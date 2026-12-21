import hashlib
import hmac
import json

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from redline.api import create_app
from redline.core.models import DroppedComment, ReviewResult
from redline.github.auth import AppCredentials, InstallationTokens, app_jwt
from redline.github.format import comment_body, review_comments, review_summary, status_description
from redline.github.webhook import review_request, verify_signature

from tests.test_review import comment

SECRET = "test-secret"


@pytest.fixture(scope="module")
def creds() -> AppCredentials:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    return AppCredentials(app_id="12345", private_key=pem.decode())


def pr_payload(action="opened", draft=False, state="open") -> dict:
    return {
        "action": action,
        "installation": {"id": 99},
        "repository": {"full_name": "octo/app"},
        "pull_request": {
            "number": 7, "draft": draft, "state": state,
            "head": {"sha": "h" * 40}, "base": {"sha": "b" * 40},
        },
    }


def sign(body: bytes, secret: str = SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


# ---------------------------------------------------------------- auth


def test_app_jwt_is_signed_and_short_lived(creds):
    token = app_jwt(creds, now=1_000_000)
    public = serialization.load_pem_private_key(creds.private_key.encode(), None).public_key()
    claims = jwt.decode(token, public, algorithms=["RS256"], options={"verify_exp": False})
    assert claims == {"iat": 999_940, "exp": 1_000_540, "iss": "12345"}


def test_installation_tokens_are_cached(creds):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        assert request.url.path == "/app/installations/99/access_tokens"
        assert request.headers["Authorization"].startswith("Bearer ")
        return httpx.Response(201, json={"token": "ghs_abc", "expires_at": "2999-01-01T00:00:00Z"})

    tokens = InstallationTokens(creds, transport=httpx.MockTransport(handler))
    assert tokens.get(99) == "ghs_abc"
    assert tokens.get(99) == "ghs_abc"
    assert len(calls) == 1


# ---------------------------------------------------------------- formatting


def test_comment_body_has_suggestion_block():
    body = comment_body(comment())
    assert "**Loop reads past the end of the list**" in body
    assert "````suggestion\n    for i in range(len(items)):\n````" in body


def test_comment_without_fix_has_no_suggestion():
    assert "suggestion" not in comment_body(comment(suggested_fix=None))


def test_review_payload_single_and_multi_line():
    result = ReviewResult(model="m", comments=[comment(), comment(start_line=2, line=4)])
    single, multi = review_comments(result)
    assert single == {"path": "stats.py", "line": 3, "side": "RIGHT", "body": single["body"]}
    assert multi["start_line"] == 2 and multi["line"] == 4 and multi["start_side"] == "RIGHT"


def test_summary_and_status():
    result = ReviewResult(
        model="gemini/x", comments=[comment(severity="minor"), comment(severity="critical")],
        dropped=[DroppedComment(comment=comment(), reason="r")], latency_s=12,
    )
    assert review_summary(result).startswith("**Redline** found 2 issues (most severe: critical).")
    assert "1 weaker finding filtered out" in review_summary(result)
    assert status_description(result) == "2 issues commented"
    assert status_description(ReviewResult(model="m")) == "No issues found"


# ---------------------------------------------------------------- webhooks


def test_signature_verification():
    body = b'{"a": 1}'
    assert verify_signature(SECRET, body, sign(body))
    assert not verify_signature(SECRET, body, sign(body, "other"))
    assert not verify_signature(SECRET, body + b" ", sign(body))
    assert not verify_signature(SECRET, body, None)


@pytest.mark.parametrize(
    "event,payload,queued",
    [
        ("pull_request", pr_payload("opened"), True),
        ("pull_request", pr_payload("synchronize"), True),
        ("pull_request", pr_payload("ready_for_review"), True),
        ("pull_request", pr_payload("closed", state="closed"), False),
        ("pull_request", pr_payload("opened", draft=True), False),
        ("pull_request", pr_payload("labeled"), False),
        ("issues", {"action": "opened"}, False),
    ],
)
def test_review_request(event, payload, queued):
    req = review_request(event, payload)
    assert (req is not None) == queued
    if req:
        assert (req.installation_id, req.repo, req.pr_number) == (99, "octo/app", 7)


def test_webhook_endpoint_verifies_then_queues():
    queued = []
    client = TestClient(create_app(SECRET, enqueue=lambda r: queued.append(r) or 1))

    body = json.dumps(pr_payload()).encode()
    bad = client.post("/webhooks/github", content=body, headers={"X-GitHub-Event": "pull_request", "X-Hub-Signature-256": sign(body, "wrong")})
    assert bad.status_code == 401 and queued == []

    ok = client.post("/webhooks/github", content=body, headers={"X-GitHub-Event": "pull_request", "X-Hub-Signature-256": sign(body)})
    assert ok.json() == {"ok": True, "queued": True, "job_id": 1}
    assert queued[0].head_sha == "h" * 40

    ping = b'{"zen": "hi"}'
    assert client.post("/webhooks/github", content=ping, headers={"X-GitHub-Event": "ping", "X-Hub-Signature-256": sign(ping)}).json()["pong"]
