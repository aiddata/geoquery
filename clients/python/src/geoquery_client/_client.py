from __future__ import annotations

import os
import re

import pandas as pd

from ._auth import CredentialStore, Session
from ._http import Api, clean_server
from ._requests import Preview, Request
from .errors import GeoQueryError

# Will become https://geoquery.org. Saved sign-ins are kept per address, so
# people sign in again after that; API keys carry on working.
DEFAULT_SERVER = "https://prod.geoquery.org"

_DATASET_COLUMNS = ["name", "title", "type", "tags", "start", "end", "source", "license", "description"]
_BOUNDARY_COLUMNS = ["name", "title", "level", "group", "source", "license"]


def _need(module: str, extra: str):
    try:
        return __import__(module)
    except ImportError:
        raise ImportError(
            f"This needs {module}: pip install 'geoquery-client[{extra}]'"
        ) from None


def _list(value) -> list:
    if value is None:
        return []
    return [value] if isinstance(value, (str, int)) else list(value)


def _csv(value) -> str | None:
    return ",".join(str(v) for v in _list(value)) or None


def _specs(datasets) -> list[dict]:
    """Dataset specs from a name, a spec, or a list of either."""
    if isinstance(datasets, (str, dict)):
        datasets = [datasets]
    specs = []
    for item in datasets:
        spec = {"name": item} if isinstance(item, str) else dict(item)
        if "name" not in spec:
            raise ValueError(f"A dataset needs a name: {item!r}")
        for key in ("extract_types", "years", "resources"):
            if key in spec:
                spec[key] = _list(spec[key])
        unknown = set(spec) - {"name", "extract_types", "years", "resources", "options", "column_name"}
        if unknown:
            raise ValueError(f"Unknown in a dataset: {', '.join(sorted(unknown))}")
        specs.append(spec)
    return specs


class GeoQuery:
    """A connection to GeoQuery.

    You can search, and read small amounts of public data, without an account.
    ``login()`` once to read more, submit requests and see data shared with
    you; it's remembered after that.

    Scripts that run on their own should use an API key from your account page
    instead, as ``GEOQUERY_API_KEY`` or ``api_key``. ``GEOQUERY_URL`` or
    ``server`` picks another server.
    """

    def __init__(self, server=None, *, api_key=None, token=None, credentials=None, timeout=120):
        from . import __version__

        if api_key and token:
            raise ValueError("Give api_key or token, not both.")
        if not api_key and not token:
            api_key = os.environ.get("GEOQUERY_API_KEY")
            token = os.environ.get("GEOQUERY_TOKEN")
        fixed = f"Api-Key {api_key.strip()}" if api_key else f"Bearer {token}" if token else None

        self.server = clean_server(server or os.environ.get("GEOQUERY_URL") or DEFAULT_SERVER)
        self._session = Session(self.server, CredentialStore(credentials), timeout)
        self._api = Api(
            self.server,
            self._session,
            fixed,
            timeout,
            f"geoquery-client/{__version__}",
        )

    def __repr__(self):
        if self._api.fixed:
            how = "with an API key" if self._api.uses_key else "with a token"
        else:
            how = "signed in" if self._session.signed_in else "signed out"
        return f"<GeoQuery {self.server}, {how}>"

    # ── Account ──────────────────────────────────────────────────────────────

    def login(self, open_browser: bool = True) -> dict:
        """Sign in by approving a code in your browser. Returns your account.

        Not needed with an API key, which is used instead of a sign-in.
        """
        if not self._api.fixed:
            self._session.login(open_browser)
        account = self.me()
        using = " with your API key" if self._api.uses_key else ""
        print(f"Signed in{using} as {account['email'] or account['username']}")
        return account

    def logout(self) -> None:
        self._session.logout()

    def me(self) -> dict:
        return self._api.call("GET", "me/")

    # ── Finding data ─────────────────────────────────────────────────────────

    def search_datasets(self, query: str = "", type: str | None = None, tag: str | None = None):
        """Datasets matching every word of ``query``, best matches first."""
        words = re.findall(r"\w+", query.lower())
        rows = []
        for d in self._api.call("GET", "datasets/"):
            tags = d["tags"] or []
            if (type and d["type"] != type) or (tag and tag not in tags):
                continue
            telling = f"{d['name']} {d['title']} {' '.join(tags)}".lower()
            rest = f"{d['description']} {d['source_name']}".lower()
            if not all(w in telling or w in rest for w in words):
                continue
            rows.append(
                {
                    "name": d["name"],
                    "title": d["title"],
                    "type": d["type"],
                    "tags": tags,
                    "start": (d["temporal_start"] or "")[:4] or None,
                    "end": (d["temporal_end"] or "")[:4] or None,
                    "source": d["source_name"],
                    "license": d["license"],
                    "description": d["description"],
                    "_score": sum(w in telling for w in words),
                }
            )
        rows.sort(key=lambda r: (-r["_score"], r["title"] or r["name"]))
        return pd.DataFrame(rows, columns=_DATASET_COLUMNS)

    def dataset(self, name: str) -> dict:
        """Everything recorded about a dataset, with its extract types and filters."""
        return self._api.call("GET", f"datasets/{name}/")

    def resources(self, dataset: str):
        """A dataset's files, usually one per year."""
        rows = self._api.call("GET", f"datasets/{dataset}/resources/")
        return pd.DataFrame(rows, columns=["name", "label", "temporal", "year"])

    def search_boundaries(self, query: str = "", limit: int = 20):
        """Boundary sets matching a search such as "Kenya ADM1"."""
        found = self._api.call("GET", "boundaries/autocomplete/", params={"q": query, "limit": limit})
        return pd.DataFrame(
            [
                {
                    "name": b["name"],
                    "title": b["title"],
                    "level": b["group_level"],
                    "group": b["group_title"] or b["group_name"],
                    "source": b["source_name"],
                    "license": b["license"],
                }
                for b in found
            ],
            columns=_BOUNDARY_COLUMNS,
        )

    def boundary(self, name: str) -> dict:
        """Everything recorded about a boundary set, with its feature ids."""
        return self._api.call("GET", f"boundaries/{name}/")

    # ── Reading values ───────────────────────────────────────────────────────

    def available(self, boundaries):
        """Datasets already extracted for these boundaries, so readable now."""
        body = self._api.call("GET", "available/", params={"boundaries": _csv(boundaries)})
        rows = [
            {
                "name": d["name"],
                "title": d["title"],
                "extract_types": [e["name"] for e in d["extract_types"]],
                "resources": d["resource_count"],
                "coverage": d["coverage_fraction"],
            }
            for d in body["datasets"]
        ]
        return pd.DataFrame(rows, columns=["name", "title", "extract_types", "resources", "coverage"])

    def data(
        self, boundaries, dataset: str, extract_type: str | None = None, *,
        years=None, resources=None, formula: str | None = None,
        shape: str = "wide", geometry: bool = False,
    ):
        """Values already extracted for some boundaries, at once.

        ``shape="long"`` gives a row per feature and year. ``geometry=True``
        gives a GeoDataFrame, ready to map. The columns' units and the sources
        to credit are in ``df.attrs["columns"]`` and ``df.attrs["attribution"]``.
        """
        return self._values(
            {
                "boundaries": _csv(boundaries), "dataset": dataset, "extract_type": extract_type,
                "years": _csv(years), "resources": _csv(resources), "formula": formula,
            },
            shape,
            geometry,
        )

    def _values(self, params, shape, geometry):
        params = {k: v for k, v in params.items() if v is not None}
        if geometry:
            if shape != "wide":
                raise ValueError("geometry=True needs shape='wide'")
            gpd = _need("geopandas", "geo")
            body = self._api.call("GET", "data/", params={**params, "output": "geojson"})
            names = [c["name"] for c in body["columns"]]
            df = _frame(gpd, body["features"], ["feature_id", "name", "boundary", *names])
        else:
            body = self._api.call("GET", "data/", params={**params, "shape": shape})
            df = pd.DataFrame(body["rows"])
            if shape == "long" and "year" in df:
                df["year"] = df["year"].astype("Int64")
        df.attrs["columns"] = {c["name"]: c for c in body["columns"]}
        df.attrs["attribution"] = body["attribution"]
        return df

    def citations(self, datasets=None, boundaries=None) -> str:
        """The references to publish with this data."""
        params = {"datasets": _csv(datasets), "boundaries": _csv(boundaries)}
        body = self._api.call("GET", "citations/", params={k: v for k, v in params.items() if v})
        return body["references"]

    # ── Requests ─────────────────────────────────────────────────────────────

    def preview(self, boundaries, datasets, feature_ids=None) -> Preview:
        """What a request would involve. Creates nothing. Needs an account.

        ``datasets`` is a name, or a dict such as ``{"name": "esa_landcover",
        "extract_types": ["mean"], "years": [2015]}``, or a list of either.
        """
        return Preview(
            self._api.call("POST", "requests/preview/", json=self._selection(boundaries, datasets, feature_ids))
        )

    def submit(self, name: str, boundaries, datasets, feature_ids=None) -> Request:
        """Create a request. It starts at once, and its results get a permanent
        page that anyone with the link can open. Needs an account, and an API
        key only works if it was created to allow submitting."""
        body = {"name": name, **self._selection(boundaries, datasets, feature_ids)}
        return Request(self, self._api.call("POST", "requests/", json=body))

    @staticmethod
    def _selection(boundaries, datasets, feature_ids) -> dict:
        ids = [int(i) for i in _list(feature_ids)]
        if feature_ids is not None and not ids:
            # An empty list would mean every feature
            raise GeoQueryError("feature_ids is empty.")
        return {"boundaries": _list(boundaries), "datasets": _specs(datasets), "feature_ids": ids}

    def request(self, id) -> Request:
        return Request(self, self._api.call("GET", f"requests/{id}/"))

    def requests(self, limit: int = 20) -> list[Request]:
        """Your requests, newest first."""
        body = self._api.call("GET", "requests/", params={"limit": limit})
        return [Request(self, r) for r in body["requests"]]

    # ── Other tools ──────────────────────────────────────────────────────────

    def stac(self):
        """The catalog as a pystac-client ``Client``."""
        _need("pystac_client", "stac")
        from pystac_client import Client

        return Client.open(f"{self.server}/api/stac/v1/")


def _frame(gpd, features, columns):
    if not features:
        return gpd.GeoDataFrame({c: [] for c in columns}, geometry=[], crs=4326)
    return gpd.GeoDataFrame.from_features(features, columns=[*columns, "geometry"], crs=4326)
