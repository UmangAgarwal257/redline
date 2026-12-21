"""Queue and worker tests against a real Postgres (scripts/dev-db.sh start).

The worker test runs end to end with no network: the "GitHub" repo is a local
git repo served over file://, the GitHub API is a mock that records calls, and
the model is LiteLLM's canned mock_response.
"""

import json
import os
import subprocess

import httpx
import psycopg
import pytest

from redline import db
from redline.core.engine import ReviewConfig
from redline.worker import Worker

from tests.test_diff import BASE, HEAD
from tests.test_review import comment

TEST_DB = os.environ.get("REDLINE_TEST_DATABASE_URL", "postgresql://redline@localhost:5433/redline_test")


def _reachable() -> bool:
    try:
        psycopg.connect(TEST_DB, connect_timeout=2).close()
        return True
    except psycopg.OperationalError:
        return False


pytestmark = pytest.mark.skipif(not _reachable(), reason="test Postgres not running (scripts/dev-db.sh start)")


@pytest.fixture
def conn():
    c = db.connect(TEST_DB)
    c.execute("DROP TABLE IF EXISTS reviews, jobs")
    db.init_schema(c)
    yield c
    c.close()


def test_enqueue_is_idempotent_per_push(conn):
    first = db.enqueue(conn, 1, "o/r", 5, "h1", "b1")
    assert first is not None
    assert db.enqueue(conn, 1, "o/r", 5, "h1", "b1") is None  # same push redelivered
    assert db.enqueue(conn, 1, "o/r", 5, "h2", "b1") is not None  # new push


def test_two_workers_never_claim_the_same_job(conn):
    db.enqueue(conn, 1, "o/r", 1, "a", "b")
    db.enqueue(conn, 1, "o/r", 2, "c", "d")
    other = db.connect(TEST_DB)
    with conn.transaction(), other.transaction():
        # Hold a lock on the first job in one transaction, like a worker mid-claim.
        locked = conn.execute("SELECT id FROM jobs ORDER BY id LIMIT 1 FOR UPDATE").fetchone()["id"]
        job = db.claim(other)
        assert job is not None and job.id != locked  # skipped the locked row instead of waiting
    other.close()


def test_failures_retry_with_backoff_then_give_up(conn):
    db.enqueue(conn, 1, "o/r", 1, "a", "b")
    job = db.claim(conn)
    assert db.fail(conn, job, "boom") == "retry"
    assert db.claim(conn) is None  # not ready until run_after passes
    conn.execute("UPDATE jobs SET run_after = now()")
    job = db.claim(conn)
    assert job.attempts == 2
    db.fail(conn, job, "boom")
    conn.execute("UPDATE jobs SET run_after = now()")
    job = db.claim(conn)
    assert db.fail(conn, job, "boom") == "failed"
    assert conn.execute("SELECT status, error FROM jobs").fetchone() == {"status": "failed", "error": "boom"}


def test_stuck_jobs_are_recovered(conn):
    db.enqueue(conn, 1, "o/r", 1, "a", "b")
    db.claim(conn)
    conn.execute("UPDATE jobs SET updated_at = now() - interval '1 hour'")
    assert db.recover_stuck(conn) == 1
    assert db.claim(conn) is not None


# ------------------------------------------------------------------ worker


class FakeGitHub:
    def __init__(self, head_sha: str, state: str = "open"):
        self.head_sha = head_sha
        self.state = state
        self.calls: list[tuple[str, str, dict | None]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        self.calls.append((request.method, request.url.path, body))
        if request.method == "GET" and request.url.path == "/repos/octo/app/pulls/1":
            return httpx.Response(200, json={"state": self.state, "head": {"sha": self.head_sha}})
        if request.url.path == "/repos/octo/app/pulls/1/reviews":
            return httpx.Response(200, json={"id": 555})
        if "/statuses/" in request.url.path:
            return httpx.Response(201, json={})
        return httpx.Response(404, json={"message": "not mocked"})


def serve_as_github(repo, tmp_path):
    """Lay out `repo` the way the worker expects to fetch it: <base>/octo/app.git with refs/pull/1/head."""
    def git(*args):
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()

    git("update-ref", "refs/pull/1/head", "pr")
    git("config", "uploadpack.allowAnySHA1InWant", "true")
    (tmp_path / "gh" / "octo").mkdir(parents=True)
    (tmp_path / "gh" / "octo" / "app.git").symlink_to(repo)
    return f"file://{tmp_path / 'gh'}", git("rev-parse", "main"), git("rev-parse", "pr")


def make_worker(conn, fake, clone_base, canned):
    config = ReviewConfig(model="openai/gpt-4o-mini", use_critique=False, llm_kwargs={"mock_response": json.dumps(canned)})
    return Worker(conn, lambda _id: "", lambda job: config, api_base="https://api.github.test",
                  clone_base=clone_base, transport=httpx.MockTransport(fake))


def test_worker_reviews_a_pull_request_end_to_end(conn, make_repo, tmp_path):
    repo, _, _ = make_repo({"stats.py": BASE}, {"stats.py": HEAD})
    clone_base, base_sha, head_sha = serve_as_github(repo, tmp_path)
    fake = FakeGitHub(head_sha)
    canned = {"comments": [comment().model_dump()]}
    worker = make_worker(conn, fake, clone_base, canned)

    db.enqueue(conn, 99, "octo/app", 1, head_sha, base_sha)
    assert worker.run_once() is True

    [review_post] = [c for c in fake.calls if c[1].endswith("/reviews")]
    assert review_post[2]["commit_id"] == head_sha
    [inline] = review_post[2]["comments"]
    assert (inline["path"], inline["line"]) == ("stats.py", 3)
    assert "````suggestion" in inline["body"]
    statuses = [c[2]["state"] for c in fake.calls if "/statuses/" in c[1]]
    assert statuses == ["pending", "success"]

    job = conn.execute("SELECT status, error FROM jobs").fetchone()
    assert job["status"] == "done" and job["error"].startswith("1 comments")
    saved = conn.execute("SELECT github_review_id, comments FROM reviews").fetchone()
    assert saved["github_review_id"] == 555 and saved["comments"][0]["line"] == 3


def test_worker_skips_outdated_push(conn, make_repo, tmp_path):
    repo, _, _ = make_repo({"stats.py": BASE}, {"stats.py": HEAD})
    clone_base, base_sha, head_sha = serve_as_github(repo, tmp_path)
    fake = FakeGitHub(head_sha="f" * 40)  # the PR moved on since this job was queued
    worker = make_worker(conn, fake, clone_base, {"comments": []})
    db.enqueue(conn, 99, "octo/app", 1, head_sha, base_sha)
    worker.run_once()
    assert conn.execute("SELECT status, error FROM jobs").fetchone() == {"status": "skipped", "error": "PR has newer commits"}
    assert not any(c[1].endswith("/reviews") for c in fake.calls)


def test_worker_stays_quiet_when_nothing_found(conn, make_repo, tmp_path):
    repo, _, _ = make_repo({"stats.py": BASE}, {"stats.py": HEAD})
    clone_base, base_sha, head_sha = serve_as_github(repo, tmp_path)
    fake = FakeGitHub(head_sha)
    worker = make_worker(conn, fake, clone_base, {"comments": []})
    db.enqueue(conn, 99, "octo/app", 1, head_sha, base_sha)
    worker.run_once()
    assert not any(c[1].endswith("/reviews") for c in fake.calls)
    final = [c[2] for c in fake.calls if "/statuses/" in c[1]][-1]
    assert final["state"] == "success" and final["description"] == "No issues found"
