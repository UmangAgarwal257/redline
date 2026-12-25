"""The few GitHub REST calls Redline needs, using an installation token."""

import base64
from urllib.parse import quote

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

    def can_write(self, repo: str, login: str) -> bool:
        """Whether this person can push to the repo. Anyone GitHub doesn't know there can't."""
        if not login:
            return False
        path = f"/repos/{repo}/collaborators/{quote(login, safe='')}/permission"
        resp = self._http.get(path)
        if resp.status_code == 404:
            return False
        if resp.status_code >= 400:
            raise GitHubError(f"GET {path} -> {resp.status_code}: {resp.text[:300]}")
        return resp.json().get("permission") in ("admin", "write")  # "maintain" is reported as write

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

    def update_pull(self, repo: str, number: int, **fields) -> dict:
        return self._request("PATCH", f"/repos/{repo}/pulls/{number}", json=fields)

    def comment(self, repo: str, number: int, body: str) -> dict:
        """A comment in the PR's conversation tab."""
        return self._request("POST", f"/repos/{repo}/issues/{number}/comments", json={"body": body})

    def reply_in_thread(self, repo: str, number: int, comment_id: int, body: str) -> dict:
        """A reply inside an inline review-comment thread."""
        return self._request("POST", f"/repos/{repo}/pulls/{number}/comments/{comment_id}/replies", json={"body": body})

    def list_review_comments(self, repo: str, number: int) -> list[dict]:
        """All inline review comments on a PR (first 300)."""
        out: list[dict] = []
        for page in (1, 2, 3):
            batch = self._request("GET", f"/repos/{repo}/pulls/{number}/comments", params={"per_page": 100, "page": page})
            out.extend(batch)
            if len(batch) < 100:
                break
        return out

    def update_review_comment(self, repo: str, comment_id: int, body: str) -> dict:
        return self._request("PATCH", f"/repos/{repo}/pulls/comments/{comment_id}", json={"body": body})

    def get_review_comment(self, repo: str, comment_id: int) -> dict:
        return self._request("GET", f"/repos/{repo}/pulls/comments/{comment_id}")

    def get_file_text(self, repo: str, path: str, ref: str) -> str | None:
        """A file's text at a commit, or None if it doesn't exist there (or isn't text)."""
        resp = self._http.get(f"/repos/{repo}/contents/{path}", params={"ref": ref})
        if resp.status_code == 404:
            return None
        if resp.status_code >= 400:
            raise GitHubError(f"GET contents {path} -> {resp.status_code}: {resp.text[:300]}")
        data = resp.json()
        if not isinstance(data, dict) or data.get("encoding") != "base64":
            return None  # a directory, a symlink, or a file too large for this endpoint
        try:
            return base64.b64decode(data["content"]).decode()
        except (ValueError, UnicodeDecodeError):
            return None

    def react(self, repo: str, comment_id: int, content: str, *, review_comment: bool = False) -> dict:
        """Add a reaction (e.g. "eyes") to show a command was picked up."""
        kind = "pulls" if review_comment else "issues"
        return self._request("POST", f"/repos/{repo}/{kind}/comments/{comment_id}/reactions", json={"content": content})
