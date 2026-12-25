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
from redline.github.commands import parse_command
from redline.github.format import comment_body, review_comments, review_summary, status_description
from redline.github.webhook import parse_event, verify_signature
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
            "number": 7,
            "draft": draft,
            "state": state,
            "head": {"sha": "h" * 40},
            "base": {"sha": "b" * 40},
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
        model="gemini/x",
        comments=[comment(severity="minor"), comment(severity="critical")],
        dropped=[DroppedComment(comment=comment(), reason="r")],
        latency_s=12,
    )
    summary = review_summary(result, repo="octo/app", head="h" * 40, files_reviewed=3)
    assert summary.startswith("### 🔍 Redline found 2 issues")
    critical, minor = [line for line in summary.splitlines() if line.startswith("| 🔴") or line.startswith("| 🟡")]
    assert critical.startswith("| 🔴 Critical") and minor.startswith("| 🟡 Minor")  # most severe first
    assert f"(https://github.com/octo/app/blob/{'h' * 40}/stats.py#L3)" in critical
    assert "<summary>Review details</summary>" in summary and "- Files reviewed: 3" in summary
    assert "- Weaker findings filtered out: 1" in summary
    assert status_description(result) == "2 issues · most severe: critical"
    assert status_description(ReviewResult(model="m")) == "No issues found"


def test_comment_layout_and_markers():
    from redline.github.format import is_redline_comment, mark_fixed

    body = comment_body(comment(title="Loop reads past the end."))
    assert body.splitlines()[0] == "🟠 **Major** · Bug"
    assert "**Loop reads past the end**" in body  # no trailing full stop
    assert "Confidence 95%" in body and body.endswith("<!-- redline:bug -->")
    bot = {"type": "Bot"}
    assert is_redline_comment({"user": bot, "body": body})
    assert is_redline_comment({"user": bot, "body": "x\n\n<sub>bug · confidence 90% · Redline</sub>"})  # older comments
    assert not is_redline_comment({"user": {"type": "User"}, "body": body})
    fixed = mark_fixed(body, "abcdef1234")
    assert "✅ **Fixed** in abcdef1" in fixed and fixed.rstrip().endswith("<!-- redline:bug -->")
    assert mark_fixed(fixed, "abcdef1234") == fixed  # only noted once


def test_description_risk_alert():
    from redline.tools.describe import FileChange, PRDescription, render

    d = PRDescription(
        summary="Adds totals.", changes=[FileChange(path="a.py", summary="New.")], risk="high", risk_notes="Check X."
    )
    text = render(d, head="1234567890")
    assert "> [!CAUTION]\n> **High risk.** Check X." in text
    assert "<summary>Changes in 1 file</summary>" in text and "<sub>Updated for 1234567</sub>" in text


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
        ("pull_request", pr_payload("opened", draft=True), False),
        ("pull_request", pr_payload("labeled"), False),
        ("issues", {"action": "opened"}, False),
    ],
)
def test_pull_request_events(event, payload, queued):
    task = parse_event(event, payload)
    assert (task is not None) == queued
    if task:
        assert (task.kind, task.installation_id, task.repo, task.pr_number) == ("pr_event", 99, "octo/app", 7)
        assert task.payload["action"] == payload["action"]


def test_closed_pr_queues_feedback_collection():
    payload = pr_payload("closed", state="closed")
    payload["pull_request"].update(merged=True, closed_at="2026-12-23T10:00:00Z")
    task = parse_event("pull_request", payload)
    assert (task.kind, task.pr_number, task.head_sha) == ("feedback", 7, "h" * 40)
    assert task.payload == {"action": "closed", "merged": True} and task.dedupe_key == "2026-12-23T10:00:00Z"


def test_uninstall_forgets_the_installation():
    forgotten, queued = [], []
    client = TestClient(create_app(SECRET, enqueue=queued.append, forget_installation=forgotten.append))
    body = json.dumps({"action": "deleted", "installation": {"id": 99}}).encode()
    resp = client.post(
        "/webhooks/github", content=body, headers={"X-GitHub-Event": "installation", "X-Hub-Signature-256": sign(body)}
    )
    assert resp.json() == {"ok": True, "forgot_installation": 99}
    assert forgotten == [99] and queued == []


def comment_payload(body: str, *, on_pr=True, bot=False, review=False, reply_to=None) -> dict:
    user = {"login": "redline-app[bot]" if bot else "octocat", "type": "Bot" if bot else "User"}
    comment = {"id": 501, "body": body, "user": user}
    payload = {
        "action": "created",
        "installation": {"id": 99},
        "repository": {"full_name": "octo/app"},
        "sender": user,
        "comment": comment,
    }
    if review:
        comment.update(path="shop/a.py", line=12, diff_hunk="@@ -1 +1 @@\n+x = 1", in_reply_to_id=reply_to)
        payload["pull_request"] = {"number": 7, "head": {"sha": "h" * 40}}
    else:
        payload["issue"] = {"number": 7, **({"pull_request": {}} if on_pr else {})}
    return payload


def test_command_comments():
    task = parse_event("issue_comment", comment_payload("/ask why cents?\nmore detail"))
    assert task.kind == "command" and task.dedupe_key == "501" and task.head_sha == ""
    assert task.payload["command"] == "ask" and task.payload["args"] == "why cents?\nmore detail"
    assert parse_event("issue_comment", comment_payload("/ask hi", on_pr=False)) is None  # plain issue
    assert parse_event("issue_comment", comment_payload("/review", bot=True)) is None  # never react to bots
    assert parse_event("issue_comment", comment_payload("looks good /review")) is None  # not at the start
    assert parse_event("issue_comment", comment_payload("/deploy now")) is None  # unknown command


def test_command_in_review_thread_carries_line_context():
    task = parse_event("pull_request_review_comment", comment_payload("/ask is this safe?", review=True, reply_to=400))
    assert task.head_sha == "h" * 40
    assert task.payload["thread"] == {"reply_to": 400, "path": "shop/a.py", "line": 12, "diff_hunk": "@@ -1 +1 @@\n+x = 1"}


def test_parse_command():
    assert parse_command("/Review").name == "review"
    assert parse_command("  /help  ").args == ""
    assert parse_command("/ask").args == ""
    assert parse_command(None) is None and parse_command("hello") is None


def test_webhook_endpoint_verifies_then_queues():
    queued = []
    client = TestClient(create_app(SECRET, enqueue=lambda t: queued.append(t) or 1))

    body = json.dumps(pr_payload()).encode()
    bad = client.post(
        "/webhooks/github", content=body, headers={"X-GitHub-Event": "pull_request", "X-Hub-Signature-256": sign(body, "wrong")}
    )
    assert bad.status_code == 401 and queued == []

    ok = client.post(
        "/webhooks/github", content=body, headers={"X-GitHub-Event": "pull_request", "X-Hub-Signature-256": sign(body)}
    )
    assert ok.json() == {"ok": True, "queued": True, "job_id": 1}
    assert queued[0].head_sha == "h" * 40

    ping = b'{"zen": "hi"}'
    assert client.post(
        "/webhooks/github", content=ping, headers={"X-GitHub-Event": "ping", "X-Hub-Signature-256": sign(ping)}
    ).json()["pong"]


def test_queueing_a_job_wakes_the_worker():
    woken = []
    client = TestClient(
        create_app(SECRET, enqueue=lambda t: 1, forget_installation=lambda i: None, on_queued=lambda: woken.append(1))
    )
    body = json.dumps(pr_payload()).encode()
    client.post("/webhooks/github", content=body, headers={"X-GitHub-Event": "pull_request", "X-Hub-Signature-256": sign(body)})
    assert woken == [1]


def test_resend_only_deliveries_that_never_got_through():
    from datetime import UTC, datetime, timedelta

    from redline.github.redeliver import missed

    now = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
    at = lambda minutes: (now - timedelta(minutes=minutes)).isoformat().replace("+00:00", "Z")  # noqa: E731
    deliveries = [
        {"id": 1, "guid": "asleep", "status_code": 0, "delivered_at": at(30)},  # timed out while waking up
        {"id": 2, "guid": "ok", "status_code": 200, "delivered_at": at(20)},
        {"id": 3, "guid": "retried", "status_code": 502, "delivered_at": at(50)},
        {"id": 4, "guid": "retried", "status_code": 200, "delivered_at": at(40)},  # already resent and accepted
        {"id": 5, "guid": "old", "status_code": 0, "delivered_at": at(60 * 24)},  # outside the window
        {"id": 6, "guid": "stuck", "status_code": 500, "delivered_at": at(9)},
        {"id": 7, "guid": "stuck", "status_code": 500, "delivered_at": at(8)},
        {"id": 8, "guid": "stuck", "status_code": 500, "delivered_at": at(7)},  # failed 3 times: give up
        {"id": 9, "guid": "twice", "status_code": 0, "delivered_at": at(15)},
        {"id": 10, "guid": "twice", "status_code": 0, "delivered_at": at(5)},  # resend the newest attempt
    ]
    assert sorted(missed(deliveries, now, timedelta(hours=6))) == [1, 10]


def test_can_write_follows_github_permissions():
    import httpx

    from redline.github.client import GitHubClient, GitHubError

    answers = {"owner": "admin", "maintainer": "write", "triager": "read", "stranger": "read", "blocked": "none"}
    asked = []

    def github(request: httpx.Request) -> httpx.Response:
        login = request.url.path.split("/")[5]
        asked.append(login)
        if login == "outage":
            return httpx.Response(502)
        if login not in answers:
            return httpx.Response(404, json={"message": f"{login} is not a user"})
        return httpx.Response(200, json={"permission": answers[login]})

    gh = GitHubClient("t", transport=httpx.MockTransport(github), base_url="https://api.github.test")
    can = {who: gh.can_write("octo/app", who) for who in [*answers, "ghost"]}
    assert can == {"owner": True, "maintainer": True, "triager": False, "stranger": False, "blocked": False, "ghost": False}
    asked.clear()
    assert gh.can_write("octo/app", "") is False and asked == []  # a deleted account: nobody to ask about
    with pytest.raises(GitHubError):
        gh.can_write("octo/app", "outage")  # unknown isn't "no": the job is retried


def test_pull_request_jobs_record_who_pushed():
    payload = {**pr_payload("synchronize"), "sender": {"login": "octocat", "type": "User"}}
    assert parse_event("pull_request", payload).payload == {
        "action": "synchronize",
        "sender": "octocat",
        "sender_type": "User",
    }
