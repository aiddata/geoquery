"""SQL for the filter-and-aggregate processors' WHERE clauses.

The processors query a dataset's GeoPackage through GDAL
(``geopandas.read_file(sql=...)``), which takes one SQL string and no bound
parameters, so every value a filter puts into the query is written here as a
literal: column names quoted as SQLite identifiers, range bounds as numbers,
category values as quoted strings. Submissions are checked against the
dataset's declared filters before they become tasks (analytics.task_options);
this is the second line, for whatever reaches a processor regardless.
"""

from __future__ import annotations

import math


def identifier(name) -> str:
    """A column name as a quoted SQLite identifier ("a""b" for a"b)."""
    if not isinstance(name, str) or not name or "\x00" in name:
        raise ValueError(f"Invalid filter column name: {name!r}")
    return '"' + name.replace('"', '""') + '"'


def number(value) -> str:
    """A range bound as a numeric literal. Numbers only, and finite."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"Range filter bound must be a number, got {value!r}")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"Range filter bound must be finite, got {value!r}")
    return repr(value)


def literal(value) -> str:
    """A category value as a SQL literal: 0/1 for booleans, otherwise a
    quoted string, which SQLite compares by the column's own type."""
    if isinstance(value, bool):
        return str(int(value))
    text = str(value)
    if "\x00" in text:
        raise ValueError(f"Invalid filter value: {value!r}")
    return "'" + text.replace("'", "''") + "'"


def range_clauses(key, value: dict) -> list[str]:
    column = identifier(key)
    return [f"{column} >= {number(value['start'])}", f"{column} <= {number(value['end'])}"]


def in_clause(key, selected) -> str:
    return f"{identifier(key)} IN ({', '.join(literal(v) for v in selected)})"


def equals_clause(key, value) -> str:
    return f"{identifier(key)} = {literal(value)}"


def where_clauses(filters: dict) -> list[str]:
    """WHERE clauses for range and categorical filters applied as one pass;
    a categorical filter with nothing selected adds none."""
    clauses = []
    for key, value in filters.items():
        if value["type"] == "range":
            clauses.extend(range_clauses(key, value))
        elif value["type"] == "categorical":
            if value["selected"]:
                clauses.append(in_clause(key, value["selected"]))
    return clauses
