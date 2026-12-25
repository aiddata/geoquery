---
description: "GeoQuery's public APIs: the Public API for datasets, boundaries, values and requests, the STAC API for catalog clients, and the stats API for GeoQuery's usage figures. Base URLs, rate limits and examples."
---

# API access

GeoQuery has APIs for finding its datasets and boundaries, reading values, requesting data, and showing its usage figures on your own site. They're free, and reading public data needs no account while they're in beta.

| API | Base URL | Reference |
|-----|----------|-----------|
| Public API | `https://geoquery.aiddata.wm.edu/api/public/v1/` | [Interactive docs](https://geoquery.aiddata.wm.edu/api/public/v1/docs/) |
| STAC API | `https://geoquery.aiddata.wm.edu/api/stac/v1/` | [Interactive docs](https://geoquery.aiddata.wm.edu/api/stac/v1/docs/) |

The STAC API allows 100 calls an hour from one address. The Public API's limits depend on whether you use a GeoQuery account, with an [API key](#api-keys) or by signing in:

| | No account | API key or signed in |
|---|---|---|
| Calls | 100 an hour | 2,000 an hour |
| Calls that read values | 20 an hour, 100 a day | Within the 2,000 |
| Values per call | 5,000 | 250,000 |
| Boundary sets per call | 1 | 500 |
| Features with geometry per call | 500 | 5,000 |
| Preview and submit requests | No | Yes, 60 submissions an hour |

Limits without an account are per address. With one they're per account, so all your keys share them. If you make too many calls, you'll get a `429` response; wait and try again.

## Public API

Datasets and boundary sets, in the same terms the application uses.

| Endpoint | What it gives |
|----------|---------------|
| `GET datasets/` | Every public dataset: title, description, type, source, license, citation, time span and extent |
| `GET datasets/{name}/` | One dataset, with its extract types and filters |
| `GET datasets/{name}/resources/` | Its files, usually one per year |
| `GET datasets/categories/` | The categories datasets are tagged with |
| `POST datasets/coverage/` | The datasets with data for the features you send, as `{"featureIds": [...]}` |
| `GET boundaries/autocomplete/?q=` | Boundary sets matching a search, such as `Ghana ADM2` |
| `GET boundaries/{name}/` | One boundary set, with the IDs of its features |
| `GET available/?boundaries=` | The datasets already extracted for these boundaries, so you can read them now |
| `GET data/?boundaries=&dataset=` | Those values, as JSON, CSV (`output=csv`) or GeoJSON (`output=geojson`) |
| `GET citations/?datasets=&boundaries=` | The references to publish with them |
| `POST requests/preview/` | How large a request would be, without creating it (needs an account) |
| `GET requests/`, `POST requests/` | Your requests, and a new one (needs an account) |
| `GET requests/{id}/` | A request's progress, and its files once it completes |
| `GET boundaries/presets/` | The [boundary presets](../../about/data/boundary-presets.md), such as "Africa ADM1" |
| `GET stats/`, `stats/timeseries/`, `stats/status/` | GeoQuery's usage figures (see [Stats](#stats)) |

For example, to find Ghana's boundary sets:

```bash
curl "https://geoquery.aiddata.wm.edu/api/public/v1/boundaries/autocomplete/?q=Ghana"
```

Or to open values straight from a spreadsheet, R or pandas:

```python
import pandas as pd

df = pd.read_csv(
    "https://geoquery.aiddata.wm.edu/api/public/v1/data/"
    "?boundaries=gB_57dcd43_KEN_ADM1&dataset=viirs_ntl_annual_v21_avg_masked&extract_type=mean&output=csv",
    storage_options={"User-Agent": "pandas"},  # Python's default name is refused
)
```

`data/` only returns values that are already extracted. For anything else, submit a request, on the [site](https://geoquery.aiddata.wm.edu) or from code. The [Python package](https://github.com/aiddata/geoquery/tree/main/clients/python) does the rest.

Errors come back as `{"error": {"code": 404, "message": "..."}}`.

### API keys

Create a key on your [account page](https://geoquery.aiddata.wm.edu/account), and send it with each call:

```bash
curl -H "Authorization: Api-Key $GEOQUERY_API_KEY" \
  "https://geoquery.aiddata.wm.edu/api/public/v1/me/"
```

A key acts as your account, so treat it like a password: keep it out of shared code and web pages, and revoke it on your account page if it gets out. It's shown only when you create it. It can only submit requests if you allow that when creating it, and it expires after a year unless you choose otherwise. A wrong, expired or revoked key gives a `401` response.

## STAC API

The same datasets as a [STAC](https://stacspec.org) catalog, for tools that read STAC, such as [pystac-client](https://pystac-client.readthedocs.io) and STAC Browser. Each dataset is a collection, and each of its time periods is an item. Boundary sets are grouped by source: each source, such as geoBoundaries v6, is one collection, and each of its boundary sets is an item.

```python
from pystac_client import Client

catalog = Client.open("https://geoquery.aiddata.wm.edu/api/stac/v1/")
for collection in catalog.get_collections():
    print(collection.id, collection.title)

# Every district-level boundary set
for item in catalog.search(query={"geoquery:level": {"eq": 2}}).items():
    print(item.id, item.properties["title"])
```

Search by area, time, collection or ID, sort the results, and search collections by keyword. CQL2 filters aren't supported. The catalog is for finding data: it has no files to download. To get values, submit a request on the [site](https://geoquery.aiddata.wm.edu).

## Stats

The figures on the [Usage and Status](system-status.md) page, for showing on your own site. Pages on any website can read them directly from the browser.

| Endpoint | What it gives | Refreshed |
|----------|---------------|-----------|
| `GET stats/` | Requests and results extracted, datasets and boundary sets available, people and organizations served, recent turnaround, and the most requested datasets and boundary sets | Every 30 minutes |
| `GET stats/timeseries/?period=month` | Requests and results extracted over time, per `day`, `month` or `year` | Every 30 minutes |
| `GET stats/status/` | Whether GeoQuery is `healthy`, `backlogged` or `delayed` right now | Each call |

```js
const res = await fetch("https://geoquery.aiddata.wm.edu/api/public/v1/stats/");
const stats = await res.json();
console.log(`${stats.requests.completed + stats.requests.earlier_versions} requests completed`);
```

The [interactive docs](https://geoquery.aiddata.wm.edu/api/public/v1/docs/) describe every field. These figures are aggregate counts and never identify anyone.

## AI assistants

We're building a way for AI assistants to work with GeoQuery directly: finding boundaries and datasets, reading values that are already processed, and preparing requests, all from a chat. It uses the [Model Context Protocol](https://modelcontextprotocol.io/) (MCP), an open standard that assistants such as Claude support. It isn't available to the public yet. This section will cover how to connect an assistant once it is, and we'll announce it on [Updates](../../updates/index.md).

## Examples

The [tutorials](tutorials/index.md) include notebooks that walk through each API with Python.
