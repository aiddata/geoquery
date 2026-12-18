from django.conf import settings
from rest_framework import serializers

from geoquery.citations import doi_from_citation, doi_url

from .sources import is_boundary_source, is_feature_collection, item_stac_id
from .utils import STAC_VERSION, bbox_from_geometry, build_url, geojson_from_geometry, to_rfc3339

WORLD_BBOX = [-180.0, -90.0, 180.0, 90.0]

# STAC requires `license` to be an SPDX identifier, "various", or
# "proprietary". Dataset.license / FeatureCollection.license hold a short
# human-readable name, which for the open licences GeoQuery redistributes
# ("CC BY 4.0", "ODbL 1.0") is close enough to pass through verbatim; when
# nothing is recorded, "proprietary" is the value the spec reserves for "no
# standard open licence is asserted -- follow the provider link".
_UNKNOWN_LICENSE = "proprietary"


def _providers(obj):
    if not obj.source_name:
        return []
    provider = {"name": obj.source_name}
    if obj.source_url:
        provider["url"] = obj.source_url
    return [provider]


class CollectionSerializer(serializers.Serializer):
    """Serializes a Dataset or FeatureCollection into a STAC Collection.

    Both models expose the same field names for everything except
    summaries (FeatureCollection-only: group_class/group_level), so one
    to_representation handles both via plain attribute access rather than
    two near-duplicate serializer classes.
    """

    def to_representation(self, obj):
        if is_boundary_source(obj):
            return _boundary_source_collection(obj, self.context["request"])
        request = self.context["request"]
        bbox = bbox_from_geometry(obj.spatial_extent)
        data = {
            "type": "Collection",
            "stac_version": STAC_VERSION,
            "id": obj.name,
            "title": obj.title or obj.name,
            "description": obj.description or obj.title or obj.name,
            "license": obj.license or _UNKNOWN_LICENSE,
            "keywords": obj.tags or [],
            "providers": _providers(obj),
            "extent": {
                "spatial": {"bbox": [bbox or WORLD_BBOX]},
                "temporal": {
                    "interval": [[to_rfc3339(obj.temporal_start), to_rfc3339(obj.temporal_end)]]
                },
            },
            "links": [
                {
                    "rel": "self",
                    "href": build_url(request, f"/api/stac/v1/collections/{obj.name}/"),
                    "type": "application/json",
                },
                {
                    "rel": "items",
                    "href": build_url(request, f"/api/stac/v1/collections/{obj.name}/items/"),
                    "type": "application/geo+json",
                },
                {"rel": "parent", "href": build_url(request, "/api/stac/v1/"), "type": "application/json"},
                {"rel": "root", "href": build_url(request, "/api/stac/v1/"), "type": "application/json"},
            ],
        }
        if obj.license_url:
            data["links"].append(
                {"rel": "license", "href": obj.license_url, "type": "text/html"}
            )
        # RFC 8574: `cite-as` points at the identifier the provider wants cited,
        # which is the only machine-readable form of our free-text citation.
        citation_url = doi_url(doi_from_citation(obj.citation))
        if citation_url:
            data["links"].append({"rel": "cite-as", "href": citation_url})
        return data


def _shared(members, attr):
    """The members' common value of an attribute, or None when they differ."""
    values = {getattr(m, attr) for m in members}
    return values.pop() if len(values) == 1 else None


def _boundary_source_collection(source, request):
    """A boundary source as a STAC Collection: its extent and metadata are
    its boundary sets' combined, and each set is one of its items."""
    members = source.members
    boxes = [b for b in (bbox_from_geometry(m.spatial_extent) for m in members) if b]
    bbox = (
        [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]
        if boxes else WORLD_BBOX
    )
    starts = [m.temporal_start for m in members if m.temporal_start]
    ends = [m.temporal_end for m in members if m.temporal_end]
    keywords = set(members[0].tags or [])
    for m in members[1:]:
        keywords &= set(m.tags or [])
    levels = sorted({m.group_level for m in members if m.group_level is not None})
    count = len(members)
    url = f"/api/stac/v1/collections/{source.name}/"
    data = {
        "type": "Collection",
        "stac_version": STAC_VERSION,
        "id": source.name,
        "title": source.title,
        "description": (
            f"{count} boundary set{'s' if count != 1 else ''} from {source.source_name or source.title}. "
            "Each boundary set is an item."
        ),
        "license": _shared(members, "license") or _UNKNOWN_LICENSE,
        "keywords": sorted(keywords),
        "providers": _providers(members[0]) if _shared(members, "source_name") else [],
        "extent": {
            "spatial": {"bbox": [bbox]},
            "temporal": {"interval": [[to_rfc3339(min(starts)) if starts else None,
                                       to_rfc3339(max(ends)) if ends else None]]},
        },
        "links": [
            {"rel": "self", "href": build_url(request, url), "type": "application/json"},
            {"rel": "items", "href": build_url(request, f"{url}items/"), "type": "application/geo+json"},
            {"rel": "parent", "href": build_url(request, "/api/stac/v1/"), "type": "application/json"},
            {"rel": "root", "href": build_url(request, "/api/stac/v1/"), "type": "application/json"},
        ],
    }
    if levels:
        data["summaries"] = {"geoquery:level": levels}
    license_url = _shared(members, "license_url")
    if license_url:
        data["links"].append({"rel": "license", "href": license_url, "type": "text/html"})
    citation_url = doi_url(doi_from_citation(_shared(members, "citation")))
    if citation_url:
        data["links"].append({"rel": "cite-as", "href": citation_url})
    return data


def item_geometry_and_datetime(item):
    """The item's own spatial_extent/temporal, falling back to the parent Dataset's.

    STAC requires every Item to carry a non-null `properties.datetime`, or both
    `start_datetime` and `end_datetime`. Since this serializer only ever emits a
    single `datetime`, that value must never be null. When no explicit temporal
    value is set anywhere in the chain, fall back to the record's creation
    timestamp (`date_added`, always populated) rather than emitting a null.
    """
    if is_feature_collection(item):
        dt = item.temporal_start if item.temporal_start is not None else item.date_added
        return item.spatial_extent, dt
    geom = item.spatial_extent if item.spatial_extent is not None else item.dataset.spatial_extent
    if item.temporal is not None:
        dt = item.temporal
    elif item.dataset.temporal_start is not None:
        dt = item.dataset.temporal_start
    else:
        dt = item.dataset.date_added
    return geom, dt


def _boundary_set_properties(fc):
    """What tells one boundary set from another within its source."""
    other = fc.other if isinstance(fc.other, dict) else {}
    props = {
        "title": fc.title or fc.name,
        "description": fc.description,
        "geoquery:country": other.get("boundaryISO"),
        "geoquery:level": fc.group_level,
        "geoquery:level_name": other.get("levelName"),
        "geoquery:feature_count": fc.feature_count,
    }
    return {k: v for k, v in props.items() if v not in (None, "")}


class ItemSerializer(serializers.Serializer):
    def to_representation(self, item):
        request = self.context["request"]
        collection_id = item.stac_source.name if is_feature_collection(item) else item.dataset.name
        item_id = item_stac_id(item)
        geom, dt = item_geometry_and_datetime(item)
        properties = {"datetime": to_rfc3339(dt)}
        if is_feature_collection(item):
            properties.update(_boundary_set_properties(item))

        return {
            "type": "Feature",
            "stac_version": STAC_VERSION,
            "id": item_id,
            "collection": collection_id,
            "geometry": geojson_from_geometry(geom),
            "bbox": bbox_from_geometry(geom),
            "properties": properties,
            "assets": {},
            "links": [
                {
                    "rel": "self",
                    "href": build_url(
                        request, f"/api/stac/v1/collections/{collection_id}/items/{item_id}/"
                    ),
                    "type": "application/geo+json",
                },
                {
                    "rel": "collection",
                    "href": build_url(request, f"/api/stac/v1/collections/{collection_id}/"),
                    "type": "application/json",
                },
                {
                    "rel": "parent",
                    "href": build_url(request, f"/api/stac/v1/collections/{collection_id}/"),
                    "type": "application/json",
                },
                {"rel": "root", "href": build_url(request, "/api/stac/v1/"), "type": "application/json"},
                {
                    "rel": "via",
                    "href": f"{settings.FRONTEND_BASE_URL}/app",
                    "title": "Request this data on GeoQuery",
                },
            ],
        }
