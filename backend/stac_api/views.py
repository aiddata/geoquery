from django.http import HttpResponsePermanentRedirect
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from . import search as stac_search
from .base import StacApiBaseMixin
from .serializers import CollectionSerializer, ItemSerializer
from .sources import (
    all_collection_sources,
    boundary_set_location,
    get_collection_source,
    get_item,
    get_items_for_collection,
)
from .utils import STAC_VERSION, build_url

# Only conformance classes actually implemented. No filter/CQL2, fields,
# sort, or transaction extensions.
STAC_CONFORMANCE_CLASSES = [
    "https://api.stacspec.org/v1.0.0/core",
    "https://api.stacspec.org/v1.0.0/collections",
    "https://api.stacspec.org/v1.0.0/ogcapi-features",
    "https://api.stacspec.org/v1.0.0/item-search",
    "http://www.opengis.net/spec/ogcapi-features-1/1.0/conf/core",
    "http://www.opengis.net/spec/ogcapi-features-1/1.0/conf/oas30",
    "http://www.opengis.net/spec/ogcapi-features-1/1.0/conf/geojson",
]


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
                    {"rel": "search", "href": build_url(request, "/api/stac/v1/search/"), "type": "application/geo+json"},
                    {"rel": "service-doc", "href": build_url(request, "/api/stac/v1/docs/"), "type": "text/html"},
                ],
            }
        )


class StacConformanceView(StacApiBaseMixin, APIView):
    """GET /api/stac/v1/conformance/"""

    def get(self, request):
        return Response({"conformsTo": STAC_CONFORMANCE_CLASSES})


class StacSearchView(StacApiBaseMixin, APIView):
    """GET/POST /api/stac/v1/search/"""

    def get(self, request):
        return self._search(request, request.query_params)

    def post(self, request):
        return self._search(request, request.data)

    def _search(self, request, params):
        bbox = stac_search.parse_bbox_param(params.get("bbox"))
        datetime_range = stac_search.parse_datetime_param(params.get("datetime"))
        collection_names = stac_search.parse_collections_param(params.get("collections"))
        limit = stac_search.parse_limit_param(params.get("limit"))

        matched, total = stac_search.search_items(
            bbox=bbox, datetime_range=datetime_range, collection_names=collection_names, limit=limit
        )
        serializer = ItemSerializer(matched, many=True, context={"request": request})

        return Response(
            {
                "type": "FeatureCollection",
                "stac_version": STAC_VERSION,
                "features": serializer.data,
                "links": [
                    {
                        "rel": "self",
                        "href": build_url(request, "/api/stac/v1/search/"),
                        "type": "application/geo+json",
                    }
                ],
                "numberMatched": total,
                "numberReturned": len(matched),
            }
        )


class StacCollectionListView(StacApiBaseMixin, APIView):
    """GET /api/stac/v1/collections/"""

    def get(self, request):
        sources = all_collection_sources()
        serializer = CollectionSerializer(sources, many=True, context={"request": request})
        return Response(
            {
                "collections": serializer.data,
                "links": [
                    {
                        "rel": "self",
                        "href": build_url(request, "/api/stac/v1/collections/"),
                        "type": "application/json",
                    }
                ],
            }
        )


class StacCollectionDetailView(StacApiBaseMixin, APIView):
    """GET /api/stac/v1/collections/{name}/"""

    def get(self, request, name):
        source = get_collection_source(name)
        if source is None:
            return _moved_boundary_set(request, name)
        serializer = CollectionSerializer(source, context={"request": request})
        return Response(serializer.data)


DEFAULT_ITEM_PAGE_SIZE = 100


class StacItemListView(StacApiBaseMixin, APIView):
    """GET /api/stac/v1/collections/{name}/items/?limit=&offset="""

    def get(self, request, name):
        source = get_collection_source(name)
        if source is None:
            return _moved_boundary_set(request, name)

        try:
            limit = int(request.query_params.get("limit", DEFAULT_ITEM_PAGE_SIZE))
            offset = int(request.query_params.get("offset", 0))
        except (TypeError, ValueError):
            raise ValidationError({"limit/offset": "must be integers"})
        if limit < 1 or limit > 1000:
            raise ValidationError({"limit": "must be between 1 and 1000"})
        if offset < 0:
            raise ValidationError({"offset": "must be non-negative"})

        items = get_items_for_collection(source)
        page = items[offset : offset + limit]
        serializer = ItemSerializer(page, many=True, context={"request": request})

        links = [
            {
                "rel": "self",
                "href": build_url(request, f"/api/stac/v1/collections/{name}/items/"),
                "type": "application/geo+json",
            }
        ]
        if offset + limit < len(items):
            next_href = build_url(
                request, f"/api/stac/v1/collections/{name}/items/?limit={limit}&offset={offset + limit}"
            )
            links.append({"rel": "next", "href": next_href, "type": "application/geo+json"})

        return Response(
            {
                "type": "FeatureCollection",
                "stac_version": STAC_VERSION,
                "features": serializer.data,
                "links": links,
                "numberMatched": len(items),
                "numberReturned": len(page),
            }
        )


class StacItemDetailView(StacApiBaseMixin, APIView):
    """GET /api/stac/v1/collections/{name}/items/{item_id}/"""

    def get(self, request, name, item_id):
        source = get_collection_source(name)
        if source is None:
            return _moved_boundary_set(request, name)
        item = get_item(source, item_id)
        if item is None:
            raise NotFound(f"No such item: {item_id}")
        serializer = ItemSerializer(item, context={"request": request})
        return Response(serializer.data)
