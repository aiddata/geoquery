"""What each payload column is: its dataset, period, measure and unit.

Payload columns are named ``<resource name>.<result name>`` (see
``visualize.data``), and resource names are unique, so a column name is enough
to find its dataset. The result name is the processing option's short name,
or ``<short name>_<class>`` for a categorical raster's per-class counts.

A ``<short name>_<suffix>`` result is a class only when the option is
categorical (as ``visualize.data._result_names`` writes them); otherwise the
suffix is a variant of the option -- a task with its own settings is stored
under ``<short name>_<settings hash>``, a split filter under its value.

Units are not a structured field anywhere in GeoQuery. The nearest thing is
``Dataset.variable_description`` ("Radiance (nW cm^-2 sr^-1)", "temperature in
Kelvins"), which describes the raster's value, and is therefore the unit of
its mean, min, max and sum alike -- the processing option descriptions say
so too ("added up over the whole feature, in nanowatts..."). A count, or a
categorical class, counts grid cells instead.
"""

from __future__ import annotations

from dataclasses import dataclass

from analytics.models import ProcessingOption
from datasets.measures import measure_label
from datasets.models import DatasetResource

CELL_UNIT = "grid cells"


@dataclass(frozen=True)
class ColumnInfo:
    name: str
    # None for a formula column, or a column whose resource has gone.
    dataset_name: str | None
    period: str | None
    # The processing option's short name (a view's "measure").
    measure: str | None
    measure_label: str
    unit: str | None
    # Columns sharing a track are one measure over time: the year slider
    # moves along a track.
    track: str


def describe_columns(columns: list[str]) -> dict[str, ColumnInfo]:
    periods = {c.partition(".")[0] for c in columns if not c.startswith("~") and "." in c}
    resources = {
        r.name: r
        for r in DatasetResource.objects.filter(name__in=periods).select_related("dataset")
    }
    dataset_ids = {r.dataset_id for r in resources.values()}
    options: dict[int, list[ProcessingOption]] = {}
    for po in ProcessingOption.objects.filter(dataset_id__in=dataset_ids).order_by("id"):
        options.setdefault(po.dataset_id, []).append(po)

    described = {}
    for col in columns:
        period, _, result = col.partition(".")
        resource = resources.get(period) if not col.startswith("~") else None
        if resource is None:
            # A formula, or something this module can't place: its own track,
            # labelled by what it is.
            label = col[1:] if col.startswith("~") else (result or col).replace("_", " ")
            described[col] = ColumnInfo(col, None, None, None, label, None, col)
            continue

        dataset = resource.dataset
        option, category = _option_for(options.get(dataset.id, []), result)
        if option is None:
            label, unit, measure = result.replace("_", " "), dataset.variable_description, None
        elif category and "categorical" in option.function:
            # A categorical raster's per-class pixel count.
            label, unit, measure = category.replace("_", " "), CELL_UNIT, option.short_name
        else:
            label = measure_label(option.short_name, option.description)
            if category:
                # Not a class: a variant of the option, such as a task run
                # with its own settings (``<short name>_<settings hash>``) or
                # a split filter's value. It keeps the option's unit.
                label = f"{label} ({category.replace('_', ' ')})"
            unit = CELL_UNIT if option.short_name == "count" else dataset.variable_description
            measure = option.short_name
        described[col] = ColumnInfo(
            name=col,
            dataset_name=dataset.name,
            period=period,
            measure=measure,
            measure_label=label,
            unit=unit or None,
            track=f"{dataset.name}.{result}",
        )
    return described


def _option_for(options: list[ProcessingOption], result: str):
    """(option, class name or None) for a result name.

    An exact short name first; otherwise the longest short name the result
    starts with, which is a categorical raster's ``<short name>_<class>``.
    """
    for po in options:
        if po.short_name == result:
            return po, None
    prefixed = [po for po in options if result.startswith(f"{po.short_name}_")]
    if not prefixed:
        return None, None
    po = max(prefixed, key=lambda p: len(p.short_name))
    return po, result[len(po.short_name) + 1 :]
