"""Build country_aliases.csv: other names people search for a country by.

Boundary search matches collection titles, which name a country the way
geoBoundaries does ("Côte d'Ivoire", "Republic of Korea", "Lao People's
Democratic Republic"). People search "Ivory Coast", "South Korea", "Laos",
"USA". This collects those other names for every country in geoBoundaries:

    CLDR      Unicode's English country names, with their short and variant
              forms ("UK", "Ivory Coast", "Czech Republic", "Turkey").
              Curated and stable.
    Wikidata  each country's English label, short names ("DRC", "USA",
              "Burma") and current official names ("Republic of Korea").
              Former official names (with an end date) are left out.
    ISO       the ISO 3166-1 alpha-3 and alpha-2 codes ("CIV", "CI")
    manual    manual.csv: aliases to add or remove by hand

Run from this folder (Python 3, standard library only):

    python3 build.py

It writes country_aliases.csv (iso3, alias, sources), the only file the
search reads, and prints aliases shared by more than one country for review.
Names equal to the country's geoBoundaries name are left out, since titles
already match them.
"""

import csv
import json
import re
import sys
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "country_aliases.csv"
MANUAL = HERE / "manual.csv"

GEOBOUNDARIES = "https://www.geoboundaries.org/api/gb80/gbOpen/ALL/ADM0/"
CLDR = ("https://raw.githubusercontent.com/unicode-org/cldr-json/main/cldr-json/"
        "cldr-localenames-full/main/en/territories.json")
WIKIDATA = "https://query.wikidata.org/sparql"
USER_AGENT = "geoquery-country-aliases/1.0 (https://geoquery.aiddata.wm.edu)"

WIKIDATA_QUERY = """
SELECT ?iso3 ?iso2 ?label ?short ?official WHERE {
  ?c wdt:P298 ?iso3.
  OPTIONAL { ?c wdt:P297 ?iso2 }
  OPTIONAL { ?c rdfs:label ?label. FILTER(LANG(?label) = "en") }
  OPTIONAL { ?c wdt:P1813 ?short. FILTER(LANG(?short) = "en") }
  OPTIONAL {
    ?c p:P1448 ?statement.
    ?statement ps:P1448 ?official.
    FILTER(LANG(?official) = "en")
    FILTER NOT EXISTS { ?statement pq:P582 [] }
  }
}
"""


def fetch(url, accept="application/json"):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
    with urllib.request.urlopen(request, timeout=180) as response:
        return json.load(response)


def key(name):
    """How search compares names: no accents, case, punctuation or "the"."""
    text = unicodedata.normalize("NFKD", name)
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = re.sub(r"[^\w\s]", "", text.replace("&", " and "))
    text = re.sub(r"\s+", " ", text).strip()
    return text.removeprefix("the ").strip()


def clean(name):
    name = re.sub(r"\s*\((en|English)\)$", "", name)  # Wikidata language tags: "Eswatini (en)"
    return re.sub(r"\s+", " ", name.replace("’", "'")).strip()


def main():
    countries = {}
    for item in fetch(GEOBOUNDARIES):
        countries.setdefault(item["boundaryISO"], item["boundaryName"])
    print(f"{len(countries)} countries in geoBoundaries")

    aliases = {}  # iso3 -> {alias: set(sources)}

    def add(iso3, alias, source):
        if iso3 in countries and alias and alias.strip():
            aliases.setdefault(iso3, {}).setdefault(clean(alias), set()).add(source)

    wikidata = fetch(f"{WIKIDATA}?{urllib.parse.urlencode({'query': WIKIDATA_QUERY})}",
                     "application/sparql-results+json")
    iso2_to_iso3 = {}
    for row in wikidata["results"]["bindings"]:
        iso3 = row["iso3"]["value"]
        if "iso2" in row:
            iso2_to_iso3[row["iso2"]["value"]] = iso3
            add(iso3, row["iso2"]["value"], "ISO")
        add(iso3, iso3, "ISO")
        for field in ("label", "short", "official"):
            if field in row:
                add(iso3, row[field]["value"], "Wikidata")

    territories = fetch(CLDR)["main"]["en"]["localeDisplayNames"]["territories"]
    for code, name in territories.items():
        iso3 = iso2_to_iso3.get(code.split("-alt-")[0])
        if iso3:
            # "Myanmar (Burma)" is two names
            for part in re.split(r"\s*\(([^)]*)\)\s*", name):
                add(iso3, part.replace(" - ", " "), "CLDR")

    removed = set()
    if MANUAL.exists():
        with open(MANUAL, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if row["action"] == "add":
                    add(row["iso3"], row["alias"], "manual")
                elif row["action"] == "remove":
                    removed.add((row["iso3"], key(row["alias"])))

    rows, by_key = [], {}
    for iso3, names in aliases.items():
        seen = {key(countries[iso3])}
        for alias, sources in sorted(names.items(), key=lambda kv: (-len(kv[1]), kv[0])):
            k = key(alias)
            if not k or k in seen or (iso3, k) in removed:
                continue
            seen.add(k)
            rows.append({"iso3": iso3, "alias": alias, "sources": "; ".join(sorted(sources))})
            by_key.setdefault(k, set()).add(iso3)
    rows.sort(key=lambda r: (r["iso3"], r["alias"].lower()))

    with open(OUT, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["iso3", "alias", "sources"])
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} aliases for {len({r['iso3'] for r in rows})} countries -> {OUT.name}")

    shared = {k: v for k, v in by_key.items() if len(v) > 1}
    if shared:
        print(f"\n{len(shared)} aliases belong to more than one country (search returns all of them):")
        for k, isos in sorted(shared.items()):
            print(f"  {k!r}: {', '.join(sorted(isos))}")
    missing = sorted(set(countries) - {r["iso3"] for r in rows})
    if missing:
        print(f"\nNo aliases: {', '.join(missing)}", file=sys.stderr)


if __name__ == "__main__":
    main()
