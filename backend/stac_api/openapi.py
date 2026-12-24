"""What the OpenAPI schema says about each STAC route.

The bodies are STAC's own objects, so they're described by reference to its
specification rather than field by field.
"""

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema

from .search import DEFAULT_LIMIT, MAX_LIMIT

_ERROR = OpenApiResponse(OpenApiTypes.OBJECT, "`code` and `description`.")
_NOT_FOUND = {404: _ERROR}
_INVALID = {400: _ERROR}


def _text(name, description):
    return OpenApiParameter(name, str, description=description)


BBOX = _text("bbox", "`west,south,east,north`, in degrees.")
DATETIME = _text("datetime", "A time, or a range such as `2015-01-01T00:00:00Z/..`.")
OFFSET = OpenApiParameter("offset", int, description="How many to skip. `next` links set it.")
LIMIT = OpenApiParameter(
    "limit", int, description=f"1 to {MAX_LIMIT:,}; default {DEFAULT_LIMIT}."
)
_ITEM_FILTERS = [
    BBOX,
    DATETIME,
    _text("ids", "Item ids, separated by commas."),
    _text("intersects", "A GeoJSON geometry. Not together with `bbox`."),
    _text("query", 'Property filters as JSON, such as `{"geoquery:level": {"eq": 2}}`.'),
    _text("sortby", "Properties separated by commas, with `-` before one to reverse it."),
    LIMIT,
    OFFSET,
]
_COLLECTIONS = _text("collections", "Collection ids, separated by commas.")
_FIELDS = _text("fields", "Fields to include, or with `-` before one, to leave out.")

_ITEMS = {(200, "application/json"): OpenApiResponse(OpenApiTypes.OBJECT, "A GeoJSON FeatureCollection of STAC Items.")}

landing_page = extend_schema(
    summary="The catalog",
    responses={200: OpenApiResponse(OpenApiTypes.OBJECT, "A STAC Catalog.")},
)
conformance = extend_schema(
    summary="Conformance classes",
    responses={200: OpenApiResponse(OpenApiTypes.OBJECT, "`conformsTo`, a list of URIs.")},
)
search = extend_schema(
    summary="Search items",
    parameters=[_COLLECTIONS, *_ITEM_FILTERS, _FIELDS],
    responses=_ITEMS | _INVALID,
)
search_post = extend_schema(
    summary="Search items, with the options as a JSON body",
    description="Takes the same options as GET, as STAC API's item search defines them for a body.",
    request=OpenApiTypes.OBJECT,
    responses=_ITEMS | _INVALID,
)
collection_list = extend_schema(
    summary="List or search collections",
    parameters=[
        _text("q", "Words to look for, separated by commas to match any."),
        BBOX,
        DATETIME,
        OpenApiParameter("limit", int, description="Default: all."),
        OFFSET,
    ],
    responses={200: OpenApiResponse(OpenApiTypes.OBJECT, "`collections`, a list of STAC Collections.")}
    | _INVALID,
)
collection_detail = extend_schema(
    summary="One collection",
    responses={200: OpenApiResponse(OpenApiTypes.OBJECT, "A STAC Collection.")} | _NOT_FOUND,
)
item_list = extend_schema(
    summary="A collection's items",
    parameters=_ITEM_FILTERS,
    responses=_ITEMS | _INVALID | _NOT_FOUND,
)
item_detail = extend_schema(
    summary="One item",
    responses={200: OpenApiResponse(OpenApiTypes.OBJECT, "A STAC Item.")} | _NOT_FOUND,
)
