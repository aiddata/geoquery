# geoquery-client

[GeoQuery](https://prod.geoquery.org) from Python: find datasets and boundaries, read values that are already extracted, request the ones that aren't, and map the results.

> **In beta, and not on PyPI yet.** Install it from GitHub; what it can do may still change.

```bash
pip install "geoquery-client[all] @ git+https://github.com/aiddata/geoquery#subdirectory=clients/python"
```

It needs Python 3.11 or newer. Instead of `[all]`, choose `[geo]`, `[viz]` or `[stac]`, or none for tables only.

## Read and map values

You can try this without an account, within [tighter limits](#limits).

```python
from geoquery_client import GeoQuery, viz

gq = GeoQuery()

gq.search_boundaries("Kenya ADM1")        # which boundaries?
gq.search_datasets("nighttime lights")    # which datasets?
gq.available("gB_57dcd43_KEN_ADM1")       # what can be read right now?

df = gq.data("gB_57dcd43_KEN_ADM1", "viirs_ntl_annual_v21_avg_masked", "mean", years=[2015, 2020])
df.attrs["columns"]                       # units, and gaps in each column

gdf = gq.data("gB_57dcd43_KEN_ADM1", "viirs_ntl_annual_v21_avg_masked", "mean", years=2020, geometry=True)
viz.map(gdf)

long = gq.data("gB_57dcd43_KEN_ADM1", "viirs_ntl_annual_v21_avg_masked", "mean", shape="long")
viz.trend(long, ["Nairobi", "Mombasa"])

print(gq.citations("viirs_ntl_annual_v21_avg_masked", "gB_57dcd43_KEN_ADM1"))
```

An empty cell can mean two things, and `df.attrs["columns"]` tells them apart: `unprocessed_features` haven't been extracted, so a request would fill them; `no_value_features` have been, and the source has nothing there.

## Request data

```python
gq.login()   # approve a code in your browser; remembered afterwards

datasets = {"name": "viirs_ntl_annual_v21_avg_masked", "extract_types": ["mean"], "years": [2015, 2020]}
gq.preview("gB_57dcd43_KEN_ADM2", datasets)    # how big is it? creates nothing

request = gq.submit("Kenya nighttime lights", "gB_57dcd43_KEN_ADM2", datasets)
request.wait()                            # or later: gq.request("<id>")
request.download("results/")
df = request.data()
```

A request's results get a permanent page that anyone with the link can open.

`login()` stores tokens in `~/.config/geoquery/credentials.json`, readable only by you. `logout()` removes and revokes them.

## Use an API key

For scripts that run on their own, such as scheduled jobs and CI, create a key on your [account page](https://prod.geoquery.org/account) and set it in the environment:

```bash
export GEOQUERY_API_KEY="gqk_..."
```

`GeoQuery()` then uses it, with no `login()`. You can also pass `GeoQuery(api_key=...)`, but keep keys out of code you share. A key can only submit requests if you allowed that when you created it.

## Limits

GeoQuery sets these, and may change them. An account raises them, by signing in or with an API key; all your keys share one allowance.

| | No account | API key or signed in |
|---|---|---|
| Calls | 100 an hour | 2,000 an hour |
| Calls that read values | 20 an hour, 100 a day | Within the 2,000 |
| Values per call | 5,000 | 250,000 |
| Boundary sets per call | 1 | 500 |
| Features with geometry per call | 500 | 5,000 |
| Preview and submit requests | No | Yes, 60 submissions an hour |

For more than one call can read, submit a request.

## Use other STAC tools

```python
catalog = gq.stac()   # a pystac-client Client
catalog.search(query={"geoquery:country": {"eq": "KEN"}})
```

## Settings

| Variable | |
|---|---|
| `GEOQUERY_URL` | Another GeoQuery server |
| `GEOQUERY_API_KEY` | An API key to use instead of the saved sign-in |
| `GEOQUERY_TOKEN` | An OAuth access token to use instead; they last an hour, so prefer a key |
| `GEOQUERY_CREDENTIALS` | Where to keep the saved sign-in |

Errors derive from `GeoQueryError`: `NotFound`, `RateLimited` (with `retry_after`), `LoginRequired`, `RequestFailed`, `Unsupported`, and `ApiError` for anything else GeoQuery refuses.

## Develop

```bash
uv sync
uv run pytest
```
