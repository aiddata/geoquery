# Dataset groups whose members differ in units, resolution or citation

**Date:** 2026-12-17
**Builds on:** `2026-12-15-dataset-groups-design.md` (GEO-52 / GEO-230)
**Status:** design agreed

## Goal

Allow a dataset group's members to differ in units, resolution, processing
notes, citation and source link. The Customize page then shows each member's
value instead of the first member's. With that in place, group nine families
of existing datasets. Also fix the Customize page's dataset count, which counts
each group as one dataset.

Today `DatasetGroupView` copies every shared metadata field from the first
member. A CRU group would show "Units: precipitation in millimeters" even with
Temperature ticked.

Measures (extract types) are unaffected. All nine groups below have
identical measures within each group.

## Decisions

| question | decision |
|---|---|
| Which fields may differ between members | `variable_description` (units), `details` (processing notes), `other.resolution`, `citation`, `source_url`. As before, `title`, `description` and `tags` are per member and not shown for the group. |
| Which must match | `source_name`, `license`, `license_url`, `type`. Ingest rejects a group where they differ. |
| Differing citations | Allowed only with a group-level `group.citation`: the text the members share, shown on the Customize page with a note to cite each dataset. Members keep their own exact citation, which is what downloads, request docs and the MCP use. |
| Differing source links | An optional `group.source_url` is used if given. Otherwise the source name is shown without a link. |
| Resource-deposit distances (gold, gem, …) | Not grouped. Their source names differ. |

## 1. Group ingest JSON

Two new optional keys in `group`:

```json
"group": {
  "name": "s5p_yearly_terrascope_v2",
  "title": "…",
  "description": "…",
  "order": {"Gas": ["Methane (CH4)", "…"]},
  "citation": "VITO. (2026). Sentinel-5P Level-3 Yearly Products - V2: …",
  "source_url": "https://…"
}
```

Per-member values go on the member, as they already can: a member's fields
override `defaults`, and `other` is merged.

### Validation (`expand_dataset_group`)

These checks run on the merged members, alongside the existing ones and
before anything is written:

- `source_name`, `license`, `license_url` and `type` must be equal across
  members. Report each field that differs and the distinct values found.
- If members' `citation` values differ, `group.citation` is required.
- `group.citation` and `group.source_url`, if given, must be strings.
  They are copied into each member's `other.group` with the rest of the group
  metadata.

A missing value counts as a value: one member with a licence and one without
is an error.

## 2. Group endpoint (`DatasetGroupView`)

The fields that may vary are `variable_description`, `details`, `resolution`,
`citation` and `source_url`. For each one, across the visible members:

- **All equal:** shared as now.
- **Different:**
  - the shared value is the group override (`citation` and `source_url` only),
    otherwise `null`;
  - the field name is added to a new `varies: string[]`;
  - each entry in `members[]` gets that field's value.

`varies` is always present, and empty when nothing differs. Existing groups
(WorldPop, MODIS LST, GHSL) return `varies: []` and render exactly as today.

`resolution` is the serializer's formatted value, so the frontend shows it
with the same formatter it uses for one dataset.

## 3. Customize page

### Pure helpers (`frontend/src/lib/utils/datasetGroups.ts`)

- `varyingBy(detail, field)` returns the dimension the field varies along:
  the one dimension whose values each give a single value of the field. It
  returns `null` if no single dimension does that. With one dimension (all
  nine groups) that dimension is returned whenever the field varies.
- `valuesByDimension(detail, field, dim)` gives `{value: fieldValue}` for that
  dimension, in the dimension's order.
- `groupedList(map)` merges values that share a field value, for display:
  `NO2 0.02°; CH4, CO, HCHO 0.05°; SO2 0.125°`.

Unit-tested in `datasetGroups.test.ts`.

### Units

- `DimensionCard` takes an optional `hints: Record<value, string>`, shown as
  a muted second line under each checkbox label, for example "Temperature" over
  "degrees Celsius".
- `GroupOptions` passes the units as hints to the dimension that
  `varyingBy(detail, 'variable_description')` returns.
- `DatasetMetadata`'s "Units:" item reads:
  - `Units: vary by <Dimension>` when that dimension exists;
  - `Units: vary by dataset; see your download's documentation` when it doesn't;
  - unchanged when units don't vary.

### Resolution and processing notes

In "More metadata", a row whose field varies shows the per-value list from
`groupedList` instead of one value. Processing notes are long, so they are
listed one value per line (`<value>: <notes>`), and values with empty notes
are left out.

### Citation

When `citation` varies, "How to cite" shows `group.citation` followed by:

> Each dataset in this group has its own citation. Cite the specific datasets
> you use; each one's exact citation is in your download's documentation.

The copy button copies `group.citation`.

### Source link

When `source_url` varies and there is no `group.source_url`, the source name is
shown as plain text. This already happens when `source_url` is null.

### Dataset count on Customize

The list header reads "{filtered} of {total} datasets" and counts entries, so
a group counts as one dataset. The boundary page's coverage count
(`SelectStep`) counts every dataset, members included, so the two pages
disagree.

Fix: count datasets, not entries. A new pure helper,
`datasetCount(entries) = Σ entryDatasets(e).length`, is used for both numbers
in `DatasetSelector`. A group that matches a search or category counts all its
members, matching what the boundary page reports. Unit-tested.

## 4. The nine groups (geo-datasets)

Each group JSON sits in its dataset's folder and replaces that family's
standalone ingest JSONs, which are deleted, as for GHSL.

- Member `name`, `path`, `file_mask`, `file_extension`, `processing_options`
  and `mappings` are copied exactly from the current JSONs, so a
  `--metadata-only` ingest only adds `other.group` and the metadata changes
  below.
- Member titles stay as they are, except where noted.
- Each member keeps its current `description`, `details`, `tags`,
  `variable_description` and `other.resolution`.

| file | group.name | title | dimension: values (member) |
|---|---|---|---|
| `sentinel5p/yearly_group_ingest.json` | `s5p_yearly_terrascope_v2` | Atmospheric Composition, Yearly - Sentinel-5P (Terrascope V2) | Gas: Methane (CH4) (`s5p_ch4_…`), Carbon monoxide (CO), Formaldehyde (HCHO), Nitrogen dioxide (NO2), Sulfur dioxide (SO2) |
| `distance_to_gb_borders/group_ingest.json` | `dist_to_gb_borders` | Distance to Administrative Borders (geoBoundaries) | Boundary level: Country (ADM0), ADM1, ADM2 |
| `cru_ts/ingest/monthly_group_ingest.json` | `cru_ts_407_monthly` | Monthly Climate - CRU TS (v4.07) | Variable: Precipitation, Temperature |
| `cru_ts/ingest/yearly_group_ingest.json` | `cru_ts_407_yearly` | Yearly Climate - CRU TS (v4.07) | Variable: Precipitation, Temperature |
| `malaria_atlas_project/travel_time_to_healthcare_group_ingest.json` | `map_travel_time_to_healthcare_2020` | Travel Time to Healthcare Facilities (2019) | Travel mode: Motorized, Walking only |
| `globalwindatlas/group_ingest.json` | `globalwindatlas` | Wind Resource Potential (Global Wind Atlas) | Variable: Wind speed, Power density |
| `distance_to_coast/gshhg_group_ingest.json` | `gshhg_distance` | Distance to Coast and Water (GSHHG) | Feature: Coast, Coast, rivers and lakes |
| `gebco2026/group_ingest.json` | `gebco2026_terrain` | Terrain - GEBCO 2026 | Variable: Elevation, Slope |
| `srtm/group_ingest.json` | `srtm_terrain_500m` | Terrain - SRTM 500m | Variable: Elevation, Slope |

The GSHHG group JSON lives in `distance_to_coast/`. `distance_to_water/` keeps
its flow code, and its README points to the group file.

### Group descriptions

- **Sentinel-5P:** Yearly averages of five atmospheric gases from Sentinel-5P
  TROPOMI, 2019–2025, composited by VITO's Terrascope (version 2). Units and
  grid resolution differ by gas.
- **Borders:** Distance from each cell to the nearest administrative border
  at the chosen level, in meters, derived from geoBoundaries.
- **CRU monthly:** Monthly precipitation (mm) and mean temperature (°C) from
  the Climatic Research Unit's CRU TS v4.07, 1901–2022, at 0.5°.
- **CRU yearly:** Yearly means of monthly precipitation (mm) and temperature
  (°C) from CRU TS v4.07, 1901–2022, at 0.5°.
- **Healthcare:** Estimated travel time in minutes to the nearest healthcare
  facility in 2019, by motorized transport or walking only, from the Malaria
  Atlas Project.
- **Wind:** Wind speed and wind power density potential at 50 m height, from
  the Global Wind Atlas 2.0.
- **GSHHG:** Distance in meters to the coast (measured on land only), or to
  the nearest coast, river or lake. Derived from World Vector Shorelines,
  with rivers and lakes from World Data Bank 2.
- **GEBCO:** Elevation (m) and slope (degrees) from the GEBCO_2026 grid at
  15 arc-seconds (~450 m), including ocean bathymetry.
- **SRTM:** Elevation (m) and slope (degrees) from SRTM v4.1 (CGIAR-CSI) at
  500 m.

### Metadata changes

- **Sentinel-5P `group.citation`:** VITO. (2026). Sentinel-5P Level-3 Yearly
  Products - V2: CH4 (https://doi.org/10.71570/f75g-fw96), CO
  (https://doi.org/10.71570/hsp1-rq52), HCHO
  (https://doi.org/10.71570/c3r4-qk51), NO2
  (https://doi.org/10.71570/rd1j-qx89), SO2
  (https://doi.org/10.71570/brbk-2r88). Flemish Institute for Technological
  Research. Contains modified Copernicus Sentinel data processed by VITO.
  There is no `group.source_url`; each member keeps its DOI.
- **Wind:** one citation in `defaults`, the windspeed version (it has a space
  before the URL), used for both members.
- **Titles:** the elevation and slope titles get the source, because GEBCO and
  SRTM currently share titles:
  - "Physical Elevation (GEBCO 2026)" and "Ground Slope (GEBCO 2026)";
  - "Physical Elevation (SRTM 500m)" and "Ground Slope (SRTM 500m)".

## Testing

- **Backend** (`backend/datasets/tests/test_groups.py`):
  - validation errors for each must-match field, and for differing citations
    with no `group.citation`;
  - `group.citation` and `group.source_url` copied into `other.group`;
  - the endpoint's `varies` and per-member values, with group overrides;
  - an existing-style group returns `varies: []`.
- **Frontend:**
  - unit tests for `varyingBy`, `valuesByDimension`, `groupedList` and
    `datasetCount`;
  - `bun run check`.
- **Group JSONs:** each passes `expand_dataset_group` from this branch.
  Each member's fields that `--metadata-only` treats as structural match the
  current JSON, so there is no drift warning.

## Rollout

1. GeoQuery: this branch → PR → merge with a deploy marker → deploy.
2. geo-datasets: the nine group JSONs; the old standalone JSONs are deleted.
3. Prod, after the deploy, run by the user:
   `ingest_dataset --metadata-only <group json>` for each group.
   - Check each member's current `other` in prod first. A metadata-only ingest
     replaces `other`, so any key prod has beyond `resolution` must be carried
     into the JSON.
   - Ingesting before the deploy would work, but the pages would show the
     first member's units.

## Out of scope

- Grouping in the MCP, STAC or docs (unchanged from GEO-52).
- A group whose members differ in source name or licence.
- Sentinel-5P monthly CO and NO2, which are not in the public catalogue.
