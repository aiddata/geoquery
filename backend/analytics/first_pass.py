"""Which collections a pair's first lap covers (GEO-199).

Background work walks the boundaries most selections use first: those with
no ADM level (non-geoBoundaries collections), or one at or below
EXTRACT_FIRST_PASS_MAX_LEVEL. Everything else waits for the pair's second
lap. The lease claim and availability must agree on this, so both take it
from here. See ExtractTaskBuildProgress.lap.

Narrowing the first lap (a lower EXTRACT_FIRST_PASS_MAX_LEVEL, or a
collection's group_level raised above it) is safe: a pair's promise then
covers fewer collections than it walked. Widening it is not: a lap-1 cursor
may already be past features of a newly first-pass collection, and a lap-2
pair would claim them all. After widening, record a rewind
(``manage.py rewind_pair_cursors --all``), which puts every pair back on lap
1 and re-scans without recomputing anything already done.
"""

from django.conf import settings


def first_pass_sql(alias: str = "fc") -> str:
    """A boolean SQL expression over feature_collections ``alias``."""
    level = int(settings.EXTRACT_FIRST_PASS_MAX_LEVEL)
    return f"({alias}.group_level IS NULL OR {alias}.group_level <= {level})"
