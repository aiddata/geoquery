import math
import struct
from unittest import mock

from django.contrib.gis.geos import GEOSGeometry, Polygon
from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from features.models import Feature, FeatureCollection
from geoquery.testing import ReplicaReadsTestMixin


def make_feature_collection(**overrides):
    defaults = dict(
        active=True,
        public=True,
        name="test-fc",
        path="test-fc",
        title="Test Feature Collection",
    )
    defaults.update(overrides)
    return FeatureCollection.objects.create(**defaults)


class SearchActivePublicTests(TestCase):
    def test_filters_to_active_and_public(self):
        active_public = make_feature_collection(name="active-public", path="active-public")
        make_feature_collection(name="inactive", path="inactive", active=False)
        make_feature_collection(name="private", path="private", public=False)

        results = list(FeatureCollection.search_active_public())

        self.assertEqual(results, [active_public])

    def test_filters_by_search_query_across_name_title_description(self):
        make_feature_collection(name="wm-districts", path="wm-districts", title="William & Mary Districts")
        make_feature_collection(
            name="other-fc",
            path="other-fc",
            title="Other",
            description="Mentions William somewhere",
        )
        make_feature_collection(name="unrelated", path="unrelated", title="Unrelated")

        results = FeatureCollection.search_active_public("William")

        self.assertEqual({fc.name for fc in results}, {"wm-districts", "other-fc"})

    def test_empty_query_returns_all_active_public_ordered_by_name(self):
        make_feature_collection(name="zzz", path="zzz")
        make_feature_collection(name="aaa", path="aaa")

        results = list(FeatureCollection.search_active_public())

        self.assertEqual([fc.name for fc in results], ["aaa", "zzz"])


class FeatureCollectionAutocompleteViewTests(ReplicaReadsTestMixin, TestCase):
    def test_response_shape_matches_expected_fields(self):
        make_feature_collection(name="test-fc", path="test-fc")

        response = self.client.get(reverse("features:feature-collection-autocomplete"), {"q": "test"})

        self.assertEqual(response.status_code, 200)
        results = response.json()
        self.assertEqual(len(results), 1)
        expected_keys = {
            "id",
            "name",
            "title",
            "short_name",
            "description",
            "bbox",
            "group_name",
            "group_title",
            "group_class",
            "group_level",
            "source_name",
            "source_url",
            "license",
            "license_url",
            "citation",
            "tags",
            "date_added",
            "feature_count",
        }
        self.assertEqual(set(results[0].keys()), expected_keys)
        self.assertEqual(results[0]["name"], "test-fc")

    def test_excludes_inactive_and_private_collections(self):
        make_feature_collection(name="visible", path="visible")
        make_feature_collection(name="inactive", path="inactive", active=False)
        make_feature_collection(name="private", path="private", public=False)

        response = self.client.get(reverse("features:feature-collection-autocomplete"))

        self.assertEqual(response.status_code, 200)
        names = {fc["name"] for fc in response.json()}
        self.assertEqual(names, {"visible"})

    def test_invalid_limit_returns_400(self):
        response = self.client.get(reverse("features:feature-collection-autocomplete"), {"limit": "abc"})

        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.json())


def _varint(buf, i):
    value = shift = 0
    while True:
        byte = buf[i]
        i += 1
        value |= (byte & 0x7F) << shift
        shift += 7
        if byte < 0x80:
            return value, i


def _fields(buf):
    """(field number, wire type, value) for each field of a protobuf message."""
    i = 0
    while i < len(buf):
        key, i = _varint(buf, i)
        field, wire = key >> 3, key & 7
        if wire == 0:
            value, i = _varint(buf, i)
        elif wire == 2:
            length, i = _varint(buf, i)
            value, i = buf[i : i + length], i + length
        elif wire == 1:
            value, i = buf[i : i + 8], i + 8
        elif wire == 5:
            value, i = buf[i : i + 4], i + 4
        else:
            raise ValueError(f"unsupported wire type {wire}")
        yield field, wire, value


def tile_at(z, lon, lat):
    """z/x/y of the web mercator tile holding lon, lat."""
    n = 2**z
    x = int((lon + 180) / 360 * n)
    y = int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)
    return f"{z}/{x}/{y}"


def _decode_value(buf):
    """An MVT Value message: string, float, double, int, uint, sint or bool."""
    ((field, _, value),) = _fields(buf)
    if field == 1:
        return value.decode()
    if field == 2:
        return struct.unpack("<f", value)[0]
    if field == 3:
        return struct.unpack("<d", value)[0]
    if field == 4:
        return value - (1 << 64) if value >= 1 << 63 else value
    if field == 6:
        return (value >> 1) ^ -(value & 1)
    if field == 7:
        return bool(value)
    return value


def decode_mvt_properties(body):
    """{layer name: [properties of each feature]} from an MVT tile.

    Geometry is skipped, except that a single point is given as `_point`:
    (x, y) in tile units, 0..4096, y down.
    """
    layers = {}
    for field, _, layer in _fields(bytes(body)):
        if field != 3:
            continue
        name, keys, values, features = None, [], [], []
        for f, _, v in _fields(layer):
            if f == 1:
                name = v.decode()
            elif f == 2:
                features.append(v)
            elif f == 3:
                keys.append(v.decode())
            elif f == 4:
                values.append(_decode_value(v))
        decoded = []
        for feature in features:
            tags, geom_type, geometry = [], None, []
            for f, wire, v in _fields(feature):
                if f in (2, 4):
                    j, ints = 0, tags if f == 2 else geometry
                    while j < len(v):
                        t, j = _varint(v, j)
                        ints.append(t)
                elif f == 3:
                    geom_type = v
            props = {keys[k]: values[t] for k, t in zip(tags[::2], tags[1::2])}
            if geom_type == 1 and len(geometry) == 3:
                # One MoveTo: zigzag-encoded x, y in tile units, y down.
                props["_point"] = tuple((g >> 1) ^ -(g & 1) for g in geometry[1:])
            decoded.append(props)
        layers[name] = decoded
    return layers


class FeaturePointsTests(TestCase):
    square = Polygon(((0, 0), (0, 2), (2, 2), (2, 0), (0, 0)), srid=4326)

    def _points(self, fc_id):
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT fm_id, geom_id, ST_SRID(pt), ST_AsText(ST_Transform(pt, 4326))"
                " FROM features_points WHERE fc_id = %s",
                [fc_id],
            )
            return cursor.fetchall()

    def test_update_writes_a_3857_centroid_per_feature(self):
        from features.matviews import update_simplified_geometries
        from features.models import FeatMap

        fc = make_feature_collection()
        feature = Feature.objects.create(shape=self.square)
        fm = FeatMap.objects.create(fc=fc, geom=feature, name="unit")

        update_simplified_geometries(fc.id)

        [(fm_id, geom_id, srid, wkt)] = self._points(fc.id)
        self.assertEqual((fm_id, geom_id, srid), (fm.id, feature.id, 3857))
        point = GEOSGeometry(wkt)
        self.assertAlmostEqual(point.x, 1, places=6)
        self.assertAlmostEqual(point.y, 1, places=6)

    def test_update_replaces_and_remove_deletes(self):
        from features.matviews import remove_simplified_geometries, update_simplified_geometries
        from features.models import FeatMap

        fc = make_feature_collection()
        feature = Feature.objects.create(shape=self.square)
        FeatMap.objects.create(fc=fc, geom=feature)

        update_simplified_geometries(fc.id)
        update_simplified_geometries(fc.id)
        self.assertEqual(len(self._points(fc.id)), 1)

        remove_simplified_geometries(fc.id)
        self.assertEqual(self._points(fc.id), [])


class MultiCollectionTileTests(ReplicaReadsTestMixin, TestCase):
    # Tile geometry is read through the "replica" alias.

    @staticmethod
    def _square(x, y):
        return Polygon(((x, y), (x + 1, y), (x + 1, y + 1), (x, y + 1), (x, y)), srid=4326)

    def setUp(self):
        from features.matviews import update_simplified_geometries
        from features.models import FeatMap

        self.fcs = []
        # Both squares sit inside z2 tile 2/1/1 (lon 0..90, lat 0..66.5).
        for name, x in (("fc-west", 1.0), ("fc-east", 10.0)):
            fc = make_feature_collection(name=name, path=name)
            feature = Feature.objects.create(shape=self._square(x, 1.0))
            FeatMap.objects.create(fc=fc, geom=feature, name=f"{name} unit")
            update_simplified_geometries(fc.id)
            self.fcs.append(fc)

    def _get(self, zxy, ids):
        return self.client.get(
            f"/api/features/multitiles/{zxy}.mvt?fc={','.join(str(i) for i in ids)}"
        )

    def test_tile_holds_every_selected_collection_in_one_layer(self):
        response = self._get("2/2/1", [fc.id for fc in self.fcs])
        self.assertEqual(response.status_code, 200)
        body = response.content
        # MVT stores layer names, keys and string values verbatim.
        self.assertIn(b"boundaries", body)
        self.assertIn(b"fc_id", body)
        self.assertIn(b"fc-west unit", body)
        self.assertIn(b"fc-east unit", body)

    def test_unselected_collections_are_left_out(self):
        body = self._get("2/2/1", [self.fcs[0].id]).content
        self.assertIn(b"fc-west unit", body)
        self.assertNotIn(b"fc-east unit", body)

    def test_tile_away_from_the_features_is_empty(self):
        response = self._get("2/0/0", [fc.id for fc in self.fcs])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"")

    def test_per_collection_endpoint_keeps_its_layer_name(self):
        body = self.client.get("/api/features/tiles/fc-west/2/2/1.mvt").content
        self.assertIn(b"fc-west", body)
        self.assertNotIn(b"boundaries", body)

    def test_simplified_tables_have_composite_fc_shape_index(self):
        tables = [
            "features_simplified_z0_5",
            "features_simplified_z6_9",
            "features_simplified_z10_12",
        ]
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT tablename FROM pg_indexes"
                " WHERE indexname = tablename || '_fc_id_shape_idx'"
                " AND indexdef ILIKE '%%USING gist (fc_id, shape)%%'"
            )
            self.assertEqual(sorted(r[0] for r in cursor.fetchall()), sorted(tables))


class MultiCollectionTileOrderTests(ReplicaReadsTestMixin, TestCase):
    """Features come out in (fc_id, id) order, whatever order the rows are
    stored in: where collections share an edge, the one drawn last colors
    it, so the order must not change with the selection (GEO-118)."""

    def setUp(self):
        from features.matviews import update_simplified_geometries
        from features.models import FeatMap

        # One square shared by both collections, so every tile over it holds
        # both. Rows are written for the later collection first, so storage
        # order is the reverse of the order the tile should use.
        square = MultiCollectionTileTests._square(1.0, 1.0)
        self.first = make_feature_collection(name="fc-first", path="fc-first")
        self.second = make_feature_collection(name="fc-second", path="fc-second")
        for fc in (self.second, self.first):
            FeatMap.objects.create(
                fc=fc, geom=Feature.objects.create(shape=square), name=f"{fc.name} unit"
            )
            update_simplified_geometries(fc.id)

    def _order(self, zxy):
        ids = f"{self.first.id},{self.second.id}"
        body = self.client.get(f"/api/features/multitiles/{zxy}.mvt?fc={ids}").content
        # MVT stores string values in the order features first use them.
        first, second = body.find(b"fc-first unit"), body.find(b"fc-second unit")
        self.assertNotEqual(first, -1)
        self.assertNotEqual(second, -1)
        return first < second

    def test_simplified_tiles_order_by_collection(self):
        self.assertTrue(self._order("2/2/1"))

    def test_raw_tiles_order_by_collection(self):
        # z13 is past the simplified tables; this tile lies inside the square.
        self.assertTrue(self._order("13/4130/4061"))


class IntersectingCollectionsTests(ReplicaReadsTestMixin, TestCase):
    @staticmethod
    def _square(x, y):
        return Polygon(((x, y), (x + 1, y), (x + 1, y + 1), (x, y + 1), (x, y)), srid=4326)

    def _collection(self, name, squares):
        from django.contrib.gis.geos import MultiPolygon

        from features.matviews import update_simplified_geometries
        from features.models import FeatMap

        shapes = [self._square(x, y) for x, y in squares]
        fc = make_feature_collection(
            name=name, path=name, spatial_extent=MultiPolygon(shapes, srid=4326).envelope
        )
        for i, shape in enumerate(shapes):
            FeatMap.objects.create(fc=fc, geom=Feature.objects.create(shape=shape), name=f"{name} {i}")
        update_simplified_geometries(fc.id)
        return fc

    def setUp(self):
        self.west = self._collection("west", [(1, 1)])
        self.east = self._collection("east", [(10, 1)])
        # Features at both ends of the map: its extent spans every longitude
        self.wide = self._collection("wide", [(-179, 1), (177, 1)])

    def _ids(self, bbox):
        response = self.client.get(f"/api/features/intersecting/?bbox={bbox}")
        self.assertEqual(response.status_code, 200)
        return response.json()["ids"]

    def test_matches_sets_with_a_feature_in_the_box(self):
        self.assertEqual(self._ids("0,0,3,3"), [self.west.id])
        self.assertEqual(self._ids("0,0,12,3"), [self.west.id, self.east.id])

    def test_a_wide_extent_alone_does_not_match(self):
        self.assertNotIn(self.wide.id, self._ids("5,0,7,3"))
        self.assertIn(self.wide.id, self._ids("176,0,179,3"))

    def test_a_box_covering_everything_matches_all(self):
        self.assertEqual(self._ids("-180,-80,180,80"), sorted([self.west.id, self.east.id, self.wide.id]))

    def test_hidden_collections_are_left_out(self):
        self.east.public = False
        self.east.save()
        self.assertEqual(self._ids("0,0,12,3"), [self.west.id])

    def test_bad_bbox_is_rejected(self):
        for bad in ("", "1,2,3", "a,b,c,d", "5,0,1,3"):
            self.assertEqual(
                self.client.get(f"/api/features/intersecting/?bbox={bad}").status_code, 400
            )


class ClusterHierarchyTests(SimpleTestCase):
    """features.clusters.build_hierarchy, on points in EPSG:3857 metres."""

    @staticmethod
    def _cloud(seed, count, x0, y0, spread):
        import numpy as np

        rng = np.random.default_rng(seed)
        return x0 + rng.random(count) * spread, y0 + rng.random(count) * spread

    def test_every_level_holds_every_point(self):
        from features.clusters import CLUSTER_MAX_ZOOM, build_hierarchy

        x, y = self._cloud(0, 5000, 7.5e6, 2.5e6, 4e5)
        levels = build_hierarchy(x, y)
        self.assertEqual(len(levels), CLUSTER_MAX_ZOOM + 1)
        for lx, ly, ln in levels:
            self.assertEqual(int(ln.sum()), 5000)
            self.assertEqual(len(lx), len(ly))
        # Coarser zooms have no more clusters than finer ones.
        sizes = [len(ln) for _, _, ln in levels]
        self.assertEqual(sizes, sorted(sizes))

    def test_points_within_the_radius_merge_and_far_ones_do_not(self):
        from features.clusters import CLUSTER_MAX_ZOOM, build_hierarchy, radius

        r = radius(CLUSTER_MAX_ZOOM)
        # Two points a quarter radius apart, and one ten radii away; on both
        # sides of 0, where grid cells change sign.
        x = [-r / 8, r / 8, 10 * r]
        y = [0.0, 0.0, 0.0]
        lx, _, ln = build_hierarchy(x, y)[CLUSTER_MAX_ZOOM]
        self.assertEqual(sorted(ln.tolist()), [1, 2])
        self.assertAlmostEqual(lx[ln == 2][0], 0, delta=r / 8)
        # At zoom 0 the radius spans all three.
        self.assertEqual(build_hierarchy(x, y)[0][2].tolist(), [3])

    def test_input_order_does_not_matter(self):
        import numpy as np

        from features.clusters import build_hierarchy

        x, y = self._cloud(1, 500, -3e6, 1e6, 1e5)
        flip = np.arange(500)[::-1]
        for a, b in zip(build_hierarchy(x, y), build_hierarchy(x[flip], y[flip])):
            for u, v in zip(a, b):
                np.testing.assert_array_equal(u, v)

    def test_points_beyond_the_mercator_world_are_clamped_to_its_edge(self):
        # A polar centroid (Antarctica's) is far south of the tiled world;
        # clamped, the last row of tiles still counts it.
        from features.clusters import WEB_MERCATOR_HALF_WIDTH as w
        from features.clusters import build_hierarchy

        _, ly, ln = build_hierarchy([0.0], [-43e6])[0]
        self.assertEqual((ly.tolist(), ln.tolist()), ([-w], [1]))

    def test_no_points(self):
        from features.clusters import build_hierarchy

        for lx, _, ln in build_hierarchy([], []):
            self.assertEqual((len(lx), len(ln)), (0, 0))


class ClusteredTileTests(ReplicaReadsTestMixin, TestCase):
    """A selection over the threshold is clusters in every tile up to
    CLUSTER_MAX_ZOOM, merged across collections exactly as the whole
    selection would be."""

    @staticmethod
    def _square(x, y, size=0.01):
        return Polygon(
            ((x, y), (x + size, y), (x + size, y + size), (x, y + size), (x, y)), srid=4326
        )

    def _collection(self, name, origins, **fields):
        from features.matviews import update_simplified_geometries
        from features.models import FeatMap

        fc = make_feature_collection(name=name, path=name, **fields)
        for i, (x, y) in enumerate(origins):
            feature = Feature.objects.create(shape=self._square(x, y))
            FeatMap.objects.create(fc=fc, geom=feature, name=f"{name} {i}")
        update_simplified_geometries(fc.id)
        return fc

    @staticmethod
    def _scatter(seed, count, lon0, lat0, spread):
        import random

        rng = random.Random(seed)
        return [
            (lon0 + rng.random() * spread, lat0 + rng.random() * spread) for _ in range(count)
        ]

    def setUp(self):
        # Three overlapping collections around lon 0..8, lat 0..8, which
        # straddle tile edges at every zoom (lon 0 and lat 0 are edges at all
        # of them). The threshold is patched to 10 below.
        self.big = self._collection("big", self._scatter(1, 60, -2, -2, 8))
        self.mid = self._collection("mid", self._scatter(2, 20, -1, -1, 6))
        self.small = self._collection("small", self._scatter(3, 4, 0, 0, 4))
        self.fcs = [self.big, self.mid, self.small]
        patcher = mock.patch("features.views.CLUSTER_MIN_FEATURES", 10)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _tile(self, z, x, y, fcs):
        response = self.client.get(
            f"/api/features/multitiles/{z}/{x}/{y}.mvt"
            f"?fc={','.join(str(fc.id) for fc in fcs)}"
        )
        self.assertEqual(response.status_code, 200)
        return decode_mvt_properties(response.content)

    @staticmethod
    def _shares(cluster):
        """{fc id: count} from a cluster's fc_<id> properties."""
        return {
            int(key[3:]): int(value) for key, value in cluster.items() if key.startswith("fc_")
        }

    def _all_tiles(self, z, fcs, west=-3, south=-3, east=7, north=7):
        """Every cluster at zoom z, from every tile over lon -3..7, lat -3..7,
        or the given bounds."""
        x0, y1 = (int(v) for v in tile_at(z, west, south).split("/")[1:])
        x1, y0 = (int(v) for v in tile_at(z, east, north).split("/")[1:])
        clusters = []
        for x in range(x0, x1 + 1):
            for y in range(y0, y1 + 1):
                clusters += self._tile(z, x, y, fcs).get("clusters", [])
        return clusters

    def _reference(self, z, fcs):
        """The merge of the whole selection at zoom z, with nothing outside it
        left out, as sorted (count, shares) pairs."""
        from features.clusters import merge_selection, radius

        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT id, fc_id, n, ST_X(pt), ST_Y(pt) FROM features_cluster_points"
                " WHERE fc_id = ANY(%s::integer[]) AND z = %s",
                [[fc.id for fc in fcs], z],
            )
            rows = cursor.fetchall()
        return sorted(
            (count, sorted(shares.items()))
            for _, _, count, shares in merge_selection(rows, radius(z))
        )

    def test_tiles_match_the_whole_selection_merge(self):
        from features.clusters import CLUSTER_MAX_ZOOM

        for z in range(2, CLUSTER_MAX_ZOOM + 1):
            with self.subTest(z=z):
                tiles = sorted(
                    (c["count"], sorted(self._shares(c).items()))
                    for c in self._all_tiles(z, self.fcs)
                )
                self.assertEqual(tiles, self._reference(z, self.fcs))

    def test_collections_merge_into_each_other(self):
        # At zoom 2 the radius is 11 degrees: everything is one cluster.
        [cluster] = self._all_tiles(2, self.fcs)
        self.assertEqual(
            self._shares(cluster), {self.big.id: 60, self.mid.id: 20, self.small.id: 4}
        )

    def test_clusters_left_by_one_round_merge_in_the_next(self):
        # Along one line at lat 10, in radii at zoom 4: heavy at -0.9, heavier
        # than next at 0; lone at 0.9 and lonelier at 0.95. heavy is the only
        # anchor, and next joins it. lone and lonelier are both outranked,
        # with no anchor in reach, so after one round they sit 0.05 radii
        # apart (GEO-142). The next round merges them.
        from features.clusters import WEB_MERCATOR_HALF_WIDTH, radius

        z = 4
        step = radius(z) / WEB_MERCATOR_HALF_WIDTH * 180

        def at(offset, count):
            return [(20 + offset * step, 10)] * count

        fcs = [
            self._collection("heavy", at(-0.9, 40)),
            self._collection("next", at(0, 30)),
            self._collection("lone", at(0.9, 5)),
            self._collection("lonelier", at(0.95, 4)),
        ]
        heavy, nxt, lone, lonelier = (fc.id for fc in fcs)
        drawn = sorted((sorted(self._shares(c).items()) for c in self._all_tiles(z, fcs, 15, 5, 26, 15)))
        self.assertEqual(
            drawn,
            [[(heavy, 40), (nxt, 30)], [(lone, 5), (lonelier, 4)]],
        )

    def test_no_two_merged_clusters_are_within_the_radius(self):
        from features.clusters import CLUSTER_MAX_ZOOM, merge_selection, radius

        for z in range(0, CLUSTER_MAX_ZOOM + 1):
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT id, fc_id, n, ST_X(pt), ST_Y(pt) FROM features_cluster_points"
                    " WHERE fc_id = ANY(%s::integer[]) AND z = %s",
                    [[fc.id for fc in self.fcs], z],
                )
                drawn = merge_selection(cursor.fetchall(), radius(z))
            r2 = radius(z) ** 2
            for i, a in enumerate(drawn):
                for b in drawn[i + 1 :]:
                    alone = len(a[3]) == 1 and a[3].keys() == b[3].keys()
                    with self.subTest(z=z, a=a[2], b=b[2]):
                        self.assertTrue(
                            alone or (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 > r2,
                        )

    def test_a_collection_alone_is_drawn_as_stored(self):
        from features.clusters import CLUSTER_MAX_ZOOM

        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT n FROM features_cluster_points WHERE fc_id = %s AND z = %s",
                [self.big.id, CLUSTER_MAX_ZOOM],
            )
            stored = sorted(n for (n,) in cursor.fetchall())
        tiles = self._all_tiles(CLUSTER_MAX_ZOOM, [self.big])
        self.assertEqual(sorted(c["count"] for c in tiles), stored)
        self.assertTrue(all(self._shares(c) == {self.big.id: c["count"]} for c in tiles))

    def test_selection_under_the_threshold_is_polygons(self):
        # At z6: the test squares are too small to survive the z0-5 tier.
        lon, lat = self._scatter(3, 1, 0, 0, 4)[0]
        z, x, y = (int(v) for v in tile_at(6, lon + 0.005, lat + 0.005).split("/"))
        layers = self._tile(z, x, y, [self.small])
        self.assertNotIn("clusters", layers)
        self.assertIn("boundaries", layers)

    def test_threshold_counts_the_whole_selection(self):
        # mid (20) + small (4) clears a threshold of 21; mid alone does not.
        with mock.patch("features.views.CLUSTER_MIN_FEATURES", 21):
            self.assertNotIn("clusters", self._tile(2, 2, 1, [self.mid]))
            self.assertIn("clusters", self._tile(2, 2, 1, [self.mid, self.small]))

    def _shapes_tile(self):
        """z/x/y at zoom 6 (the z0-5 tier drops the small test squares) of a
        tile holding some of big's features."""
        lon, lat = self._scatter(1, 1, -2, -2, 8)[0]
        return tile_at(6, lon + 0.005, lat + 0.005)

    def test_shapes_draws_a_tile_with_few_features_as_polygons(self):
        fcs = ",".join(str(fc.id) for fc in self.fcs)
        url = f"/api/features/multitiles/{self._shapes_tile()}.mvt?fc={fcs}"
        clustered = decode_mvt_properties(self.client.get(url).content)
        layers = decode_mvt_properties(self.client.get(url + "&shapes=1").content)
        self.assertNotIn("clusters", layers)
        self.assertEqual(
            len({(f["fc_id"], f["id"]) for f in layers["boundaries"]}),
            sum(c["count"] for c in clustered["clusters"]),
        )

    def test_shapes_still_clusters_a_tile_with_too_many_features(self):
        fcs = ",".join(str(fc.id) for fc in self.fcs)
        url = f"/api/features/multitiles/{self._shapes_tile()}.mvt?fc={fcs}&shapes=1"
        with mock.patch("features.views.SHAPES_TILE_MAX_FEATURES", 0):
            layers = decode_mvt_properties(self.client.get(url).content)
        self.assertIn("clusters", layers)
        self.assertNotIn("boundaries", layers)

    def test_shapes_on_the_single_collection_endpoint(self):
        url = f"/api/features/tiles/big/{self._shapes_tile()}.mvt"
        self.assertIn("clusters", decode_mvt_properties(self.client.get(url).content))
        layers = decode_mvt_properties(self.client.get(url + "?shapes=1").content)
        self.assertNotIn("clusters", layers)
        self.assertIn("big", layers)

    def test_counts_tiles_are_clusters_whatever_is_drawn(self):
        fcs = ",".join(str(fc.id) for fc in self.fcs)
        url = f"/api/features/multitiles/{self._shapes_tile()}.mvt?fc={fcs}"
        plain = decode_mvt_properties(self.client.get(url).content)
        counts = decode_mvt_properties(self.client.get(url + "&counts=1&shapes=1").content)
        self.assertEqual(counts, plain)
        self.assertIn("clusters", counts)

    def test_counts_tiles_are_empty_where_the_selection_is_never_clusters(self):
        from features.clusters import CLUSTER_MAX_ZOOM

        url = f"/api/features/multitiles/{self._shapes_tile()}.mvt?fc={self.small.id}&counts=1"
        self.assertEqual(self.client.get(url).content, b"")
        lon, lat = self._scatter(1, 1, -2, -2, 8)[0]
        zxy = tile_at(CLUSTER_MAX_ZOOM + 1, lon + 0.005, lat + 0.005)
        fcs = ",".join(str(fc.id) for fc in self.fcs)
        url = f"/api/features/multitiles/{zxy}.mvt?fc={fcs}&counts=1"
        self.assertEqual(self.client.get(url).content, b"")

    def test_counts_on_the_single_collection_endpoint(self):
        url = f"/api/features/tiles/big/{self._shapes_tile()}.mvt"
        self.assertEqual(
            decode_mvt_properties(self.client.get(url + "?counts=1").content),
            decode_mvt_properties(self.client.get(url).content),
        )

    def test_polygons_above_max_zoom(self):
        from features.clusters import CLUSTER_MAX_ZOOM

        z = CLUSTER_MAX_ZOOM + 1
        lon, lat = self._scatter(1, 1, -2, -2, 8)[0]
        zxy = tile_at(z, lon + 0.005, lat + 0.005)
        layers = decode_mvt_properties(
            self.client.get(f"/api/features/multitiles/{zxy}.mvt?fc={self.big.id}").content
        )
        self.assertNotIn("clusters", layers)
        self.assertIn("boundaries", layers)

    def test_single_collection_endpoint_clusters_too(self):
        layers = decode_mvt_properties(
            self.client.get("/api/features/tiles/big/2/2/1.mvt").content
        )
        self.assertNotIn("big", layers)
        self.assertGreater(sum(c["count"] for c in layers["clusters"]), 0)

    def test_refresh_replaces_and_remove_deletes_the_clusters(self):
        from features.matviews import remove_simplified_geometries, update_simplified_geometries

        def stored():
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT count(DISTINCT z), sum(n) FROM features_cluster_points"
                    " WHERE fc_id = %s",
                    [self.small.id],
                )
                return cursor.fetchone()

        from features.clusters import CLUSTER_MAX_ZOOM

        update_simplified_geometries(self.small.id)
        self.assertEqual(stored(), (CLUSTER_MAX_ZOOM + 1, 4 * (CLUSTER_MAX_ZOOM + 1)))
        remove_simplified_geometries(self.small.id)
        self.assertEqual(stored(), (0, None))


class GeoboundariesTitleTests(TestCase):
    def test_collection_title_appends_known_canonical(self):
        from features.management.commands.ingest_geoboundaries import collection_title

        def title(canonical):
            return collection_title(
                {"title": "geoBoundaries v6 - Ghana ADM2", "other": {"boundaryCanonical": canonical}}
            )

        self.assertEqual(title("Districts"), "geoBoundaries v6 - Ghana ADM2 (Districts)")
        self.assertEqual(title("  Districts "), "geoBoundaries v6 - Ghana ADM2 (Districts)")
        for missing in ("", "   ", "Unknown", "unknown", "gbOpen", "nan", None):
            self.assertEqual(title(missing), "geoBoundaries v6 - Ghana ADM2", missing)
        self.assertEqual(
            collection_title({"title": "geoBoundaries v6 - Ghana ADM2", "other": {}}),
            "geoBoundaries v6 - Ghana ADM2",
        )

        def adm0(canonical):
            return collection_title(
                {
                    "title": "geoBoundaries v6 - Ghana ADM0",
                    "other": {"boundaryType": "ADM0", "boundaryCanonical": canonical},
                }
            )

        for missing in ("Republic of Ghana", "Country", "", "Unknown", "gbOpen", None):
            self.assertEqual(adm0(missing), "geoBoundaries v6 - Ghana ADM0 (Country)", missing)

    def test_migration_updates_existing_titles_once_and_reverses(self):
        import importlib

        migration = importlib.import_module(
            "features.migrations.0015_geoboundaries_canonical_titles"
        )
        rows = {
            "gB_57dcd43_GHA_ADM2": ("ADM2", "Districts"),
            "gB_57dcd43_GHA_ADM1": ("ADM1", "Unknown"),
            "gB_57dcd43_BIH_ADM2": ("ADM2", "gbOpen"),
            "gB_57dcd43_BIH_ADM0": ("ADM0", "gbOpen"),
            "gB_57dcd43_BEN_ADM0": ("ADM0", ""),
            "gB_57dcd43_TGO_ADM0": ("ADM0", "Republic"),
            "other_GHA_ADM2": ("ADM2", "Districts"),
        }
        for name, (level, canonical) in rows.items():
            FeatureCollection.objects.create(
                name=name, path=f"/{name}", title=f"T {name}",
                other={"boundaryType": level, "boundaryCanonical": canonical},
            )
        FeatureCollection.objects.create(
            name="gB_57dcd43_NOM_ADM1", path="/none", title="T none", other={}
        )
        changed = {
            "gB_57dcd43_GHA_ADM2": "T gB_57dcd43_GHA_ADM2 (Districts)",
            "gB_57dcd43_BIH_ADM0": "T gB_57dcd43_BIH_ADM0 (Country)",
            "gB_57dcd43_BEN_ADM0": "T gB_57dcd43_BEN_ADM0 (Country)",
            "gB_57dcd43_TGO_ADM0": "T gB_57dcd43_TGO_ADM0 (Republic)",
        }

        def titles():
            return dict(FeatureCollection.objects.values_list("name", "title"))

        before = titles()
        with connection.cursor() as cursor:
            cursor.execute(migration.FORWARD)
            cursor.execute(migration.FORWARD)
        after = titles()
        self.assertEqual(after, {**before, **changed})
        with connection.cursor() as cursor:
            cursor.execute(migration.REVERSE)
        self.assertEqual(titles(), before)


class GeoboundariesAdm0TitleTests(TestCase):
    def test_migration_makes_every_adm0_a_country_and_reverses(self):
        import importlib

        migration = importlib.import_module(
            "features.migrations.0016_geoboundaries_adm0_country_titles"
        )
        rows = {
            # name: (level, canonical, title after 0015)
            "gB_57dcd43_FJI_ADM0": ("ADM0", "Republic of Fiji", "T FJI (Republic of Fiji)"),
            "gB_57dcd43_BEN_ADM0": ("ADM0", "", "T BEN (Country)"),
            "gB_57dcd43_NEW_ADM0": ("ADM0", "Republic", "T NEW"),
            "gB_57dcd43_FJI_ADM1": ("ADM1", "Divisions", "T FJI1 (Divisions)"),
            "gB_57dcd43_ODD_ADM1": ("ADM1", "Country", "T ODD (Country)"),
        }
        for name, (level, canonical, title) in rows.items():
            FeatureCollection.objects.create(
                name=name, path=f"/{name}", title=title,
                other={"boundaryType": level, "boundaryCanonical": canonical},
            )

        def titles():
            return dict(FeatureCollection.objects.values_list("name", "title"))

        before = titles()
        with connection.cursor() as cursor:
            cursor.execute(migration.FORWARD)
            cursor.execute(migration.FORWARD)
        self.assertEqual(
            titles(),
            {
                **before,
                "gB_57dcd43_FJI_ADM0": "T FJI (Country)",
                "gB_57dcd43_NEW_ADM0": "T NEW (Country)",
            },
        )
        with connection.cursor() as cursor:
            cursor.execute(migration.REVERSE)
        self.assertEqual(
            titles(), {**before, "gB_57dcd43_NEW_ADM0": "T NEW (Republic)"}
        )


class GeoboundariesLevelNameTitleTests(TestCase):
    def test_collection_title_prefers_level_name(self):
        from features.management.commands.ingest_geoboundaries import collection_title

        def title(other, level="ADM2"):
            return collection_title(
                {"title": f"geoBoundaries v8 - Afghanistan {level}", "other": {"boundaryType": level, **other}}
            )

        self.assertEqual(
            title({"boundaryCanonical": "wuleswali", "levelName": "District"}),
            "geoBoundaries v8 - Afghanistan ADM2 (District)",
        )
        # A level that is the whole country can be named Country below ADM0
        self.assertEqual(
            title({"boundaryCanonical": "Republic of Lebanon", "levelName": "Country"}, "ADM1"),
            "geoBoundaries v8 - Afghanistan ADM1 (Country)",
        )
        # Without levelName, the canonical rules still apply
        self.assertEqual(
            title({"boundaryCanonical": "Districts", "levelName": None}),
            "geoBoundaries v8 - Afghanistan ADM2 (Districts)",
        )
        self.assertEqual(title({"boundaryCanonical": "Unknown", "levelName": "  "}), "geoBoundaries v8 - Afghanistan ADM2")
        self.assertEqual(title({"boundaryCanonical": "Islamic Republic"}, "ADM0"), "geoBoundaries v8 - Afghanistan ADM0 (Country)")

    def test_migration_retitles_with_level_name_once_and_reverses(self):
        import importlib

        migration = importlib.import_module("features.migrations.0017_geoboundaries_level_name_titles")
        rows = {
            # name: (level, canonical, levelName, title after 0016)
            "gB_57dcd43_AFG_ADM2": ("ADM2", "wuleswali", "District", "T AFG2 (wuleswali)"),
            "gB_57dcd43_GHA_ADM2": ("ADM2", "Districts", "District", "T GHA2 (Districts)"),
            "gB_57dcd43_FJI_ADM0": ("ADM0", "Republic of Fiji", "Country", "T FJI (Country)"),
            "gB_57dcd43_LBN_ADM1": ("ADM1", "Republic of Lebanon", "Country", "T LBN1 (Republic of Lebanon)"),
            "gB_57dcd43_NOR_ADM2": ("ADM2", "Unknown", "Municipality", "T NOR2"),
            "gB_57dcd43_SAM_ADM1": ("ADM1", "District", "District", "T SAM1 (District)"),
            "gB_57dcd43_NUL_ADM1": ("ADM1", "Regions", None, "T NUL1 (Regions)"),
            "other_AFG_ADM2": ("ADM2", "wuleswali", "District", "T other (wuleswali)"),
        }
        for name, (level, canonical, level_name, title) in rows.items():
            other = {"boundaryType": level, "boundaryCanonical": canonical}
            if level_name is not None:
                other["levelName"] = level_name
            FeatureCollection.objects.create(name=name, path=f"/{name}", title=title, other=other)

        def titles():
            return dict(FeatureCollection.objects.values_list("name", "title"))

        before = titles()
        with connection.cursor() as cursor:
            cursor.execute(migration.FORWARD)
            cursor.execute(migration.FORWARD)
        self.assertEqual(
            titles(),
            {
                **before,
                "gB_57dcd43_AFG_ADM2": "T AFG2 (District)",
                "gB_57dcd43_GHA_ADM2": "T GHA2 (District)",
                "gB_57dcd43_LBN_ADM1": "T LBN1 (Country)",
                "gB_57dcd43_NOR_ADM2": "T NOR2 (Municipality)",
            },
        )
        with connection.cursor() as cursor:
            cursor.execute(migration.REVERSE)
        self.assertEqual(titles(), before)


class GeoBoundariesVersionTagTests(SimpleTestCase):
    def test_version_comes_from_the_title(self):
        from features.management.commands.ingest_geoboundaries import collection_tags, version_tag

        meta = {"title": "geoBoundaries v6 - Ghana ADM1", "tags": ["geoboundaries", "administrative"]}
        self.assertEqual(version_tag(meta), "geoboundaries_v6")
        self.assertEqual(collection_tags(meta), ["geoboundaries", "administrative", "geoboundaries_v6"])

    def test_metadata_version_wins_and_is_normalised(self):
        from features.management.commands.ingest_geoboundaries import version_tag

        self.assertEqual(version_tag({"title": "geoBoundaries v6 - X", "other": {"version": "7"}}), "geoboundaries_v7")
        self.assertEqual(version_tag({"title": "x", "other": {"version": "V8"}}), "geoboundaries_v8")

    def test_unknown_version_adds_no_tag_and_no_duplicates(self):
        from features.management.commands.ingest_geoboundaries import collection_tags, version_tag

        self.assertIsNone(version_tag({"title": "Some boundaries"}))
        self.assertEqual(collection_tags({"title": "Some boundaries", "tags": ["a"]}), ["a"])
        already = {"title": "geoBoundaries v6 - X", "tags": ["geoboundaries_v6"]}
        self.assertEqual(collection_tags(already), ["geoboundaries_v6"])


class BoundaryPresetConfigTests(SimpleTestCase):
    """The shipped config/boundary_presets.yaml loads into well-formed presets."""

    def presets(self):
        from features.views import BoundaryPresetsView

        BoundaryPresetsView._presets_cache = None
        return BoundaryPresetsView._load_presets()

    def test_every_preset_is_a_rule_or_a_list(self):
        for p in self.presets():
            with self.subTest(preset=p["name"]):
                self.assertTrue(p["name"])
                for key in ("tags", "any_tags", "exclude_tags", "aliases"):
                    self.assertIsInstance(p[key], list)
                if p["members"] is not None:
                    self.assertTrue(all(isinstance(m, str) and m for m in p["members"]))

    def test_geoboundaries_rules_are_pinned_to_a_release(self):
        rules = [p for p in self.presets() if p["members"] is None and p.get("source_name") == "geoBoundaries"]
        self.assertTrue(rules)
        for p in rules:
            self.assertIn("geoboundaries_v6", p["tags"])

    def test_list_preset_carries_its_members(self):
        na = next(p for p in self.presets() if p["name"] == "North America ADM1")
        self.assertIn("gB_57dcd43_USA_ADM1", na["members"])
        self.assertIn("NA ADM1", na["aliases"])


class IngestFeatureNameTests(TestCase):
    """Feature names come from the column the dataset names them in."""

    def setUp(self):
        import tempfile
        from pathlib import Path

        self.dir = Path(tempfile.mkdtemp())

    def write(self, name, ingest, features):
        import json

        geojson = self.dir / f"{name}.geojson"
        geojson.write_text(json.dumps({"type": "FeatureCollection", "features": [
            {"type": "Feature", "properties": props,
             "geometry": {"type": "Polygon", "coordinates": [[[i, 0], [i + 1, 0], [i + 1, 1], [i, 0]]]}}
            for i, props in enumerate(features)
        ]}))
        ingest_json = self.dir / f"{name}.json"
        ingest_json.write_text(json.dumps({"name": name, "path": str(geojson), "title": name, **ingest}))
        return str(ingest_json)

    def names(self, fc_name):
        from features.models import FeatMap

        return sorted(FeatMap.objects.filter(fc__name=fc_name).values_list("name", flat=True), key=str)

    def test_generic_ingest_uses_name_field(self):
        from django.core.management import call_command

        path = self.write("atlas_test", {"name_field": "City Name"},
                          [{"City Name": "Accra", "Country": "Ghana"}, {"City Name": " Lagos ", "Country": "Nigeria"}])
        call_command("ingest_boundary", path, "--no-refresh-views", stdout=mock.MagicMock())
        self.assertEqual(self.names("atlas_test"), ["Accra", "Lagos"])
        # name_field configures the ingest; it isn't stored on the collection
        self.assertFalse(hasattr(FeatureCollection.objects.get(name="atlas_test"), "name_field"))

    def test_generic_ingest_defaults_to_shape_name(self):
        from django.core.management import call_command

        path = self.write("gb_style", {}, [{"shapeName": "Ashanti"}, {"shapeName": None}])
        call_command("ingest_boundary", path, "--no-refresh-views", stdout=mock.MagicMock())
        self.assertEqual(self.names("gb_style"), ["Ashanti", None])

    def test_metadata_only_rerun_fills_names_from_stored_attributes(self):
        import json
        from pathlib import Path

        from django.core.management import call_command

        path = self.write("late_names", {}, [{"City Name": "Accra"}, {"City Name": "Lagos"}])
        call_command("ingest_boundary", path, "--no-refresh-views", stdout=mock.MagicMock())
        self.assertEqual(self.names("late_names"), [None, None])

        ingest = json.loads(Path(path).read_text())
        Path(path).write_text(json.dumps({**ingest, "name_field": "City Name"}))
        call_command("ingest_boundary", path, "--no-refresh-views", stdout=mock.MagicMock())
        self.assertEqual(self.names("late_names"), ["Accra", "Lagos"])

        # Without name_field, a rerun leaves existing names alone
        Path(path).write_text(json.dumps(ingest))
        call_command("ingest_boundary", path, "--no-refresh-views", stdout=mock.MagicMock())
        self.assertEqual(self.names("late_names"), ["Accra", "Lagos"])

    def test_ingest_stores_feature_count(self):
        from django.core.management import call_command

        path = self.write("counted", {}, [{"shapeName": "A"}, {"shapeName": "B"}, {"shapeName": "C"}])
        call_command("ingest_boundary", path, "--no-refresh-views", stdout=mock.MagicMock())
        self.assertEqual(FeatureCollection.objects.get(name="counted").feature_count, 3)

        # Reloading the geometry replaces the features, and the count with them
        path = self.write("counted", {}, [{"shapeName": "A"}])
        call_command("ingest_boundary", path, "--no-refresh-views", "--reload-geometry", stdout=mock.MagicMock())
        self.assertEqual(FeatureCollection.objects.get(name="counted").feature_count, 1)

    def test_tiger_ingest_uses_namelsad(self):
        from django.core.management import call_command

        path = self.write("TIGER_TEST_COUNTY", {},
                          [{"NAME": "Baltimore", "NAMELSAD": "Baltimore County"},
                           {"NAME": "Baltimore", "NAMELSAD": "Baltimore city"}])
        call_command("ingest_tiger", "--path", path, stdout=mock.MagicMock())
        self.assertEqual(self.names("TIGER_TEST_COUNTY"), ["Baltimore County", "Baltimore city"])
        self.assertEqual(FeatureCollection.objects.get(name="TIGER_TEST_COUNTY").feature_count, 2)

    def test_feature_name_cleans_values(self):
        from features.feature_names import MAX_LENGTH, feature_name

        self.assertEqual(feature_name("  Accra "), "Accra")
        for nothing in (None, "", "   ", float("nan")):
            self.assertIsNone(feature_name(nothing))
        self.assertEqual(feature_name(40075), "40075")
        self.assertEqual(len(feature_name("x" * (MAX_LENGTH + 50))), MAX_LENGTH)


class CollectionsByFeatureNameTests(ReplicaReadsTestMixin, TestCase):
    """GEO-59: "Utah" finds the boundary set that includes Utah."""

    def setUp(self):
        from features.models import FeatMap

        self.sets = {}
        rows = {
            # name: (level, title, feature names)
            "usa1": (1, "United States ADM1 (State)", ["Utah", "Texas"]),
            "usa2": (2, "United States ADM2 (County)", ["Utah County", "Salt Lake"]),
            "ind5": (5, "India ADM5 (Village)", ["Utaha", "Kutahar", "Nagla Utaha"]),
            "gha2": (2, "Ghana ADM2 (District)", ["Kumasi Metropolitan", "Greater Ashanti"]),
            "ken1": (1, "Kenya ADM1 (County)", ["Nairobi"]),
            "hidden": (1, "Hidden ADM1", ["Utah"]),
        }
        for name, (level, title, features) in rows.items():
            fc = make_feature_collection(name=name, path=name, title=title, group_level=level,
                                         public=name != "hidden")
            for i, feature_name in enumerate(features):
                shape = Polygon(((i, 0), (i + 1, 0), (i + 1, 1), (i, 0)))
                FeatMap.objects.create(fc=fc, geom=Feature.objects.create(shape=shape), name=feature_name)
            self.sets[name] = fc

    def search(self, query, **kwargs):
        from features.search import collections_by_feature_name

        visible = FeatureCollection.objects.filter(active=True, public=True)
        return [(m.fc.name, m.names, m.count, m.approximate) for m in collections_by_feature_name(visible, query, **kwargs)]

    def test_exact_name_ranks_first_then_level(self):
        # "Utaha" starts with "utah" too, but an exact match and a lower level come first
        self.assertEqual(self.search("utah"), [
            ("usa1", ["Utah"], 1, False),
            ("usa2", ["Utah County"], 1, False),
            ("ind5", ["Utaha"], 1, False),
        ])

    def test_access_control_comes_from_the_caller(self):
        self.assertNotIn("hidden", [name for name, *_ in self.search("utah")])

    def test_substring_only_when_nothing_starts_with_the_query(self):
        self.assertEqual(self.search("ashanti"), [("gha2", ["Greater Ashanti"], 1, False)])
        # "Kumasi" starts a name, so it never reaches the substring tier
        self.assertEqual(self.search("kumasi"), [("gha2", ["Kumasi Metropolitan"], 1, False)])

    def test_misspelling_falls_back_to_closest_spelling(self):
        self.assertEqual(self.search("nairobbi"), [("ken1", ["Nairobi"], 1, True)])

    def test_names_per_set_and_count(self):
        self.assertEqual(self.search("utaha"), [("ind5", ["Utaha"], 1, False)])
        self.assertEqual(self.search("utah", max_sets=1), [("usa1", ["Utah"], 1, False)])
        result = dict((name, (names, count)) for name, names, count, _ in self.search("uta", names_per_set=1))
        self.assertEqual(result["ind5"], (["Utaha"], 1))

    def test_short_queries_find_nothing(self):
        self.assertEqual(self.search("ut"), [])

    def test_autocomplete_adds_place_matches_after_title_matches(self):
        url = reverse("features:feature-collection-autocomplete")
        # Without places=1 the response is unchanged: titles only
        self.assertEqual(self.client.get(url, {"q": "utah"}).json(), [])

        results = self.client.get(url, {"q": "utah", "places": "1"}).json()
        self.assertEqual([r["name"] for r in results], ["usa1", "usa2", "ind5"])
        self.assertEqual(results[0]["matched_places"], ["Utah"])
        self.assertEqual(results[0]["matched_place_count"], 1)
        self.assertFalse(results[0]["matched_places_approximate"])

        # A title match keeps its place and gains the names it includes
        results = self.client.get(url, {"q": "kenya", "places": "1"}).json()
        self.assertEqual([r["name"] for r in results], ["ken1"])
        self.assertNotIn("matched_places", results[0])
        results = self.client.get(url, {"q": "nairobi", "places": "1"}).json()
        self.assertEqual([(r["name"], r["matched_places"]) for r in results], [("ken1", ["Nairobi"])])


class CollectionsByFeatureNameDistinctTests(ReplicaReadsTestMixin, TestCase):
    def test_repeated_names_are_listed_once_and_counted(self):
        from features.models import FeatMap
        from features.search import collections_by_feature_name

        fc = make_feature_collection(name="tiger", path="tiger", group_level=2)
        for i, name in enumerate(["Kiowa County", "Kiowa County", "Kiowa County", "Kiowa"]):
            shape = Polygon(((i, 0), (i + 1, 0), (i + 1, 1), (i, 0)))
            FeatMap.objects.create(fc=fc, geom=Feature.objects.create(shape=shape), name=name)
        [match] = collections_by_feature_name(FeatureCollection.objects.all(), "kiowa")
        self.assertEqual((match.names, match.count), (["Kiowa", "Kiowa County"], 4))


class CountryAliasTests(SimpleTestCase):
    def test_other_names_find_the_country(self):
        from features.aliases import countries_matching

        self.assertEqual(countries_matching("Ivory Coast"), {"CIV": "Ivory Coast"})
        self.assertEqual(countries_matching("ivory"), {"CIV": "Ivory Coast"})
        self.assertEqual(countries_matching("ivroy coast"), {"CIV": "Ivory Coast"})
        self.assertEqual(countries_matching("U.S.A."), {"USA": "USA"})
        self.assertEqual(countries_matching("DRC"), {"COD": "DRC"})

    def test_codes_match_only_whole(self):
        from features.aliases import countries_matching

        self.assertEqual(countries_matching("uk"), {"GBR": "UK"})
        self.assertEqual(countries_matching("iv"), {})
        self.assertEqual(countries_matching("u"), {})

    def test_shipped_csv_is_well_formed(self):
        import csv

        from features.aliases import ALIASES_CSV

        with open(ALIASES_CSV, encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        self.assertGreater(len(rows), 500)
        for row in rows:
            self.assertRegex(row["iso3"], r"^[A-Z]{3}$", row)
            self.assertTrue(row["alias"].strip() and row["sources"].strip(), row)


class SearchCollectionTitleTests(ReplicaReadsTestMixin, TestCase):
    """GEO-58: accents, other names and misspellings in boundary search."""

    def setUp(self):
        for iso3, country in (("CIV", "Côte d'Ivoire"), ("KEN", "Kenya"), ("ARM", "Armenia"),
                              ("GBR", "United Kingdom"), ("UKR", "Ukraine")):
            make_feature_collection(
                name=f"gB_v8_{iso3}_ADM1", path=iso3, title=f"geoBoundaries v8 - {country} ADM1 (Region)",
                group_title=f"{country} - geoBoundaries v8", other={"boundaryISO": iso3},
            )

    def get(self, q):
        response = self.client.get(reverse("features:feature-collection-autocomplete"), {"q": q})
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_accents_are_ignored(self):
        self.assertEqual([r["name"] for r in self.get("cote")], ["gB_v8_CIV_ADM1"])
        self.assertNotIn("matched_alias", self.get("cote")[0])

    def test_other_names_say_which(self):
        [result] = self.get("ivory coast")
        self.assertEqual((result["name"], result["matched_alias"]), ("gB_v8_CIV_ADM1", "Ivory Coast"))
        # A code finds its country, and "uk" no longer finds Ukraine by substring of an alias
        self.assertEqual({r["name"] for r in self.get("uk")}, {"gB_v8_GBR_ADM1", "gB_v8_UKR_ADM1"})
        self.assertEqual([r.get("matched_alias") for r in self.get("uk") if r["name"] == "gB_v8_GBR_ADM1"], ["UK"])

    def test_misspellings_offer_the_closest_titles(self):
        results = self.get("kenia")
        self.assertEqual(results[0]["name"], "gB_v8_KEN_ADM1")
        self.assertTrue(all(r["approximate"] for r in results))
        # Exact matches never come with an approximate flag
        self.assertNotIn("approximate", self.get("kenya")[0])


class FeatureCountTests(TestCase):
    """A collection's stored feature count (GEO-222)."""

    def add_features(self, fc, n):
        from features.models import FeatMap

        for i in range(n):
            shape = Polygon(((i, 0), (i + 1, 0), (i + 1, 1), (i, 0)), srid=4326)
            FeatMap.objects.create(fc=fc, geom=Feature.objects.create(shape=shape), name=f"{fc.name} {i}")

    def test_refresh_counts_and_leaves_other_fields_alone(self):
        fc = make_feature_collection(name="refresh", path="refresh")
        self.add_features(fc, 4)
        updated = FeatureCollection.objects.get(pk=fc.pk).date_updated

        self.assertEqual(fc.refresh_feature_count(), 4)

        stored = FeatureCollection.objects.get(pk=fc.pk)
        self.assertEqual(stored.feature_count, 4)
        self.assertEqual(stored.date_updated, updated)

    def test_migration_backfills_every_collection_and_can_run_again(self):
        import importlib

        migration = importlib.import_module("features.migrations.0018_featurecollection_feature_count")
        full = make_feature_collection(name="full", path="full")
        make_feature_collection(name="empty", path="empty")
        stale = make_feature_collection(name="stale", path="stale", feature_count=99)
        self.add_features(full, 3)
        self.add_features(stale, 2)

        with connection.cursor() as cursor:
            cursor.execute(migration.BACKFILL_SQL)
            cursor.execute(migration.BACKFILL_SQL)

        counts = dict(FeatureCollection.objects.values_list("name", "feature_count"))
        self.assertEqual(counts, {"full": 3, "empty": 0, "stale": 2})
