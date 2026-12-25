"""Checking a submitted dataset's options (its task ``kwargs``) before they
become tasks.

A task's kwargs are passed to its processing function as keyword arguments,
and the filter-and-aggregate processors write them into SQL, so a submission
may only set what the dataset declares in ``other``: its ``filters`` (each a
range or a set of categories) and which of its ``outcomes`` to add up. A
dataset that declares neither takes no options. Values are normalized to
the declared ones where that's unambiguous (a category sent as "2020" for a
declared 2020, a bound sent as "10"), so a request is matched to existing
tasks the same however it was written.
"""

from __future__ import annotations

import math

_FIELDS = {
    "range": {"type", "start", "end", "aggregate"},
    "categorical": {"type", "selected", "aggregate"},
}


class InvalidOptions(ValueError):
    """A submitted option the dataset doesn't offer, or a value it can't take."""


def _number(key: str, which: str, value):
    if isinstance(value, str):
        try:
            parsed = float(value)
        except ValueError:
            parsed = None
        if parsed is not None and math.isfinite(parsed):
            return int(parsed) if parsed.is_integer() else parsed
    elif not isinstance(value, bool) and isinstance(value, (int, float)):
        if not isinstance(value, float) or math.isfinite(value):
            return value
    raise InvalidOptions(f"the {which} of '{key}' must be a number")


def _categories(key: str, declared: list, selected) -> list:
    if not isinstance(selected, list):
        raise InvalidOptions(f"'{key}' needs a list of selected values")
    # Exact matches by type as well as value (True is not 1), then by text
    exact = {(type(c), c) for c in declared}
    by_text = {str(c): c for c in declared}
    cleaned = []
    for value in selected:
        if isinstance(value, (str, int, float, bool)) and (type(value), value) in exact:
            cleaned.append(value)
        elif isinstance(value, (str, int, float, bool)) and str(value) in by_text:
            cleaned.append(by_text[str(value)])
        else:
            raise InvalidOptions(f"{value!r} isn't one of the values of '{key}'")
    return cleaned


def clean_task_kwargs(dataset, kwargs) -> dict:
    """The submitted kwargs, checked against what ``dataset`` declares and
    normalized; raises InvalidOptions naming the first problem."""
    if not isinstance(kwargs, dict):
        raise InvalidOptions("options must be an object")
    other = dataset.other if isinstance(dataset.other, dict) else {}
    filters = other.get("filters") if isinstance(other.get("filters"), dict) else {}
    outcomes = other.get("outcomes") or {}
    if not filters and not outcomes:
        raise InvalidOptions("this dataset has no options to set")

    cleaned = {}
    for key, value in kwargs.items():
        if key == "outcome":
            if not isinstance(value, str) or value not in outcomes:
                raise InvalidOptions(f"{value!r} isn't one of this dataset's outcomes")
            cleaned[key] = value
            continue

        declared = filters.get(key)
        if not isinstance(declared, dict) or declared.get("type") not in _FIELDS:
            raise InvalidOptions(f"'{key}' isn't one of this dataset's filters")
        if not isinstance(value, dict):
            raise InvalidOptions(f"'{key}' must be an object")
        kind = declared["type"]
        if value.get("type") != kind:
            raise InvalidOptions(f"'{key}' is a {kind} filter")
        extra = set(value) - _FIELDS[kind]
        if extra:
            raise InvalidOptions(f"'{key}' doesn't take {', '.join(sorted(map(repr, extra)))}")
        if "aggregate" in value and not isinstance(value["aggregate"], bool):
            raise InvalidOptions(f"'aggregate' of '{key}' must be true or false")

        if kind == "range":
            cleaned[key] = {
                **value,
                "start": _number(key, "start", value.get("start")),
                "end": _number(key, "end", value.get("end")),
            }
        else:
            cleaned[key] = {
                **value,
                "selected": _categories(key, declared.get("categories") or [], value.get("selected")),
            }
    return cleaned
