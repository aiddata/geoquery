# Custom indices and change over time in Map & Visualize (GEO-200)

## Goal

Bring the old explore page's custom indices into the Map & Visualize step, and
make change over time a first-class choice on each dataset rather than
something a user has to build as a formula.

**In scope:** change over time on dataset cards, custom indices, both carried
through share links, the saved view and the Charts tab.

**Out of scope:** pointing MCP `viz_url` links at the new step (they keep
opening `/viz/explore`), retiring `/viz/explore` or `/viz/[id]`, and writing
index values into request downloads.

## Decisions

| Question | Decision |
|---|---|
| Where change over time lives | On each dataset card, as a three-way **Show** switch: One year, Difference, % change |
| How indices are written | Lettered terms (A, B, C…), each a dataset · measure · year, and a formula over the letters |
| Index years | A term is either a fixed year or **Same year**. An index with any Same-year term gets its own slider and Show switch |
| Where results appear | Map, legend, Summary, hover popup, Charts tab, share links and the saved view |
| Where values are computed | In the browser, from values the page already fetches. There's no server-side formula engine |

## User interface

### Dataset cards

- A dataset with more than one period gets a **Show** row, between Measure and
  Time period: `One year | Difference | % change`. A dataset with one period
  has no Show row.
- **One year:** the existing single-handle Time period slider.
- **Difference or % change:** the slider becomes a two-handle range labelled
  **Years**, with the from year on the left and the to year on the right.
  - When the switch first moves off One year, the range defaults to the
    earliest period → the currently selected period.
  - If those two periods are the same, the range is the earliest → the latest.
  - The two handles can't land on the same period.
- **Difference** is `to − from`. **% change** is `(to − from) / |from| × 100`.

### Index cards

- Indices are listed after the datasets, in the order they were added.
- Each card shows:
  - the name, in italics;
  - ✎ to edit the index and ✕ to remove it;
  - a line spelling out the formula, such as
    `A / B · A = WGLC Lightning · Average, B = LTDR NDVI · max`, where fixed
    terms add their year (`· 2015`).
- An index with any Same-year term:
  - has the same Show row and slider as a dataset;
  - can only use the periods that every Same-year term's dataset has, matched
    by period label;
  - shows a note under the slider: "Years all inputs have: 2010–2020".
- An index whose terms are all fixed years has no Show row and no slider.
- An index card can be mapped and ticked for the hover popup, like a dataset
  card.
- "+ Add custom index" is a link button below the last card.

### Index builder dialog

The builder opens in a dialog, from "+ Add custom index" or from ✎.

- **Name:** required, and unique among this page's indices.
- **Terms:** start with A and B; "+ Add term" adds up to Z.
  - Each term has a dataset · measure select and a year select. The year
    select offers "Same year" followed by that dataset's periods; "Same year"
    is only offered for datasets with more than one period.
  - Each term except A can be removed. The remaining letters stay as they are.
- **Formula:**
  - Numbers, the term letters, `+ - * /`, `×` and `÷` (aliases for `*` and
    `/`), unary minus and parentheses.
  - It's checked as the user types. Errors read like "Unexpected ')'" or
    "C isn't a term".
  - A term that isn't used in the formula is allowed.
- **Preview line:** the year range the index will have (or "One value" for all
  fixed years), plus how many features have a value at the preview period.
  - The preview period is the latest shared period.
  - The count needs the terms' values. Inputs that haven't loaded yet show
    "Loading values…".
- **Add index** (or **Save** when editing) is disabled until the name and
  formula are valid. Cancel discards the changes.
- **Editing** keeps the index's id, so whatever shows it updates in place: the
  map, the popup, and charts that use it.
- **Removing** an index also takes it out of the popup and out of any chart
  series. If it was mapped, the first dataset is mapped instead.

### Map, legend and palette

- When a card switches from One year to Difference or % change and the current
  palette isn't diverging, the palette switches to the first diverging palette
  (Red → Blue). The user can change it afterwards, and switching back to One
  year leaves the palette as it is.
- A change column drawn with a diverging palette and the **Equal intervals**
  method gets classes centred on zero: equal steps from −m to +m, where m is
  the largest absolute value. Quantile and Natural breaks are not centred.
- The legend's second line names the view:
  - "Average lightning stroke density · Difference 2010–2025";
  - "% change 2010–2025";
  - for an index, "Lightning per NDVI · 2018".
- % change values are labelled with a `%` suffix in the legend, popup and
  Summary.

## Data model

### Derived columns

All derived columns start with `~`, which no real column id does. Their parts
are URI-encoded (with `.` and `~` encoded too), joined with `~`, and followed
by a `.suffix`. The chart code labels a column by what follows its first `.`,
so the suffix is what charts show as the field name.

| Kind | Column id | Inputs |
|---|---|---|
| Change on a dataset or index | `~chg~<layerKey>~<measure>~<fromPeriodKey>~<toPeriodKey>~<diff\|pct>.difference` (or `.percent_change`) | the layer's columns for the from and to periods |
| Index at a period | `~idx~<indexId>~<periodKey>.index` | each used term's column: the term's fixed period, or the period with the same label in the term's dataset |

- An index layer's key is `~idxlayer~<indexId>`.
- An index's period keys are the shared period labels, or `~fixed` (the `~` keeps it apart from any period label) when every
  term is a fixed year.
- `indexId` is a short random id made when the index is created. It's kept
  through edits and saved in the view.
- Period keys differ between datasets (`ntl_2020`), so "Same year" terms match
  periods by label ("2020").

### Indices as layers

Each index is added to `data.layers` as a synthetic `SelectionLayer` with:
- key `~idxlayer~<indexId>`;
- title: the index name;
- one measure, key `index`, labelled with the name;
- periods: the shared period labels, or one `~fixed` period labelled "One value";
- `cells.index[period]`: that period's index column.

Every one of its columns is added to `data.columns`. Each also gets:
- `col_temporal`: the period label, or none for `~fixed`;
- `col_dataset_titles` and `col_groups`: the index name;
- `col_progress`: the smallest `done` count among its inputs.

Because an index is a layer, the card list, `colInfo`, `colLayer`, the popup
and the charts' column pickers treat it like a dataset. Change columns are
added to `data.columns` when a card shows one, with the layer's title, no
`col_temporal` (so time-series charts don't mix them in with the years), and
the group "<title> · change". That way the Charts tab can chart the current
change view.

### Fetching and computing

- `wantedColumns` expands each derived column into its real inputs,
  recursively, before planning fetches. The real columns go through the
  existing `planValueFetches` batches.
- A new pure module, `frontend/src/lib/utils/derivedColumns.ts`, handles the
  derived columns:
  - It parses derived ids and lists each one's inputs.
  - It computes a derived column's values per feature from `data.features`
    once all of its inputs are loaded.
  - Results are merged into `data.features`. A column counts as loaded once
    computed, and it's recomputed when an input changes.
  - Indices are computed before the change columns built on them.
- **Null rules:**
  - A missing or non-numeric input gives null.
  - Dividing by zero gives null.
  - % change from a from-value of 0 gives null.
  - A non-finite result gives null.
- `frontend/src/lib/formula.ts` gains letter terms (single `A`–`Z` tokens,
  stored as `{type: 'col', name: 'A'}`), unary minus, and `×` and `÷`. The
  `[column]` syntax stays for the old explore page.

### Saved view and share links

`VisualizeView` in `frontend/src/lib/visualizeView.ts` gains:

```ts
choices: { layer: LayerRef; measure: string; period: string;
           show?: 'year' | 'diff' | 'pct'; from?: string }[];
indices?: { id?: string; name: string; formula: string;
            terms: Record<string, { layer: LayerRef; measure: string; period: string | null }>;
            show?: 'year' | 'diff' | 'pct'; period?: string; from?: string }[];
mapped: LayerRef | { index: number } | null;
hover: (LayerRef | { index: number })[];
```

- `{index: n}` points into `indices`. An index keeps its saved `id` when a
  link is opened (so saved charts of it still apply); one without an id, or
  with a duplicate, gets a fresh one. Formulas are saved normalised: `×÷·−–`
  as `* / * - -`, whitespace collapsed.
- `parseView` accepts the new fields and ignores malformed ones, as it does
  today.
- When a view is applied:
  - an index whose term datasets aren't in the request, or whose formula
    doesn't parse, is dropped;
  - a `mapped` or `hover` entry that points to a dropped index is ignored.
- `backend/analytics/recipe.py` `_normalize_view` validates the new fields:
  - `show` is one of `year`, `diff`, `pct`;
  - `from` and `period` are text;
  - `indices` has at most 10 entries;
  - each index has a name of at most 80 characters, a formula of at most 300
    characters made only of `A`–`Z`, digits, `.`, `+-*/×÷−·–()` and whitespace,
    an optional `id` of 1–40 of `A-Za-z0-9_-`, and
    at most 26 terms keyed by single uppercase letters;
  - each term has `layer` as a LayerRef, `measure` as text, and `period` as
    text or null;
  - `mapped` and `hover` entries are a LayerRef or `{index: int}` with
    0 ≤ index < len(indices).
- A view without the new fields normalizes exactly as today.

## Testing

- **`bun test`, `derivedColumns.test.ts`:**
  - parsing ids and listing inputs, including an index change;
  - difference and % change values;
  - the null cases;
  - shared periods across terms;
  - fixed-year indices;
  - recomputing after an input changes.
- **`bun test`, `formula.test.ts`:** letters, unary minus, `×` and `÷`, and
  error messages. The bracket syntax still parses.
- **`bun test`, `visualizeView.test.ts`:** the new fields round-trip; malformed
  ones are dropped.
- **Django, `analytics/tests`:** `_normalize_view` accepts the new fields,
  rejects bad formulas, out-of-range index references, too many indices and
  bad terms, and leaves old views unchanged.
- **Manual (headless Chrome screenshots):**
  - a dataset in Difference and in % change, with the legend centred on zero;
  - an index with a slider;
  - an index in Charts;
  - a share link that restores all of these.
