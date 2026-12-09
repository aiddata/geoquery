"""Which collections a pair's first pass covers (GEO-199).

Background work walks the boundaries most selections use first: those with
no ADM level (non-geoBoundaries collections), or one at or below
EXTRACT_FIRST_PASS_MAX_LEVEL. Everything else waits for the pair's second,
full pass. The lease claim and availability must agree on this, so both
take it from here. See ExtractTaskBuildProgress.first_pass_cursor_fm_id.

Narrowing the first pass (a lower EXTRACT_FIRST_PASS_MAX_LEVEL, or a
collection's group_level raised above it) is safe: the first-pass cursor then
vouches for fewer collections than it walked. Widening it is not: a
first-pass cursor may already be past features of a newly first-pass
collection that it skipped. After widening, record a rewind
(``manage.py rewind_pair_cursors --all``), which restarts both cursors and
re-scans without recomputing anything already done.
"""

from django.conf import settings


def first_pass_sql(alias: str = "fc") -> str:
    """A boolean SQL expression over feature_collections ``alias``."""
    level = int(settings.EXTRACT_FIRST_PASS_MAX_LEVEL)
    return f"({alias}.group_level IS NULL OR {alias}.group_level <= {level})"
