from django.http import HttpResponsePermanentRedirect
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from . import openapi
from . import search as stac_search
from .base import StacApiBaseMixin
from .serializers import CollectionSerializer, ItemSerializer
from .sources import (
    all_collection_sources,
    boundary_set_location,
    get_collection_source,
    get_item,
)
from .utils import STAC_VERSION, build_url

# Only conformance classes actually implemented. No filter/CQL2 or transaction.
STAC_CONFORMANCE_CLASSES = [
    "https://api.stacspec.org/v1.0.0/core",
    "https://api.stacspec.org/v1.0.0/collections",
    "https://api.stacspec.org/v1.0.0/ogcapi-features",
    "https://api.stacspec.org/v1.0.0/item-search",
    "https://api.stacspec.org/v1.0.0/item-search#query",
    "https://api.stacspec.org/v1.0.0/item-search#sort",
    "https://api.stacspec.org/v1.0.0/item-search#fields",
    "https://api.stacspec.org/v1.0.0-rc.1/collection-search",
    "https://api.stacspec.org/v1.0.0-rc.1/collection-search#free-text",
    "http://www.opengis.net/spec/ogcapi-common-2/1.0/conf/simple-query",
    "http://www.opengis.net/spec/ogcapi-features-1/1.0/conf/core",
    "http://www.opengis.net/spec/ogcapi-features-1/1.0/conf/oas30",
    "http://www.opengis.net/spec/ogcapi-features-1/1.0/conf/geojson",
]


def _query_url(request, path, **changes):
    """This request's URL with some query parameters changed."""
    query = request.query_params.copy()
    for key, value in changes.items():
        query[key] = value
    return build_url(request, f"{path}?{query.urlencode()}" if query else path)


def _moved_boundary_set(request, name):
    """A boundary set's old collection URL, redirected to its item.

    Boundary sets were collections of their own, each with one item; they are
    now items of their source's collection (e.g. geoboundaries-v6).
    """
    location = boundary_set_location(name)
    if location is None:
        raise NotFound(f"No such collection: {name}")
    collection, item_id = location
    return HttpResponsePermanentRedirect(
        build_url(request, f"/api/stac/v1/collections/{collection}/items/{item_id}/")
    )


class StacLandingPageView(StacApiBaseMixin, APIView):
    """GET /api/stac/v1/ — STAC Catalog / OGC API landing page."""

    @openapi.landing_page
    def get(self, request):
        return Response(
            {
                "type": "Catalog",
                "stac_version": STAC_VERSION,
                "id": "geoquery-stac",
                "title": "GeoQuery STAC Catalog",
                "description": "Discovery catalog for GeoQuery datasets and boundaries.",
                "conformsTo": STAC_CONFORMANCE_CLASSES,
                "links": [
                    {"rel": "self", "href": build_url(request, "/api/stac/v1/"), "type": "application/json"},
                    {"rel": "root", "href": build_url(request, "/api/stac/v1/"), "type": "application/json"},
                    {
                        "rel": "conformance",
                        "href": build_url(request, "/api/stac/v1/conformance/"),
                        "type": "application/json",
                    },
                    {"rel": "data", "href": build_url(request, "/api/stac/v1/collections/"), "type": "application/json"},
                    *(
                        {
                            "rel": "search",
                            "href": build_url(request, "/api/stac/v1/search/"),
                            "type": "application/geo+json",
                            "method": method,
                        }
                        for method in ("GET", "POST")
                    ),
                    {
                        "rel": "service-desc",
                        "href": build_url(request, "/api/stac/v1/schema/"),
                        "type": "application/vnd.oai.openapi",
                    },
                    {"rel": "service-doc", "href": build_url(request, "/api/stac/v1/docs/"), "type": "text/html"},
                ],
            }
        )


class StacConformanceView(StacApiBaseMixin, APIView):
    """GET /api/stac/v1/conformance/"""

    @openapi.conformance
    def get(self, request):
        return Response({"conformsTo": STAC_CONFORMANCE_CLASSES})


class StacSearchView(StacApiBaseMixin, APIView):
    """GET/POST /api/stac/v1/search/"""

    @openapi.search
    def get(self, request):
        return self._search(request, request.query_params)

    @openapi.search_post
    def post(self, request):
        return self._search(request, request.data)

    def _search(self, request, params):
        if not hasattr(params, "get"):
            raise ValidationError("The request body must be a JSON object")
        query = stac_search.ItemQuery.from_params(params)
        include, exclude = stac_search.parse_fields_param(params)
        page, total = stac_search.search_items(query)
        features = ItemSerializer(page, many=True, context={"request": request}).data
        if include or exclude:
            features = [stac_search.apply_fields(f, include, exclude) for f in features]

        path = "/api/stac/v1/search/"
        links = [
            {"rel": "self", "href": _query_url(request, path), "type": "application/geo+json"},
            {"rel": "root", "href": build_url(request, "/api/stac/v1/"), "type": "application/json"},
        ]
        following = query.offset + query.limit
        if following < total:
            links.append(self._next_link(request, path, following))
        return Response(
            {
                "type": "FeatureCollection",
                "stac_version": STAC_VERSION,
                "features": features,
                "links": links,
                "numberMatched": total,
                "numberReturned": len(page),
            }
        )

    @staticmethod
    def _next_link(request, path, offset):
        link = {"rel": "next", "type": "application/geo+json", "method": request.method}
        if request.method == "POST":
            # `merge`: the client resends its own body with the offset added
            return {**link, "href": build_url(request, path), "body": {"offset": offset}, "merge": True}
        return {**link, "href": _query_url(request, path, offset=offset)}


class StacCollectionListView(StacApiBaseMixin, APIView):
    """GET /api/stac/v1/collections/?q=&bbox=&datetime=&limit=&offset="""

    @openapi.collection_list
    def get(self, request):
        params = request.query_params
        collections = CollectionSerializer(
            all_collection_sources(), many=True, context={"request": request}
        ).data
        matched = stac_search.filter_collections(collections, params)
        # Every collection unless a limit is asked for, as before
        limit = stac_search.parse_limit_param(params.get("limit"), default=None)
        offset = stac_search.parse_offset_param(params.get("offset"))
        page = matched[offset : offset + limit if limit else None]

        path = "/api/stac/v1/collections/"
        links = [
            {"rel": "self", "href": _query_url(request, path), "type": "application/json"},
            {"rel": "root", "href": build_url(request, "/api/stac/v1/"), "type": "application/json"},
        ]
        if offset + len(page) < len(matched) and page:
            links.append(
                {
                    "rel": "next",
                    "href": _query_url(request, path, offset=offset + len(page)),
                    "type": "application/json",
                }
            )
        return Response(
            {
                "collections": page,
                "links": links,
                "numberMatched": len(matched),
                "numberReturned": len(page),
            }
        )


class StacCollectionDetailView(StacApiBaseMixin, APIView):
    """GET /api/stac/v1/collections/{name}/"""

    @openapi.collection_detail
    def get(self, request, name):
        source = get_collection_source(name)
        if source is None:
            return _moved_boundary_set(request, name)
        serializer = CollectionSerializer(source, context={"request": request})
        return Response(serializer.data)


class StacItemListView(StacApiBaseMixin, APIView):
    """GET /api/stac/v1/collections/{name}/items/?limit=&offset=&bbox=&datetime="""

    @openapi.item_list
    def get(self, request, name):
        source = get_collection_source(name)
        if source is None:
            return _moved_boundary_set(request, name)

        query = stac_search.ItemQuery.from_params(request.query_params)
        query.collections = {name}
        page, total = stac_search.search_items(query, sources=[source])
        serializer = ItemSerializer(page, many=True, context={"request": request})

        path = f"/api/stac/v1/collections/{name}/items/"
        links = [
            {"rel": "self", "href": _query_url(request, path), "type": "application/geo+json"},
            {"rel": "root", "href": build_url(request, "/api/stac/v1/"), "type": "application/json"},
            {
                "rel": "collection",
                "href": build_url(request, f"/api/stac/v1/collections/{name}/"),
                "type": "application/json",
            },
        ]
        following = query.offset + query.limit
        if following < total:
            links.append(
                {
                    "rel": "next",
                    "href": _query_url(request, path, offset=following),
                    "type": "application/geo+json",
                }
            )
        return Response(
            {
                "type": "FeatureCollection",
                "stac_version": STAC_VERSION,
                "features": serializer.data,
                "links": links,
                "numberMatched": total,
                "numberReturned": len(page),
            }
        )


class StacItemDetailView(StacApiBaseMixin, APIView):
    """GET /api/stac/v1/collections/{name}/items/{item_id}/"""

    @openapi.item_detail
    def get(self, request, name, item_id):
        source = get_collection_source(name)
        if source is None:
            return _moved_boundary_set(request, name)
        item = get_item(source, item_id)
        if item is None:
            raise NotFound(f"No such item: {item_id}")
        serializer = ItemSerializer(item, context={"request": request})
        return Response(serializer.data)
