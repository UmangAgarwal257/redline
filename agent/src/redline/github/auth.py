"""Authenticate as a GitHub App.

A GitHub App proves who it is with a short-lived JWT signed by its private key,
then swaps that JWT for an *installation token*: a 1-hour token that only works
on the repos where the app is installed. We cache tokens until shortly before
they expire.
"""

import os
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import httpx
import jwt

API = "https://api.github.com"


@dataclass
class AppCredentials:
    app_id: str
    private_key: str

    @classmethod
    def from_env(cls) -> "AppCredentials":
        app_id = os.environ.get("GITHUB_APP_ID")
        key = os.environ.get("GITHUB_PRIVATE_KEY")
        key_path = os.environ.get("GITHUB_PRIVATE_KEY_PATH")
        if not key and key_path:
            key = Path(key_path).expanduser().read_text()
        if not app_id or not key:
            raise RuntimeError("Set GITHUB_APP_ID and GITHUB_PRIVATE_KEY_PATH (or GITHUB_PRIVATE_KEY).")
        return cls(app_id=app_id, private_key=key)


def app_jwt(creds: AppCredentials, now: float | None = None) -> str:
    """A JWT valid for ~9 minutes, backdated 60s to allow for clock drift (GitHub's recommendation)."""
    now = int(now or time.time())
    payload = {"iat": now - 60, "exp": now + 9 * 60, "iss": creds.app_id}
    return jwt.encode(payload, creds.private_key, algorithm="RS256")


def list_installations(creds: AppCredentials, transport: httpx.BaseTransport | None = None) -> list[dict]:
    """Every account the app is installed on (first 100), as GitHub returns them."""
    with httpx.Client(base_url=API, transport=transport, timeout=30) as http:
        resp = http.get(
            "/app/installations",
            params={"per_page": 100},
            headers={
                "Authorization": f"Bearer {app_jwt(creds)}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        resp.raise_for_status()
        return resp.json()


class InstallationTokens:
    """Fetches and caches installation tokens."""

    def __init__(self, creds: AppCredentials, transport: httpx.BaseTransport | None = None):
        self.creds = creds
        self._http = httpx.Client(base_url=API, transport=transport, timeout=30)
        self._cache: dict[int, tuple[str, float]] = {}
        self._lock = threading.Lock()

    def get(self, installation_id: int) -> str:
        with self._lock:
            cached = self._cache.get(installation_id)
            if cached and cached[1] - time.time() > 300:  # reuse until 5 minutes before expiry
                return cached[0]
            resp = self._http.post(
                f"/app/installations/{installation_id}/access_tokens",
                headers={
                    "Authorization": f"Bearer {app_jwt(self.creds)}",
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28",
                },
            )
            resp.raise_for_status()
            data = resp.json()
            expires = datetime.fromisoformat(data["expires_at"].replace("Z", "+00:00")).timestamp()
            self._cache[installation_id] = (data["token"], expires)
            return data["token"]
