"""Summaries of the time periods a request asks for, for its documentation.

Resource labels are years (``2010``) or year-months (``201003``). A long run of
them reads better as ranges: ``2000–2010, 2015 (12 years)`` or ``January 1998 –
December 2023 (312 months)``. Labels in any other form are left as they are.
"""

from __future__ import annotations

import calendar
import re

_YEAR = re.compile(r"^\d{4}$")
_YEAR_MONTH = re.compile(r"^(\d{4})(0[1-9]|1[0-2])$")

MONTHS = list(calendar.month_name)[1:]


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _runs(values: list[int]) -> list[tuple[int, int]]:
    """Consecutive runs in sorted, distinct integers, as (first, last)."""
    runs: list[tuple[int, int]] = []
    for v in values:
        if runs and v == runs[-1][1] + 1:
            runs[-1] = (runs[-1][0], v)
        else:
            runs.append((v, v))
    return runs


def _year_ranges(years: list[int]) -> str:
    return ", ".join(str(a) if a == b else f"{a}–{b}" for a, b in _runs(years))


def _month_name(index: int) -> str:
    """A month counted from year 0, e.g. 2010 * 12 + 2 -> "March 2010"."""
    year, month = divmod(index, 12)
    return f"{MONTHS[month]} {year}"


def _months_of_year(months: list[int]) -> str:
    """Months of the year (0-11) as names, with consecutive ones as a range."""
    parts = []
    for a, b in _runs(months):
        parts.append(MONTHS[a] if a == b else f"{MONTHS[a]}–{MONTHS[b]}")
    return ", ".join(parts)


def _summarize_months(indexes: list[int]) -> str:
    runs = _runs(indexes)
    count = _plural(len(indexes), "month")

    # The same months picked in every one of a run of years (a season, say)
    # read better as that pattern than as a range per year.
    if len(runs) > 2:
        by_year: dict[int, set[int]] = {}
        for i in indexes:
            by_year.setdefault(i // 12, set()).add(i % 12)
        patterns = {frozenset(m) for m in by_year.values()}
        years = sorted(by_year)
        if len(patterns) == 1 and len(_runs(years)) == 1 and len(years) > 1:
            months = sorted(next(iter(patterns)))
            return f"{_months_of_year(months)} of each year, {years[0]}–{years[-1]} ({count})"

    text = ", ".join(
        _month_name(a) if a == b else f"{_month_name(a)} – {_month_name(b)}" for a, b in runs
    )
    return f"{text} ({count})"


def summarize_periods(labels: list) -> str | None:
    """A short description of these period labels, or None to list them as is.

    Only labels that are all years, or all year-months, are summarized.
    """
    values = [str(label).strip() for label in labels if str(label).strip()]
    if not values:
        return None

    if all(_YEAR.match(v) for v in values):
        years = sorted({int(v) for v in values})
        if len(years) == 1:
            return None
        return f"{_year_ranges(years)} ({_plural(len(years), 'year')})"

    matches = [_YEAR_MONTH.match(v) for v in values]
    if all(matches):
        indexes = sorted({int(m.group(1)) * 12 + int(m.group(2)) - 1 for m in matches})
        if len(indexes) == 1:
            return _month_name(indexes[0])
        return _summarize_months(indexes)

    return None
