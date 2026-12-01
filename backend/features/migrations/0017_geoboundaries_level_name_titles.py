"""Title geoBoundaries collections with their clean level name.

0015 and 0016 suffixed titles with the boundary metadata's boundaryCanonical
("geoBoundaries v6 - Afghanistan ADM2 (wuleswali)"), and every ADM0 with
"(Country)". The geo-datasets pipeline now adds levelName to ``other``, a
clean English name for the level ("District"), and the ingest command titles
with it (``collection_title`` in ingest_geoboundaries). This replaces the
suffix with levelName wherever a collection has one: the previous suffix is
removed, then " (<levelName>)" is appended. Collections without levelName are
left alone.

Titles feed no capture trigger, so nothing is invalidated. Safe to run again.
The reverse restores the 0015/0016 suffix.
"""

import importlib

from django.db import migrations

_0015 = importlib.import_module("features.migrations.0015_geoboundaries_canonical_titles")

# The suffix 0015/0016 leave on a title: "(Country)" for every ADM0, else the
# usable boundaryCanonical, else none.
_PREVIOUS = f"""
    CASE
        WHEN other->>'boundaryType' = 'ADM0' THEN ' (Country)'
        ELSE coalesce({_0015._SUFFIX}, '')
    END
"""
_NEW = "' (' || btrim(other->>'levelName') || ')'"
_ELIGIBLE = "name LIKE 'gB\\_%' AND coalesce(btrim(other->>'levelName'), '') <> ''"


def _strip(suffix):
    """The title without suffix, when it ends with it."""
    return f"""
        CASE
            WHEN length({suffix}) > 0 AND right(title, length({suffix})) = {suffix}
                THEN left(title, length(title) - length({suffix}))
            ELSE title
        END
    """


FORWARD = f"""
UPDATE feature_collections
SET title = {_strip(_PREVIOUS)} || {_NEW}
WHERE {_ELIGIBLE} AND right(title, length({_NEW})) <> {_NEW};
"""

REVERSE = f"""
UPDATE feature_collections
SET title = {_strip(_NEW)} || {_PREVIOUS}
WHERE {_ELIGIBLE} AND right(title, length({_NEW})) = {_NEW}
  -- Where levelName matched the previous suffix, the forward changed nothing
  AND NOT (length({_PREVIOUS}) > 0 AND right(title, length({_PREVIOUS})) = {_PREVIOUS});
"""


class Migration(migrations.Migration):
    dependencies = [("features", "0016_geoboundaries_adm0_country_titles")]

    operations = [migrations.RunSQL(FORWARD, reverse_sql=REVERSE)]
