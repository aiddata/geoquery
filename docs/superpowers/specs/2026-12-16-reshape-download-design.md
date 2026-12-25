# Reshaped results downloads (GEO-182): design

## Goal
A request's results CSV is **wide**: one row per boundary feature, and one column per dataset, period and measure (for example `esa_lc_2015.mean`, `esa_lc_2020.mean`, `viirs_2015.sum`). The year exists only inside a column name, so time-series analysis starts with a manual reshape.

The download page will offer two reshaped versions of the same results, produced on the server as the file downloads:

- **Long:** one row per value. The columns are the feature fields, then `dataset, date, measure, value`.
- **Panel:** one row per feature per date. The columns are the feature fields, then `date`, then one column per `<dataset>.<measure>`. This is the shape used for panel regressions in Stata, R and pandas.

## Decisions (user)
- Offer both shapes.
- In the panel, **undated values repeat on every row** of their feature, like a time-invariant covariate.
- **Stream on request.** Nothing is stored. Each click recomputes the file from `<id>_results.csv`, so it works for every completed request, old ones included.
- Add a section to the user docs, with pandas, R and Stata snippets.

## Context (checked 2026-12-16, main at 5f207749)
- **Results CSV:** `_build_output` (`backend/analytics/management/commands/manage_user_requests.py`) writes `requests/<id>/<id>_results.csv` next to `<id>.zip`. It writes one row per `(feature_collection, geom_id)`, so a streaming reshape needs only one input row at a time.
- **Feature columns:** `feature_collection`, `geom_id` and `boundary.<attr>`.
- **Value columns** (`analytics/tasks/merge.py`) are `<prefix>.<result>`. The prefix takes one of three forms:
  - a raster `DatasetResource.name`, for example `esa_lc_2015`;
  - a named feature-dataset version from `request.data["datasets"][i]["name"]` (`feature_column_names`);
  - in older requests, `<dataset>_<outcome>`.
- **Result names:**
  - a processing option's short name, for example `mean`;
  - for filter-and-aggregate datasets, `<short_name>`, or `<short_name>_<label>` when a categorical filter is non-aggregate. There is one label per selected value, joined with `_` when there are several such filters.
- **Dates:** `DatasetResource.temporal` is a datetime and `Dataset.temporal_type` gives its precision. `backend/mcp_server/data/tidy.py` already dates columns this way, falling back to the year in the resource name.
- **Download page:** `frontend/src/routes/requests/[id=uuid]/+page.svelte` already shows Download Results, Download GeoPackage, Visualize Data and the notebook export links. The export links point at an API endpoint, as the new links will.
- **Serving:** the backend runs on uvicorn (ASGI). `/api` is proxied to the backend (`aiddata/helm-charts`, `charts/geoquery/values.yaml` `backendPaths`).

## Design

### 1. `backend/analytics/reshape.py` (pure, no Django, no I/O)
- `ValueColumn(column, dataset, date, measure)`. `date` is a string (`"2015"`, `"2015-03"`, `"2015-03-16"`) or `None` for undated.
- `Layout(feature_columns, value_columns, dates)`:
  - `feature_columns` keeps header order;
  - `dates` is the sorted union of the non-null dates;
  - `series` is the ordered list of distinct `(dataset, measure)` pairs.
- `make_layout(header, info: dict[str, ValueColumn]) -> Layout`. A header column is a value column if `info` has it, and a feature column otherwise.
- `long_header(layout)` / `long_rows(row: dict, layout) -> Iterator[list]`:
  - one output row per value column whose cell is non-empty;
  - the output is `[*feature values, dataset, date or "", measure, value]`;
  - empty cells (nodata) produce no row.
- `panel_header(layout)` / `panel_rows(row, layout) -> Iterator[list]`:
  - one output row per date in `layout.dates`: `[*feature values, date, *series values]`;
  - each series cell is that series' value at that date, or "" if there is none;
  - undated series repeat on every row;
  - with no dates at all, there is one row per feature with `date` empty.
- **Duplicates:** if two value columns map to the same `(dataset, date, measure)`, `make_layout` raises `ValueError`. The panel would otherwise drop a value without saying so. The long shape is unaffected, but the check runs for both so the problem surfaces.
- **Mixed precision:** a panel mixing `2015` and `2015-03` keeps them as different dates. That is correct but sparse, and the docs say so.

### 2. `backend/analytics/reshape_columns.py`: `column_info(request, header) -> dict[str, ValueColumn]` (reads the database)
- **Raster prefixes:** resource rows are looked up by name, narrowed to the request's datasets (as `tidy.column_years` does).
  - `dataset` is the dataset name;
  - `date` is `temporal` formatted to the dataset's `temporal_type`: year gives `%Y`, month gives `%Y-%m`, anything else gives `%Y-%m-%d`. If `temporal` is empty, the date falls back to the year in the resource name (the shared `_year_from_text`, moved from `tidy.py` to a common place and imported by both);
  - `measure` is the result name.
- **Feature-dataset prefixes:** a named version or `<dataset>_<outcome>`.
  - `dataset` is the prefix.
  - If that version's kwargs have exactly one non-aggregate categorical filter, and it is named `year`, the trailing `_<year>` of the result becomes `date` and is stripped from `measure`.
  - Otherwise `date` is `None` and `measure` is the full result name. This covers LandMark's `kind` split and multi-filter combinations.
- **Unmatched columns:** a column that matches neither form becomes `ValueColumn(dataset=prefix, date=None, measure=result)`. The reshape never fails on an unknown column.

### 3. Endpoint: `GET /api/analytics/requests/<uuid>/reshape/?shape=long|panel`
- **Route:** `backend/analytics/urls.py`, next to `request-detail`. The view is the function `request_reshape`, which returns an async iterator so Django streams it under ASGI instead of collecting a sync iterator into a list. Access is the same as `RequestDetailView` (`AllowAny`, by id).
- **Errors:**
  - 404 if the request doesn't exist, isn't completed, or `<id>_results.csv` is missing;
  - 400 for any `shape` other than `long` or `panel`.
- **Response:** a `StreamingHttpResponse` with `content_type="text/csv"` and `Content-Disposition: attachment; filename="<id>_results_<shape>.csv"`.
  - The view reads the CSV with `csv.DictReader` (header first, then `column_info`).
  - It writes rows through `csv.writer` into a small buffer, yielding about 64 KB at a time.
  - Any error found before streaming starts returns a status code. A `ValueError` from duplicate columns returns a 409 with a message saying the request can't be reshaped as a panel.
- **Proxy:** no chart change is needed. nginx's `proxy_read_timeout` limits the gap between two successive reads from the backend, not the whole response. A stream that keeps yielding chunks is never cut off, however large the file. The first chunk (the header) is sent before any rows are read.

### 4. Download page
In `frontend/src/routes/requests/[id=uuid]/+page.svelte`, inside the "ready to download" alert and under the existing buttons:
- A row labelled **Reshape results** with two outline buttons, **Long CSV** and **Panel CSV**, linking to `/api/analytics/requests/<id>/reshape/?shape=long` and `?shape=panel`. They are plain `href`s, so the browser handles the download.
- One help line: "Long: one row per value. Panel: one row per feature per year or month, with a column per dataset measure."
- They appear only when `request.download_url` is set, and never for legacy requests, which use a different page.

### 5. Docs
Add a "Reshaped downloads" section to `docs/docs/using-geoquery/results.md` with:
- what each shape is, with a three-row sample of each;
- how dates are worked out, that undated values repeat in the panel, and that mixed yearly and monthly datasets sit on separate rows;
- snippets to load the panel and declare it as a panel: pandas (`set_index(["geom_id", "date"])`), R (`read.csv` plus `plm::pdata.frame(..., index = c("geom_id", "date"))`) and Stata (`import delimited`, `xtset`, encoding `date` where needed).

### 6. Tests
- **`analytics/tests/test_reshape.py`** (SimpleTestCase) covers:
  - long: empty cells are skipped and feature columns keep their order;
  - panel: the date union, undated values repeating, the no-dates case, and mixed precision;
  - duplicate mapping raising `ValueError`.
- **`analytics/tests/test_reshape_columns.py`** (database) covers:
  - raster columns dated from `temporal` at year and month precision;
  - the resource-name fallback;
  - a feature version with a non-aggregate year filter;
  - a non-year split staying in the measure;
  - an unknown column.
- **`analytics/tests/test_reshape_view.py`** (database) uses a temporary results CSV under a temporary requests dir:
  - 404 for missing, incomplete and absent-CSV requests;
  - 400 for a bad shape;
  - both shapes streamed, checking the headers, filename and rows.
- **Frontend:** the existing page test, if there is one, also checks the two links. Otherwise they are checked manually.

## Out of scope
- Storing or caching reshaped files.
- Reshaping legacy requests.
- Reshaping inside the zip.
- Aggregating monthly values to years.
- Choosing columns or filtering rows before download.
