"""Finding boundaries and datasets, and seeing what is already processed.

Everything here is read-only and goes through ``catalog.access``, so a caller
sees exactly what they would see on the website: public resources plus
anything in a catalog they have been granted.

``list_available_data`` is the hub of the explore path. It answers the question
that decides everything after it -- "what can I have right now, without
waiting?" -- by splitting the catalog into what is already extracted for these
boundaries (``ready``) and what would have to be processed first
(``requestable``).
"""

from __future__ import annotations
from datasets.measures import measure_label, split_measure

import json
import re
from typing import Annotated

from django.db.models import Count, Q
from pydantic import Field

from analytics.availability import selection_availability
from analytics.coverage import valid_coverage
from catalog.access import (
    filter_processing_options,
    visible_datasets,
    visible_feature_collections,
    visible_processing_options,
)
from datasets.models import Dataset, DatasetResource
from features.models import FeatMap, FeatureCollection
from features.search import search_feature_names
from mcp_server.data.attribution import (
    attribution_for,
    attribution_for_request,
    attribution_summary,
    attribution_text,
    missing_attribution,
)
from mcp_server.schemas import BOUNDARIES_DESC, CitationStyle, GENERIC_OUTPUT_SCHEMA
from visualize.data import build_explore_available

from .common import READ_ONLY, csv_block, fmt_count, result, tool_body

# A boundary name is gB_<release>_<ISO3>_<level>, so an ISO3 filter is an
# infix match on the delimited code -- not a prefix or a bare substring, which
# would also match e.g. "GHA" inside a release hash.
def _iso3_filter(iso3: str) -> Q:
    return Q(name__icontains=f"_{iso3.strip().upper()}_")


def _boundary_summary(fc: FeatureCollection) -> dict:
    return {
        "name": fc.name,
        "title": fc.title or fc.name,
        "description": fc.description,
        "group_title": fc.group_title or fc.group_name,
        "level": fc.group_level,
        "bbox": list(fc.spatial_extent.extent) if fc.spatial_extent else None,
        "tags": fc.tags or [],
        "source_name": fc.source_name,
        "license": fc.license,
    }


def _boundary_brief(fc: FeatureCollection) -> dict:
    """A boundary set as a search lists it: enough to choose one.

    The description and tags are left to get_boundary. For the geoBoundaries
    sets that make up most of the catalog the description is boilerplate
    ("This feature collection represents the ADM1 level boundaries for ..."),
    and a search can list twenty of them.
    """
    return {
        "name": fc.name,
        "title": fc.title or fc.name,
        "group_title": fc.group_title or fc.group_name,
        "level": fc.group_level,
        "bbox": list(fc.spatial_extent.extent) if fc.spatial_extent else None,
        "source_name": fc.source_name,
        "license": fc.license,
    }


def _dataset_brief(ds: Dataset) -> dict:
    """A dataset as an availability listing names it, without its description.

    list_available_data can list every dataset in the catalog as requestable;
    search_datasets and get_dataset are where descriptions are read.
    """
    return {
        "name": ds.name,
        "title": ds.title or ds.name,
        "type": ds.type,
        "temporal_range": _temporal_range(ds),
        "source_name": ds.source_name,
        "license": ds.license,
    }


def _dataset_summary(ds: Dataset) -> dict:
    return {
        "name": ds.name,
        "title": ds.title or ds.name,
        "description": ds.description,
        "type": ds.type,
        "tags": ds.tags or [],
        "temporal_range": _temporal_range(ds),
        "source_name": ds.source_name,
        "license": ds.license,
    }


def _temporal_range(ds: Dataset) -> str | None:
    if not (ds.temporal_start or ds.temporal_end):
        return None
    start = ds.temporal_start.strftime("%Y") if ds.temporal_start else "?"
    end = ds.temporal_end.strftime("%Y") if ds.temporal_end else "?"
    return f"{start}–{end}"


# ── search_boundaries ────────────────────────────────────────────────────────


def _search_boundaries(user, query="", iso3=None, level=None, limit=20) -> dict:
    # User uploads are never public, so they are already excluded -- but say so
    # explicitly: an ephemeral custom boundary must not become selectable here
    # just because someone added it to a catalog.
    scope = visible_feature_collections(user).filter(is_user_upload=False)
    if iso3:
        scope = scope.filter(_iso3_filter(iso3))
    if level is not None:
        scope = scope.filter(group_level=level)

    qs = scope
    if query:
        qs = qs.filter(
            Q(name__icontains=query)
            | Q(title__icontains=query)
            | Q(description__icontains=query)
        )

    total = qs.count()
    results = list(qs.order_by("group_level", "name")[: max(1, limit)])
    # Collection titles only name countries, so on their own they cannot
    # answer "Nairobi" or "Kumasi". The districts and regions inside the
    # collections can, within the same iso3/level scope.
    places = search_feature_names(scope, query, max(1, limit))
    cited = {fc.id: fc for fc in results}
    for fm in places.matches:
        cited.setdefault(fm.fc_id, fm.fc)
    return {
        "boundaries": [_boundary_brief(fc) for fc in results],
        "total_matching": total,
        "truncated": total > len(results),
        "places": [_place_summary(fm) for fm in places.matches],
        "places_truncated": places.truncated,
        "places_approximate": places.approximate,
        "attribution": attribution_summary([], cited.values()),
    }


def _place_summary(fm: FeatMap) -> dict:
    return {
        "name": fm.name,
        "feature_id": fm.geom_id,
        "boundary": fm.fc.name,
        "boundary_title": fm.fc.title or fm.fc.name,
        "level": fm.fc.group_level,
    }


def _search_boundaries_table(payload: dict) -> str | None:
    """The matched boundary sets as CSV: what a model picks a set by, and the
    source and licence of each. ``bbox`` is W S E N."""
    if not payload["boundaries"]:
        return None
    return csv_block(
        ["name", "title", "group", "level", "bbox", "source", "license"],
        [
            [
                fc["name"],
                fc["title"],
                fc["group_title"],
                fc["level"],
                " ".join(f"{v:.4f}" for v in fc["bbox"]) if fc["bbox"] else None,
                fc["source_name"],
                fc["license"],
            ]
            for fc in payload["boundaries"]
        ],
    )


def _search_boundaries_lines(query: str, payload: dict) -> list[str]:
    boundaries, places = payload["boundaries"], payload["places"]
    found = payload["total_matching"]
    lines = [
        f"{fmt_count(found, 'boundary set', 'boundary sets')} matched"
        + (f"; showing {len(boundaries)}." if payload["truncated"] else ".")
    ]
    if places:
        if payload["places_approximate"]:
            lines.append(f"No place is named '{query}'; closest spellings:")
        elif payload["places_truncated"]:
            lines.append(
                f"Places named like '{query}' (more exist; narrow with iso3 or level):"
            )
        else:
            lines.append(f"Places named like '{query}':")
        for place in places:
            lines.append(
                f"- {place['name']} [feature {place['feature_id']}] in "
                f"{place['boundary']} ({place['boundary_title']}"
                + (f", level {place['level']})" if place["level"] is not None else ")")
            )
        lines.append(
            "A place is one feature of its boundary set. Pass that set as "
            "boundaries=[...] to list_available_data, then read just this place "
            "with get_data(search='<place name>'), or export it with "
            "preview_request(boundary=..., feature_ids=[...])."
        )
    elif query and not boundaries:
        # Without this a model given "Nairobi" -> nothing has no idea whether
        # GeoQuery lacks Kenya or merely lacks the word, and usually gives up.
        lines.append(
            f"Nothing matched '{query}'. This searches country names, ISO3 "
            "codes and the names of administrative areas (regions, "
            "districts) -- not towns, neighbourhoods or landmarks. If this "
            "is a town, search for the district or region it lies in, or for "
            "its country by name or iso3= (e.g. iso3='KEN')."
        )
    return lines


# ── get_boundary ─────────────────────────────────────────────────────────────

_FEATURE_PREVIEW = 10


def _get_boundary(user, name: str) -> dict:
    fc = visible_feature_collections(user).filter(name=name).first()
    if fc is None:
        from mcp_server.data.selection import SelectionError

        raise SelectionError(
            f"No boundary available named '{name}'. Use search_boundaries to "
            "find the exact name."
        )

    feature_count = FeatMap.objects.filter(fc=fc).count()
    preview = list(
        FeatMap.objects.filter(fc=fc)
        .order_by("name", "geom_id")
        .values("geom_id", "name")[:_FEATURE_PREVIEW]
    )
    return {
        **_boundary_summary(fc),
        "details": fc.details,
        "source_url": fc.source_url,
        "license_url": fc.license_url,
        "citation": fc.citation,
        "feature_count": feature_count,
        "features_preview": [
            {"feature_id": row["geom_id"], "name": row["name"]} for row in preview
        ],
        "attribution": attribution_for([], [fc]),
    }


# ── search_datasets ──────────────────────────────────────────────────────────


# Matching is word by word: a model asking for "rainfall precipitation" wants
# anything about either word, not the literal phrase. Words that say nothing
# about a dataset's subject are dropped so they cannot match every row.
_STOPWORDS = frozenset(
    "a an and or of the in for to on with by data dataset datasets".split()
)

# A word found in the name, title or tags says more about what a dataset *is*
# than one found somewhere in its prose description.
_DATASET_FIELD_WEIGHTS = (
    ("name", 3),
    ("title", 3),
    ("tags", 3),
    ("variable_description", 2),
    ("source_name", 2),
    ("description", 1),
)


def _query_terms(query: str) -> list[str]:
    text = (query or "").strip().lower()
    if not text:
        return []
    terms = []
    for token in re.findall(r"[a-z0-9]+", text):
        if len(token) > 1 and token not in _STOPWORDS and token not in terms:
            terms.append(token)
    # A query of only stopwords or punctuation must not match everything (no
    # terms) -- fall back to the literal text, as the search used to.
    return terms or [text]


# How well a query word matched a field. Substrings still count, so "land"
# finds "landcover", but "rain" as a whole word beats "rainfed" (start of a
# word), which beats "constrained" (somewhere inside one).
_EXACT_WORD, _WORD_START, _SUBSTRING = 3, 2, 1


def _match_quality(term: str, text: str, words: list[str]) -> int:
    if term not in text:
        return 0
    if term in words:
        return _EXACT_WORD
    if any(word.startswith(term) for word in words):
        return _WORD_START
    return _SUBSTRING


def _score_dataset(
    ds: Dataset, terms: list[str]
) -> tuple[int, int, int, list[str]]:
    """(words matched, match quality, field weight, the matched words).

    Results rank on these in order: matching more of the query first, then
    better matches (whole word > start of word > substring), then matches in
    more telling fields. Each query word counts once, at its best match --
    quality first, then field weight.
    """
    fields = []
    for attr, weight in _DATASET_FIELD_WEIGHTS:
        value = getattr(ds, attr)
        if attr == "tags":
            value = " ".join(value or [])
        text = (value or "").lower()
        # Underscores split words too, so "pre" is a word of
        # "cru_ts_407_pre_yearly_mean".
        fields.append((text, re.findall(r"[a-z0-9]+", text), weight))

    matched, quality, field_weight = [], 0, 0
    for term in terms:
        best = max(
            ((_match_quality(term, text, words), w) for text, words, w in fields),
            default=(0, 0),
        )
        if best[0]:
            matched.append(term)
            quality += best[0]
            field_weight += best[1]
    return len(matched), quality, field_weight, matched


def _search_datasets(user, query="", tag=None, type=None, limit=20) -> dict:
    qs = visible_datasets(user)
    if tag:
        qs = qs.filter(tags__contains=[tag])
    if type:
        qs = qs.filter(type=type)

    terms = _query_terms(query)
    limit = max(1, limit)
    matched_terms: dict[int, list[str]] = {}
    if terms:
        # The catalog is a few dozen rows, so ranking in Python is cheap and
        # keeps the weighting readable.
        scored = []
        for ds in qs:
            count, quality, weight, matched = _score_dataset(ds, terms)
            if count:
                key = (-count, -quality, -weight, ds.title or ds.name, ds.name)
                scored.append((key, ds))
                matched_terms[ds.pk] = matched
        scored.sort(key=lambda pair: pair[0])
        total = len(scored)
        results = [ds for _, ds in scored[:limit]]
    else:
        total = qs.count()
        results = list(qs.order_by("title", "name")[:limit])

    datasets = []
    for ds in results:
        summary = _dataset_summary(ds)
        if terms:
            summary["matched_terms"] = matched_terms[ds.pk]
        datasets.append(summary)

    payload = {
        "datasets": datasets,
        "total_matching": total,
        "truncated": total > len(results),
        "query_terms": terms,
        "attribution": attribution_summary(results, []),
    }
    if not results:
        # A model told only "nothing matched" tends to give up; the tags show
        # it the vocabulary the catalog actually uses.
        payload["available_tags"] = sorted(
            {t for tags in qs.values_list("tags", flat=True) for t in (tags or [])}
        )
    return payload


def _search_datasets_table(payload: dict) -> str | None:
    """The matches as CSV, descriptions included: they are what a model
    chooses between datasets by."""
    if not payload["datasets"]:
        return None
    return csv_block(
        ["name", "title", "type", "years", "tags", "source", "license", "matched", "description"],
        [
            [
                ds["name"],
                ds["title"],
                ds["type"],
                ds["temporal_range"],
                " ".join(ds["tags"]),
                ds["source_name"],
                ds["license"],
                " ".join(ds.get("matched_terms") or []),
                ds["description"],
            ]
            for ds in payload["datasets"]
        ],
    )


def _search_datasets_lines(query: str, payload: dict) -> list[str]:
    lines = [
        f"{fmt_count(payload['total_matching'], 'dataset')} matched"
        + (f"; showing {len(payload['datasets'])}." if payload["truncated"] else ".")
    ]
    if not payload["datasets"] and payload["query_terms"]:
        tags = payload.get("available_tags") or []
        lines.append(
            f"Nothing matched '{query}'. Try a broader or alternative term "
            "(e.g. 'precipitation' rather than 'rainfall')"
            + (f", one of these tags: {', '.join(tags)}" if tags else "")
            + ", or an empty query to list every dataset."
        )
    return lines


# ── get_dataset ──────────────────────────────────────────────────────────────

# A dataset can have thousands of resources (one per day for two decades).
# Listing them all would swamp the model's context to no purpose, so the cap
# is a hard one and the tool says when it bit.
_MAX_RESOURCES = 500


def _get_dataset(user, name: str, include_resources: bool = False) -> dict:
    ds = visible_datasets(user).filter(name=name).first()
    if ds is None:
        from mcp_server.data.selection import SelectionError

        raise SelectionError(
            f"No dataset available named '{name}'. Use search_datasets to find "
            "the exact name."
        )

    options = sorted(
        filter_processing_options(user, ds.processing_options.all()),
        key=lambda po: po.short_name,
    )
    other = ds.other if isinstance(ds.other, dict) else {}
    resource_count = ds.resources.count()

    payload = {
        **_dataset_summary(ds),
        "details": ds.details,
        "variable_description": ds.variable_description,
        "source_url": ds.source_url,
        "license_url": ds.license_url,
        "citation": ds.citation,
        "extract_types": [
            {
                "short_name": po.short_name,
                # What the option measures, e.g. "Average light intensity"
                "label": measure_label(po.short_name, po.description),
                "description": split_measure(po.description)[1],
            }
            for po in options
        ],
        "filters": other.get("filters"),
        "outcomes": other.get("outcomes"),
        "resource_count": resource_count,
        "attribution": attribution_for([ds], []),
    }

    if include_resources:
        resources = list(
            ds.resources.order_by("temporal", "name").values("name", "label", "temporal")[
                :_MAX_RESOURCES
            ]
        )
        payload["resources"] = [
            {
                "name": r["name"],
                "label": r["label"],
                "year": r["temporal"].year if r["temporal"] else None,
            }
            for r in resources
        ]
        payload["resources_truncated"] = resource_count > len(resources)

    return payload


def _get_dataset_lines(payload: dict) -> list[str]:
    """Everything get_dataset returns, as text, but the resource list.

    ``filters`` and ``outcomes`` (the options of a filtered aggregate such as
    ACLED's) are nested specifications a model has to pass back exactly, so
    they stay JSON.
    """
    lines = [
        f"{payload['title']} ({payload['name']}) — {payload['type']}, "
        f"{fmt_count(payload['resource_count'], 'resource')}"
        + (f", {payload['temporal_range']}." if payload["temporal_range"] else "."),
        payload.get("description") or "",
    ]
    if payload.get("variable_description"):
        lines.append(f"Values: {payload['variable_description']}")
    if payload.get("details"):
        lines.append(f"Details: {payload['details']}")
    if payload["tags"]:
        lines.append(f"Tags: {', '.join(payload['tags'])}")
    if payload["extract_types"]:
        lines.append("Extract types (the values get_data's extract_type accepts):")
        for e in payload["extract_types"]:
            label = "" if e["label"] == e["short_name"] else f" — {e['label']}"
            detail = f": {e['description']}" if e["description"] else ""
            lines.append(f"- {e['short_name']}{label}{detail}")
    else:
        lines.append("Extract types: (none configured)")
    for key in ("filters", "outcomes"):
        if payload.get(key):
            lines.append(
                f"{key.capitalize()} (JSON): "
                + json.dumps(payload[key], ensure_ascii=False, separators=(",", ":"))
            )
    lines.append(
        f"Source: {payload.get('source_name') or 'not recorded'}"
        + (f" ({payload['source_url']})" if payload.get("source_url") else "")
        + f"; license: {payload.get('license') or 'not recorded'}"
        + (f" ({payload['license_url']})" if payload.get("license_url") else "")
        + "."
    )
    return lines


def _resources_table(payload: dict) -> str | None:
    if "resources" not in payload:
        return None
    note = (
        f"First {len(payload['resources'])} of {payload['resource_count']:,} resources:"
        if payload["resources_truncated"]
        else "Resources:"
    )
    return note + "\n" + csv_block(
        ["name", "label", "year"],
        [[r["name"], r["label"], r["year"]] for r in payload["resources"]],
    )


# Enough to name every requestable dataset in a typical catalog without
# letting a pathological one fill the model's context.
_REQUESTABLE_NAMES = 60


# ── list_available_data ──────────────────────────────────────────────────────


def _list_available_data(user, boundaries: list[str]) -> dict:
    from mcp_server.data.selection import _resolve_boundaries

    fcs = _resolve_boundaries(user, boundaries)
    fc_ids = [fc.id for fc in fcs]
    # Only the caller's visible extract types count, for coverage as for
    # `ready`: a feature processed solely for a private extract type is not
    # one this caller can read.
    po_ids = list(visible_processing_options(user).values_list("id", flat=True))

    # Read from a standby: an answer a few seconds behind the primary is still
    # the right answer to "what is processed here". One computation feeds both
    # `ready` and the coverage fractions.
    availability = selection_availability(fc_ids, po_ids)
    ready = build_explore_available(fc_ids, po_ids, availability=availability)
    ready_dataset_ids = {entry["dataset_id"] for entry in ready}

    datasets = {
        d.id: d for d in Dataset.objects.filter(id__in=ready_dataset_ids)
    }
    resource_counts = dict(
        DatasetResource.objects.filter(dataset_id__in=ready_dataset_ids)
        .values("dataset_id")
        .annotate(n=Count("id"))
        .values_list("dataset_id", "n")
    )

    ready_payload = []
    for entry in ready:
        ds = datasets.get(entry["dataset_id"])
        if ds is None:
            continue
        ready_payload.append(
            {
                "dataset": ds.name,
                "title": ds.title or ds.name,
                "extract_types": [o["short_name"] for o in entry["options"]],
                # What each measures in a few words, e.g. "Average light
                # intensity". The full descriptions (19 KB of a Kenya listing
                # in production) are get_dataset's.
                "extract_type_labels": {
                    o["short_name"]: measure_label(o["short_name"], o["description"])
                    for o in entry["options"]
                },
                "resource_count": resource_counts.get(ds.id, 0),
                "temporal_range": _temporal_range(ds),
                # Share of the selection's features with a completed extract
                # for at least one resource. "Completed" is not "has a
                # value": a nodata result (a feature smaller than a pixel, or
                # past a raster's edge) counts here. get_data and show_map
                # report nodata and per-year gaps per column from the values
                # they load.
                "coverage_fraction": availability.coverage_fraction(ds.id),
                "source_name": ds.source_name,
                "license": ds.license,
            }
        )

    requestable = _requestable_datasets(user, fc_ids, ready_dataset_ids)

    return {
        "boundaries": [fc.name for fc in fcs],
        "feature_count": availability.total_features,
        "ready": ready_payload,
        "requestable": [_dataset_brief(ds) for ds in requestable],
        # In the order `ready` presents them, not set order, so the same
        # selection always cites its sources the same way round.
        "attribution": attribution_summary(
            [
                datasets[entry["dataset_id"]]
                for entry in ready
                if entry["dataset_id"] in datasets
            ],
            fcs,
        ),
    }


def _requestable_datasets(user, fc_ids: list[int], ready_dataset_ids: set[int]):
    """Visible datasets that *could* cover these boundaries but have no extracts.

    "Could cover" is either global coverage or a confirmed (status 1) coverage
    row for one of these features; see analytics.coverage.valid_coverage. Without that filter the list would include every dataset in the
    catalog, and exporting one that does not reach this area produces nothing.
    """
    geom_ids = FeatMap.objects.filter(fc_id__in=fc_ids).values("geom_id")
    return list(
        visible_datasets(user)
        .filter(
            Q(is_global=True)
            | Q(
                id__in=valid_coverage().filter(geom_id__in=geom_ids).values(
                    "dataset_id"
                )
            )
        )
        .exclude(id__in=ready_dataset_ids)
        .order_by("title", "name")
    )


def _ready_table(ready: list[dict]) -> str | None:
    """The ready datasets as CSV, one row each.

    ``extract_types`` pairs each value get_data accepts with what it
    measures, e.g. ``mean=Average light intensity``.
    """
    if not ready:
        return None
    return csv_block(
        ["dataset", "title", "extract_types", "years", "resources",
         "coverage_fraction", "source", "license"],
        [
            [
                entry["dataset"],
                entry["title"],
                "; ".join(
                    short if label == short else f"{short}={label}"
                    for short, label in entry["extract_type_labels"].items()
                ),
                entry["temporal_range"],
                entry["resource_count"],
                entry["coverage_fraction"],
                entry["source_name"],
                entry["license"],
            ]
            for entry in ready
        ],
    )


# ── get_citations ────────────────────────────────────────────────────────────


def _get_citations(
    user, datasets=None, boundaries=None, request_id=None, style="apa"
) -> dict:
    from mcp_server.data.selection import SelectionError, _resolve_request

    if request_id:
        attribution = attribution_for_request(_resolve_request(request_id))
    else:
        ds = list(visible_datasets(user).filter(name__in=datasets or []))
        fcs = list(visible_feature_collections(user).filter(name__in=boundaries or []))
        if not ds and not fcs:
            raise SelectionError(
                "Nothing to cite. Pass datasets=[...], boundaries=[...], or "
                "request_id=."
            )
        attribution = attribution_for(ds, fcs)

    missing = missing_attribution(attribution)
    return {
        "references": attribution_text(attribution, style=style),
        "licenses": [
            {
                "name": item["title"],
                "license": item["license"],
                "license_url": item["license_url"],
                "source_name": item["source_name"],
                "source_url": item["source_url"],
            }
            for item in (*attribution["datasets"], *attribution["boundaries"])
        ],
        "missing_citation": missing["missing_citation"],
        "missing_license": missing["missing_license"],
        "attribution": attribution,
    }


# ── registration ─────────────────────────────────────────────────────────────


def register(mcp, user_dep):
    @mcp.tool(annotations=READ_ONLY, output_schema=GENERIC_OUTPUT_SCHEMA)
    @tool_body
    def search_boundaries(
        query: Annotated[
            str,
            Field(
                description=(
                    "A country, region or district name, e.g. 'Ghana' or "
                    "'Kumasi'. Matched against boundary sets and against the "
                    "names of the areas inside them; case and accents are "
                    "ignored."
                )
            ),
        ] = "",
        iso3: Annotated[
            str | None, Field(description="ISO3 country code, e.g. 'GHA'.")
        ] = None,
        level: Annotated[
            int | None,
            Field(description="Administrative level: 0 country, 1 region, 2 district."),
        ] = None,
        limit: Annotated[int, Field(description="Maximum results.", ge=1, le=200)] = 20,
        user=user_dep,
    ):
        """Find GeoQuery boundaries by place: look up a country, region,
        province, district or city and get the administrative boundaries
        that cover it.

        Start here: every other GeoQuery tool takes boundaries by the `name`
        this returns. A country name matches boundary sets directly
        (`boundaries`). A region or district name matches the administrative
        areas inside them (`places`): each place gives the boundaries it
        belongs to and its `feature_id`. Narrow with `iso3` and `level` when
        you already know the country and how fine a breakdown you need.

        Only administrative areas are named here, not towns or landmarks;
        a city is usually found as the district of the same name.
        """
        payload = _search_boundaries(user, query, iso3, level, limit)
        return result(
            _search_boundaries_lines(query, payload),
            payload,
            data_block=_search_boundaries_table(payload),
        )

    @mcp.tool(annotations=READ_ONLY, output_schema=GENERIC_OUTPUT_SCHEMA)
    @tool_body
    def get_boundary(
        name: Annotated[str, Field(description="Feature collection name.")],
        user=user_dep,
    ):
        """Details of one boundary set: how many features, a sample of their
        names and ids, and its source and license.

        Results include `attribution`; relay the sources, licenses and
        citations to the user.
        """
        payload = _get_boundary(user, name)
        lines = [
            f"{payload['title']} ({payload['name']}) — "
            f"{fmt_count(payload['feature_count'], 'feature')}"
            + (f", level {payload['level']}" if payload["level"] is not None else "")
            + (f" of {payload['group_title']}" if payload["group_title"] else "")
            + ".",
            payload.get("description") or "",
            f"Details: {payload['details']}" if payload.get("details") else "",
            f"Bounding box (W, S, E, N): {payload['bbox']}" if payload["bbox"] else "",
        ]
        preview = payload["features_preview"]
        if preview:
            lines.append(
                f"Features (first {len(preview)} by name): "
                + ", ".join(f"{f['name']} [{f['feature_id']}]" for f in preview)
                + ("…" if payload["feature_count"] > len(preview) else "")
            )
        lines.append(
            f"Source: {payload.get('source_name') or 'not recorded'}"
            + (f" ({payload['source_url']})" if payload.get("source_url") else "")
            + f"; license: {payload.get('license') or 'not recorded'}"
            + (f" ({payload['license_url']})" if payload.get("license_url") else "")
            + "."
        )
        return result(lines, payload)

    @mcp.tool(annotations=READ_ONLY, output_schema=GENERIC_OUTPUT_SCHEMA)
    @tool_body
    def search_datasets(
        query: Annotated[
            str,
            Field(
                description=(
                    "Words to look for in dataset names, titles, tags and "
                    "descriptions. Any word can match; datasets matching more "
                    "words rank first."
                )
            ),
        ] = "",
        tag: Annotated[str | None, Field(description="Exact tag, e.g. 'climate'.")] = None,
        type: Annotated[
            str | None, Field(description="Dataset type, e.g. 'raster' or 'vector'.")
        ] = None,
        limit: Annotated[int, Field(description="Maximum results.", ge=1, le=200)] = 20,
        user=user_dep,
    ):
        """Search the dataset catalog.

        This searches everything GeoQuery holds, whether or not it is already
        processed for a particular place. To find what you can read *right
        now* for specific boundaries, use list_available_data instead.

        The query is matched word by word, and an empty query lists the
        whole catalog.
        """
        payload = _search_datasets(user, query, tag, type, limit)
        return result(
            _search_datasets_lines(query, payload),
            payload,
            data_block=_search_datasets_table(payload),
        )

    @mcp.tool(annotations=READ_ONLY, output_schema=GENERIC_OUTPUT_SCHEMA)
    @tool_body
    def get_dataset(
        name: Annotated[str, Field(description="Dataset name.")],
        include_resources: Annotated[
            bool,
            Field(
                description=(
                    "Include the individual resource (per-year/per-file) names. "
                    "Capped at 500; leave off unless you need exact names."
                )
            ),
        ] = False,
        user=user_dep,
    ):
        """What a dataset measures, which extract types it offers, what years
        it spans, and how to cite it.

        The `extract_types` are the values `get_data`'s `extract_type`
        argument accepts. Results include `attribution`; relay the sources,
        licenses and citations to the user.
        """
        payload = _get_dataset(user, name, include_resources)
        return result(_get_dataset_lines(payload), payload, data_block=_resources_table(payload))

    @mcp.tool(annotations=READ_ONLY, output_schema=GENERIC_OUTPUT_SCHEMA)
    @tool_body
    def list_available_data(
        boundaries: Annotated[list[str], Field(description=BOUNDARIES_DESC)],
        user=user_dep,
    ):
        """What data is available for these boundaries, split by how you can
        get it.

        `ready` is already processed and readable immediately with get_data or
        show_map -- prefer it. `coverage_fraction` is the share of the
        boundary's features processed for at least one year; well under 1.0
        means only part of this area has been processed. It does not mean
        every feature has a value: get_data and show_map report, per column,
        features not yet processed for that year and features the source has
        no data for (e.g. smaller than a pixel).

        `requestable` would have to be processed first, via preview_request
        and submit_request, which takes minutes to hours.

        Each dataset names its source and license. Full references come with
        the data (get_data, show_map), or from get_citations.
        """
        payload = _list_available_data(user, boundaries)
        lines = [
            f"{fmt_count(len(payload['ready']), 'dataset')} ready to read now, "
            f"{len(payload['requestable'])} more available by export, across "
            f"{fmt_count(payload['feature_count'], 'feature')}.",
        ]
        requestable = payload["requestable"]
        if requestable:
            # Named, not just counted: "37 more available by export" is not
            # something a model can offer the user, and the names are the
            # cheapest part of the payload.
            shown = requestable[:_REQUESTABLE_NAMES]
            lines.append(
                "Requestable by export (not processed for these boundaries "
                "yet): "
                + ", ".join(ds["name"] for ds in shown)
                + (
                    f", and {len(requestable) - len(shown)} more — "
                    "search_datasets lists them all."
                    if len(requestable) > len(shown)
                    else "."
                )
            )
        return result(lines, payload, data_block=_ready_table(payload["ready"]))

    @mcp.tool(annotations=READ_ONLY, output_schema=GENERIC_OUTPUT_SCHEMA)
    @tool_body
    def get_citations(
        datasets: Annotated[
            list[str] | None, Field(description="Dataset names to cite.")
        ] = None,
        boundaries: Annotated[
            list[str] | None, Field(description="Boundary names to cite.")
        ] = None,
        request_id: Annotated[
            str | None,
            Field(description="Cite everything a finished export used."),
        ] = None,
        style: Annotated[
            CitationStyle,
            Field(description="'apa' numbers the entries; 'plain' does not."),
        ] = "apa",
        user=user_dep,
    ):
        """Citations and licenses for the data you used, as a formatted
        reference list.

        Also names the items with no recorded citation or license -- tell the
        user about those explicitly, because they have to check the source
        themselves before publishing.
        """
        payload = _get_citations(user, datasets, boundaries, request_id, style)
        lines = [payload["references"]]
        if payload["missing_citation"]:
            lines.append(
                "No citation recorded for: "
                + ", ".join(payload["missing_citation"])
                + " — check the source before publishing."
            )
        if payload["missing_license"]:
            lines.append(
                "No license recorded for: " + ", ".join(payload["missing_license"]) + "."
            )
        # The lines are already the reference list, with licenses.
        return result(lines, payload, references=False)
