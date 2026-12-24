"""Calls to the public API: authorization, retries and errors."""

from __future__ import annotations

import time
from urllib.parse import urlsplit

import requests

from .errors import ApiError, LoginRequired, NotFound, RateLimited, Unsupported

_LOCAL = {"localhost", "127.0.0.1", "::1"}
# Wait out a rate limit this long; past it, tell the caller instead
_MAX_WAIT = 60


def clean_server(url: str) -> str:
    parts = urlsplit(url if "//" in url else f"https://{url}")
    if parts.scheme != "https" and parts.hostname not in _LOCAL:
        raise ValueError(f"GeoQuery's address must use https: {url}")
    return f"{parts.scheme}://{parts.netloc}"


def _message(body, response) -> str:
    message = body.get("error", {}).get("message") if isinstance(body, dict) else None
    if isinstance(message, dict):
        message = "; ".join(
            f"{k}: {' '.join(map(str, v)) if isinstance(v, list) else v}" for k, v in message.items()
        )
    elif isinstance(message, list):
        message = " ".join(map(str, message))
    return str(message) if message else f"GeoQuery answered {response.status_code}."


class Api:
    def __init__(self, server, session, fixed, timeout, user_agent):
        # fixed: an Authorization header to use instead of the saved sign-in
        self.server, self.session, self.fixed = server, session, fixed
        self.timeout = timeout
        self.http = requests.Session()
        self.http.headers["User-Agent"] = user_agent

    @property
    def uses_key(self) -> bool:
        return bool(self.fixed) and self.fixed.startswith("Api-Key ")

    def _authorization(self, renew=False) -> dict:
        # Set per call, never on the session: downloads come from elsewhere
        if self.fixed:
            return {"Authorization": self.fixed}
        token = self.session.token(renew)
        return {"Authorization": f"Bearer {token}"} if token else {}

    def call(self, method, path, *, params=None, json=None, raw=False):
        url = f"{self.server}/api/public/v1/{path}"
        headers = self._authorization()
        renewed = False
        for attempt in range(4):
            last = attempt == 3
            response = self.http.request(
                method, url, params=params, json=json, headers=headers, timeout=self.timeout
            )
            if response.status_code == 401 and headers and not self.fixed and not renewed:
                headers, renewed = self._authorization(renew=True), True
                continue
            # Only reads are repeated: a request that timed out at a proxy may
            # still have been created
            if response.status_code in (502, 503, 504) and method == "GET" and not last:
                time.sleep(2**attempt)
                continue
            if response.status_code == 429 and not last:
                wait = _seconds(response.headers.get("Retry-After"))
                if wait is not None and wait <= _MAX_WAIT:
                    time.sleep(wait)
                    continue
            break
        if response.ok:
            return response.text if raw else response.json()
        self._raise(response, path)

    def _raise(self, response, path):
        try:
            body = response.json()
        except ValueError:
            body = None
        message = _message(body, response)
        if response.status_code == 401:
            if self.fixed:
                what = "API key" if self.uses_key else "token"
                raise LoginRequired(f"GeoQuery refused your {what}: {message}")
            raise LoginRequired("Sign in first, with login(), or use an API key.")
        if response.status_code == 429:
            raise RateLimited(message, _seconds(response.headers.get("Retry-After")))
        if response.status_code == 404:
            if body is None:
                # GeoQuery's own 404s are JSON; a page means there's no such route
                raise Unsupported(f"{self.server} doesn't have {path} yet.")
            raise NotFound(message, 404)
        raise ApiError(message, response.status_code)


def _seconds(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
