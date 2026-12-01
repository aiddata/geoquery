# Country aliases

Other names people search for a country by: "Ivory Coast" for Côte d'Ivoire,
"USA", "UK", "Laos", "Burma", "DRC". Boundary search matches them in addition
to collection titles, which use geoBoundaries' names.

**The search reads only `country_aliases.csv`** (via `features/aliases.py`).
Everything else here is for building and reviewing it.

| File | What it is |
|---|---|
| `country_aliases.csv` | The output: `iso3`, `alias`, `sources`. One row per alias. |
| `build.py` | Rebuilds the CSV from the sources below. Python 3, standard library only. |
| `manual.csv` | Hand edits: `iso3`, `alias`, `action` (`add` or `remove`), `note`. Applied on every build. |

## Sources

| Source | What it adds |
|---|---|
| [Unicode CLDR](https://github.com/unicode-org/cldr-json) English names | Common names and their short and variant forms ("UK", "Ivory Coast", "Czech Republic", "Turkey"). Curated and stable. |
| [Wikidata](https://www.wikidata.org) (CC0) | Each country's English label, short names (P1813: "DRC", "USA", "Burma") and current official names (P1448, without an end date: "Republic of Korea"). |
| ISO 3166-1 | The alpha-3 and alpha-2 codes ("CIV", "CI"), from Wikidata |
| `manual.csv` | Fixes and additions, each with a note |

Only countries in geoBoundaries are included, and a name equal to the
country's geoBoundaries name is left out, since titles already match it.

## Rebuilding and reviewing

```bash
cd backend/features/country_aliases
python3 build.py
git diff country_aliases.csv
```

Review the diff before committing: the sources change over time, Wikidata
especially. To drop a bad alias or add a missing one, add a row to
`manual.csv` with a note, and build again. The build prints aliases shared by
more than one country; search returns all of them.

## How search uses it

Names are compared without accents, case, punctuation or a leading "the"
("U.S.A." equals "usa"). A query matches an alias whole, or as a prefix from
four characters ("ivor" finds "Ivory Coast"). Aliases of three characters or
fewer, mostly codes, match only whole, so "iv" finds nothing. When nothing
matches, close spellings are tried ("ivroy coast"). A match returns the
country's boundary sets, each saying which alias matched (`matched_alias`).
