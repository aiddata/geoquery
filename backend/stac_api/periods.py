"""The time an item covers.

A resource's `temporal` is the first moment of its period: the 2015 file of a
yearly dataset is dated 2015-01-01. Published as a bare instant, it can't be
found by a search for June 2015, so items carry the whole period.
"""

import datetime

from dateutil.relativedelta import relativedelta

_ONE_SECOND = datetime.timedelta(seconds=1)


def _step(temporal_type):
    """The length of one resource's period, from the dataset's date mask."""
    parts = (temporal_type or "").lower()
    if "day" in parts:
        return relativedelta(days=1)
    if "month" in parts:
        return relativedelta(months=1)
    if "year" in parts:
        return relativedelta(years=1)
    return None


def period_of(start, temporal_type):
    """(start, last second) of the period beginning at ``start``, or None."""
    step = _step(temporal_type)
    if start is None or step is None:
        return None
    return start, start + step - _ONE_SECOND
