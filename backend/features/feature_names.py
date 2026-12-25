"""The name a feature is stored and searched under (``FeatMap.name``).

Ingest commands take it from one column of the source file: ``shapeName`` in
geoBoundaries, ``NAMELSAD`` in TIGER, and whatever a generic dataset's
``boundary_ingest.json`` names in ``name_field``. Without it a feature has no
name, so place search can't find it and exports leave its name blank.
"""

import math

from features.models import FeatMap

# FeatMap.name's max_length
MAX_LENGTH = FeatMap._meta.get_field("name").max_length


def feature_name(value) -> str | None:
    """A source value as a feature name: trimmed, or None when it names nothing."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    text = str(value).strip()
    return text[:MAX_LENGTH] or None


def refresh_names(fc, field: str) -> int:
    """Set each of ``fc``'s feature names from ``field`` in its stored attributes.

    For collections ingested before their name column was known: the source
    attributes are kept in ``FeatMap.attr``, so no geometry is reloaded.
    A name doesn't feed any capture trigger, so nothing is invalidated.
    Returns how many names changed.
    """
    changed = []
    for fm in FeatMap.objects.filter(fc=fc).only("id", "name", "attr").iterator():
        name = feature_name((fm.attr or {}).get(field))
        if name != fm.name:
            fm.name = name
            changed.append(fm)
    FeatMap.objects.bulk_update(changed, ["name"], batch_size=1000)
    return len(changed)
