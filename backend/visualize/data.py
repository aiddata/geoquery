"""
Visualization data builder.

Constructs per-request and per-explore DATA payloads consumed by the
frontend viz routes. Reads exclusively from the database so renderer
improvements apply to all past requests without re-running anything.
"""

from __future__ import annotations
from datasets.measures import split_measure

import json
from dataclasses import dataclass
from contextlib import contextmanager

from django.contrib.gis.db.models import Extent
from django.db import connections, transaction

from features.models import Feature, FeatMap
from analytics.availability import Availability, selection_availability
from analytics.models import ProcessingOption
from analytics.services import (
    RequestPlan, ResolvedDataset, plan_progress, requested_resource_ids, resolve_request_plan,
)
from datasets.models import Dataset, DatasetResource, Mapping

# Every read here is of finished extraction results and the boundaries and
# metadata around them, so none of it needs read-after-write consistency, and
# the extract_data joins are among the heaviest reads the app serves. They run
# on a standby. In a process without PG_RO_* the alias falls back to the
# primary (see settings._pg).
_DB = "replica"


@contextmanager
def _one_snapshot():
    """Read a whole response from one snapshot.

    Boundaries, values and their validity are separate statements; under
    READ COMMITTED a reshape or reset committing between them could pair new
    geometry with old values. REPEATABLE READ gives every statement the same
    snapshot (standbys allow it). Inside an outer transaction (tests) the
    reads already share it.
    """
    if connections[_DB].in_atomic_block:
        yield
        return
    with transaction.atomic(using=_DB):
        with connections[_DB].cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        yield


def _fmt_kwargs(kwargs: dict) -> str:
    parts = []
    for key, val in kwargs.items():
        if isinstance(val, dict):
            if val.get("type") == "range":
                parts.append(f"{key}: {val.get('start')}–{val.get('end')}")
            elif val.get("type") == "categorical" and isinstance(val.get("selected"), list):
                parts.append(f"{key}: {', '.join(str(s) for s in val['selected'])}")
            else:
                parts.append(f"{key}: {json.dumps(val)}")
        else:
            parts.append(f"{key}: {val}")
    return "; ".join(parts)


def _dictfetchall(cursor) -> list[dict]:
    """Return all rows from a cursor as a list of dicts keyed by column name.

    Standard Django raw-SQL recipe -- lets the aggregation loops below index
    rows by name exactly like the ORM's .values(...) querysets they replace.
    """
    columns = [col[0] for col in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def _load_jsonb(value):
    """Decode a jsonb column value fetched via a raw cursor.

    Django's postgresql backend registers psycopg's plain TextLoader for jsonb
    (see django/db/backends/postgresql/psycopg_any.py) so that ORM JSONField
    reads aren't double-decoded through Django's own decoder --
    but that means jsonb values fetched through a raw cursor (bypassing
    JSONField entirely, as here) come back as the raw JSON text, not a dict.
    """
    return json.loads(value) if isinstance(value, str) else value


# Reconstructs the pre-redesign one-row-per-(task, resource, name) shape from
# ExtractTask.resource_ids and ExtractData's value columns (see
# analytics.models.ExtractTask/ExtractData docstrings for the
# position-alignment invariant this depends on).
#
# An ExtractData row populates exactly one side: the scalar columns
# (int_value/float_value/str_value) when the task covers a single resource,
# or the array columns (*_values, position-aligned with resource_ids) when
# it covers several. Never both, and possibly neither (a nodata result).
#
# unnest(et.resource_ids, ed.float_values, ed.int_values, ed.str_values)
# WITH ORDINALITY walks all four arrays in lockstep by position: position i
# of resource_ids pairs with position i of each value array, one output row
# per position. But a scalar row's array columns are NULL, and Postgres
# treats a NULL array argument to a multi-array unnest() as empty -- so
# without help, a scalar row would come out with every value column NULL
# instead of surfacing the scalar. COALESCE(ed.float_values,
# ARRAY[ed.float_value]) (and the same for int/str) falls back to a
# 1-element array wrapping the scalar whenever the array side is NULL, so
# the single position lines up with resource_ids' single element either
# way. The Python loop below then just picks whichever of
# int_value/float_value/str_value came back non-NULL for a given row --
# no discriminator column needed.
#
# Joins wherever extract_tasks/extract_data appear include dataset_id
# alongside the id column: both tables are LIST partitioned on dataset_id
# (see migration 0021_partition_extract_tasks_and_data), and including the
# partition key in the join condition lets Postgres do a partition-wise join
# instead of scanning every partition. Not required for correctness (a
# single IDENTITY sequence backs the whole partitioned table, so ids are
# already globally unique) -- just free performance.
_REQUEST_EXTRACT_DATA_SQL = """
    SELECT
        fm.geom_id AS geom_id,
        dr.name AS resource_name,
        dr.label AS resource_label,
        d.short_name AS dataset_short_name,
        d.title AS dataset_title,
        d.name AS dataset_name,
        po.dataset_id AS po_dataset_id,
        po.short_name AS po_short_name,
        et.kwargs AS task_kwargs,
        ed.name AS name,
        u.int_value AS int_value,
        u.float_value AS float_value,
        u.str_value AS str_value
    FROM extract_data ed
    INNER JOIN extract_valid_tasks et
        ON et.dataset_id = ed.dataset_id AND et.id = ed.extract_task_id
    INNER JOIN request_map rm
        ON rm.dataset_id = et.dataset_id AND rm.task_id = et.id
    INNER JOIN feat_map fm ON fm.id = et.fm_id
    INNER JOIN processing_options po ON po.id = et.po_id
    -- A row populates either the scalar side (one resource) or the array side
    -- (several). Multi-arg unnest pads shorter arrays with NULL to match the
    -- longest, so et.resource_ids drives the row count either way: a scalar
    -- row still produces its row, but every value column comes back NULL --
    -- silently reading as nodata rather than failing loudly. Wrapping each
    -- scalar in a 1-element array lines it up with resource_ids' single
    -- position so the real value comes through.
    CROSS JOIN LATERAL unnest(
            et.resource_ids,
            COALESCE(ed.float_values, ARRAY[ed.float_value]),
            COALESCE(ed.int_values,   ARRAY[ed.int_value]),
            COALESCE(ed.str_values,   ARRAY[ed.str_value])
        )
        WITH ORDINALITY AS u(resource_id, float_value, int_value, str_value, ord)
    INNER JOIN dataset_resources dr ON dr.id = u.resource_id
    INNER JOIN datasets d ON d.id = dr.dataset_id
    WHERE rm.req_id = %s
      AND et.status = 1
      -- A grouped task covers its whole bucket; keep the positions the
      -- request asked for (NULL: every position, for older requests).
      AND (%s::int[] IS NULL OR u.resource_id = ANY(%s::int[]))
"""

# Same shape as _REQUEST_EXTRACT_DATA_SQL (see its comment for the unnest and
# partition-wise-join rationale, both identical here) but filtered directly
# by fc/po id instead of going through request_map, plus the datasets those
# options belong to: extract_tasks is partitioned on dataset_id, and without
# it every partition is scanned (database.md section 1).
#
# Explore shows what is current, not every set ever computed. A grouped
# result counts only if its task belongs to a current pair (pair_id, against
# the small pair table): when a bucket gains or loses a resource the old set
# is retired, and its values must not sit beside the new set's. A request's
# own view (above) still shows the sets it was built from, while their
# inputs and results remain valid. "preferred" marks a current pair's
# result, so where a feature has both that and a singleton request task for
# the same resource, the pair's value wins (see _aggregate_data_rows).
_EXPLORE_EXTRACT_DATA_SQL = """
    SELECT
        fm.geom_id AS geom_id,
        dr.name AS resource_name,
        dr.label AS resource_label,
        d.short_name AS dataset_short_name,
        d.title AS dataset_title,
        d.name AS dataset_name,
        po.dataset_id AS po_dataset_id,
        po.short_name AS po_short_name,
        et.kwargs AS task_kwargs,
        ed.name AS name,
        u.int_value AS int_value,
        u.float_value AS float_value,
        u.str_value AS str_value,
        cardinality(et.resource_ids) > 1 AS preferred
    FROM extract_data ed
    INNER JOIN extract_valid_tasks et
        ON et.dataset_id = ed.dataset_id AND et.id = ed.extract_task_id
    INNER JOIN feat_map fm ON fm.id = et.fm_id
    INNER JOIN processing_options po ON po.id = et.po_id
    -- A row populates either the scalar side (one resource) or the array side
    -- (several). Multi-arg unnest pads shorter arrays with NULL to match the
    -- longest, so et.resource_ids drives the row count either way: a scalar
    -- row still produces its row, but every value column comes back NULL --
    -- silently reading as nodata rather than failing loudly. Wrapping each
    -- scalar in a 1-element array lines it up with resource_ids' single
    -- position so the real value comes through.
    CROSS JOIN LATERAL unnest(
            et.resource_ids,
            COALESCE(ed.float_values, ARRAY[ed.float_value]),
            COALESCE(ed.int_values,   ARRAY[ed.int_value]),
            COALESCE(ed.str_values,   ARRAY[ed.str_value])
        )
        WITH ORDINALITY AS u(resource_id, float_value, int_value, str_value, ord)
    INNER JOIN dataset_resources dr ON dr.id = u.resource_id
    INNER JOIN datasets d ON d.id = dr.dataset_id
    WHERE fm.fc_id = ANY(%s) AND et.po_id = ANY(%s)
      AND et.dataset_id = ANY(%s::int[]) AND ed.dataset_id = ANY(%s::int[])
      AND et.status = 1
      AND (cardinality(et.resource_ids) = 1
           OR EXISTS (SELECT 1 FROM extract_task_build_progress p
                      WHERE p.id = et.pair_id AND p.current))
"""

# Optional narrowing appended to _EXPLORE_EXTRACT_DATA_SQL when the caller
# names specific resources (the MCP server's `years=`/`resources=` arguments).
# It filters the unnested position, not the task: a grouped task covers many
# resources, and only the requested positions should survive.
_EXPLORE_RESOURCE_FILTER_SQL = "    AND u.resource_id = ANY(%s)\n"

# Narrowing for the visualize step (build_selection_data): only the features
# picked on the map, and only results computed with a dataset's own options.
# A request's custom options (a feature dataset's filters) produce tasks with
# kwargs under the same processing option, and those values must not stand in
# for the defaults the selection asked for.
_EXPLORE_FEATURE_FILTER_SQL = "    AND fm.geom_id = ANY(%s)\n"
_EXPLORE_DEFAULT_KWARGS_SQL = "    AND et.kwargs IS NULL\n"

# Values for named columns only (build_explore_values): the visualize step
# asks for what it is showing rather than every column.
_EXPLORE_COLUMN_FILTER_SQL = "    AND dr.name || '.' || ed.name = ANY(%s)\n"
# With it, the tasks for the named columns' resources, before their results
# are read: the column filter alone applies after every result has been
# looked up, which is most of the query's time.
_EXPLORE_TASK_RESOURCE_FILTER_SQL = "    AND et.resource_ids && %s::int[]\n"


def _aggregate_data_rows(data_rows: list[dict], features: dict[str, dict]):
    """Shared aggregation for build_request_data/build_explore_data.

    Walks the flattened (one-row-per-resource) rows from either extract-data
    SQL constant above, filling `features` in place and returning the column
    bookkeeping both callers assemble the rest of the payload from.
    """
    data_cols_set: set[str] = set()
    po_keys_per_col: dict[str, tuple[int, str]] = {}
    col_dataset_titles: dict[str, str] = {}
    col_temporal: dict[str, str] = {}
    col_kwargs: dict[str, dict] = {}
    # (geom_id, col) cells already filled from a current pair's grouped task;
    # a singleton task for the same cell must not overwrite them.
    preferred_cells: set[tuple] = set()

    for dr in data_rows:
        col = f"{dr['resource_name']}.{dr['name']}"
        data_cols_set.add(col)
        po_keys_per_col[col] = (dr["po_dataset_id"], dr["po_short_name"])
        if col not in col_dataset_titles:
            col_dataset_titles[col] = (
                dr["dataset_short_name"]
                or dr["dataset_title"]
                or dr["dataset_name"]
                or ""
            )
        if col not in col_temporal and dr["resource_label"]:
            col_temporal[col] = dr["resource_label"]
        if col not in col_kwargs and dr["task_kwargs"]:
            col_kwargs[col] = _load_jsonb(dr["task_kwargs"])

        geom_id = dr["geom_id"]
        record = features.get(str(geom_id))
        if record is None:
            continue  # data row points to a feature not in feat_map for this request

        # Whichever column the unnest produced a value in. All three NULL is a
        # nodata result -- the extraction ran and found nothing -- and stays
        # None. Tested with `is not None` rather than truthiness so a genuine
        # 0, 0.0 or "" is not mistaken for absence.
        if dr["int_value"] is not None:
            value = int(dr["int_value"])
        elif dr["float_value"] is not None:
            value = float(dr["float_value"])
        else:
            value = dr["str_value"]
        cell = (geom_id, col)
        if dr.get("preferred"):
            preferred_cells.add(cell)
        elif cell in preferred_cells:
            continue
        record[col] = value

    return data_cols_set, po_keys_per_col, col_dataset_titles, col_temporal, col_kwargs


def _col_descriptions_for(po_keys_per_col: dict[str, tuple[int, str]]) -> dict[str, str]:
    col_descriptions: dict[str, str] = {}
    if po_keys_per_col:
        ds_ids = {k[0] for k in po_keys_per_col.values() if k[0] is not None}
        short_names = {k[1] for k in po_keys_per_col.values() if k[1] is not None}
        if ds_ids and short_names:
            po_descriptions = {
                (po.dataset_id, po.short_name): po.description
                for po in ProcessingOption.objects.using(_DB).filter(
                    dataset_id__in=ds_ids,
                    short_name__in=short_names,
                )
                if po.description
            }
            for col, key in po_keys_per_col.items():
                desc = po_descriptions.get(key)
                if desc:
                    label, detail = split_measure(desc)
                    col_descriptions[col] = f"{label}: {detail}" if label and detail else (label or detail)
    return col_descriptions


def _feature_rows(**filter_kwargs) -> tuple[dict[str, dict], set[str]]:
    feat_rows = (
        FeatMap.objects.using(_DB)
        .filter(**filter_kwargs)
        .select_related("fc")
        .values("geom_id", "name", "attr", "fc__name")
        .distinct()
    )

    features: dict[str, dict] = {}
    fc_names_set: set[str] = set()
    for fr in feat_rows:
        fc_name = fr["fc__name"]
        fc_names_set.add(fc_name)
        record: dict = {
            "name": fr["name"] or f"Feature {fr['geom_id']}",
            "fc": fc_name,
        }
        if fr["attr"]:
            for k, v in fr["attr"].items():
                record[f"boundary.{k}"] = v
        features[str(fr["geom_id"])] = record
    return features, fc_names_set


def _feature_fcs(fc_ids: list[int], feature_ids: list[int]) -> dict[str, list[int]]:
    """Each boundary set's feature ids, by set name: what the visualize step
    needs to place features on the map, without their names or attributes."""
    rows = (
        FeatMap.objects.using(_DB)
        .filter(fc_id__in=fc_ids, geom_id__in=feature_ids)
        .order_by("fc__name", "geom_id")
        .values_list("fc__name", "geom_id")
        .distinct()
    )
    feature_fcs: dict[str, list[int]] = {}
    for fc_name, geom_id in rows:
        feature_fcs.setdefault(fc_name, []).append(geom_id)
    return feature_fcs


def _feature_names(fc_ids: list[int], feature_ids: list[int]) -> dict[str, str]:
    """Each feature's name, by feature id, as _feature_rows names it."""
    rows = (
        FeatMap.objects.using(_DB)
        .filter(fc_id__in=fc_ids, geom_id__in=feature_ids)
        .values_list("geom_id", "name")
    )
    return {str(geom_id): name or f"Feature {geom_id}" for geom_id, name in rows}


def _bbox_for(features: dict[str, dict]):
    geom_ids = [int(k) for k in features.keys()]
    if not geom_ids:
        return None
    extent = Feature.objects.using(_DB).filter(id__in=geom_ids).aggregate(extent=Extent("shape"))["extent"]
    return list(extent) if extent else None


def _dataset_ids_for(po_ids: list[int]) -> list[int]:
    """The datasets these processing options belong to, for partition pruning."""
    return sorted(
        set(
            ProcessingOption.objects.using(_DB)
            .filter(id__in=po_ids)
            .values_list("dataset_id", flat=True)
        )
    )


def build_request_data(request) -> dict:
    """Build the visualization payload for a single Request.

    The returned dict matches the existing baked-HTML DATA shape so the
    renderer port is a straight 1:1 mapping. Tile base URL and Protomaps
    key are intentionally omitted — the frontend reads those from /api/config/.
    """
    with _one_snapshot():
        # ── 1. Features touched by the request (one row per FeatMap) ─────────
        # id__in=request.featmap_ids() rather than joining through
        # extracttask__requestmap__request: extract_tasks is LIST partitioned
        # on dataset_id, so that join scans every partition (see
        # Request.featmap_ids).
        features, fc_names_set = _feature_rows(id__in=request.featmap_ids(using=_DB))

        # ── 2. Extract data values + the metadata needed for column names ────
        # Results with a reset pending are not served (extract_valid_tasks):
        # they are about to be recomputed.
        with connections[_DB].cursor() as cursor:
            requested = requested_resource_ids(request)
            requested = sorted(requested) if requested is not None else None
            cursor.execute(_REQUEST_EXTRACT_DATA_SQL, [str(request.id), requested, requested])
            data_rows = _dictfetchall(cursor)
        bbox = _bbox_for(features)

    data_cols_set, po_keys_per_col, col_dataset_titles, col_temporal, col_kwargs = (
        _aggregate_data_rows(data_rows, features)
    )

    data_cols = sorted(data_cols_set)
    fc_names = sorted(fc_names_set)

    # ── 3. Column groups (resource name → list of columns) ───────────────────
    col_groups: dict[str, list[str]] = {}
    for col in data_cols:
        group = col.split(".", 1)[0]
        col_groups.setdefault(group, []).append(col)

    # ── 4. Column descriptions (ProcessingOption.description = units string) ─
    col_descriptions = _col_descriptions_for(po_keys_per_col)

    col_filter_desc: dict[str, str] = {
        col: _fmt_kwargs(kw) for col, kw in col_kwargs.items()
    }

    # ── 5. Bounding box from Feature geometries (read above, in the snapshot)
    req_data = request.data or {}
    return {
        "request_id": str(request.id),
        "request_name": request.custom_name or str(request.id)[:8],
        "selection_label": req_data.get("selection_label") or "",
        "request_status": request.status,
        "fc_names": fc_names,
        "columns": data_cols,
        "col_groups": col_groups,
        "col_descriptions": col_descriptions,
        "col_filter_desc": col_filter_desc,
        "col_dataset_titles": col_dataset_titles,
        "col_temporal": col_temporal,
        "features": features,
        "bbox": bbox,
    }


def _explore_filters(fc_ids, po_ids, resource_ids, geom_ids, default_kwargs_only) -> tuple[str, list]:
    """The WHERE narrowing build_explore_data's queries share, and its params."""
    dataset_ids = _dataset_ids_for(po_ids)
    filters = ""
    params = [fc_ids, po_ids, dataset_ids, dataset_ids]
    if resource_ids is not None:
        filters += _EXPLORE_RESOURCE_FILTER_SQL
        params.append(resource_ids)
    if geom_ids is not None:
        filters += _EXPLORE_FEATURE_FILTER_SQL
        params.append(geom_ids)
    if default_kwargs_only:
        filters += _EXPLORE_DEFAULT_KWARGS_SQL
    return filters, params


def _explore_values_query(filters: str, params: list, columns: list[str] | None) -> tuple[str, list]:
    sql = _EXPLORE_EXTRACT_DATA_SQL + filters
    params = list(params)
    if columns is not None:
        # Column names start with their resource's name, which is unique
        names = {col.partition(".")[0] for col in columns}
        resource_ids = list(
            DatasetResource.objects.using(_DB).filter(name__in=names).values_list("id", flat=True)
        )
        sql += _EXPLORE_TASK_RESOURCE_FILTER_SQL + _EXPLORE_COLUMN_FILTER_SQL
        params += [resource_ids, list(columns)]
    # Singleton rows first, so a current pair's grouped value for the same
    # cell is applied after them and kept.
    sql += "    ORDER BY preferred\n"
    return sql, params


def build_explore_values(
    fc_ids: list[int],
    po_ids: list[int],
    columns: list[str],
    resource_ids: list[int] | None = None,
    geom_ids: list[int] | None = None,
    default_kwargs_only: bool = False,
) -> dict[str, dict]:
    """Only the values of ``columns``, per feature id: what build_explore_data
    would put in its features for them, without listing the columns or
    describing the features again. For a caller that already has those and
    is filling in a column (the visualize step)."""
    if not columns:
        return {}
    filters, params = _explore_filters(fc_ids, po_ids, resource_ids, geom_ids, default_kwargs_only)
    sql, params = _explore_values_query(filters, params, columns)
    with connections[_DB].cursor() as cursor:
        cursor.execute(sql, params)
        rows = _dictfetchall(cursor)
    features: dict[str, dict] = {str(row["geom_id"]): {} for row in rows}
    _aggregate_data_rows(rows, features)
    return features


def build_explore_data(
    fc_ids: list[int],
    po_ids: list[int],
    resource_ids: list[int] | None = None,
    geom_ids: list[int] | None = None,
    default_kwargs_only: bool = False,
) -> dict:
    """Build the visualization payload for the explore page.

    Filters by FC and ProcessingOption IDs directly rather than through a
    request. Returns the same shape as build_request_data minus request-
    specific fields, so the frontend renderer works unchanged.

    ``resource_ids`` is an optional extra narrowing to particular
    DatasetResources (i.e. particular years). ``None`` means every resource,
    which is what the explore page passes -- its behaviour is unchanged.

    ``geom_ids`` narrows to particular features of those collections, and
    ``default_kwargs_only`` drops results computed with custom options.
    """
    filters, params = _explore_filters(fc_ids, po_ids, resource_ids, geom_ids, default_kwargs_only)
    sql, params = _explore_values_query(filters, params, None)

    with _one_snapshot():
        feature_filter = {"fc_id__in": fc_ids}
        if geom_ids is not None:
            feature_filter["geom_id__in"] = geom_ids
        features, fc_names_set = _feature_rows(**feature_filter)
        with connections[_DB].cursor() as cursor:
            cursor.execute(sql, params)
            data_rows = _dictfetchall(cursor)
        bbox = _bbox_for(features)

    data_cols_set, po_keys_per_col, col_dataset_titles, col_temporal, col_kwargs = (
        _aggregate_data_rows(data_rows, features)
    )

    data_cols = sorted(data_cols_set)
    fc_names = sorted(fc_names_set)

    col_groups: dict[str, list[str]] = {}
    for col in data_cols:
        group = col.split(".", 1)[0]
        col_groups.setdefault(group, []).append(col)

    col_descriptions = _col_descriptions_for(po_keys_per_col)

    col_filter_desc: dict[str, str] = {
        col: _fmt_kwargs(kw) for col, kw in col_kwargs.items()
    }

    return {
        "fc_names": fc_names,
        "columns": data_cols,
        "col_groups": col_groups,
        "col_descriptions": col_descriptions,
        "col_filter_desc": col_filter_desc,
        "col_dataset_titles": col_dataset_titles,
        "col_temporal": col_temporal,
        "features": features,
        "bbox": bbox,
    }


def _result_names(po: ProcessingOption, class_names: list[str]) -> list[str]:
    """The names a processing option's results are stored under, as the
    worker writes them: the option's short name, or for a categorical
    function one per class of the dataset's mappings (``_categorical_output``).

    A raster value missing from the mappings is stored too, under its raw
    value; those aren't listed (GEO-220).
    """
    if "categorical" in po.function:
        return [f"{po.short_name}_{name}" for name in class_names]
    return [po.short_name]


def results_per_task(po_ids) -> dict[int, int]:
    """How many values one task of each processing option stores."""
    options = list(ProcessingOption.objects.using(_DB).filter(id__in=po_ids))
    class_names: dict[int, list[str]] = {}
    for dataset_id, name in (
        Mapping.objects.using(_DB)
        .filter(dataset_id__in={po.dataset_id for po in options})
        .values_list("dataset_id", "map_name")
    ):
        class_names.setdefault(dataset_id, []).append(name)
    # A categorical dataset with no mappings still stores something.
    return {po.id: len(_result_names(po, class_names.get(po.dataset_id, []))) or 1 for po in options}


@dataclass(frozen=True)
class _PlannedColumn:
    resolved: ResolvedDataset
    po: ProcessingOption
    resource: DatasetResource
    task_set: tuple[int, int, tuple[int, ...]]  # (dataset_id, po_id, resource_ids)


def _planned_columns(resolved_list: list) -> dict[str, _PlannedColumn]:
    """Every column a plan's tasks produce, computed or not:
    ``<resource name>.<result name>`` for each task set's resources. Result
    names are fixed by the processing option (and a categorical dataset's
    mappings), so no results need reading to list them."""
    class_names: dict[int, list[str]] = {}
    for dataset_id, name in (
        Mapping.objects.using(_DB)
        .filter(dataset_id__in={r.dataset.id for r in resolved_list})
        .order_by("dataset_id", "map_val")
        .values_list("dataset_id", "map_name")
    ):
        class_names.setdefault(dataset_id, []).append(name)

    planned: dict[str, _PlannedColumn] = {}
    for resolved in resolved_list:
        resources = {r.id: r for r in resolved.resources}
        names = class_names.get(resolved.dataset.id, [])
        for task_set in resolved.task_sets:
            key = (resolved.dataset.id, task_set.po.id, tuple(task_set.resource_ids))
            for resource_id in task_set.resource_ids:
                resource = resources.get(resource_id)
                if resource is None:
                    continue
                for name in _result_names(task_set.po, names):
                    planned.setdefault(
                        f"{resource.name}.{name}", _PlannedColumn(resolved, task_set.po, resource, key)
                    )
    return planned


def build_selection_data(
    user,
    fc_ids: list[int],
    feature_ids: list[int],
    datasets: list[dict],
    columns: list[str] | None = None,
    values_only: bool = False,
    progress_only: bool = False,
    names_only: bool = False,
) -> dict:
    """The visualize step's payload: the values already computed for a
    selection and cart that haven't been submitted as a request.

    ``datasets`` is the cart in the shape ``POST /api/analytics/requests/``
    takes, resolved by the same ``resolve_request_plan`` a submission uses, so
    the map shows the same processing options and resources (years) the
    request would. Nothing is created here: ``progress`` counts what isn't
    computed yet, and the view queues it (``visualize.tasks.compute_selection``)
    so the map fills in as it lands.

    ``columns`` lists every column the plan produces, computed or not, from
    the plan alone (_planned_columns); ``col_progress`` says how far each has
    got. Features carry values for the ``columns`` argument only (every column
    when it's None). With ``values_only``, the payload is just those values,
    per feature (build_explore_values): the page filling in a column it lists.
    With ``progress_only``, it is just ``progress`` and ``unavailable``, with
    no features or columns: Explore saying how much can be mapped right away
    (GEO-216). With ``names_only``, it is just ``{"names": {id: name}}``,
    for the charts, which label features by name.

    Features aren't described one by one (GEO-225): ``feature_fcs`` lists
    each boundary set's feature ids, and ``values`` holds the values asked
    for, per feature id. The map takes names from its tiles; the charts ask
    for them (``names_only``) when they are opened.

    A dataset with custom options (a feature dataset's filters) is listed in
    ``unavailable`` instead: its values are computed for the request that asks
    for them, so there is nothing to show before submitting.

    The caller narrows ``fc_ids`` to collections the user may see;
    ``resolve_request_plan`` applies the same rule to datasets and features.
    """
    if names_only:
        return {"names": _feature_names(fc_ids, feature_ids)}

    plan = resolve_request_plan(user, feature_ids, datasets)
    computable = [r for r in plan.resolved if r.task_kwargs is None]
    unavailable = [
        r.spec.get("name") or r.dataset.title or r.dataset.name
        for r in plan.resolved
        if r.task_kwargs is not None
    ]
    po_ids = sorted({po.id for r in computable for po in r.pos})
    resource_ids = sorted({res.id for r in computable for res in r.resources})
    planned = _planned_columns(computable)
    wanted = sorted(planned) if columns is None else [c for c in columns if c in planned]

    def values():
        return build_explore_values(
            fc_ids, po_ids, wanted, resource_ids, geom_ids=feature_ids, default_kwargs_only=True,
        )

    if values_only:
        return {"features": values()}

    progress = plan_progress(RequestPlan(resolved=computable))
    progress_counts = {
        "total": progress.total,
        "done": progress.done,
        "failed": progress.failed,
        "pending": progress.pending,
    }
    if progress_only:
        return {"progress": progress_counts, "unavailable": unavailable}
    with _one_snapshot():
        feature_fcs = _feature_fcs(fc_ids, feature_ids)
        selected = {str(geom_id) for ids in feature_fcs.values() for geom_id in ids}
        feature_values = {geom_id: record for geom_id, record in values().items() if geom_id in selected}
        bbox = _bbox_for(dict.fromkeys(selected))

    data_cols = sorted(planned)
    col_groups: dict[str, list[str]] = {}
    for col in data_cols:
        col_groups.setdefault(planned[col].resource.name, []).append(col)
    col_progress = {}
    for col in data_cols:
        done, failed = progress.by_task_set.get(planned[col].task_set, (0, 0))
        col_progress[col] = {"total": len(planned[col].resolved.fms), "done": done, "failed": failed}

    return {
        "fc_names": sorted(feature_fcs),
        "columns": data_cols,
        "col_groups": col_groups,
        "col_descriptions": _col_descriptions_for(
            {col: (p.po.dataset_id, p.po.short_name) for col, p in planned.items()}
        ),
        "col_filter_desc": {},
        "col_dataset_titles": {
            col: p.resolved.dataset.short_name or p.resolved.dataset.title or p.resolved.dataset.name or ""
            for col, p in planned.items()
        },
        "col_temporal": {col: p.resource.label for col, p in planned.items() if p.resource.label},
        "col_progress": col_progress,
        "feature_fcs": feature_fcs,
        "values": feature_values,
        "bbox": bbox,
        "progress": progress_counts,
        "unavailable": unavailable,
        "warnings": plan.warnings,
        "layers": _selection_layers(computable, data_cols),
    }


def _selection_layers(resolved: list, columns: list[str]) -> list[dict]:
    """The cart's datasets as the visualize panel shows them: per dataset, its
    measures (processing options), its periods (resources) in time order, and
    the column holding each measure for each period.

    Columns are ``<resource name>.<result name>`` and resource names are
    unique, so the resource half finds the dataset and period. Every planned
    column is listed, computed or not; ``col_progress`` in the payload says
    which have results.
    """
    layers: list[dict] = []
    owner: dict[str, tuple[dict, str]] = {}
    for index, r in enumerate(resolved):
        periods = sorted(
            r.resources,
            key=lambda res: (res.temporal is None, res.temporal.timestamp() if res.temporal else 0, res.name),
        )
        # The order the cart lists them in, as the dataset's options show them
        wanted = r.spec.get("extractTypes") or []
        pos = sorted(
            r.pos,
            key=lambda po: (wanted.index(po.short_name) if po.short_name in wanted else len(wanted), po.id),
        )
        layer = {
            "key": f"{index}:{r.dataset.name}",
            # What the layer is, apart from where it sits: a saved view
            # (a share link's, GEO-215) names layers by these
            "dataset": r.dataset.name,
            "version": (r.spec.get("name") or "").strip() or None,
            "title": (r.spec.get("name") or "").strip() or r.dataset.short_name or r.dataset.title or r.dataset.name,
            "measures": [{"key": po.short_name, "description": po.description or ""} for po in pos],
            "periods": [{"key": res.name, "label": res.label or res.name} for res in periods],
            "cells": {},
        }
        layers.append(layer)
        for res in r.resources:
            owner.setdefault(res.name, (layer, res.name))

    for col in columns:
        resource_name, _, measure = col.partition(".")
        hit = owner.get(resource_name)
        if hit is None or not measure:
            continue
        layer, _ = hit
        if not any(m["key"] == measure for m in layer["measures"]):
            # A result named differently from its processing option
            layer["measures"].append({"key": measure, "description": ""})
        layer["cells"].setdefault(measure, {})[resource_name] = col
    return layers


def build_explore_available(
    fc_ids: list[int], po_ids: list[int], availability: Availability | None = None
) -> list[dict]:
    """Return datasets + processing options that have completed extracts for
    the given FC IDs. Used by the explore page to populate the option picker.

    The caller is responsible for having narrowed both id lists to what the
    requesting user may see -- see catalog.access and ExploreAvailableView.

    Which (dataset, po) pairs qualify comes from
    analytics.availability.selection_availability, which answers from pair
    cursors where it can rather than reading every task of the selection.
    A caller that also needs the per-feature counts (list_available_data)
    computes it once and passes it in. Dataset name/title and option
    labels come from separate lookups.
    """
    if availability is None:
        availability = selection_availability(fc_ids, po_ids, using=_DB)
    option_ids = {po_id for _, po_id in availability.options}
    rows = [
        {
            "dataset_id": po["dataset_id"],
            "po_id": po["id"],
            "po__short_name": po["short_name"],
            "po__description": po["description"],
        }
        for po in ProcessingOption.objects.using(_DB)
        .filter(id__in=option_ids)
        .values("id", "dataset_id", "short_name", "description")
    ]
    dataset_ids = {row["dataset_id"] for row in rows}
    dataset_lookup = {
        d["id"]: d
        for d in Dataset.objects.using(_DB).filter(id__in=dataset_ids).values("id", "name", "title")
    }

    def _sort_key(row):
        ds = dataset_lookup.get(row["dataset_id"], {})
        title = ds.get("title") or ds.get("name") or ""
        return (title, row["po__short_name"] or "")

    rows.sort(key=_sort_key)

    datasets: dict[int, dict] = {}
    for row in rows:
        ds_id = row["dataset_id"]
        if ds_id not in datasets:
            ds = dataset_lookup.get(ds_id, {})
            datasets[ds_id] = {
                "dataset_id": ds_id,
                "dataset_name": ds.get("name"),
                "dataset_title": ds.get("title") or ds.get("name"),
                "options": [],
            }
        datasets[ds_id]["options"].append({
            "po_id": row["po_id"],
            "short_name": row["po__short_name"],
            "description": row["po__description"] or "",
        })

    return list(datasets.values())
