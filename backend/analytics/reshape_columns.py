"""What each value column of a request's results CSV holds: its dataset, date
and measure, for analytics.reshape.

A value column is ``<prefix>.<result>`` (analytics.tasks.merge):

- raster datasets: the prefix is a DatasetResource name (``esa_lc_2015``),
  dated by the resource's ``temporal`` at its dataset's precision;
- feature datasets: the prefix is the version's column name from the request
  (``request.data["datasets"][i]["name"]``), or ``<dataset>_<outcome>`` for
  requests made before versions were named. When the version splits by a
  non-aggregate ``year`` filter, the processor appends ``_<year>`` to the
  result name, and that suffix is the column's date.

A column that matches neither keeps its prefix as the dataset, no date, and
its result name as the measure, so an unexpected column is carried through
rather than failing the reshape.
"""

from __future__ import annotations

import re

from analytics.reshape import ValueColumn, year_from_text

# Dataset.temporal_type (datasets.ingest) -> date format of its resources
_DATE_FORMATS = {
    "year": "%Y",
    "year month": "%Y-%m",
}
_DEFAULT_DATE_FORMAT = "%Y-%m-%d"

_YEAR_SUFFIX = re.compile(r"^(?P<measure>.+)_(?P<year>\d{4})$")


def _non_aggregate_categoricals(kwargs: dict) -> list[str]:
    return [
        key
        for key, value in (kwargs or {}).items()
        if isinstance(value, dict)
        and value.get("type") == "categorical"
        and not value.get("aggregate", True)
    ]


def _feature_versions(request) -> dict[str, dict]:
    """``{column prefix: kwargs}`` for the request's feature-dataset versions."""
    versions = {}
    for d in (request.data or {}).get("datasets") or []:
        kwargs = d.get("kwargs")
        if kwargs is None:
            continue  # a raster dataset
        if d.get("name"):
            versions[d["name"]] = kwargs
        elif d.get("dataset_name") and kwargs.get("outcome"):
            versions[f"{d['dataset_name']}_{kwargs['outcome']}"] = kwargs
    return versions


def _feature_column(column: str, prefix: str, result: str, kwargs: dict) -> ValueColumn:
    if _non_aggregate_categoricals(kwargs) == ["year"]:
        m = _YEAR_SUFFIX.match(result)
        if m:
            return ValueColumn(column, prefix, m["year"], m["measure"])
    return ValueColumn(column, prefix, None, result)


def _raster_columns(request, prefixes: set[str]) -> dict[str, tuple[str, str | None]]:
    """``{resource name: (dataset name, date)}`` for the prefixes that are
    resources of the request's datasets."""
    from datasets.models import DatasetResource

    qs = DatasetResource.objects.filter(name__in=prefixes).select_related("dataset")
    dataset_ids = [
        d["dataset_id"]
        for d in (request.data or {}).get("datasets") or []
        if d.get("dataset_id") is not None
    ]
    if dataset_ids:
        # Two datasets sharing a resource name must not date each other's columns
        qs = qs.filter(dataset_id__in=dataset_ids)
    found = {}
    for resource in qs:
        dataset = resource.dataset
        if resource.temporal is not None:
            fmt = _DATE_FORMATS.get(dataset.temporal_type or "", _DEFAULT_DATE_FORMAT)
            date = resource.temporal.strftime(fmt)
        else:
            year = year_from_text(resource.name) if dataset.temporal_type else None
            date = str(year) if year else None
        found[resource.name] = (dataset.name, date)
    return found


def column_info(request, header: list[str]) -> dict[str, ValueColumn]:
    """``{column: ValueColumn}`` for every value column in ``header``.

    Feature columns (``feature_collection``, ``geom_id``, ``boundary.*``) are
    left out; analytics.reshape carries them through as they are.
    """
    split = {}
    for col in header:
        if col in ("feature_collection", "geom_id") or col.startswith("boundary."):
            continue
        prefix, dot, result = col.rpartition(".")
        if dot:
            split[col] = (prefix, result)

    versions = _feature_versions(request)
    rasters = _raster_columns(request, {p for p, _ in split.values() if p not in versions})

    info = {}
    for col, (prefix, result) in split.items():
        if prefix in versions:
            info[col] = _feature_column(col, prefix, result, versions[prefix])
        elif prefix in rasters:
            dataset, date = rasters[prefix]
            info[col] = ValueColumn(col, dataset, date, result)
        else:
            info[col] = ValueColumn(col, prefix, None, result)
    return info
