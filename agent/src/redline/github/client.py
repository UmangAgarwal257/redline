"""The few GitHub REST calls Redline needs, using an installation token."""

import httpx

from redline.github.auth import API


class GitHubError(Exception):
    pass


class GitHubClient:
    def __init__(self, token: str, transport: httpx.BaseTransport | None = None, base_url: str = API):
        self._http = httpx.Client(
            base_url=base_url,
            transport=transport,
            timeout=30,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )

    def _request(self, method: str, path: str, **kwargs) -> dict:
        resp = self._http.request(method, path, **kwargs)
        if resp.status_code >= 400:
            raise GitHubError(f"{method} {path} -> {resp.status_code}: {resp.text[:300]}")
        return resp.json() if resp.content else {}

    def get_pull(self, repo: str, number: int) -> dict:
        return self._request("GET", f"/repos/{repo}/pulls/{number}")

    def create_review(self, repo: str, number: int, commit_id: str, body: str, comments: list[dict]) -> dict:
        """Post one review containing all inline comments (event COMMENT: never approves or blocks)."""
        return self._request(
            "POST",
            f"/repos/{repo}/pulls/{number}/reviews",
            json={"commit_id": commit_id, "body": body, "event": "COMMENT", "comments": comments},
        )

    def set_status(self, repo: str, sha: str, state: str, description: str, target_url: str | None = None) -> dict:
        """A commit status ('redline' check next to the commit): pending, success, failure or error."""
        payload = {"state": state, "description": description[:140], "context": "redline"}
        if target_url:
            payload["target_url"] = target_url
        return self._request("POST", f"/repos/{repo}/statuses/{sha}", json=payload)
