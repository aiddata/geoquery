"""Item and collection search.

Everything filters in Python over the whole public catalog: a few thousand
items, read in two queries. If that grows enough to matter, push bbox and
datetime into SQL against DatasetResource.spatial_extent/temporal.
"""

import datetime
import json
from dataclasses import dataclass, field

from django.contrib.gis.geos import GEOSException, GEOSGeometry
from django.contrib.gis.gdal import GDALException
from django.utils import timezone as django_timezone
from django.utils.dateparse import parse_datetime
from rest_framework.exceptions import ValidationError

from .serializers import (
    item_collection_id,
    item_geometry_and_datetime,
    item_period,
    item_properties,
)
from .sources import all_collection_sources, item_stac_id, items_for_sources
from .utils import bbox_from_geometry

DEFAULT_LIMIT = 100
MAX_LIMIT = 1000


# ── Parameters ───────────────────────────────────────────────────────────────


def _raw_list(params, name):
    """A list parameter from a JSON body, or from a query string as comma-
    separated values, repeated keys, or both."""
    if hasattr(params, "getlist"):
        values = [v for raw in params.getlist(name) for v in raw.split(",")]
    else:
        values = params.get(name)
        if values is None:
            return None
        if isinstance(values, str):
            values = values.split(",")
        if not isinstance(values, (list, tuple)):
            raise ValidationError({name: "must be a list"})
    values = [v.strip() if isinstance(v, str) else v for v in values]
    return [v for v in values if v not in ("", None)] or None


def parse_names_param(params, name):
    values = _raw_list(params, name)
    if values is None:
        return None
    if not all(isinstance(v, str) for v in values):
        raise ValidationError({name: "must be a list of strings"})
    return set(values)


def parse_bbox_param(params):
    parts = _raw_list(params, "bbox")
    if parts is None:
        return None
    message = "must be 4 numbers (west, south, east, north), or 6 with elevations"
    try:
        values = [float(p) for p in parts]
    except (TypeError, ValueError):
        raise ValidationError({"bbox": message})
    if len(values) == 6:
        values = [values[0], values[1], values[3], values[4]]
    if len(values) != 4 or not all(-1e6 < v < 1e6 for v in values):
        raise ValidationError({"bbox": message})
    if values[1] > values[3]:
        raise ValidationError({"bbox": "south must not be greater than north"})
    return values


def parse_intersects_param(raw):
    if not raw:
        return None
    try:
        geometry = GEOSGeometry(raw if isinstance(raw, str) else json.dumps(raw))
    except (GEOSException, GDALException, ValueError, TypeError):
        raise ValidationError({"intersects": "must be a GeoJSON geometry"})
    if not geometry.valid:
        raise ValidationError({"intersects": f"invalid geometry: {geometry.valid_reason}"})
    return geometry


def _parse_single_datetime(raw):
    try:
        parsed = parse_datetime(raw)
    except ValueError:
        parsed = None
    if parsed is None:
        raise ValidationError({"datetime": f"invalid RFC3339 datetime: {raw!r}"})
    if django_timezone.is_naive(parsed):
        parsed = django_timezone.make_aware(parsed, datetime.timezone.utc)
    return parsed


def parse_datetime_param(raw):
    """Returns (start, end); either side is None for an open interval."""
    if not raw:
        return None, None
    if not isinstance(raw, str):
        raise ValidationError({"datetime": "must be a string"})
    if "/" in raw:
        start_raw, end_raw = raw.split("/", 1)
    else:
        start_raw = end_raw = raw
    start = None if start_raw in ("", "..") else _parse_single_datetime(start_raw)
    end = None if end_raw in ("", "..") else _parse_single_datetime(end_raw)
    if start and end and start > end:
        raise ValidationError({"datetime": "the interval ends before it starts"})
    return start, end


def parse_limit_param(raw, default=DEFAULT_LIMIT):
    """OGC API: a limit above the server's maximum is lowered to it, not refused."""
    if raw in (None, ""):
        return default
    try:
        limit = int(raw)
    except (TypeError, ValueError):
        raise ValidationError({"limit": "must be an integer"})
    if limit < 1:
        raise ValidationError({"limit": "must be at least 1"})
    return min(limit, MAX_LIMIT)


def parse_offset_param(raw):
    try:
        offset = int(raw or 0)
    except (TypeError, ValueError):
        raise ValidationError({"offset": "must be an integer"})
    if offset < 0:
        raise ValidationError({"offset": "must be non-negative"})
    return offset


def parse_sortby_param(params):
    """[(field, descending)], from `+a,-b` or [{"field", "direction"}]."""
    raw = _raw_list(params, "sortby")
    sort = []
    for entry in raw or []:
        if isinstance(entry, dict):
            name, direction = entry.get("field"), entry.get("direction", "asc")
            if direction not in ("asc", "desc"):
                raise ValidationError({"sortby": "direction must be asc or desc"})
            descending = direction == "desc"
        else:
            # "+" arrives as a space from a query string that didn't encode it
            entry = str(entry).strip()
            name, descending = entry.lstrip("+-"), entry.startswith("-")
        if not isinstance(name, str) or not name:
            raise ValidationError({"sortby": "each entry needs a field"})
        sort.append((name.removeprefix("properties."), descending))
    return sort


def parse_fields_param(params):
    """(include, exclude) sets, from `a,-b` or {"include", "exclude"}."""
    raw = params.get("fields")
    if isinstance(raw, dict):
        include, exclude = raw.get("include") or [], raw.get("exclude") or []
    else:
        entries = _raw_list(params, "fields") or []
        include = [str(e).strip().lstrip("+") for e in entries if not str(e).startswith("-")]
        exclude = [str(e)[1:] for e in entries if str(e).startswith("-")]
    if not all(isinstance(names, (list, tuple)) and all(isinstance(n, str) for n in names)
               for names in (include, exclude)):
        raise ValidationError({"fields": "include and exclude must be lists of field names"})
    return set(include), set(exclude)


_OPERATORS = {
    "eq": lambda a, b: a == b,
    "neq": lambda a, b: a != b,
    "lt": lambda a, b: a < b,
    "lte": lambda a, b: a <= b,
    "gt": lambda a, b: a > b,
    "gte": lambda a, b: a >= b,
    "startsWith": lambda a, b: str(a).startswith(b),
    "endsWith": lambda a, b: str(a).endswith(b),
    "contains": lambda a, b: b in a,
    "in": lambda a, b: a in b,
}


def parse_query_param(raw):
    """The STAC `query` extension: {property: {operator: value}}."""
    if not raw:
        return {}
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            raise ValidationError({"query": "must be a JSON object"})
    if not isinstance(raw, dict) or not all(isinstance(ops, dict) for ops in raw.values()):
        raise ValidationError({"query": "must be an object of {property: {operator: value}}"})
    unknown = {op for ops in raw.values() for op in ops} - set(_OPERATORS)
    if unknown:
        raise ValidationError(
            {"query": f"unknown operator(s) {', '.join(sorted(unknown))}; use {', '.join(_OPERATORS)}"}
        )
    return {name.removeprefix("properties."): ops for name, ops in raw.items()}


@dataclass
class ItemQuery:
    bbox: list | None = None
    intersects: GEOSGeometry | None = None
    datetime_range: tuple = (None, None)
    collections: set | None = None
    ids: set | None = None
    query: dict = field(default_factory=dict)
    sort: list = field(default_factory=list)
    limit: int = DEFAULT_LIMIT
    offset: int = 0

    @classmethod
    def from_params(cls, params):
        # A CQL2 filter this API doesn't implement must not be dropped: the
        # caller would take the whole catalog for the matches.
        if params.get("filter"):
            raise ValidationError({"filter": "CQL2 filters aren't supported; use query"})
        bbox = parse_bbox_param(params)
        intersects = parse_intersects_param(params.get("intersects"))
        if bbox is not None and intersects is not None:
            raise ValidationError({"intersects": "give bbox or intersects, not both"})
        return cls(
            bbox=bbox,
            intersects=intersects,
            datetime_range=parse_datetime_param(params.get("datetime")),
            collections=parse_names_param(params, "collections"),
            ids=parse_names_param(params, "ids"),
            query=parse_query_param(params.get("query")),
            sort=parse_sortby_param(params),
            limit=parse_limit_param(params.get("limit")),
            offset=parse_offset_param(params.get("offset")),
        )


# ── Matching ─────────────────────────────────────────────────────────────────


def bbox_overlaps(item_bbox, query_bbox):
    if item_bbox is None:
        return False
    ixmin, iymin, ixmax, iymax = item_bbox
    qxmin, qymin, qxmax, qymax = query_bbox
    if iymax < qymin or iymin > qymax:
        return False
    if qxmin > qxmax:
        # West greater than east crosses the antimeridian (RFC 7946 5.2)
        return ixmax >= qxmin or ixmin <= qxmax
    return not (ixmax < qxmin or ixmin > qxmax)


def periods_overlap(period, start, end):
    first, last = period
    if first is None and last is None:
        return False
    if start is not None and last is not None and last < start:
        return False
    if end is not None and first is not None and first > end:
        return False
    return True


def _matches_query(properties, query):
    for name, ops in query.items():
        value = properties.get(name)
        if value is None:
            return False
        for op, expected in ops.items():
            try:
                if not _OPERATORS[op](value, expected):
                    return False
            except TypeError:
                # Comparing text with a number: not a match, as in SQL
                return False
    return True


def _sort_items(items, sort):
    def value_of(item, name):
        if name == "id":
            return item_stac_id(item)
        if name == "collection":
            return item_collection_id(item)
        return item_properties(item).get(name)

    # Stable sorts applied last key first; items without the field stay last
    # in either direction.
    for name, descending in reversed(sort):
        keyed = [(value_of(item, name), item) for item in items]
        present = [pair for pair in keyed if pair[0] is not None]
        present.sort(key=lambda pair: (isinstance(pair[0], str), pair[0]), reverse=descending)
        items = [item for _, item in present] + [item for value, item in keyed if value is None]
    return items


def search_items(q: ItemQuery, sources=None):
    """Returns (one page of matching items, how many matched in all)."""
    if sources is None:
        sources = all_collection_sources()
    if q.collections is not None:
        sources = [s for s in sources if s.name in q.collections]
    start, end = q.datetime_range
    dated = start is not None or end is not None
    prepared = q.intersects.prepared if q.intersects is not None else None

    matched = []
    for item in items_for_sources(sources):
        if q.ids is not None and item_stac_id(item) not in q.ids:
            continue
        if q.bbox is not None or prepared is not None:
            geom, _ = item_geometry_and_datetime(item)
            if q.bbox is not None and not bbox_overlaps(bbox_from_geometry(geom), q.bbox):
                continue
            if prepared is not None and (geom is None or not prepared.intersects(geom)):
                continue
        if dated and not periods_overlap(item_period(item), start, end):
            continue
        if q.query and not _matches_query(item_properties(item), q.query):
            continue
        matched.append(item)

    if q.sort:
        matched = _sort_items(matched, q.sort)
    return matched[q.offset : q.offset + q.limit], len(matched)


def apply_fields(item, include, exclude):
    """The STAC `fields` extension: a serialized item cut to what was asked for.

    What identifies the item always stays, so a client can still follow it up.
    """
    always = ("type", "stac_version", "id", "collection")
    if include:
        cut = {k: item[k] for k in always}
        for path in include:
            _copy_path(item, cut, path.split("."))
        # Named by whole or in part, `properties` must be an object
        cut.setdefault("properties", {})
        item = cut
    for path in exclude:
        if path not in always:
            _drop_path(item, path.split("."))
    return item


def _copy_path(source, target, parts):
    head, *rest = parts
    if not isinstance(source, dict) or head not in source:
        return
    if not rest:
        target[head] = source[head]
    else:
        _copy_path(source[head], target.setdefault(head, {}), rest)


def _drop_path(target, parts):
    head, *rest = parts
    if not isinstance(target, dict) or head not in target:
        return
    if rest:
        _drop_path(target[head], rest)
    else:
        del target[head]


# ── Collections ──────────────────────────────────────────────────────────────


def _collection_text(collection):
    return " ".join(
        [collection["id"], collection["title"], collection["description"], *collection["keywords"]]
    ).lower()


def filter_collections(collections, params):
    """Collection search over serialized collections: bbox, datetime and `q`.

    `q` follows STAC's basic free-text search: comma-separated terms, any of
    which may match.
    """
    bbox = parse_bbox_param(params)
    start, end = parse_datetime_param(params.get("datetime"))
    terms = [t.lower() for t in _raw_list(params, "q") or []]

    kept = []
    for collection in collections:
        extent = collection["extent"]
        if bbox is not None and not bbox_overlaps(extent["spatial"]["bbox"][0], bbox):
            continue
        if start is not None or end is not None:
            first, last = (
                parse_datetime(v) if v else None for v in extent["temporal"]["interval"][0]
            )
            if not periods_overlap((first, last), start, end):
                continue
        if terms:
            text = _collection_text(collection)
            if not any(term in text for term in terms):
                continue
        kept.append(collection)
    return kept


