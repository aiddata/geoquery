from pathlib import Path

import yaml
from catalog.access import (
    resolve_feature_collection_for_tiles,
    resolve_feature_collections_for_tiles,
    visible_feature_collections,
)
from django.db import connections
from django.http import HttpResponse, HttpResponseBadRequest
from django.utils.cache import patch_vary_headers
from rest_framework import generics, status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .clusters import CLUSTER_MAX_ZOOM, WEB_MERCATOR_HALF_WIDTH, radius
from .matviews import CLUSTER_POINTS_TABLE
from .models import FeatMap, FeatureCollection
from .search import collections_by_feature_name, search_collection_titles

_MVT_CONTENT_TYPE = "application/vnd.mapbox-vector-tile"

# MVT layer name of the multi-collection endpoint. The frontend matches on it
# via `source-layer` (MULTI_TILE_LAYER in frontend/src/lib/api.ts).
MULTI_TILE_LAYER = "boundaries"

# MVT layer of point clusters, on both tile endpoints. A selection whose
# collections hold at least CLUSTER_MIN_FEATURES features between them is drawn
# as clusters instead of polygons, in every tile up to CLUSTER_MAX_ZOOM
# (features.clusters): each a point carrying `count`, its features in all, and
# fc_<id>, each collection's share. The frontend matches on it via
# `source-layer` (CLUSTER_TILE_LAYER in frontend/src/lib/api.ts).
CLUSTER_TILE_LAYER = "clusters"
# Over the whole selection, not per tile, so every tile of a selection agrees.
# India ADM5 (650k features) is 96 MB of polygons even at the coarsest
# simplification tier.
CLUSTER_MIN_FEATURES = 2000

# Every collection in the catalog fits (719 today), and the comma-separated
# list stays well under nginx's 8 KB request line.
MAX_MULTI_TILE_FCS = 1000


class FeatureCollectionAutocompleteView(generics.ListAPIView):
    """
    API endpoint for autocomplete functionality of feature collections.
    Returns a list of feature collection names matching the search query.

    Query parameters:
    - q: Search query string (searches in name, title, and description)
    - limit: Maximum number of results to return (default: 10; 0 = no limit)
    - places: "1" to also return collections with a feature named like q
      ("Utah" finds USA ADM1), after the title matches. Each result then has
      matched_places (up to 3 feature names), matched_place_count, and
      matched_places_approximate (true for closest spellings, not matches).
    """

    # How many collections found through feature names are added to the title matches
    MAX_PLACE_SETS = 10

    def get(self, request, *args, **kwargs):
        query = request.query_params.get("q", "").strip()
        try:
            limit = int(request.query_params.get("limit", 10))
        except (ValueError, TypeError):
            return Response(
                {"error": "limit must be an integer"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Start with the collections visible to the caller. User uploads are
        # never public so they are already excluded, but say so explicitly: an
        # ephemeral upload must not become selectable just because someone
        # added it to a catalog.
        queryset = visible_feature_collections(
            request.user, FeatureCollection.objects.using("replica")
        ).filter(is_user_upload=False)
        visible = queryset

        aliases, approximate = {}, False
        if query:
            # Accent-insensitive, with countries' other names and close spellings (GEO-58)
            found = search_collection_titles(queryset, query)
            queryset, aliases, approximate = found.collections, found.aliases, found.approximate
        else:
            queryset = queryset.order_by("name")

        # Limit results (limit=0 means no limit)
        if limit > 0:
            queryset = queryset[:limit]
        collections = list(queryset)
        title_ids = {fc.id for fc in collections}

        # Collections found through a feature's name: title matches keep their
        # place, and gain the matched names when they have them; the rest follow.
        places = {}
        if query and request.query_params.get("places") == "1":
            matches = collections_by_feature_name(visible, query, max_sets=self.MAX_PLACE_SETS)
            places = {m.fc.id: m for m in matches}
            listed = {fc.id for fc in collections}
            collections += [m.fc for m in matches if m.fc.id not in listed]

        # Return simplified data for autocomplete with grouping info
        results = [
            {
                "id": fc.id,
                "name": fc.name,
                "title": fc.title,
                "short_name": fc.short_name,
                "description": fc.description,
                "bbox": list(fc.spatial_extent.extent) if fc.spatial_extent else None,
                "group_name": fc.group_name,
                "group_title": fc.group_title,
                "group_class": fc.group_class,
                "group_level": fc.group_level,
                "source_name": fc.source_name,
                "source_url": fc.source_url,
                "license": fc.license,
                "license_url": fc.license_url,
                "citation": fc.citation,
                "tags": fc.tags or [],
                "date_added": fc.date_added.isoformat() if fc.date_added else None,
                **(
                    {
                        "matched_places": places[fc.id].names,
                        "matched_place_count": places[fc.id].count,
                        "matched_places_approximate": places[fc.id].approximate,
                    }
                    if fc.id in places
                    else {}
                ),
                # Why a set matched when its title doesn't say: the other name
                # its country goes by, or that the title is a close spelling
                **({"matched_alias": aliases[iso3]} if (iso3 := (fc.other or {}).get("boundaryISO")) in aliases else {}),
                **({"approximate": True} if approximate and fc.id in title_ids else {}),
            }
            for fc in collections
        ]

        return Response(results)


def feature_collection_vector_tiles(request, fc_name, z, x, y):
    """
    Return MVT vector tiles for a given feature collection.

    URL parameters:
    - fc_name: Name of the feature collection
    - z, x, y: Tile coordinates (zoom, x, y)

    Returns Mapbox Vector Tile (MVT) format for use with MapLibre GL JS.
    Standard FCs use pre-simplified matviews. User-upload FCs use per-request
    dynamic simplification to avoid rebuilding shared matviews for unknown geometry.

    Visibility is resolved in Python (see catalog.access) rather than in the
    SQL, so the tile builders take a resolved fc id. This costs no extra query:
    it replaces the is_user_upload probe this view already ran, and removes the
    correlated subquery from each statement.
    """
    fc = resolve_feature_collection_for_tiles(request.user, fc_name)
    if fc is None:
        # An empty tile rather than a 404: it is byte-for-byte what an unknown
        # name produced before this change, and it keeps MapLibre from logging
        # an error for every tile in the viewport.
        return HttpResponse(b"", content_type=_MVT_CONTENT_TYPE)

    if fc.is_user_upload:
        # Dynamic simplify at request time. The z<=5 tier uses a finer
        # tolerance than the matview equivalent because custom requests
        # typically render fewer / smaller features, so the per-tile vertex
        # budget can afford more detail without hurting render performance.
        # Never clustered: uploads have no points (see features.matviews).
        if z <= 5:
            sql = _mvt_sql_dynamic_simplify(0.01)
        elif z <= 9:
            sql = _mvt_sql_dynamic_simplify(0.003)
        elif z <= 12:
            sql = _mvt_sql_dynamic_simplify(0.0003)
        else:
            sql = _mvt_sql_user_upload_raw()
    else:
        table = _simplified_table_for_zoom(z)
        sql = _mvt_sql_simplified(table) if table else _mvt_sql_raw()

    # Param order: layer_name, z/x/y (AsMVTGeom), fc_id, z/x/y (&&), z/x/y (Intersects).
    # The first param stays the *name*: it is the MVT layer name, which the
    # frontend matches on via `source-layer`. Only the WHERE param is an id.
    params = [fc_name, z, x, y, fc.id, z, x, y, z, x, y]

    # The visibility resolution above deliberately stays on the primary so a
    # freshly revoked catalog grant takes effect immediately; only the bulk
    # geometry read -- by far the hottest query in the app -- goes to a standby.
    with connections["replica"].cursor() as cursor:
        # User uploads have no points, so they never cluster.
        if not fc.is_user_upload and _clusters_selection(cursor, z, [fc.id]):
            body = _cluster_layer(cursor, z, x, y, [fc.id])
        else:
            cursor.execute(sql, params)
            result = cursor.fetchone()
            body = bytes(result[0]) if result and result[0] else b""
    response = HttpResponse(body, content_type=_MVT_CONTENT_TYPE)
    if not fc.public:
        # Behind a shared cache, one caller's permissioned tile must never be
        # served to another.
        response["Cache-Control"] = "private, no-store"
        patch_vary_headers(response, ["Cookie"])
    return response


def multi_feature_collection_vector_tiles(request, z, x, y):
    """
    Return one MVT tile covering several feature collections at once.

    Query parameters:
    - fc: comma-separated FeatureCollection ids

    All features go into a single layer, MULTI_TILE_LAYER, each carrying `id`
    (Feature.id), `fc_id` and `name`, so the map styles the selection with one
    source and data-driven expressions instead of a source per collection.

    Ids the caller may not see are dropped, as are user uploads (see
    catalog.access.resolve_feature_collections_for_tiles).
    """
    raw = request.GET.get("fc", "").strip()
    if not raw:
        return HttpResponseBadRequest("fc parameter is required")
    try:
        requested = sorted({int(v) for v in raw.split(",") if v.strip()})
    except ValueError:
        return HttpResponseBadRequest("fc must be a comma-separated list of integers")
    if not requested:
        return HttpResponseBadRequest("fc parameter is required")
    if len(requested) > MAX_MULTI_TILE_FCS:
        return HttpResponseBadRequest(
            f"fc may list at most {MAX_MULTI_TILE_FCS} feature collections"
        )

    fcs = resolve_feature_collections_for_tiles(request.user, requested)

    if fcs:
        table = _simplified_table_for_zoom(z)
        sql = _mvt_sql_multi(table) if table else _mvt_sql_multi_raw()
        with connections["replica"].cursor() as cursor:
            fc_ids = [fc.id for fc in fcs]
            if _clusters_selection(cursor, z, fc_ids):
                body = _cluster_layer(cursor, z, x, y, fc_ids)
            else:
                # Param order: layer_name, z/x/y (AsMVTGeom), fc_ids, z/x/y (&&), z/x/y (Intersects).
                params = [MULTI_TILE_LAYER, z, x, y, fc_ids, z, x, y, z, x, y]
                cursor.execute(sql, params)
                result = cursor.fetchone()
                body = bytes(result[0]) if result and result[0] else b""
    else:
        body = b""

    response = HttpResponse(body, content_type=_MVT_CONTENT_TYPE)
    # The tile is the same for every caller only when every requested id is a
    # public collection. Otherwise its content depends on the caller's grants
    # -- a granted private collection is in it, an ungranted one is silently
    # missing -- so no shared cache may store it.
    public_ids = {fc.id for fc in fcs if fc.public}
    if len(public_ids) < len(requested):
        response["Cache-Control"] = "private, no-store"
        patch_vary_headers(response, ["Cookie"])
    return response


_SIMPLIFIED_VIEWS = frozenset(
    {
        "features_simplified_z0_5",
        "features_simplified_z6_9",
        "features_simplified_z10_12",
    }
)


def _simplified_table_for_zoom(z):
    """Pre-simplified geometry table for zoom z, or None above z12, where
    tiles come from the raw geometry instead."""
    if z <= 5:
        return "features_simplified_z0_5"
    if z <= 9:
        return "features_simplified_z6_9"
    if z <= 12:
        return "features_simplified_z10_12"
    return None


def _clusters_selection(cursor, z, fc_ids):
    """Whether tiles at zoom z draw this selection as clusters.

    Counted from the zoom-0 clusters: a handful of rows per collection.
    """
    if z > CLUSTER_MAX_ZOOM:
        return False
    cursor.execute(
        f"SELECT coalesce(sum(n), 0) FROM {CLUSTER_POINTS_TABLE}"
        " WHERE fc_id = ANY(%s::integer[]) AND z = 0",
        [fc_ids],
    )
    return cursor.fetchone()[0] >= CLUSTER_MIN_FEATURES


def _cluster_layer(cursor, z, x, y, fc_ids):
    """The CLUSTER_TILE_LAYER for one tile: the selected collections' clusters
    at zoom z, merged across collections (_CLUSTER_TILE_SQL)."""
    w = WEB_MERCATOR_HALF_WIDTH
    size = 2 * w / 2**z
    r = radius(z)
    last = 2**z - 1
    cursor.execute(
        _CLUSTER_TILE_SQL,
        {
            "layer": CLUSTER_TILE_LAYER,
            "fc_ids": fc_ids,
            "z": z,
            "x": x,
            "y": y,
            "r": r,
            "r2": r * r,
            "xmin": -w + x * size,
            "xmax": -w + (x + 1) * size,
            "ymin": w - (y + 1) * size,
            "ymax": w - y * size,
            # The tile owns its west and north edges; the last column and row
            # also own the world's east and south edges.
            "last_col": x == last,
            "last_row": y == last,
        },
    )
    result = cursor.fetchone()
    return bytes(result[0]) if result and result[0] else b""


# Clusters from different collections merge; a collection's own never do.
# Order clusters by weight, n, ties broken by id: then
#
#   - an anchor is a cluster with no heavier cluster of another collection
#     within r;
#   - every other cluster joins the heaviest anchor of another collection
#     within r, or, with none in reach, stays on its own;
#   - each anchor and the clusters that joined it are drawn as one, at their
#     weighted mean, in the tile that holds that point.
#
# Every decision looks at most r away, and a merged cluster is within r of its
# anchor, so reading 4r around the tile gives exactly the whole selection's
# answer: anchors are exact within 3r of the tile, choices within 2r, and the
# groups drawn here have anchors within r and members within 2r. No seams.
#
# Neighbours within r are found on a grid of r-sized cells by hash join on
# (cx, cy), rather than ST_DWithin, which a CTE has no index for. Postgres
# estimates one row for every CTE here, so anything it would join row by row
# against `pairs` (134k rows for every collection at z0) is written as NOT IN,
# which it runs as one hashed lookup however many rows it expects.
_CLUSTER_TILE_SQL = f"""
    WITH c AS MATERIALIZED (
        SELECT id, fc_id, n, x, y,
            floor(x / %(r)s)::bigint AS cx,
            floor(y / %(r)s)::bigint AS cy,
            x BETWEEN %(xmin)s - 3 * %(r)s AND %(xmax)s + 3 * %(r)s
                AND y BETWEEN %(ymin)s - 3 * %(r)s AND %(ymax)s + 3 * %(r)s AS near3,
            x BETWEEN %(xmin)s - 2 * %(r)s AND %(xmax)s + 2 * %(r)s
                AND y BETWEEN %(ymin)s - 2 * %(r)s AND %(ymax)s + 2 * %(r)s AS near2
        FROM (
            SELECT id, fc_id, n, ST_X(pt) AS x, ST_Y(pt) AS y
            FROM {CLUSTER_POINTS_TABLE}
            -- ::integer[]: btree_gist cannot index integer = ANY(smallint[]),
            -- which psycopg sends a list of small ints as.
            WHERE fc_id = ANY(%(fc_ids)s::integer[]) AND z = %(z)s
                AND pt && ST_MakeEnvelope(
                    %(xmin)s - 4 * %(r)s, %(ymin)s - 4 * %(r)s,
                    %(xmax)s + 4 * %(r)s, %(ymax)s + 4 * %(r)s, 3857)
        ) window_points
    ),
    -- Every cluster within 3r of the tile, paired with each cluster of another
    -- collection within r of it.
    pairs AS MATERIALIZED (
        SELECT a.id AS aid, a.n AS an, a.near2, b.id AS bid, b.n AS bn
        FROM c a
        CROSS JOIN (VALUES (-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 0),
                           (0, 1), (1, -1), (1, 0), (1, 1)) AS o(dx, dy)
        JOIN c b ON b.cx = a.cx + o.dx AND b.cy = a.cy + o.dy
        WHERE a.near3 AND b.fc_id <> a.fc_id
            AND (b.x - a.x) * (b.x - a.x) + (b.y - a.y) * (b.y - a.y) <= %(r2)s
    ),
    -- Clusters with a heavier neighbour: not anchors. Exact within 3r.
    outranked AS MATERIALIZED (
        SELECT DISTINCT aid FROM pairs
        WHERE bn > an OR (bn = an AND bid > aid)
    ),
    -- Each cluster within 2r that joins an anchor, and which: its heaviest
    -- neighbour that is not outranked. Those neighbours are within 3r, where
    -- outranked is exact. An anchor never has one: of two neighbours, the
    -- lighter is outranked.
    joins AS MATERIALIZED (
        SELECT DISTINCT ON (aid) aid, bid AS head
        FROM pairs
        WHERE near2 AND bid NOT IN (SELECT aid FROM outranked)
        ORDER BY aid, bn DESC, bid DESC
    ),
    members AS (
        SELECT coalesce(j.head, c.id) AS head, c.fc_id, c.n, c.x, c.y
        FROM c LEFT JOIN joins j ON j.aid = c.id
        WHERE c.near2
    ),
    per_fc AS (
        SELECT head, fc_id, sum(n) AS n, sum(n * x) AS sx, sum(n * y) AS sy
        FROM members GROUP BY head, fc_id
    ),
    groups AS (
        SELECT
            sum(sx) / sum(n) AS mx,
            sum(sy) / sum(n) AS my,
            sum(n)::integer AS count,
            jsonb_object_agg('fc_' || fc_id, n) AS counts
        FROM per_fc GROUP BY head
    )
    SELECT ST_AsMVT(t.*, %(layer)s) FROM (
        SELECT
            ST_AsMVTGeom(
                ST_SetSRID(ST_MakePoint(mx, my), 3857),
                ST_TileEnvelope(%(z)s, %(x)s, %(y)s), 4096, 0, false
            ) AS geom,
            count,
            counts
        FROM groups
        WHERE mx >= %(xmin)s AND (mx < %(xmax)s OR %(last_col)s)
            AND my <= %(ymax)s AND (my > %(ymin)s OR %(last_row)s)
    ) t
"""


def _mvt_sql_multi(view_name):
    """Like _mvt_sql_simplified, for a list of fc ids. One layer for all of
    them, with fc_id so the frontend can style per collection; no attr.

    fc_id = ANY(...) together with the envelope test is a bitmap scan on the
    (fc_id, shape) GiST index. Measured on a copy of production's z0_5 table,
    joining unnest(ids) instead was never meaningfully faster, and for large
    selections it planned a nested loop per collection, up to 250x slower.

    Features are written in (fc_id, id) order. Where collections share an
    edge, the one drawn last colors it, so the order has to stay the same as
    the selection changes and from one request to the next (GEO-118).
    """
    assert view_name in _SIMPLIFIED_VIEWS, f"Unknown simplified view: {view_name!r}"
    return f"""
        SELECT ST_AsMVT(mvtgeoms.*, %s ORDER BY mvtgeoms.fc_id, mvtgeoms.id) AS mvt FROM (
            SELECT
                ST_AsMVTGeom(
                    sv.shape,
                    ST_TileEnvelope(%s, %s, %s),
                    4096, 256, true
                ) AS geom,
                sv.geom_id AS id,
                sv.fc_id,
                sv.name
            FROM {view_name} sv
            WHERE sv.fc_id = ANY(%s)
                AND sv.shape && ST_TileEnvelope(%s, %s, %s)
                AND ST_Intersects(sv.shape, ST_TileEnvelope(%s, %s, %s))
        ) mvtgeoms
        WHERE mvtgeoms.geom IS NOT NULL
    """


def _mvt_sql_multi_raw():
    """Like _mvt_sql_raw, for a list of fc ids (see _mvt_sql_multi, including
    why features are ordered)."""
    return """
        SELECT ST_AsMVT(mvtgeoms.*, %s ORDER BY mvtgeoms.fc_id, mvtgeoms.id) AS mvt FROM (
            SELECT
                ST_AsMVTGeom(
                    ST_Transform(f.shape, 3857),
                    ST_TileEnvelope(%s, %s, %s),
                    4096, 256, true
                ) AS geom,
                f.id,
                fm.fc_id,
                fm.name
            FROM feat_map fm
            JOIN features f ON fm.geom_id = f.id
            WHERE fm.fc_id = ANY(%s)
                AND f.shape && ST_Transform(ST_TileEnvelope(%s, %s, %s), 4326)
                AND ST_Intersects(
                    f.shape,
                    ST_Transform(ST_TileEnvelope(%s, %s, %s), 4326)
                )
        ) mvtgeoms
        WHERE mvtgeoms.geom IS NOT NULL
    """


def _mvt_sql_simplified(view_name):
    assert view_name in _SIMPLIFIED_VIEWS, f"Unknown simplified view: {view_name!r}"
    return f"""
        SELECT ST_AsMVT(mvtgeoms.*, %s) AS mvt FROM (
            SELECT
                ST_AsMVTGeom(
                    sv.shape,
                    ST_TileEnvelope(%s, %s, %s),
                    4096, 256, true
                ) AS geom,
                sv.geom_id AS id,
                sv.name,
                sv.attr
            FROM {view_name} sv
            WHERE sv.fc_id = %s
                AND sv.shape && ST_TileEnvelope(%s, %s, %s)
                AND ST_Intersects(sv.shape, ST_TileEnvelope(%s, %s, %s))
        ) mvtgeoms
        WHERE mvtgeoms.geom IS NOT NULL
    """


class FeatureIdsView(APIView):
    """
    GET /api/features/ids/?fc=1,2,3

    Returns all Feature.ids belonging to the given FeatureCollection ids.
    Used by the frontend to resolve whole-FC selections to a flat feature list
    before submitting a request.
    """

    # Authentication left at the project default so catalog grants resolve.
    permission_classes = [AllowAny]

    def get(self, request):
        fc_param = request.query_params.get("fc", "").strip()
        if not fc_param:
            return Response({"error": "fc parameter is required"}, status=400)

        try:
            fc_ids = [int(v) for v in fc_param.split(",") if v.strip()]
        except ValueError:
            return Response(
                {"error": "fc must be a comma-separated list of integers"}, status=400
            )

        feature_ids = list(
            FeatMap.objects.using("replica")
            .filter(
                fc__in=visible_feature_collections(
                    request.user, FeatureCollection.objects.using("replica")
                ).filter(id__in=fc_ids)
            )
            .values_list("geom_id", flat=True)
            .distinct()
        )
        return Response({"featureIds": feature_ids})


class IntersectingCollectionsView(APIView):
    """
    GET /api/features/intersecting/?bbox=west,south,east,north

    Ids of the visible boundary sets with a feature inside the box: the map's
    area-of-interest tool. Checked against the features rather than each set's
    extent, which for a set crossing the antimeridian (US counties, Russia,
    Fiji) spans nearly every longitude and would match any box.

    Sets whose extent lies inside the box match outright; the rest whose extent
    touches it are checked through features_simplified_z6_9's (fc_id, shape)
    index, stopping at the first feature found.
    """

    permission_classes = [AllowAny]

    def get(self, request):
        try:
            west, south, east, north = (
                float(v) for v in request.query_params.get("bbox", "").split(",")
            )
        except ValueError:
            return Response(
                {"error": "bbox must be west,south,east,north in degrees"}, status=400
            )
        # Web Mercator stops short of the poles
        south, north = max(south, -85.0), min(north, 85.0)
        west, east = max(west, -180.0), min(east, 180.0)
        if west >= east or south >= north:
            return Response({"error": "bbox is empty"}, status=400)

        visible = list(
            visible_feature_collections(
                request.user, FeatureCollection.objects.using("replica")
            )
            .filter(is_user_upload=False)
            .values_list("id", flat=True)
        )
        sql = """
            WITH box AS (SELECT ST_MakeEnvelope(%s, %s, %s, %s, 4326) AS g)
            SELECT fc.id
            FROM feature_collections fc, box
            WHERE fc.id = ANY(%s)
              AND fc.spatial_extent && box.g
              AND (
                ST_Within(fc.spatial_extent, box.g)
                OR EXISTS (
                    SELECT 1 FROM features_simplified_z6_9 s
                    WHERE s.fc_id = fc.id
                      AND s.shape && ST_Transform(box.g, 3857)
                      AND ST_Intersects(s.shape, ST_Transform(box.g, 3857))
                )
              )
            ORDER BY fc.id
        """
        with connections["replica"].cursor() as cursor:
            cursor.execute(sql, [west, south, east, north, visible])
            ids = [row[0] for row in cursor.fetchall()]
        return Response({"ids": ids})


def _normalize_preset(preset: dict) -> dict:
    """A preset with every key present: list fields default to [], and
    `members` is a list of boundary set names, or None for a rule preset."""
    out = dict(preset)
    for key in ("tags", "any_tags", "exclude_tags", "aliases"):
        out[key] = list(out.get(key) or [])
    members = out.get("members")
    out["members"] = [str(m) for m in members] if members else None
    return out


class BoundaryPresetsView(APIView):
    """
    GET /api/features/presets/

    Returns boundary presets loaded from config/boundary_presets.yaml.
    Each preset defines filter criteria (group_class, group_level, tags) that
    the frontend can use to batch-select boundaries client-side.

    The YAML is cached but reloaded automatically when the file's mtime changes,
    so edits are picked up without restarting the backend.
    """

    authentication_classes = []
    permission_classes = [AllowAny]

    _presets_cache = None
    _cache_mtime = None

    @classmethod
    def _load_presets(cls):
        """Load boundary presets from YAML, reloading if the file has changed.

        Also called directly by public_api.views.PublicBoundaryPresetsView —
        changing this method's signature or return shape affects that
        external consumer too.
        """
        config_path = Path(__file__).parent.parent / "config" / "boundary_presets.yaml"
        try:
            current_mtime = config_path.stat().st_mtime
        except FileNotFoundError:
            cls._presets_cache = []
            cls._cache_mtime = None
            return cls._presets_cache

        if cls._presets_cache is not None and cls._cache_mtime == current_mtime:
            return cls._presets_cache

        with open(config_path, "r") as f:
            data = yaml.safe_load(f) or {}
            cls._presets_cache = sorted(
                (_normalize_preset(p) for p in data.get("presets", [])),
                key=lambda p: p.get("sort_order", 999),
            )
            cls._cache_mtime = current_mtime
            return cls._presets_cache

    def get(self, request):
        presets = self._load_presets()
        return Response(presets)


def _mvt_sql_raw():
    """SQL for generating MVT tiles from the raw (unsimplified) geometry.

    Exposes f.id (Feature.id) as the tile feature id for client-side selection.
    """
    return """
        SELECT ST_AsMVT(mvtgeoms.*, %s) AS mvt FROM (
            SELECT
                ST_AsMVTGeom(
                    ST_Transform(f.shape, 3857),
                    ST_TileEnvelope(%s, %s, %s),
                    4096, 256, true
                ) AS geom,
                f.id,
                fm.name,
                fm.attr
            FROM feat_map fm
            JOIN features f ON fm.geom_id = f.id
            WHERE fm.fc_id = %s
                AND f.shape && ST_Transform(ST_TileEnvelope(%s, %s, %s), 4326)
                AND ST_Intersects(
                    f.shape,
                    ST_Transform(ST_TileEnvelope(%s, %s, %s), 4326)
                )
        ) mvtgeoms
        WHERE mvtgeoms.geom IS NOT NULL
    """


def _mvt_sql_dynamic_simplify(tolerance: float) -> str:
    """SQL for user-upload FCs: ST_Simplify applied per request at the given
    degree tolerance. No matview needed. Takes a resolved fc id -- visibility
    is decided by the caller (see catalog.access)."""
    return f"""
        SELECT ST_AsMVT(mvtgeoms.*, %s) AS mvt FROM (
            SELECT
                ST_AsMVTGeom(
                    ST_Transform(ST_Simplify(f.shape, {tolerance}), 3857),
                    ST_TileEnvelope(%s, %s, %s),
                    4096, 256, true
                ) AS geom,
                f.id,
                fm.name
            FROM feat_map fm
            JOIN features f ON fm.geom_id = f.id
            WHERE fm.fc_id = %s
                AND f.shape && ST_Transform(ST_TileEnvelope(%s, %s, %s), 4326)
                AND ST_Intersects(
                    f.shape,
                    ST_Transform(ST_TileEnvelope(%s, %s, %s), 4326)
                )
        ) mvtgeoms
        WHERE mvtgeoms.geom IS NOT NULL
    """


def _mvt_sql_user_upload_raw() -> str:
    """Raw geometry for user-upload FCs at high zoom. Takes a resolved fc id --
    visibility is decided by the caller (see catalog.access)."""
    return """
        SELECT ST_AsMVT(mvtgeoms.*, %s) AS mvt FROM (
            SELECT
                ST_AsMVTGeom(
                    ST_Transform(f.shape, 3857),
                    ST_TileEnvelope(%s, %s, %s),
                    4096, 256, true
                ) AS geom,
                f.id,
                fm.name
            FROM feat_map fm
            JOIN features f ON fm.geom_id = f.id
            WHERE fm.fc_id = %s
                AND f.shape && ST_Transform(ST_TileEnvelope(%s, %s, %s), 4326)
                AND ST_Intersects(
                    f.shape,
                    ST_Transform(ST_TileEnvelope(%s, %s, %s), 4326)
                )
        ) mvtgeoms
        WHERE mvtgeoms.geom IS NOT NULL
    """
