# Dataset groups (GEO-52)

**Date:** 2026-12-15
**Issue:** GEO-52, "[DATASET] WorldPop population by age/sex group"
**Status:** design agreed, not yet planned

## Goal

Let a family of closely related datasets appear in the request UI as **one
entry with extra dimensions**, instead of dozens of near-identical rows. The
first users are two WorldPop population-by-age-and-sex groups. MODIS LST
(day/night) and the Sentinel-5P products are candidates to revisit afterwards.

Example: WorldPop R2025A age/sex has about 40 members (2 sexes × about 20 age
bands), each a yearly raster series. A user should pick the group once, then
tick sexes, age bands, measures and years.

## Decisions

| question | decision |
|---|---|
| What the user picks | One group entry, with an extra card per dimension next to Measure and Time Periods. |
| What a request produces | One output column per member × measure × year, exactly as if each member had been picked on its own. No combined sums. |
| How groups are modelled | **UI-only grouping.** Each member stays an ordinary `Dataset`, with its own resources, tasks and output columns. Nothing in task creation, task reuse, request storage, results, the MCP, STAC or the docs changes. |
| Dimension picker | One checkbox list per dimension (e.g. Sex, Age band). The selection is the cross product of the ticked values. No combination grid, no presets. |
| Dataset list | One row per group; members are not listed separately. |
| Review step | One summary line per group. |
| Where group metadata comes from | A single **group ingest JSON** per group, which the ingest command expands into member datasets. |
| WorldPop data | Two groups: Global1 2000–2020 (unconstrained) and R2025A 2015–2030. |

Not in scope: combined sums across members (would need members as resources
of one dataset); grouping in the MCP, STAC or the docs; MODIS LST and
Sentinel-5P groups (revisit later).

## 1. Group ingest JSON

One file per group, e.g. `geo-datasets/datasets/worldpop_age_sex/r2025a_group_ingest.json`:

```json
{
  "type": "dataset_group",
  "group": {
    "name": "worldpop_age_sex_r2025a",
    "title": "WorldPop Population by Age and Sex, 2015–2030 (R2025A)",
    "description": "…",
    "order": {
      "Sex": ["Female", "Male"],
      "Age band": ["0–1", "1–4", "5–9", "…", "90+"]
    }
  },
  "defaults": {
    "type": "raster",
    "file_extension": ".tif",
    "processing_options": ["…"],
    "citation": "…",
    "license": "CC BY 4.0",
    "license_url": "…",
    "source_name": "WorldPop",
    "source_url": "…",
    "tags": ["…"],
    "variable_description": "…"
  },
  "members": [
    {
      "name": "worldpop_agesex_r2025a_f_15",
      "path": "/data/datasets/worldpop/population_age_sex/r2025a/f_15",
      "file_mask": "worldpop_r2025a_f_15_YYYY.tif",
      "dimensions": {"Sex": "Female", "Age band": "15–19"}
    }
  ]
}
```

- `group.name` is a slug, unique across groups. `group.order` lists every
  dimension and its values in display order.
- `defaults` holds any field of a normal dataset ingest JSON. A member's own
  fields override `defaults`.
- Each member needs `name`, `path`, `file_mask` (if the dataset uses one) and
  `dimensions`.
- A member's `title` defaults to `"<group title>: <value>, <value>"` (e.g.
  "WorldPop Population by Age and Sex, 2015–2030 (R2025A): Female, 15–19").
  `short_name` is generated the same way from the values.

### Ingest (`backend/datasets/ingest.py`, `ingest_dataset` command)

- When the JSON has `"type": "dataset_group"`, `ingest_dataset` expands it.
  For each member, it merges `defaults` with the member's fields, sets
  `other.group` (see below), and ingests the result as an ordinary dataset.
  `--update`, `--update-or-insert` and `--metadata-only` apply to every member.
- Each member's `other.group` gets
  `{"name", "title", "description", "order", "dimensions"}`. This is the
  database copy of the group. Re-ingesting the group JSON rewrites it, and the
  group JSON stays the one source of truth.
- Validation, before anything is written:
  - every member has exactly the dimensions in `order`, with values listed there;
  - no two members have the same combination of values;
  - member names are unique.
- Members in the database that carry this `group.name` but are missing from the
  file trigger a warning. They are not deleted.
- No new table and no migration.

## 2. Backend API

- **`DatasetSummarySerializer`** (`backend/datasets/serializers.py`), which
  feeds `/api/datasets/` and `/api/datasets/coverage/`, gets a `group` field:
  `{"name", "title", "dimensions"}` from `other.group`, or `null`.
- **New endpoint `GET /api/datasets/groups/<name>/`** returns:
  - `name`, `title`, `description`, `order`;
  - shared metadata from one member: source, citation, licence, temporal
    fields, `type`, `processing_class`;
  - `extract_types`: the measures every visible member has, filtered by user
    access as in the dataset detail view;
  - `resources`: the time periods every visible member has, matched by
    resource name;
  - `members`: `[{name, title, dimensions}]` for members visible to the user.
  It returns 404 if no member is visible.
- **Visibility:** members stay active or public individually. A group is
  listed only if at least one member is visible to the user. Only visible
  members are offered.
- Members are expected to share measures and time periods. The group ingest
  produces them that way, and the endpoint's intersection is a safety net, so
  a selection can never ask a member for something it doesn't have.

## 3. Frontend

All paths are under `frontend/src/lib/`.

- **`utils/datasetGroups.ts`** (new, pure): turns `DatasetSummary[]` into
  entries `{kind: "dataset", dataset} | {kind: "group", group, members}`.
  - Members are ordered by `order`.
  - The group has a lookup from a combination of dimension values to a member.
  - Coverage is the lowest coverage among the members.
- **`components/datasets/DatasetSelector.svelte`**: renders entries.
  - A group row shows the group title, "N datasets", the column count and a coverage chip.
  - Search matches the group title and any member's title or tags.
  - A category matches a group if any member matches.
  - Sorting uses the group title.
  - The "unsaved" icon and column count are totalled across members.
- **`components/steps/CustomizeStep.svelte`**: selecting a group calls
  `fetchDatasetGroup(name)` (new in `api.ts`), shows the group's title,
  description and shared metadata, and renders `GroupOptions`.
- **`components/datasets/GroupOptions.svelte`** (new):
  - reuses the Measure and Time Periods cards from `RasterOptions` (factor them
    out if needed);
  - adds one checkbox card per dimension under "Split results by", with an
    "All" toggle each;
  - a selection is complete when it has at least one measure, at least one
    value in every dimension, and at least one time period;
  - the column note shows members × measures × periods.
- **Cart (`stores/cart.ts`)**: each ticked combination becomes an ordinary
  raster cart item for that member, with the chosen measures and periods.
  - `CartItem` gets an optional `group: {name, title, dimensions}`.
  - Changing the ticks adds or removes member items.
  - Reopening a group rebuilds the ticks from its items, so drafts and saved
    selections keep working.
  - `requestDatasets` is unchanged: one spec per member.
- **Review step and cart summary**: items with the same `group.name` collapse
  into one line. Example: "WorldPop Population by Age and Sex, 2015–2030
  (R2025A): Female, Male × 15–19, 20–24, 25–29 (6 of 40) · 2015, 2020, 2025 ·
  Sum → 18 columns". Edit returns to the group.
- **Unchanged:** Visualize, results, downloads (one column per member), share
  links and request reopening (rebuilt from member specs plus summaries).

## 4. WorldPop age/sex data (geo-datasets)

Promote `datasets/_new/worldpop_age_sex` to `datasets/worldpop_age_sex`.

- A `release` config value selects `global1` or `r2025a`. It sets the URL
  template, the age bands and the default years. `years` defaults to the whole
  release; the draft only downloaded 2019 and 2020.

| release | source | years | bands | members |
|---|---|---|---|---|
| `global1` | WorldPop Global1 unconstrained 1km mosaics (hub listing 65) | 2000–2020 | 0, 1, 5–80 in 5-year steps | 36 |
| `r2025a` | WorldPop R2025A global 1km age/sex mosaics (hub listing 140, DOI 10.5258/SOTON/WP00846) | 2015–2030 | 0–1, 1–4, 5-year bands to 90+ | about 40 |

- **First step:** confirm the R2025A download paths and exact band list.
  data.worldpop.org didn't respond when checked from a workstation, so check
  from a cluster pod if needed.
- **Downloads:** each sex × age × year file is downloaded and written as a COG
  without overviews, to
  `<output_dir>/<release>/<sex>_<age>/worldpop_<release>_<sex>_<age>_<YYYY>.tif`.
- **Group JSONs:** a script in the dataset directory generates
  `global1_group_ingest.json` and `r2025a_group_ingest.json` from the band
  lists, and the output is committed.
  - Dimension labels are "Female"/"Male" and "15–19"-style bands.
  - Measures are sum (public) and mean.
  - Licence is CC BY 4.0, with each release's citation and DOI.
- **Totals check:** for a couple of years, sum all members and compare with the
  matching population count dataset (R2025A against `worldpop_pop_count_new`,
  Global1 against `worldpop_pop_count`). Log a warning above a small tolerance.
- **Group descriptions** explain how the two releases differ (years covered,
  unconstrained versus R2025A), so users can tell the overlapping series apart.
- **Storage:** about 750 Global1 and about 640 R2025A global 1km files. Estimate
  the size from the first downloads before running everything.

## Testing

- **Ingest:**
  - group expansion: defaults merged, member overrides, generated titles, `other.group` written;
  - each validation error;
  - the missing-member warning;
  - `--metadata-only` on a group.
- **API:**
  - the summary `group` field;
  - the group endpoint's shared measures and periods when members differ;
  - member visibility and the 404 when no member is visible.
- **Frontend unit tests:**
  - `datasetGroups.ts`: entries, ordering, search and category matching, coverage;
  - cart: ticking and unticking combinations, rebuilding ticks from items, the Review summary line.
- **Component test:** `GroupOptions` completeness and column count.
- **End to end:** ingest a small test group locally, submit a request with 2
  sexes × 2 bands × 2 years, and check there are 8 tasks and 8 columns per measure.

## Later

- MODIS LST (day/night) and the Sentinel-5P gases as groups.
- Grouping in the MCP `search_datasets`, STAC (parent collections) and the dataset docs.
- Combined sums across members, if users ask for them.
