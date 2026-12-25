"""Values, availability, citations and requests for the public API.

The rules -- who may see what, how a selection resolves, how values are read,
how a request is created -- belong to ``mcp_server.data`` and
``analytics.services``, which the website and the MCP server use too. This
module only turns HTTP parameters into calls to them, so a number read here is
the number the site shows. It imports nothing from ``mcp_server.tools``, which
needs FastMCP.
"""

from __future__ import annotations

import csv
import io
import re

from django.conf import settings
from django.db.models import Count
from rest_framework.exceptions import NotFound, ValidationError

from analytics.availability import selection_availability
from analytics.models import ExtractTask, Request, RequestMap
from analytics.services import (
    STATUS_LABELS,
    NoExtractTasksError,
    RequestTooLarge,
    create_request,
    plan_progress,
    request_links,
    request_progress,
    resolve_request_plan,
)
from catalog.access import (
    visible_datasets,
    visible_feature_collections,
    visible_processing_options,
)
from datasets.measures import measure_label
from datasets.models import Dataset, DatasetResource
from features.models import FeatMap
from features.selection import selection_feature_ids
from mcp_server.data import geometry, tidy
from mcp_server.data.attribution import (
    attribution_for,
    attribution_for_request,
    attribution_text,
    missing_attribution,
)
from mcp_server.data.columns import describe_columns
from mcp_server.data.selection import (
    SelectionError,
    apply_formula,
    column_status,
    get_request_or_error,
    load_payload,
    resolve_selection,
)
from visualize.data import build_explore_available, results_per_task

from .limits import check

# The selection layer words its errors for an assistant, naming the MCP tool to
# call next. Here the next step is an endpoint.
_TOOL_ENDPOINTS = {
    "search_boundaries": "boundaries/autocomplete/",
    "search_datasets": "datasets/",
    "get_boundary": "boundaries/{name}/",
    "get_dataset": "datasets/{name}/",
    "list_available_data": "available/",
    "get_data": "data/",
    "preview_request": "requests/preview/",
    "submit_request": "requests/",
    "get_request_status": "requests/{id}/",
    "list_my_requests": "requests/",
}
_TOOL_NAME = re.compile(r"\b(" + "|".join(_TOOL_ENDPOINTS) + r")\b")


def _readable(error: Exception) -> ValidationError:
    return ValidationError(_TOOL_NAME.sub(lambda m: _TOOL_ENDPOINTS[m.group(1)], str(error)))


# ── Values ───────────────────────────────────────────────────────────────────

_NARROW = "Narrow the boundaries, years or extract type, or submit a request."


def _request_tasks_by_option(request_id) -> dict[int, int]:
    """How many of a request's tasks use each processing option."""
    counts: dict[int, int] = {}
    linked = RequestMap.objects.using("replica").filter(request=request_id)
    # One dataset at a time: extract_tasks is partitioned by dataset, and its
    # primary key starts with it.
    for dataset_id in linked.order_by().values_list("dataset_id", flat=True).distinct():
        for po_id, count in (
            ExtractTask.objects.using("replica")
            .filter(dataset_id=dataset_id, id__in=linked.filter(dataset_id=dataset_id).values("task_id"))
            .values_list("po_id")
            .annotate(Count("id"))
        ):
            counts[po_id] = counts.get(po_id, 0) + count
    return counts


def _check_size(user, selection) -> None:
    """Refuse a selection too large to read in one call, before reading it."""
    if selection.request_id:
        tasks = _request_tasks_by_option(selection.request_id)
        remedy = "Download the request's files instead: see download_url in requests/{id}/."
    else:
        check(user, "boundaries", len(selection.fc_ids), _NARROW)
        features = FeatMap.objects.using("replica").filter(fc_id__in=selection.fc_ids).count()
        if selection.resource_ids is not None:
            resources = len(selection.resource_ids)
        else:
            resources = DatasetResource.objects.filter(dataset__in=selection.datasets).count()
        tasks = dict.fromkeys(selection.po_ids, features * resources)
        remedy = _NARROW
    # A categorical option returns a value for each of its classes.
    values = results_per_task(tasks)
    cells = sum(count * values.get(po_id, 1) for po_id, count in tasks.items())
    check(user, "values", cells, remedy)


def read_values(user, *, formula=None, **selection_args) -> dict:
    """One selection's values with everything needed to present them."""
    try:
        selection = resolve_selection(user, **selection_args)
        _check_size(user, selection)
        payload = load_payload(selection)
        if formula:
            apply_formula(payload, formula)
    except SelectionError as exc:
        raise _readable(exc) from exc

    columns = list(payload.get("columns") or [])
    status = column_status(payload)
    years = tidy.column_years(selection, payload, columns)
    described = describe_columns(columns)
    features = sorted(
        (payload.get("features") or {}).items(), key=lambda kv: (kv[1].get("name") or "", int(kv[0]))
    )
    if selection.request_id:
        attribution = attribution_for_request(Request.objects.get(id=selection.request_id))
    else:
        attribution = attribution_for(selection.datasets, selection.feature_collections)
    return {
        "selection": selection,
        "features": features,
        "titles": payload.get("col_dataset_titles") or {},
        "bbox": payload.get("bbox"),
        "years": years,
        "columns": [
            {
                "name": col,
                "dataset": described[col].dataset_name,
                "dataset_title": (payload.get("col_dataset_titles") or {}).get(col),
                "measure": described[col].measure,
                "label": described[col].measure_label,
                "unit": described[col].unit,
                "year": years.get(col),
                **status[col],
            }
            for col in columns
        ],
        "attribution": attribution,
    }


def _wide_rows(values):
    names = [c["name"] for c in values["columns"]]
    for feature_id, record in values["features"]:
        yield {
            "feature_id": int(feature_id),
            "name": record.get("name"),
            "boundary": record.get("fc"),
            **{name: record.get(name) for name in names},
        }


def _long_rows(values):
    names = [c["name"] for c in values["columns"]]
    for row in tidy.long_rows(values["features"], names, values["years"], values["titles"]):
        row["boundary"] = row.pop("fc")
        yield row


_LONG_FIELDS = ["feature_id", "name", "boundary", "column", "series", "year", "value"]


def table_rows(values, shape) -> list[dict]:
    return list(_long_rows(values) if shape == "long" else _wide_rows(values))


def table_csv(values, shape) -> str:
    fields = _LONG_FIELDS if shape == "long" else [
        "feature_id", "name", "boundary", *(c["name"] for c in values["columns"])
    ]
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(table_rows(values, shape))
    return out.getvalue()


def values_geojson(user, values) -> dict:
    ids = [int(feature_id) for feature_id, _ in values["features"]]
    check(
        user, "geometries", len(ids),
        "Read the values as csv or json, or submit a request, which includes a GeoPackage.",
    )
    shapes = geometry.geometries_for(values["selection"].fc_ids, ids, values["bbox"])
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "id": row["feature_id"],
                "geometry": shapes.get(row["feature_id"]),
                "properties": row,
            }
            for row in _wide_rows(values)
        ],
        "columns": values["columns"],
        "attribution": values["attribution"],
    }


# ── Availability and citations ───────────────────────────────────────────────


def _boundary_sets(user, names):
    found = {fc.name: fc for fc in visible_feature_collections(user).filter(name__in=names)}
    missing = [n for n in names if n not in found]
    if missing:
        raise ValidationError(f"No boundary set named {', '.join(missing)}.")
    return [found[n] for n in dict.fromkeys(names)]


def available(user, names) -> dict:
    """What can be read right now for these boundary sets, without a request."""
    check(user, "boundaries", len(set(names)), "Ask about fewer at a time.")
    fcs = _boundary_sets(user, names)
    fc_ids = [fc.id for fc in fcs]
    po_ids = list(visible_processing_options(user).values_list("id", flat=True))
    availability = selection_availability(fc_ids, po_ids)
    ready = build_explore_available(fc_ids, po_ids, availability=availability)
    ids = [entry["dataset_id"] for entry in ready]
    datasets = Dataset.objects.in_bulk(ids)
    resources = dict(
        DatasetResource.objects.filter(dataset_id__in=ids)
        .values("dataset_id").annotate(n=Count("id")).values_list("dataset_id", "n")
    )
    return {
        "boundaries": [fc.name for fc in fcs],
        "feature_count": availability.total_features,
        "datasets": [
            {
                "name": datasets[entry["dataset_id"]].name,
                "title": datasets[entry["dataset_id"]].title or datasets[entry["dataset_id"]].name,
                "extract_types": [
                    {
                        "name": option["short_name"],
                        "label": measure_label(option["short_name"], option["description"]),
                    }
                    for option in entry["options"]
                ],
                "resource_count": resources.get(entry["dataset_id"], 0),
                "coverage_fraction": availability.coverage_fraction(entry["dataset_id"]),
            }
            for entry in ready
            if entry["dataset_id"] in datasets
        ],
    }


def citations(user, datasets, boundaries, request_id, style) -> dict:
    if request_id:
        attribution = attribution_for_request(find_request(request_id))
    else:
        if not datasets and not boundaries:
            raise ValidationError("Give datasets, boundaries, or request_id.")
        found = list(visible_datasets(user).filter(name__in=datasets))
        missing = sorted(set(datasets) - {d.name for d in found})
        if missing:
            raise ValidationError(f"No dataset named {', '.join(missing)}.")
        attribution = attribution_for(found, _boundary_sets(user, boundaries))
    return {
        "references": attribution_text(attribution, style=style),
        "attribution": attribution,
        **missing_attribution(attribution),
    }


# ── Requests ─────────────────────────────────────────────────────────────────


def find_request(request_id) -> Request:
    try:
        return get_request_or_error(str(request_id), "")
    except SelectionError:
        raise NotFound(f"No request with id {request_id}.") from None


def _service_specs(user, specs) -> list[dict]:
    """The API's dataset specs in the shape analytics.services takes."""
    out = []
    for spec in specs:
        resources = list(spec["resources"])
        if spec["years"]:
            by_year = DatasetResource.objects.filter(
                dataset__in=visible_datasets(user).filter(name=spec["name"]),
                temporal__year__in=spec["years"],
            )
            if resources:
                by_year = by_year.filter(name__in=resources)
            resources = list(by_year.values_list("name", flat=True))
            if not resources:
                # An empty list would mean every year
                raise ValidationError(f"{spec['name']} has nothing for the requested years.")
        converted = {
            "datasetName": spec["name"],
            "extractTypes": spec["extract_types"],
            "resources": resources,
            "kwargs": spec["options"] or None,
        }
        if spec["column_name"]:
            converted["name"] = spec["column_name"]
        out.append(converted)
    return out


def _selection(user, data):
    """(boundary sets, feature ids, dataset specs) for a request body."""
    fcs = _boundary_sets(user, data["boundaries"])
    ids = selection_feature_ids(user, [fc.id for fc in fcs])
    if data["feature_ids"]:
        members, wanted = set(ids), dict.fromkeys(data["feature_ids"])
        strangers = [i for i in wanted if i not in members]
        if strangers:
            raise ValidationError(
                f"{len(strangers)} of the feature_ids are not in these boundaries, "
                f"starting with {strangers[0]}."
            )
        ids = list(wanted)
    return fcs, ids, _service_specs(user, data["datasets"])


def preview(user, data) -> dict:
    fcs, ids, specs = _selection(user, data)
    plan = resolve_request_plan(user, ids, specs)
    progress = plan_progress(plan)
    return {
        "boundaries": [fc.name for fc in fcs],
        "feature_count": len(ids),
        "task_count": progress.total,
        "tasks_done": progress.done,
        "datasets": [
            {
                "name": r.dataset.name,
                "title": r.dataset.title or r.dataset.name,
                "extract_types": [po.short_name for po in r.pos],
                "resource_count": len(r.resources),
                "task_count": r.task_count,
            }
            for r in plan.resolved
        ],
        "warnings": plan.warnings,
        "max_tasks": settings.PUBLIC_API_SUBMIT_MAX_TASKS,
        "can_submit": 0 < progress.total <= settings.PUBLIC_API_SUBMIT_MAX_TASKS,
    }


def submit(user, data) -> dict:
    if not user.email:
        raise ValidationError("Your GeoQuery account has no email address to send results to.")
    fcs, ids, specs = _selection(user, data)
    plan = resolve_request_plan(user, ids, specs)
    # A script can't read a warning and stop: what the website shows beside
    # the submit button would here be a request missing data nobody noticed.
    if plan.warnings:
        raise ValidationError(" ".join(plan.warnings))
    if plan.task_count > settings.PUBLIC_API_SUBMIT_MAX_TASKS:
        raise ValidationError(
            f"This request needs {plan.task_count:,} extractions, over the "
            f"{settings.PUBLIC_API_SUBMIT_MAX_TASKS:,} limit. Narrow the boundaries, years or extract types."
        )
    label = fcs[0].title or fcs[0].name
    if len(fcs) > 1:
        label = f"{label} and {len(fcs) - 1} more"
    try:
        created = create_request(
            user=user,
            contact=user.email,
            name=data["name"],
            feature_ids=ids,
            fc_ids=[fc.id for fc in fcs],
            datasets=specs,
            selection_label=label,
            selection_detail=f"{len(ids)} features",
            source="api",
        )
    except NoExtractTasksError as exc:
        raise ValidationError(" ".join([str(exc), *exc.warnings])) from exc
    except RequestTooLarge as exc:
        raise ValidationError(str(exc)) from exc
    return status_of(created.request, user)


def request_summary(req: Request, user) -> dict:
    links = request_links(req, user)
    return {
        "id": str(req.id),
        "name": req.custom_name,
        "status": STATUS_LABELS.get(req.status, "unknown"),
        "finished": req.status in (1, -2),
        "submitted": req.submit_time,
        "completed": req.complete_time,
        "download_url": links.get("download_url"),
        "documentation_url": links.get("documentation_url"),
        "features_url": links.get("features_url"),
        "page_url": f"{settings.FRONTEND_BASE_URL.rstrip('/')}/requests/{req.id}",
    }


def status_of(req: Request, user) -> dict:
    done, total = request_progress(req)
    return {**request_summary(req, user), "tasks_done": done, "task_count": total}
