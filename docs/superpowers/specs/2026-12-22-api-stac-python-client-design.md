# Public API, STAC and a Python package: design

Status: draft for review. The API, STAC and package changes below are built, as separate pull requests. Portolan was assessed and set aside.

## Goal

People should be able to do in code what they can do on the site: find data, read it, request it, map it and cite it. Existing geospatial tools should work with GeoQuery's catalog without special handling.

## Where it stood (checked against production, 2026-12-22)

**Public API:** described datasets and boundaries, but had no values, geometry, extract types, requests or sign-in.

**STAC API:** opened in `pystac-client`, with these problems:

| Problem | Effect |
|---|---|
| Search had no paging | At most 1,000 of 5,295 items reachable by search; 100 by default |
| `ids` and `intersects` ignored | A search for one item returned everything |
| `collections=a&collections=b` kept only `b` | Wrong results, no error |
| Licenses that aren't SPDX | 5 of 83 collections failed validation |
| A yearly file dated only January 1 | A search for June 2015 missed 2015 |
| No collection search, sort, fields or property filters | Clients downloaded everything and filtered locally, or failed |

## What this adds

### STAC API

Fixes for every row above, and STAC 1.1.0. An unsupported CQL2 `filter` is now an error, because ignoring one returns the whole catalog as if it matched.

Licenses with no SPDX identifier become `other`, STAC 1.1's value for them, with the source's wording kept in `geoquery:license`.

**The catalog is for search only** (decided 2026-12-22). Items have no assets, on purpose: GeoQuery doesn't redistribute source data or boundaries through it. Each item links to the site, and each dataset collection to its API record.

### Public API

`available/`, `data/`, `citations/`, `me/`, `requests/`, `requests/preview/` and `datasets/{name}/resources/`, and more detail on `datasets/{name}/`.

- **No new rules.** Values come from the code behind the MCP server, and requests from the code behind the site's submit button.
- **`data/` never computes.** It reads finished extracts, up to a limit per call. Everything else is a request.
- **No endpoint for boundaries alone** (decided 2026-12-22). Values can come with simplified geometry, for maps (`output=geojson`).
- **Submitting is stricter than on the site.** Anything that can't be extracted is an error, not a warning, because a script won't read a warning.

### Limits

Signed-out callers can try things out; real use needs an account (decided 2026-12-22). The server enforces this, so it holds for any client. The numbers are a starting point: each has an environment variable, and a value in the Helm chart.

| | No account | API key or signed in |
|---|---|---|
| Calls | 100 an hour | 2,000 an hour |
| Calls that read values | 20 an hour, 100 a day | Within the 2,000 |
| Values per call | 5,000 | 250,000 |
| Boundary sets per call | 1 | 500 |
| Features with geometry per call | 500 | 5,000 |
| Preview and submit requests | No | Yes, 60 submissions an hour |

### API keys

For scripts that run on their own. People make them on the account page.

- **A key is the account.** Same access, same limits, one shared allowance. There are no separate tiers to manage.
- **Read-only unless asked.** Submitting is a choice made when the key is created. Keys expire after a year by default, or after 30 or 90 days, or never.
- **Shown once, stored as a hash.** The first ten characters are kept to recognize it by. Keys start with `gqk_`, so secret scanners can spot them.
- **Only the website's session can make or revoke one**, so a leaked key can't make another.
- **A bad key is an error**, not a signed-out caller. A revoked key shouldn't look like missing data.

Revoking deletes the row. If we ever need a history of revoked keys, that would have to change.

### Sign-in

GeoQuery's existing OpenID provider, with OAuth's device flow: the package shows a code, and you approve it in a browser. It works in a notebook or over SSH, and needs no secret in the package. Two scopes: `geoquery.read` and `geoquery.submit`.

It needs **django-allauth 65.23.3**. With the 65.21.1 now in the lockfile, the device flow fails with a server error, because that release lacks a method its own OAuth library calls.

### Python package

`clients/python/`, distribution `geoquery-client`, import `geoquery_client`. Base install is `pandas` and `requests`; `[geo]`, `[viz]` and `[stac]` add the rest. See its README.

It is its own project, not a member of the uv workspace: the backend image installs from the workspace lockfile, and shouldn't change when the package does.

## Tool support

| Tool | Status |
|---|---|
| `pystac-client`, `pystac` | Tested: paging, every search option over GET and POST, validation, no warnings |
| pandas, R, Excel | `data/?output=csv` is a plain URL. Tested as CSV only |
| GeoPandas | Tested, through the package |
| QGIS | Its source accepts STAC 1.1.0 (3.40 onward). **Not tested in the application** |
| STAC Browser | CORS and paging are in place. **Not tested** |
| `rio-tiler`, `stackstac`, `odc-stac` | Not applicable: they open raster files, and the catalog is for search only |

## Portolan: set aside

[Portolan](https://github.com/portolan-sdi/portolan-spec) (read at commit `60ce97f`) is a convention for publishing geospatial data as static files: a STAC catalog beside GeoParquet, COGs and tables on object storage. It exists to distribute data. GeoQuery's STAC catalog exists to help people find datasets, and the only data we want to distribute for now is extracted values. So it doesn't fit, and neither do STAC assets: the values are tables keyed by feature ID, which STAC describes poorly.

### Distributing extracted values instead

1. **Now:** the API's `data/` and finished requests.
2. **If people want bulk access:** Parquet files, one per dataset and boundary level, only where every feature is extracted, with citation and license alongside. DuckDB, pandas and R read them from a URL. This needs hosting, and a license check for each dataset.
3. **For citing:** deposit a finished request in a repository such as Zenodo for a DOI.

Files made for option 2 could be wrapped in a Portolan catalog later without redoing them.

## Not done, in suggested order

1. **CQL2 filters.** `query` covers today's needs.
2. **Requests with your own boundaries** (uploads) from the API.
3. **An R package**, or an example, given the audience.

## Before this can go live

1. The chart must pass the limits through and run `ensure_api_oidc_client` in the migration Job. API keys don't need the second part; `login()` does.
2. Clients should use `prod.geoquery.org`, which is production's address and its sign-in issuer. When production moves to `geoquery.org`, change the chart's `django.baseUrl` and the package's `DEFAULT_SERVER` together. People signed in from Python will need to sign in again. API keys keep working.
3. Set `NUM_PROXIES` to match production, so limits count each caller's own address.
4. Consider raising the STAC API's limit of 100 calls an hour. Reading the whole STAC catalog 100 items at a time takes 53.

## Decisions needed

1. Is one approval enough for both reading and submitting when signing in from Python? The draft asks for both at once. API keys separate them.

Decided 2026-12-22: the name `geoquery-client`; it lives in this repository for now and moves to its own around its first PyPI release; the limits above as a starting point.
