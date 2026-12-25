"""Requests: extractions GeoQuery runs for you, and their files."""

from __future__ import annotations

import time
from pathlib import Path
from urllib.parse import urlsplit

import requests

from .errors import GeoQueryError, RequestFailed


class Preview:
    """What a request would involve, before anything is created."""

    def __init__(self, data: dict):
        self.data = data
        self.feature_count = data["feature_count"]
        self.task_count = data["task_count"]
        self.tasks_done = data["tasks_done"]
        self.warnings = data["warnings"]
        self.can_submit = data["can_submit"] and not self.warnings

    def __repr__(self):
        done = f"{self.tasks_done / self.task_count:.0%}" if self.task_count else "none"
        lines = [
            f"{self.task_count:,} extractions over {self.feature_count:,} features; {done} already done"
        ]
        lines += [
            f"  {d['name']}: {', '.join(d['extract_types'])} x {d['resource_count']} resources"
            for d in self.data["datasets"]
        ]
        lines += [f"  Warning: {w}" for w in self.warnings]
        if self.task_count > self.data["max_tasks"]:
            lines.append(f"  Over the limit of {self.data['max_tasks']:,} extractions")
        return "\n".join(lines)


class Request:
    def __init__(self, client, data: dict):
        self._client, self.info = client, data

    def __repr__(self):
        return f"<Request {self.info['name'] or 'unnamed'!r} {self.status} {self.id}>"

    @property
    def id(self) -> str:
        return self.info["id"]

    @property
    def status(self) -> str:
        return self.info["status"]

    @property
    def url(self) -> str:
        """The request's page on GeoQuery. Anyone with the link can open it."""
        return self.info["page_url"]

    def refresh(self) -> Request:
        self.info = self._client._api.call("GET", f"requests/{self.id}/")
        return self

    def wait(self, timeout: float | None = None, poll: float = 30, quiet: bool = False) -> Request:
        """Block until it completes. Large requests take hours: it's fine to stop
        waiting and come back with ``gq.request(id)``."""
        started, shown = time.monotonic(), None
        while True:
            self.refresh()
            line = f"{self.status}: {self.info['tasks_done']:,} of {self.info['task_count']:,}"
            if not quiet and line != shown:
                print(line)
                shown = line
            if self.status == "completed":
                return self
            if self.info["finished"]:
                raise RequestFailed(f"Request {self.id} failed. See {self.url}")
            if timeout is not None and time.monotonic() - started + poll > timeout:
                raise TimeoutError(f"Request {self.id} is still {self.status}.")
            time.sleep(poll)

    def _completed_url(self, name) -> str:
        if self.status != "completed":
            self.refresh()
        if self.status != "completed":
            raise GeoQueryError(f"Request {self.id} isn't finished: it's {self.status}.")
        url = self.info.get(name)
        if not url:
            raise GeoQueryError(f"Request {self.id} has no such file.")
        return url

    def download(self, folder=".", boundaries: bool = False) -> Path:
        """Save the results zip, or with ``boundaries=True`` the GeoPackage of
        its boundaries, and return the file's path."""
        url = self._completed_url("features_url" if boundaries else "download_url")
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"{self.id}{Path(urlsplit(url).path).suffix}"
        partial = target.with_name(target.name + ".part")
        # A plain call: the files are public, and mustn't be sent our token
        with requests.get(url, stream=True, timeout=self._client._api.timeout) as response:
            if not response.ok:
                raise GeoQueryError(f"Couldn't download {url} ({response.status_code}).")
            with partial.open("wb") as f:
                for chunk in response.iter_content(1 << 20):
                    f.write(chunk)
        partial.replace(target)
        return target

    def data(self, shape: str = "wide", geometry: bool = False):
        """The results as a DataFrame, or a GeoDataFrame with ``geometry=True``."""
        self._completed_url("page_url")
        return self._client._values({"request_id": self.id}, shape, geometry)

    def citations(self) -> str:
        return self._client._api.call("GET", "citations/", params={"request_id": self.id})["references"]
