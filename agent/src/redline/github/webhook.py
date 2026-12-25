"""Verify GitHub webhook deliveries and turn them into queue tasks."""

import hashlib
import hmac
from dataclasses import dataclass, field

from redline.github.commands import parse_command

PR_ACTIONS = {"opened", "reopened", "synchronize", "ready_for_review"}


def verify_signature(secret: str, body: bytes, signature_header: str | None) -> bool:
    """GitHub signs each delivery with HMAC-SHA256 of the raw body, using the webhook secret.

    compare_digest takes the same time whether or not the strings match, so an
    attacker can't guess the signature byte by byte from response times.
    """
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header)


@dataclass(frozen=True)
class Task:
    kind: str  # "pr_event" (automatic) or "command" (typed in a comment)
    installation_id: int
    repo: str
    pr_number: int
    head_sha: str = ""  # unknown for comment commands; the worker looks it up
    base_sha: str = ""
    payload: dict = field(default_factory=dict)
    dedupe_key: str = ""


def uninstalled_installation(event: str, payload: dict) -> int | None:
    """The installation id when the app was uninstalled, so everything kept for it can be deleted."""
    if event == "installation" and payload.get("action") == "deleted":
        return payload["installation"]["id"]
    return None


def parse_event(event: str, payload: dict) -> Task | None:
    """Return the task for this delivery, or None if Redline should ignore it."""
    if event == "pull_request":
        return _pull_request(payload)
    if event in ("issue_comment", "pull_request_review_comment"):
        return _comment(event, payload)
    return None


def _pull_request(payload: dict) -> Task | None:
    pr = payload["pull_request"]
    if payload.get("action") == "closed":
        # Collect reactions and committed fixes on Redline's comments (no webhook exists for reactions).
        return Task(
            kind="feedback",
            installation_id=payload["installation"]["id"],
            repo=payload["repository"]["full_name"],
            pr_number=pr["number"],
            head_sha=pr["head"]["sha"],
            base_sha=pr["base"]["sha"],
            payload={"action": "closed", "merged": bool(pr.get("merged"))},
            dedupe_key=str(pr.get("closed_at") or ""),  # closing again after a reopen collects again
        )
    if payload.get("action") not in PR_ACTIONS:
        return None
    if pr.get("draft") or pr.get("state") != "open":
        return None
    return Task(
        kind="pr_event",
        installation_id=payload["installation"]["id"],
        repo=payload["repository"]["full_name"],
        pr_number=pr["number"],
        head_sha=pr["head"]["sha"],
        base_sha=pr["base"]["sha"],
        payload={
            "action": payload["action"],
            # Who opened or pushed: the worker checks they may spend the account's AI key.
            "sender": payload.get("sender", {}).get("login", ""),
            "sender_type": payload.get("sender", {}).get("type", ""),
        },
    )


def _comment(event: str, payload: dict) -> Task | None:
    if payload.get("action") != "created":
        return None
    comment = payload["comment"]
    # Never react to bots, including Redline's own comments.
    if payload.get("sender", {}).get("type") == "Bot" or comment.get("user", {}).get("type") == "Bot":
        return None
    command = parse_command(comment.get("body"))
    if command is None:
        return None

    info = {
        "command": command.name,
        "args": command.args,
        "comment_id": comment["id"],
        "author": comment.get("user", {}).get("login", ""),
    }
    if event == "issue_comment":
        issue = payload["issue"]
        if "pull_request" not in issue:  # a comment on a plain issue, not a PR
            return None
        number, head = issue["number"], ""
        info["source"] = "issue_comment"
    else:
        pr = payload["pull_request"]
        number, head = pr["number"], pr["head"]["sha"]
        info["source"] = "review_comment"
        info["thread"] = {
            "reply_to": comment.get("in_reply_to_id") or comment["id"],
            "path": comment.get("path"),
            "line": comment.get("line") or comment.get("original_line"),
            "diff_hunk": comment.get("diff_hunk", ""),
        }
    return Task(
        kind="command",
        installation_id=payload["installation"]["id"],
        repo=payload["repository"]["full_name"],
        pr_number=number,
        head_sha=head,
        payload=info,
        dedupe_key=str(comment["id"]),
    )
