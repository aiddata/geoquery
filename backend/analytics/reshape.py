"""Reshape a request's wide results CSV into long or panel form, a row at a time.

The results CSV (analytics.tasks.merge) is wide: one row per feature, and one
column per dataset, period and measure, so the year of ``esa_lc_2015.mean``
lives only in its name. Two other shapes are more useful for analysis:

- long: one row per value -- the feature's columns, then dataset, date,
  measure and value;
- panel: one row per feature per date -- the feature's columns, the date, then
  one column per dataset measure. Undated values (a static dataset, an
  undivided filter-and-aggregate total) repeat on every row of their feature,
  like a time-invariant covariate.

The input has exactly one row per feature, so both shapes are produced from
one input row at a time and a file of any size streams in constant memory.
Nothing here reads the database or a file: the column meanings come in as a
``{column: ValueColumn}`` mapping (analytics.reshape_columns).
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

SHAPES = ("long", "panel")

_YEAR_RE = re.compile(r"(?<!\d)(1[89]\d{2}|2[01]\d{2})(?!\d)")


def year_from_text(*candidates: str | None) -> int | None:
    """Last four-digit year appearing in any of these strings.

    The fallback for a column whose resource has no ``temporal``. Last rather
    than first because a resource is named like ``esa_lc_2015`` far more often
    than ``2015_esa_lc``, and a dataset name can itself contain a year
    (``ghsl_2023_release``) ahead of the real one.
    """
    for text in candidates:
        if not text:
            continue
        found = _YEAR_RE.findall(text)
        if found:
            return int(found[-1])
    return None


@dataclass(frozen=True)
class ValueColumn:
    """What one value column of the wide CSV holds."""

    column: str
    dataset: str
    date: str | None
    measure: str


@dataclass(frozen=True)
class Layout:
    feature_columns: list[str]
    value_columns: list[ValueColumn]
    # Sorted union of the value columns' dates (strings sort correctly at one
    # precision; "2015" and "2015-03" are kept apart, as different dates).
    dates: list[str]
    # (dataset, measure) pairs in first-seen order: the panel's value columns
    series: list[tuple[str, str]]


def make_layout(header: list[str], info: dict[str, ValueColumn]) -> Layout:
    """Split the wide header into feature columns and value columns.

    A column is a value column if ``info`` describes it; everything else
    (``feature_collection``, ``geom_id``, ``boundary.*``) is carried along as a
    feature column. Raises ValueError if two columns claim the same
    (dataset, date, measure): the panel would have to drop one of them.
    """
    feature_columns, value_columns = [], []
    seen: dict[tuple, str] = {}
    series: dict[tuple[str, str], None] = {}
    dates: set[str] = set()
    for col in header:
        vc = info.get(col)
        if vc is None:
            feature_columns.append(col)
            continue
        key = (vc.dataset, vc.date, vc.measure)
        if key in seen:
            raise ValueError(
                f"Columns {seen[key]!r} and {col!r} both hold {vc.dataset} "
                f"{vc.measure} for {vc.date or 'no date'}"
            )
        seen[key] = col
        value_columns.append(vc)
        series[(vc.dataset, vc.measure)] = None
        if vc.date is not None:
            dates.add(vc.date)
    return Layout(feature_columns, value_columns, sorted(dates), list(series))


def long_header(layout: Layout) -> list[str]:
    return [*layout.feature_columns, "dataset", "date", "measure", "value"]


def long_rows(row: dict, layout: Layout) -> Iterator[list]:
    """One output row per non-empty value cell; an empty cell is nodata and
    contributes no row."""
    features = [row.get(c, "") for c in layout.feature_columns]
    for vc in layout.value_columns:
        value = row.get(vc.column)
        if value is None or value == "":
            continue
        yield [*features, vc.dataset, vc.date or "", vc.measure, value]


def panel_header(layout: Layout) -> list[str]:
    return [*layout.feature_columns, "date", *(f"{d}.{m}" for d, m in layout.series)]


def panel_rows(row: dict, layout: Layout) -> Iterator[list]:
    """One output row per date (or a single undated row when the request has
    no dated columns), with undated values repeated on every row."""
    features = [row.get(c, "") for c in layout.feature_columns]
    dated: dict[tuple[str, str, str], str] = {}
    undated: dict[tuple[str, str], str] = {}
    for vc in layout.value_columns:
        value = row.get(vc.column) or ""
        if vc.date is None:
            undated[(vc.dataset, vc.measure)] = value
        else:
            dated[(vc.dataset, vc.measure, vc.date)] = value
    for date in layout.dates or [""]:
        yield [
            *features,
            date,
            *(
                undated[s] if s in undated else dated.get((*s, date), "")
                for s in layout.series
            ),
        ]
