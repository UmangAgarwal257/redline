"""Verify and interpret GitHub webhook deliveries."""

import hashlib
import hmac
from dataclasses import dataclass

REVIEW_ACTIONS = {"opened", "reopened", "synchronize", "ready_for_review"}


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
class ReviewRequest:
    installation_id: int
    repo: str
    pr_number: int
    head_sha: str
    base_sha: str


def review_request(event: str, payload: dict) -> ReviewRequest | None:
    """Return what to review for this delivery, or None if it needs no review."""
    if event != "pull_request" or payload.get("action") not in REVIEW_ACTIONS:
        return None
    pr = payload["pull_request"]
    if pr.get("draft") or pr.get("state") != "open":
        return None
    return ReviewRequest(
        installation_id=payload["installation"]["id"],
        repo=payload["repository"]["full_name"],
        pr_number=pr["number"],
        head_sha=pr["head"]["sha"],
        base_sha=pr["base"]["sha"],
    )
