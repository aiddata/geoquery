import csv
import json
import math
from collections import defaultdict
from pathlib import Path

import numpy as np
import shapely
import pandas as pd
import geopandas as gpd
import pyogrio
from django.contrib.gis.db.models.functions import AsWKB
from django.db.models import CharField, F, Func, IntegerField

from datasets.models import Dataset, DatasetResource
from features.models import FeatMap, FeatureCollection
from analytics.models import ExtractTask, ExtractData, ProcessingOption


def _group_by_dataset(task_map):
    """Invert a {task_id: dataset_id} map into {dataset_id: [task_id, ...]}.

    extract_tasks and extract_data are both LIST partitioned on dataset_id
    with PRIMARY KEY (dataset_id, id). id is the second PK column, so a
    filter on id alone can't seek the index and scans every partition --
    every query in this module goes one dataset at a time to stay pruned.
    """
    grouped = defaultdict(list)
    for task_id, dataset_id in task_map.items():
        grouped[dataset_id].append(task_id)
    return grouped


# How many tasks' rows are prefetched at once. Bounds peak memory for the
# large requests that exist in production (61k tasks) while still cutting the
# round trips by three orders of magnitude -- the whole point of batching
# here is round trips, not query time.
MERGE_CHUNK_SIZE = 1000


class _MergeLookups:
    """Batched stand-ins for the per-task queries this module used to run.

    The merge issued five queries per task (ExtractTask, ExtractData, FeatMap,
    FeatureCollection, DatasetResource). Each is ~0.1ms against its index, so
    the queries were never the cost -- the round trips were. A 1040-task
    request measured 3h38m here, ~2.5s per round trip, because every one of
    them queued for a pooler server slot.

    Feature collections and dataset resources are cached for the whole merge
    rather than per chunk: there are a handful of each no matter how many
    tasks reference them.
    """

    def __init__(self):
        self.fc_names = {}
        self.resources = {}

    def load(self, chunk):
        """Fetch what one chunk of ``(task_id, dataset_id)`` pairs needs.

        Returns ``(tasks, data_by_task, featmaps)``.
        """
        by_dataset = defaultdict(list)
        for task_id, dataset_id in chunk:
            by_dataset[dataset_id].append(task_id)

        tasks = {}
        data_by_task = defaultdict(list)
        for dataset_id, ds_task_ids in by_dataset.items():
            # dataset_id is required on both lookups, not just nice to have:
            # extract_tasks/extract_data are LIST partitioned on dataset_id
            # with PRIMARY KEY (dataset_id, id), so filtering on id alone
            # can't seek the PK index (id is its second column) and scans
            # every partition.
            for task in ExtractTask.objects.filter(
                dataset_id=dataset_id, id__in=ds_task_ids
            ):
                tasks[task.id] = task
            for row in ExtractData.objects.filter(
                dataset_id=dataset_id, extract_task_id__in=ds_task_ids
            ):
                data_by_task[row.extract_task_id].append(row)

        featmaps = {
            fm.id: fm
            for fm in FeatMap.objects.filter(
                id__in={task.fm_id for task in tasks.values()}
            )
        }

        missing_fcs = {fm.fc_id for fm in featmaps.values()} - self.fc_names.keys()
        if missing_fcs:
            self.fc_names.update(
                FeatureCollection.objects.filter(id__in=missing_fcs).values_list(
                    "id", "name"
                )
            )

        missing_resources = {
            resource_id
            for task in tasks.values()
            for resource_id in task.resource_ids
        } - self.resources.keys()
        if missing_resources:
            self.resources.update(
                {
                    resource.id: resource
                    for resource in DatasetResource.objects.filter(
                        id__in=missing_resources
                    )
                }
            )

        return tasks, data_by_task, featmaps


def _chunked(items, size):
    for start in range(0, len(items), size):
        yield items[start : start + size]


# Geometry written to request_features.gpkg per batch, by stored size. The
# whole file used to be built in memory first: one request's 4.5 GB of
# geometry needed several times that and could never finish (2026-12-04).
FEATURE_BATCH_BYTES = 50 * 2**20
# Feature ids per query when sizing and typing the features up front.
FEATURE_SCAN_CHUNK = 10_000

# The multi type each geometry type is written as. A layer whose features all
# fall in one family is that type; any other mix, or a geometry collection,
# makes a generic layer, where each feature keeps its own (multi) type.
_MULTI_TYPE = {
    "POINT": "MultiPoint",
    "MULTIPOINT": "MultiPoint",
    "LINESTRING": "MultiLineString",
    "MULTILINESTRING": "MultiLineString",
    "POLYGON": "MultiPolygon",
    "MULTIPOLYGON": "MultiPolygon",
}


def _task_fm_ids(task_map):
    """The FeatMap ids of the given {task_id: dataset_id} mapping's tasks, sorted."""
    fm_ids = set()
    for dataset_id, ds_task_ids in _group_by_dataset(task_map).items():
        fm_ids.update(
            ExtractTask.objects.filter(dataset_id=dataset_id, id__in=ds_task_ids)
            .values_list("fm_id", flat=True)
            .distinct()
        )
    return sorted(fm_ids)


def _feature_batches(fm_ids):
    """fm_ids in batches of about FEATURE_BATCH_BYTES of geometry, and the
    layer's geometry type.

    Sized by pg_column_size and typed by GeometryType, which both read only
    the start of each stored geometry, so nothing is loaded whole here.
    """
    batches, batch, batch_bytes, types = [], [], 0, set()
    for chunk in _chunked(fm_ids, FEATURE_SCAN_CHUNK):
        rows = (
            FeatMap.objects.filter(id__in=chunk)
            .order_by("id")
            .annotate(
                size=Func(F("geom__shape"), function="pg_column_size", output_field=IntegerField()),
                kind=Func(F("geom__shape"), function="GeometryType", output_field=CharField()),
            )
            .values_list("id", "size", "kind")
        )
        for fm_id, size, kind in rows:
            types.add(_MULTI_TYPE.get(kind))
            if batch and batch_bytes + size > FEATURE_BATCH_BYTES:
                batches.append(batch)
                batch, batch_bytes = [], 0
            batch.append(fm_id)
            batch_bytes += size
    if batch:
        batches.append(batch)
    geometry_type = types.pop() if len(types) == 1 and None not in types else "Unknown"
    return batches, geometry_type


def write_task_features(task_map, path):
    """Write the unique features covered by the given {task_id: dataset_id}
    mapping to a GeoPackage at path, about FEATURE_BATCH_BYTES of geometry at
    a time, appending each batch.

    One layer, named after the file, with feature_collection and geom_id. Every
    geometry is written as its multi type (see _MULTI_TYPE). Returns "Empty",
    writing nothing, when no task has a feature left; otherwise "Success".
    """
    fm_ids = _task_fm_ids(task_map)
    if not fm_ids:
        return "Empty"

    batches, geometry_type = _feature_batches(fm_ids)
    layer = Path(path).stem
    written = False
    for batch in batches:
        rows = list(
            FeatMap.objects.filter(id__in=batch)
            .order_by("id")
            .annotate(wkb=AsWKB("geom__shape"))
            .values_list("fc__name", "geom_id", "wkb")
        )
        if not rows:
            # Every feature of the batch was deleted since it was sized
            continue
        names, geom_ids, wkbs = zip(*rows)
        gdf = gpd.GeoDataFrame(
            {"feature_collection": list(names), "geom_id": list(geom_ids)},
            geometry=shapely.from_wkb(list(wkbs)),
            crs="EPSG:4326",
        )
        del rows, wkbs
        pyogrio.write_dataframe(
            gdf, path, layer=layer, driver="GPKG", append=written,
            geometry_type=geometry_type, promote_to_multi=True,
        )
        written = True
    return "Success" if written else "Empty"


def merge_task_results(task_map, resource_ids=None, column_names=None):
    """merge processing task results for the given {task_id: dataset_id} mapping

    ``resource_ids`` keeps only those resources' positions: a request for some
    months of a grouped dataset links tasks that cover the whole bucket (see
    analytics.services.requested_resource_ids). None keeps every position.

    ``column_names`` maps (dataset id, canonical kwargs) to a feature-dataset
    version's column prefix (analytics.services.feature_column_names), so two
    versions of one dataset get separate columns.

    Holds every row at once; the output build writes the same rows straight to
    a file with write_task_results instead.
    """
    rows = list(_result_rows(task_map, resource_ids, column_names))
    if not rows:
        return "Empty", None
    return "Success", pd.DataFrame(rows)


def write_task_results(task_map, path, resource_ids=None, column_names=None):
    """Write merge_task_results' table to a CSV at path without holding it in
    memory: "Success", or "Empty" with nothing written.

    The header has to list every column that any row has a value for, so rows
    are written first to a scratch file of JSON lines, a batch of features at
    a time, while the columns are collected in the order they first appear.
    The CSV is then written from the scratch file. Building the table in
    memory first needed about 1.3 GB for 255k features with four option sets,
    most of a worker's 2 GiB (2026-12-04).

    Rows, columns and values are merge_task_results', with one difference in
    how they read: pandas wrote an integer column with any gaps as floats
    ("12.0"); here it stays "12".
    """
    path = Path(path)
    scratch = path.with_name(path.name + ".rows")
    columns = {}
    try:
        written = 0
        with scratch.open("w", encoding="utf-8") as rows_out:
            for row in _result_rows(task_map, resource_ids, column_names):
                columns.update(dict.fromkeys(row))
                rows_out.write(json.dumps(row) + "\n")
                written += 1
        if not written:
            return "Empty"
        with (
            scratch.open(encoding="utf-8") as rows_in,
            path.open("w", newline="", encoding="utf-8") as csv_out,
        ):
            writer = csv.DictWriter(csv_out, fieldnames=list(columns), restval="", lineterminator="\n")
            writer.writeheader()
            for line in rows_in:
                writer.writerow(
                    # NaN, which a float result can be, is an empty cell, as
                    # pandas wrote it; csv would write "nan"
                    {k: "" if isinstance(v, float) and math.isnan(v) else v
                     for k, v in json.loads(line).items()}
                )
    finally:
        scratch.unlink(missing_ok=True)
    return "Success"


def _features_in_order(task_map):
    """task_map's tasks, each feature's together, as (task_ids, dataset_ids,
    fm_ids) arrays.

    Features come in the order of their first task in task_map, and each
    feature's tasks in task_map order, so the rows built from them come out as
    they would one task at a time. Only each task's feature is read, a chunk
    at a time, into arrays of about 24 bytes a task.
    """
    n = len(task_map)
    task_ids = np.fromiter(task_map.keys(), dtype=np.int64, count=n)
    dataset_ids = np.fromiter(task_map.values(), dtype=np.int64, count=n)
    fm_ids = np.full(n, -1, dtype=np.int64)
    by_id = np.argsort(task_ids, kind="stable")
    sorted_ids = task_ids[by_id]
    for dataset_id in np.unique(dataset_ids).tolist():
        for chunk in _chunked(task_ids[dataset_ids == dataset_id].tolist(), FEATURE_SCAN_CHUNK):
            found = np.array(
                list(
                    ExtractTask.objects.filter(dataset_id=dataset_id, id__in=chunk)
                    .values_list("id", "fm_id")
                ),
                dtype=np.int64,
            ).reshape(-1, 2)
            fm_ids[by_id[np.searchsorted(sorted_ids, found[:, 0])]] = found[:, 1]
    missing = np.flatnonzero(fm_ids < 0)
    if missing.size:
        raise Exception(f"ExtractTask with id {task_ids[missing[0]]} not found.")
    _, first, inverse = np.unique(fm_ids, return_index=True, return_inverse=True)
    order = np.lexsort((np.arange(n), first[inverse]))
    return task_ids[order], dataset_ids[order], fm_ids[order]


def _feature_chunks(task_map):
    """task_map in chunks of about MERGE_CHUNK_SIZE (task_id, dataset_id)
    pairs, never splitting a feature's tasks between chunks."""
    task_ids, dataset_ids, fm_ids = _features_in_order(task_map)
    start, n = 0, len(task_ids)
    while start < n:
        end = min(start + MERGE_CHUNK_SIZE, n)
        while end < n and fm_ids[end] == fm_ids[end - 1]:
            end += 1
        yield list(zip(task_ids[start:end].tolist(), dataset_ids[start:end].tolist()))
        start = end


def _result_rows(task_map, resource_ids=None, column_names=None):
    """Yield one row per feature, a chunk of whole features at a time: its
    feature_collection, geom_id, boundary.* attributes, and a column per result
    that has a value. See merge_task_results for the arguments."""
    from analytics.services import canonical_kwargs
    from analytics.tasks.processing import kwargs_hash

    column_names = column_names or {}
    lookups = _MergeLookups()

    for chunk in _feature_chunks(task_map):
        tasks, data_by_task, featmaps = lookups.load(chunk)
        rows = {}

        for task_id, dataset_id in chunk:
            task_item = tasks.get(task_id)
            task_data = data_by_task.get(task_id, [])

            if task_item is None:
                raise Exception(f"ExtractTask with id {task_id} not found.")

            fm_item = featmaps.get(task_item.fm_id)
            fc_name = lookups.fc_names[fm_item.fc_id]
            geom_id = fm_item.geom_id

            # The prefetch returns resources in no particular order, so they
            # must be re-ordered against task_item.resource_ids by dict
            # lookup -- same reindex pattern _run_extract_task uses
            # (processing.py): position i here has to line up with position i
            # in every ExtractData row's value arrays for this task (see
            # ExtractTask/ExtractData docstrings).
            resources = [
                lookups.resources[rid] for rid in task_item.resource_ids
            ]

            # Feature datasets (single GPKG, no file mask) get resource name
            # "{dataset}_none". Substitute the outcome field from task kwargs so
            # the CSV column reads "acled_event_count.*" instead of "acled_none.*".
            # Computed independently per resource -- in a grouped task, each
            # position may or may not end in "_none" regardless of the others.
            version_name = (
                column_names.get((dataset_id, canonical_kwargs(task_item.kwargs)))
                if task_item.kwargs is not None
                else None
            )
            # A named version's columns read "<name>.<result>": the stored
            # result name keeps its kwargs hash (it keeps tasks' results
            # apart in the database), but the name already does that here.
            hash_suffix = f"_{kwargs_hash(task_item.kwargs)}" if version_name else None
            dr_names = []
            for resource in resources:
                if version_name:
                    dr_names.append(version_name)
                    continue
                dr_name = resource.name
                if (
                    dr_name.endswith("_none")
                    and task_item.kwargs
                    and "outcome" in task_item.kwargs
                ):
                    dr_name = f"{dr_name[:-5]}_{task_item.kwargs['outcome']}"
                dr_names.append(dr_name)

            key = (fc_name, geom_id)
            if key not in rows:
                row_base = {"feature_collection": fc_name, "geom_id": geom_id}
                if fm_item.attr:
                    for attr_key, attr_val in fm_item.attr.items():
                        row_base[f"boundary.{attr_key}"] = attr_val
                rows[key] = row_base

            for td in task_data:
                # Exactly one side of the row is populated: the array columns
                # when the task covers several resources, the scalar columns
                # when it covers one. A row with neither is a nodata result --
                # the record that the extraction ran and found nothing -- and
                # contributes no cells at all.
                #
                # Arrays are checked first because a grouped row is the case
                # where position matters; a scalar row is wrapped into a
                # 1-element list so the position loop below is identical for
                # both shapes.
                if td.int_values is not None:
                    values, coerce = td.int_values, int
                elif td.float_values is not None:
                    values, coerce = td.float_values, float
                elif td.str_values is not None:
                    values, coerce = td.str_values, str
                elif td.int_value is not None:
                    values, coerce = [td.int_value], int
                elif td.float_value is not None:
                    values, coerce = [td.float_value], float
                elif td.str_value is not None:
                    values, coerce = [td.str_value], str
                else:
                    continue

                for i, dr_name in enumerate(dr_names):
                    if resource_ids is not None and task_item.resource_ids[i] not in resource_ids:
                        continue
                    # A None at position i is a final answer, not a gap: either
                    # the extraction found nodata there, or that position failed
                    # this run (in which case the task is status=-1 and merge is
                    # never reached for it -- see ExtractData's docstring). It is
                    # expected, not an error: skip it entirely rather than
                    # writing a placeholder, so the resulting uneven row set
                    # leaves a genuinely empty cell (NaN in merge_task_results'
                    # DataFrame), not a fabricated value.
                    if i >= len(values) or values[i] is None:
                        continue
                    result = td.name.replace(hash_suffix, "", 1) if hash_suffix else td.name
                    rows[key][f"{dr_name}.{result}"] = coerce(values[i])

        yield from rows.values()
