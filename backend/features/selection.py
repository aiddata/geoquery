"""A boundary selection as the feature ids it covers (GEO-225).

The browser sends whole boundary sets as their ids and lets the server list
their features, instead of downloading every feature id and sending the list
back. Features clicked on the map (part of one set) still come as ids.
"""

from catalog.access import visible_feature_collections

from .models import FeatMap, FeatureCollection


def selection_feature_ids(user, fc_ids: list[int], feature_ids: list[int] | None = None, using: str = "default") -> list[int]:
    """The feature ids a selection covers: ``feature_ids`` when given (part
    of one set), otherwise every feature of the sets in ``fc_ids`` that
    ``user`` may see, by ``Feature.id`` (``FeatMap.geom_id``) in id order --
    what ``GET /api/features/ids/`` lists for the same sets."""
    if feature_ids:
        return list(feature_ids)
    if not fc_ids:
        return []
    visible = visible_feature_collections(user, FeatureCollection.objects.using(using)).filter(id__in=fc_ids)
    return list(
        FeatMap.objects.using(using)
        .filter(fc__in=visible)
        .order_by("geom_id")
        .values_list("geom_id", flat=True)
        .distinct()
    )
