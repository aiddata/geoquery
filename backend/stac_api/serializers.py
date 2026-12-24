from django.conf import settings
from rest_framework import serializers

from geoquery.citations import doi_from_citation, doi_url

from .licenses import stac_license
from .periods import period_of
from .sources import is_boundary_source, is_feature_collection, item_stac_id
from .utils import STAC_VERSION, bbox_from_geometry, build_url, geojson_from_geometry, to_rfc3339

WORLD_BBOX = [-180.0, -90.0, 180.0, 90.0]

SCIENTIFIC_EXTENSION = "https://stac-extensions.github.io/scientific/v1.0.0/schema.json"


def _providers(obj):
    """The data's producer, when recorded, and GeoQuery as who serves it."""
    providers = []
    if obj is not None and obj.source_name:
        producer = {"name": obj.source_name, "roles": ["producer"]}
        if obj.source_url:
            producer["url"] = obj.source_url
        providers.append(producer)
    providers.append(
        {"name": "GeoQuery", "roles": ["processor", "host"], "url": settings.FRONTEND_BASE_URL}
    )
    return providers


def _license_fields(data, license_name, license_url):
    """Set `license`, its link, and the source's own wording when it has no
    SPDX identifier to stand for it."""
    data["license"] = stac_license(license_name)
    if data["license"] == "other" and license_name and license_name.lower() != "other":
        data["geoquery:license"] = license_name
    if license_url:
        data["links"].append({"rel": "license", "href": license_url, "type": "text/html"})


def _citation_fields(data, citation):
    if not citation:
        return
    data["stac_extensions"] = [SCIENTIFIC_EXTENSION]
    data["sci:citation"] = citation
    doi = doi_from_citation(citation)
    if doi:
        data["sci:doi"] = doi
        # RFC 8574: `cite-as` points at the identifier the provider wants
        # cited, the only machine-readable form of our free-text citation.
        data["links"].append({"rel": "cite-as", "href": doi_url(doi)})


class CollectionSerializer(serializers.Serializer):
    """Serializes a Dataset or FeatureCollection into a STAC Collection.

    Both models expose the same field names for everything except
    summaries, so one to_representation handles both via plain attribute
    access rather than two near-duplicate serializer classes.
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
        _license_fields(data, obj.license, obj.license_url)
        _citation_fields(data, obj.citation)
        data["links"].append(
            {
                "rel": "describedby",
                "href": build_url(request, f"/api/public/v1/datasets/{obj.name}/"),
                "type": "application/json",
                "title": "Extract types, units and options in the GeoQuery API",
            }
        )
        summaries = {"geoquery:type": [obj.type]} if obj.type else {}
        if obj.variable_description:
            summaries["geoquery:variable"] = [obj.variable_description]
        if summaries:
            data["summaries"] = summaries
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
        "keywords": sorted(keywords),
        "providers": _providers(members[0] if _shared(members, "source_name") else None),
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
    _license_fields(data, _shared(members, "license"), _shared(members, "license_url"))
    _citation_fields(data, _shared(members, "citation"))
    return data


def item_geometry_and_datetime(item):
    """The item's own spatial_extent/temporal, falling back to the parent Dataset's.

    STAC requires every Item to carry a non-null `properties.datetime`, or both
    `start_datetime` and `end_datetime`. When no explicit temporal value is set
    anywhere in the chain, fall back to the record's creation timestamp
    (`date_added`, always populated) rather than emitting a null.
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


def item_period(item):
    """(start, end) of the time the item covers; equal for an instant."""
    _, dt = item_geometry_and_datetime(item)
    if is_feature_collection(item):
        if item.temporal_start and item.temporal_end:
            return item.temporal_start, item.temporal_end
    elif item.temporal is not None:
        return period_of(item.temporal, item.dataset.temporal_type) or (dt, dt)
    elif item.dataset.temporal_start and item.dataset.temporal_end:
        return item.dataset.temporal_start, item.dataset.temporal_end
    return dt, dt


def _boundary_set_properties(fc):
    """What tells one boundary set from another within its source."""
    other = fc.other if isinstance(fc.other, dict) else {}
    return {
        "title": fc.title or fc.name,
        "description": fc.description,
        "geoquery:country": other.get("boundaryISO"),
        "geoquery:level": fc.group_level,
        "geoquery:level_name": other.get("levelName"),
        "geoquery:feature_count": fc.feature_count,
    }


def item_properties(item):
    """An item's STAC properties. Search's `query` and `sortby` read these too,
    so what a client can filter on is exactly what it can see."""
    _, dt = item_geometry_and_datetime(item)
    start, end = item_period(item)
    props = {"datetime": to_rfc3339(dt)}
    if start != end:
        props["start_datetime"], props["end_datetime"] = to_rfc3339(start), to_rfc3339(end)
    if is_feature_collection(item):
        props.update(_boundary_set_properties(item))
    else:
        props["title"] = item.label or item.name
    return {k: v for k, v in props.items() if v not in (None, "")}


def item_collection_id(item):
    return item.stac_source.name if is_feature_collection(item) else item.dataset.name


class ItemSerializer(serializers.Serializer):
    def to_representation(self, item):
        request = self.context["request"]
        collection_id = item_collection_id(item)
        item_id = item_stac_id(item)
        geom, _ = item_geometry_and_datetime(item)
        collection_url = build_url(request, f"/api/stac/v1/collections/{collection_id}/")
        data = {
            "type": "Feature",
            "stac_version": STAC_VERSION,
            "id": item_id,
            "collection": collection_id,
            "geometry": geojson_from_geometry(geom),
            "properties": item_properties(item),
            # None, on purpose: this catalog is for finding what GeoQuery
            # offers. It doesn't redistribute source data or boundaries.
            "assets": {},
            "links": [
                {"rel": "self", "href": f"{collection_url}items/{item_id}/", "type": "application/geo+json"},
                {"rel": "collection", "href": collection_url, "type": "application/json"},
                {"rel": "parent", "href": collection_url, "type": "application/json"},
                {"rel": "root", "href": build_url(request, "/api/stac/v1/"), "type": "application/json"},
                {
                    "rel": "via",
                    "href": f"{settings.FRONTEND_BASE_URL}/app",
                    "title": "Request this data on GeoQuery",
                },
            ],
        }
        # STAC forbids a bbox on an item with no geometry
        if geom is not None:
            data["bbox"] = bbox_from_geometry(geom)
        return data
