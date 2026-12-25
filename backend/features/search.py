"""Finding features by name across feature collections.

Collection search (``FeatureCollection.search_active_public`` and friends)
matches titles like "geoBoundaries v6 - Ghana ADM2", so it finds countries
but never the districts inside them. This searches the districts themselves.

Matching is case- and accent-insensitive ("sao tome" finds "São Tomé") and
runs on ``idx_feat_map_name_trgm``. Substring matches win outright; fuzzy
trigram matches are only offered when there are none, because they are
always noisy ("Kumasi" also fuzzily matches "Kumasgam") and only worth
showing when the caller has misspelled something.
"""

from __future__ import annotations

from dataclasses import dataclass

from django.contrib.postgres.search import TrigramSimilarity, TrigramWordSimilarity
from django.db.models import Case, Count, F, FloatField, IntegerField, Min, Q, Value, When, Window
from django.db.models.functions import RowNumber

from .models import FeatMap, FeatureCollection, NormalizedName

# Below three characters a trigram index cannot narrow anything, and the
# matches would be meaningless anyway.
MIN_QUERY_LENGTH = 3


@dataclass(frozen=True)
class FeatureNameMatches:
    matches: list[FeatMap]
    truncated: bool
    # True when nothing contained the query and these are closest spellings.
    approximate: bool


def search_feature_names(collections, query: str, limit: int = 20) -> FeatureNameMatches:
    """Features whose name matches ``query``, within ``collections``.

    ``collections`` is a FeatureCollection queryset that has already had
    access control applied -- this does none of its own. Each returned
    FeatMap has ``fc`` loaded.
    """
    query = (query or "").strip()
    if len(query) < MIN_QUERY_LENGTH:
        return FeatureNameMatches([], truncated=False, approximate=False)

    # Normalised in SQL, not Python, so both sides go through exactly the
    # same unaccent rules as the index. It is a constant expression, so the
    # planner folds it before choosing the index.
    needle = NormalizedName(Value(query))
    base = FeatMap.objects.filter(fc__in=collections).annotate(
        normalized=NormalizedName("name")
    )

    rows = _ranked(
        base.filter(normalized__contains=needle).annotate(
            closeness=Case(
                When(normalized=needle, then=Value(0)),
                When(normalized__startswith=needle, then=Value(1)),
                default=Value(2),
                output_field=IntegerField(),
            )
        ),
        limit,
    )
    approximate = False
    if not rows:
        rows = _ranked(
            base.filter(normalized__trigram_word_similar=needle).annotate(
                closeness=-TrigramWordSimilarity(needle, "normalized")
            ),
            limit,
        )
        approximate = bool(rows)

    return FeatureNameMatches(
        rows[:limit], truncated=len(rows) > limit, approximate=approximate
    )


@dataclass(frozen=True)
class CollectionPlaceMatch:
    """A collection found through the names of its features."""

    fc: object  # FeatureCollection
    names: list[str]  # the best-matching distinct feature names, at most names_per_set
    count: int  # how many of its features matched
    # True when no feature name contained the query and these are closest spellings.
    approximate: bool


def collections_by_feature_name(
    collections, query: str, max_sets: int = 10, names_per_set: int = 3
) -> list[CollectionPlaceMatch]:
    """Collections with a feature named like ``query``: "Utah" finds USA ADM1.

    Matches come in tiers, and a tier is used only when the ones before it
    found nothing, so close matches aren't drowned out:

    1. names equal to or starting with the query ("Utah", "Utah County")
    2. names containing it ("Kumasi" in "Kumasi Metropolitan" is tier 1;
       "ashanti" in "Greater Ashanti" is tier 2)
    3. similar spellings ("Nairobbi" finds "Nairobi")

    Collections are ordered by their best match, then by level, so a state
    named Utah comes before a village named Utaha. ``collections`` must
    already have access control applied.
    """
    query = (query or "").strip()
    if len(query) < MIN_QUERY_LENGTH:
        return []

    # Same database as the collections (the replica, for the web search):
    # a subquery can't cross databases.
    db = collections.db
    needle = NormalizedName(Value(query))
    base = FeatMap.objects.using(db).filter(fc__in=collections).annotate(normalized=NormalizedName("name"))
    tiers = (
        (base.filter(normalized__startswith=needle).annotate(
            closeness=Case(When(normalized=needle, then=Value(0.0)), default=Value(1.0), output_field=FloatField())
        ), False),
        (base.filter(normalized__contains=needle).annotate(
            closeness=Value(2.0, output_field=FloatField())
        ), False),
        (base.filter(normalized__trigram_word_similar=needle).annotate(
            closeness=3.0 - TrigramWordSimilarity(needle, "normalized")
        ), True),
    )
    for matches, approximate in tiers:
        ranked = list(
            matches.values("fc_id")
            .annotate(best=Min("closeness"), count=Count("id"), level=Min("fc__group_level"))
            .order_by("best", F("level").asc(nulls_last=True), "fc_id")[:max_sets]
        )
        if ranked:
            break
    else:
        return []

    fc_ids = [r["fc_id"] for r in ranked]
    # Distinct names: three counties called Kiowa list "Kiowa" once
    top_names = (
        matches.filter(fc_id__in=fc_ids)
        .values("fc_id", "name")
        .annotate(best=Min("closeness"))
        .annotate(rank=Window(RowNumber(), partition_by=F("fc_id"), order_by=[F("best"), F("name")]))
        .filter(rank__lte=names_per_set)
        .values_list("fc_id", "name")
    )
    names = {}
    for fc_id, name in top_names:
        names.setdefault(fc_id, []).append(name)
    by_id = FeatureCollection.objects.using(db).in_bulk(fc_ids)
    return [
        CollectionPlaceMatch(by_id[r["fc_id"]], names.get(r["fc_id"], []), r["count"], approximate)
        for r in ranked
        if r["fc_id"] in by_id
    ]


def _ranked(qs, limit: int) -> list[FeatMap]:
    # One extra row tells us whether there were more, without a count().
    return list(
        qs.select_related("fc").order_by(
            "closeness", "fc__group_level", "name", "fc__name"
        )[: limit + 1]
    )


# A title has to be at least this similar to a misspelled query to be offered
TITLE_FUZZY_THRESHOLD = 0.45
TITLE_FUZZY_MIN_LENGTH = 4


@dataclass(frozen=True)
class CollectionTitleMatches:
    collections: object  # FeatureCollection queryset, ordered
    # iso3 -> the other name it matched by ("Ivory Coast" for CIV)
    aliases: dict
    # True when nothing matched and these titles are the closest spellings
    approximate: bool


def search_collection_titles(collections, query: str) -> CollectionTitleMatches:
    """Collections whose name, title or description match ``query`` (GEO-58).

    - Accent- and case-insensitive: "cote" finds "Côte d'Ivoire".
    - A country's other names (features/aliases.py): "Ivory Coast" and "CIV"
      find Côte d'Ivoire's sets, "USA" the United States', "UK" the United
      Kingdom's (and not Ukraine's, since codes match only whole).
    - When nothing matches, close spellings: "kenia" finds Kenya.

    ``collections`` must already have access control applied.
    """
    from .aliases import countries_matching

    query = (query or "").strip()
    needle = NormalizedName(Value(query))
    text = collections.annotate(
        n_name=NormalizedName("name"),
        n_title=NormalizedName("title"),
        n_description=NormalizedName("description"),
    )
    aliases = countries_matching(query)
    matches = text.filter(
        Q(n_name__contains=needle)
        | Q(n_title__contains=needle)
        | Q(n_description__contains=needle)
        | Q(other__boundaryISO__in=list(aliases))
    ).order_by("name")
    if len(query) < TITLE_FUZZY_MIN_LENGTH or matches.exists():
        return CollectionTitleMatches(matches, aliases, approximate=False)

    close = text.annotate(
        word=TrigramWordSimilarity(needle, "n_title"),
        whole=TrigramSimilarity(needle, NormalizedName("group_title")),
    ).filter(word__gte=TITLE_FUZZY_THRESHOLD).order_by("-word", "-whole", "name")
    return CollectionTitleMatches(close, aliases, approximate=True)
