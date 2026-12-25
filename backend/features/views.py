import json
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

from .clusters import (
    CLUSTER_MAX_ZOOM,
    WEB_MERCATOR_HALF_WIDTH,
    merge_reach,
    merge_selection,
    radius,
)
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
# A selection over CLUSTER_MIN_FEATURES is still drawn as polygons in a tile
# requested with shapes=1, if the tile holds at most this many of its features.
# The map asks for that when the tiles it shows hold few features between them
# (GEO-143: MapFrame.svelte, SHAPES_MAX_FEATURES, counted from counts=1 tiles),
# so a tile over this is a safety net, and is clusters as without shapes=1.
SHAPES_TILE_MAX_FEATURES = 4000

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
                # Measures a selection against the request size limit (GEO-222)
                "feature_count": fc.feature_count,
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

    Query parameters:
    - shapes=1: polygons rather than clusters, where the tile allows it
      (_clusters_tile)
    - counts=1: the selection's clusters whatever is drawn, for the map to
      count features with; empty where the selection is never clusters
      (_selection_clusters)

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
        if _wants_counts(request):
            clustered = not fc.is_user_upload and _selection_clusters(cursor, z, [fc.id])
            body = _cluster_layer(cursor, z, x, y, [fc.id]) if clustered else b""
        elif not fc.is_user_upload and _clusters_tile(
            cursor, z, x, y, [fc.id], _wants_shapes(request)
        ):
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
    - shapes=1: polygons rather than clusters, where the tile allows it
      (_clusters_tile)
    - counts=1: the selection's clusters whatever is drawn, for the map to
      count features with; empty where the selection is never clusters
      (_selection_clusters)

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
            if _wants_counts(request):
                clustered = _selection_clusters(cursor, z, fc_ids)
                body = _cluster_layer(cursor, z, x, y, fc_ids) if clustered else b""
            elif _clusters_tile(cursor, z, x, y, fc_ids, _wants_shapes(request)):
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


def _wants_shapes(request):
    return request.GET.get("shapes") == "1"


def _wants_counts(request):
    return request.GET.get("counts") == "1"


def _selection_clusters(cursor, z, fc_ids):
    """Whether the selection is clusters at zoom z unless shapes asks otherwise:
    up to CLUSTER_MAX_ZOOM, when the whole selection holds at least
    CLUSTER_MIN_FEATURES, counted from the zoom-0 clusters (a handful of rows
    per collection)."""
    if z > CLUSTER_MAX_ZOOM:
        return False
    cursor.execute(
        f"SELECT coalesce(sum(n), 0) FROM {CLUSTER_POINTS_TABLE}"
        " WHERE fc_id = ANY(%s::integer[]) AND z = 0",
        [fc_ids],
    )
    return cursor.fetchone()[0] >= CLUSTER_MIN_FEATURES


def _clusters_tile(cursor, z, x, y, fc_ids, shapes):
    """Whether this tile draws the selection as clusters rather than polygons.

    Clusters where _selection_clusters says so. With shapes, the map has
    counted few features in the tiles it shows, so the tile is polygons anyway
    when it holds at most SHAPES_TILE_MAX_FEATURES, counted from the finest
    clusters whose points fall in it.
    """
    if not _selection_clusters(cursor, z, fc_ids):
        return False
    if not shapes:
        return True
    cursor.execute(
        f"SELECT coalesce(sum(n), 0) FROM {CLUSTER_POINTS_TABLE}"
        " WHERE fc_id = ANY(%s::integer[]) AND z = %s"
        " AND pt && ST_TileEnvelope(%s, %s, %s)",
        [fc_ids, CLUSTER_MAX_ZOOM, z, x, y],
    )
    return cursor.fetchone()[0] > SHAPES_TILE_MAX_FEATURES


def _cluster_layer(cursor, z, x, y, fc_ids):
    """The CLUSTER_TILE_LAYER for one tile: the selected collections' clusters
    at zoom z, merged across collections (features.clusters.merge_selection).

    Reads the clusters within merge_reach of the tile, so the merge here is
    exactly the whole selection's, and keeps those drawn inside the tile."""
    w = WEB_MERCATOR_HALF_WIDTH
    size = 2 * w / 2**z
    xmin, xmax = -w + x * size, -w + (x + 1) * size
    ymin, ymax = w - (y + 1) * size, w - y * size
    reach = merge_reach(z)
    cursor.execute(
        _CLUSTER_WINDOW_SQL,
        {
            "fc_ids": fc_ids,
            "z": z,
            "xmin": xmin - reach,
            "ymin": ymin - reach,
            "xmax": xmax + reach,
            "ymax": ymax + reach,
        },
    )
    # The tile owns its west and north edges; the last column and row also own
    # the world's east and south edges.
    last = 2**z - 1
    drawn = [
        (cx, cy, count, shares)
        for cx, cy, count, shares in merge_selection(cursor.fetchall(), radius(z))
        if xmin <= cx and (cx < xmax or x == last) and cy <= ymax and (cy > ymin or y == last)
    ]
    if not drawn:
        return b""
    cursor.execute(
        _CLUSTER_MVT_SQL,
        {
            "layer": CLUSTER_TILE_LAYER,
            "z": z,
            "x": x,
            "y": y,
            "xs": [c[0] for c in drawn],
            "ys": [c[1] for c in drawn],
            "counts": [c[2] for c in drawn],
            "shares": [json.dumps({f"fc_{fc}": n for fc, n in c[3].items()}) for c in drawn],
        },
    )
    result = cursor.fetchone()
    return bytes(result[0]) if result and result[0] else b""


_CLUSTER_WINDOW_SQL = f"""
    SELECT id, fc_id, n, ST_X(pt), ST_Y(pt)
    FROM {CLUSTER_POINTS_TABLE}
    -- ::integer[]: btree_gist cannot index integer = ANY(smallint[]), which
    -- psycopg sends a list of small ints as.
    WHERE fc_id = ANY(%(fc_ids)s::integer[]) AND z = %(z)s
        AND pt && ST_MakeEnvelope(%(xmin)s, %(ymin)s, %(xmax)s, %(ymax)s, 3857)
"""

# `shares` is jsonb so that ST_AsMVT writes each fc_<id> key as its own property.
_CLUSTER_MVT_SQL = """
    SELECT ST_AsMVT(t.*, %(layer)s) FROM (
        SELECT
            ST_AsMVTGeom(
                ST_SetSRID(ST_MakePoint(cx, cy), 3857),
                ST_TileEnvelope(%(z)s, %(x)s, %(y)s), 4096, 0, false
            ) AS geom,
            count,
            shares AS counts
        FROM unnest(
            %(xs)s::float8[], %(ys)s::float8[], %(counts)s::integer[], %(shares)s::jsonb[]
        ) AS c(cx, cy, count, shares)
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
