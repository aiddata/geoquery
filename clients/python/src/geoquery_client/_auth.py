"""Signing in with a GeoQuery account, by OAuth's device flow (RFC 8628).

You approve a short code in a browser, on any device, so it works the same in a
notebook, over SSH or on a laptop, and this package never sees a password.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
import webbrowser
from pathlib import Path
from urllib.parse import urlsplit

import requests

from .errors import LoginError, LoginRequired

CLIENT_ID = "geoquery-python"
SCOPE = "openid geoquery.read geoquery.submit"
DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"
# Renew this long before expiry, so a token can't lapse on its way to the server
_MARGIN = 60


def default_path() -> Path:
    if os.environ.get("GEOQUERY_CREDENTIALS"):
        return Path(os.environ["GEOQUERY_CREDENTIALS"])
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "geoquery" / "credentials.json"


class CredentialStore:
    """Tokens in one file only its owner can read, keyed by server."""

    def __init__(self, path=None):
        self.path = Path(path) if path else default_path()

    def _read(self) -> dict:
        try:
            data = json.loads(self.path.read_text())
        except (FileNotFoundError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def load(self, server: str) -> dict | None:
        return self._read().get(server)

    def save(self, server: str, tokens: dict | None) -> None:
        data = self._read()
        if tokens is None:
            data.pop(server, None)
        else:
            data[server] = tokens
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        # mkstemp creates the file readable by its owner alone; replacing in
        # one step leaves no moment with a half-written file
        fd, temporary = tempfile.mkstemp(dir=self.path.parent, prefix=".credentials-")
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(data, f)
            os.replace(temporary, self.path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise


class Session:
    """The signed-in state for one server."""

    def __init__(self, server: str, store: CredentialStore, timeout: float):
        self.server, self.store, self.timeout = server, store, timeout
        self._endpoints: dict | None = None

    @property
    def signed_in(self) -> bool:
        return self.store.load(self.server) is not None

    def _endpoint(self, name: str) -> str:
        if self._endpoints is None:
            response = requests.get(
                f"{self.server}/api/idp/.well-known/openid-configuration", timeout=self.timeout
            )
            if not response.ok:
                raise LoginError(f"{self.server} doesn't offer sign-in ({response.status_code}).")
            self._endpoints = response.json()
        url = self._endpoints[name]
        # Tokens go to this address, so it has to be the server that was asked for
        if urlsplit(url)[:2] != urlsplit(self.server)[:2]:
            raise LoginError(f"{self.server} sends sign-ins to another address: {url}")
        return url

    def _post(self, endpoint: str, fields: dict) -> tuple[int, dict]:
        response = requests.post(
            self._endpoint(endpoint),
            data={"client_id": CLIENT_ID, **fields},
            timeout=self.timeout,
            allow_redirects=False,
        )
        try:
            body = response.json()
        except ValueError:
            body = {}
        return response.status_code, body if isinstance(body, dict) else {}

    def login(self, open_browser: bool = True, echo=print) -> None:
        status, device = self._post("device_authorization_endpoint", {"scope": SCOPE})
        if status != 200:
            # An unknown client comes back as either, by server version
            if device.get("error") in ("invalid_client", "invalid_request") or status == 401:
                raise LoginError(f"{self.server} doesn't support signing in from Python yet.")
            raise LoginError(f"Couldn't start signing in: {device.get('error', status)}.")
        page = device.get("verification_uri_complete") or device["verification_uri"]
        echo(f"To sign in to GeoQuery, open {page}\nand check that it shows {device['user_code']}")
        if open_browser:
            try:
                webbrowser.open(page)
            except webbrowser.Error:
                pass
        self._save(self._poll(device))

    def _poll(self, device: dict) -> dict:
        interval = device.get("interval", 5)
        deadline = time.monotonic() + device["expires_in"]
        while time.monotonic() < deadline:
            time.sleep(interval)
            status, body = self._post(
                "token_endpoint",
                {"grant_type": DEVICE_GRANT, "device_code": device["device_code"]},
            )
            if status == 200:
                return body
            error = body.get("error")
            if error == "slow_down":
                interval += 5
            elif error == "access_denied":
                raise LoginError("The sign-in was declined.")
            elif error in ("expired_token", "invalid_grant"):
                break
            elif error != "authorization_pending":
                raise LoginError(f"Couldn't finish signing in: {error or status}.")
        raise LoginError("The code expired before it was approved. Call login() again.")

    def _save(self, body: dict) -> str:
        self.store.save(
            self.server,
            {
                "access_token": body["access_token"],
                "refresh_token": body.get("refresh_token"),
                "expires_at": time.time() + body.get("expires_in", 3600),
            },
        )
        return body["access_token"]

    def token(self, renew: bool = False) -> str | None:
        """A current access token, or None when signed out."""
        saved = self.store.load(self.server)
        if saved is None:
            return None
        if not renew and saved["expires_at"] - _MARGIN > time.time():
            return saved["access_token"]
        if saved.get("refresh_token"):
            status, body = self._post(
                "token_endpoint",
                {"grant_type": "refresh_token", "refresh_token": saved["refresh_token"]},
            )
            if status == 200:
                return self._save(body)
            # A refresh token works once. Another process may have used this
            # one and saved its successor.
            latest = self.store.load(self.server)
            if latest and latest["refresh_token"] != saved["refresh_token"]:
                return latest["access_token"]
            if status >= 500:
                raise LoginError(f"{self.server} couldn't renew the sign-in ({status}). Try again.")
        self.store.save(self.server, None)
        raise LoginRequired("Your GeoQuery sign-in has expired. Call login() again.")

    def logout(self) -> None:
        saved = self.store.load(self.server)
        self.store.save(self.server, None)
        if saved and saved.get("refresh_token"):
            try:
                self._post("revocation_endpoint", {"token": saved["refresh_token"]})
            except (requests.RequestException, LoginError):
                pass  # signed out here regardless; the token lapses on its own
