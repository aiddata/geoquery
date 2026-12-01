"""Other names for countries in boundary search ("Ivory Coast", "USA", "Laos").

Collection titles name a country the way geoBoundaries does ("Côte d'Ivoire",
"Lao People's Democratic Republic"). country_aliases/country_aliases.csv
lists the other names people search by; see country_aliases/README.md for
how it's built and reviewed. This reads only that CSV.
"""

import csv
import difflib
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

ALIASES_CSV = Path(__file__).resolve().parent / "country_aliases" / "country_aliases.csv"

# Aliases this short are codes and abbreviations ("UK", "CIV", "DRC"): they match
# only exactly, so "uk" doesn't find "Ukraine" through some longer alias.
EXACT_ONLY_LENGTH = 3
# Prefix matching starts here: "ivor" finds "Ivory Coast", "iv" finds nothing.
MIN_PREFIX_LENGTH = 4
# Close spellings ("ivroy coast") are tried for queries this long, when nothing else matched.
MIN_FUZZY_LENGTH = 5
FUZZY_CUTOFF = 0.85


def key(name: str) -> str:
    """How names are compared: no accents, case, punctuation or leading "the".

    "U.S.A." and "usa" compare equal, as do "Côte d'Ivoire" and "cote divoire".
    Keep in step with ``key`` in country_aliases/build.py.
    """
    text = unicodedata.normalize("NFKD", name)
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = re.sub(r"[^\w\s]", "", text.replace("&", " and "))
    text = re.sub(r"\s+", " ", text).strip()
    return text.removeprefix("the ").strip()


@lru_cache(maxsize=1)
def _aliases() -> tuple[tuple[str, str, str], ...]:
    """(key, alias, iso3) for every row of the CSV."""
    with open(ALIASES_CSV, encoding="utf-8") as f:
        return tuple((key(r["alias"]), r["alias"], r["iso3"]) for r in csv.DictReader(f) if key(r["alias"]))


def countries_matching(query: str) -> dict[str, str]:
    """{iso3: the alias that matched} for countries also known as ``query``."""
    q = key(query or "")
    if not q:
        return {}
    aliases = _aliases()
    found = [(alias, iso3) for k, alias, iso3 in aliases if k == q]
    if not found and len(q) >= MIN_PREFIX_LENGTH:
        found = [(alias, iso3) for k, alias, iso3 in aliases
                 if len(k) > EXACT_ONLY_LENGTH and k.startswith(q)]
    if not found and len(q) >= MIN_FUZZY_LENGTH:
        long_keys = {k: (alias, iso3) for k, alias, iso3 in aliases if len(k) > EXACT_ONLY_LENGTH}
        found = [long_keys[k] for k in difflib.get_close_matches(q, list(long_keys), n=3, cutoff=FUZZY_CUTOFF)]
    matches = {}
    for alias, iso3 in found:
        matches.setdefault(iso3, alias)
    return matches
