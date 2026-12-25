"""Queue and worker tests against a real Postgres (scripts/dev-db.sh start).

The worker test runs end to end with no network: the "GitHub" repo is a local
git repo served over file://, the GitHub API is a mock that records calls, and
the model is LiteLLM's canned mock_response.
"""

import base64
import json
import os
import subprocess

import httpx
import psycopg
import pytest

from redline import db, installations
from redline.core.engine import ReviewConfig
from redline.core.llm import AccountBudget
from redline.core.models import ReviewResult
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


if os.environ.get("REDLINE_REQUIRE_DB") and not _reachable():
    # CI sets this, so a broken database service fails the build instead of skipping the queue tests.
    raise RuntimeError(f"REDLINE_REQUIRE_DB is set but {TEST_DB} is not reachable")

pytestmark = pytest.mark.skipif(not _reachable(), reason="test Postgres not running (scripts/dev-db.sh start)")


@pytest.fixture
def conn():
    c = db.connect(TEST_DB)
    c.execute("DROP TABLE IF EXISTS model_usage, reviews, jobs, installations, comment_feedback")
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
    def __init__(self, head_sha: str, base_sha: str = "", state: str = "open", body: str = "Author notes."):
        self.head_sha = head_sha
        self.base_sha = base_sha
        self.state = state
        self.body = body
        self.review_comments: list[dict] = []
        self.files: dict[tuple[str, str], str] = {}  # (path, ref) -> text, for the contents API
        self.permissions = {"octocat": "admin"}  # everyone else can only read, as on a public repo
        self.author = {"login": "octocat", "type": "User"}
        self.head_repo_id = 1  # the PR's branch is in the repo itself; a fork has another id
        self.calls: list[tuple[str, str, dict | None]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        path = request.url.path
        self.calls.append((request.method, path, body))
        if path == "/repos/octo/app/pulls/1" and request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "state": self.state,
                    "title": "Add stats",
                    "body": self.body,
                    "user": self.author,
                    "head": {"sha": self.head_sha, "repo": {"id": self.head_repo_id}},
                    "base": {"sha": self.base_sha, "repo": {"id": 1}},
                },
            )
        if path.startswith("/repos/octo/app/collaborators/"):
            if self.permissions is None:
                return httpx.Response(500, json={"message": "GitHub is having a moment"})
            login = path.split("/")[5]
            return httpx.Response(200, json={"permission": self.permissions.get(login, "read")})
        if path == "/repos/octo/app/pulls/1" and request.method == "PATCH":
            self.body = body["body"]
            return httpx.Response(200, json={})
        if path.startswith("/repos/octo/app/contents/"):
            text = self.files.get((path.removeprefix("/repos/octo/app/contents/"), request.url.params.get("ref")))
            if text is None:
                return httpx.Response(404, json={"message": "Not Found"})
            return httpx.Response(200, json={"encoding": "base64", "content": base64.b64encode(text.encode()).decode()})
        if path == "/repos/octo/app/pulls/1/comments" and request.method == "GET":
            return httpx.Response(200, json=self.review_comments)
        if path.endswith("/reviews"):
            return httpx.Response(200, json={"id": 555})
        if "/statuses/" in path or path.endswith("/comments") or path.endswith("/replies") or path.endswith("/reactions"):
            return httpx.Response(201, json={"id": 1})
        if path.startswith("/repos/octo/app/pulls/comments/"):
            return httpx.Response(200, json={"body": "Redline: this loop overruns."})
        return httpx.Response(404, json={"message": "not mocked"})

    def posted(self, suffix: str) -> list[dict]:
        return [b for m, p, b in self.calls if m in ("POST", "PATCH") and p.endswith(suffix)]


# One canned model answer with every tool's fields; each tool reads the fields it needs.
CANNED = {
    "comments": [comment().model_dump()],
    "summary": "Fixes how totals are computed.",
    "changes": [{"path": "stats.py", "summary": "Change the loop bounds."}],
    "risk": "medium",
    "risk_notes": "Check the loop end.",
    "answer": "Because `range(len(items) + 1)` goes one past the end.",
    "suggestions": [],
    "section": "Fixed",
    "entries": ["Totals no longer crash on the last item"],
    "path": "tests/test_stats.py",
    "code": "from stats import total\n\n\ndef test_total():\n    assert total([1, 2]) == 3\n",
    "covers": ["total"],
}


def serve_as_github(repo, tmp_path):
    """Lay out `repo` the way the worker expects to fetch it: <base>/octo/app.git with refs/pull/1/head."""

    def git(*args):
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()

    git("update-ref", "refs/pull/1/head", "pr")
    git("config", "uploadpack.allowAnySHA1InWant", "true")
    (tmp_path / "gh" / "octo").mkdir(parents=True)
    (tmp_path / "gh" / "octo" / "app.git").symlink_to(repo)
    return f"file://{tmp_path / 'gh'}", git("rev-parse", "main"), git("rev-parse", "pr")


def make_worker(conn, fake, clone_base, canned=None):
    config = ReviewConfig(
        model="openai/gpt-4o-mini", use_critique=False, llm_kwargs={"mock_response": json.dumps(canned or CANNED)}
    )
    return Worker(
        conn,
        lambda _id: "",
        lambda job: config,
        api_base="https://api.github.test",
        clone_base=clone_base,
        transport=httpx.MockTransport(fake),
    )


@pytest.fixture
def playground(conn, make_repo, tmp_path):
    repo, _, _ = make_repo({"stats.py": BASE}, {"stats.py": HEAD})
    clone_base, base_sha, head_sha = serve_as_github(repo, tmp_path)
    fake = FakeGitHub(head_sha, base_sha)
    return repo, clone_base, base_sha, head_sha, fake


def test_opened_pr_gets_description_and_review(conn, playground):
    repo, clone_base, base_sha, head_sha, fake = playground
    worker = make_worker(conn, fake, clone_base)
    db.enqueue(conn, 99, "octo/app", 1, head_sha, base_sha, payload={"action": "opened"})
    assert worker.run_once() is True

    assert fake.body.startswith("Author notes.\n\n<!-- redline:describe:start -->")
    assert "Fixes how totals are computed." in fake.body
    [review_post] = fake.posted("/reviews")
    assert review_post["commit_id"] == head_sha
    [inline] = review_post["comments"]
    assert (inline["path"], inline["line"]) == ("stats.py", 3) and "````suggestion" in inline["body"]
    assert [b["state"] for b in fake.posted(head_sha) if b and "state" in b] == ["pending", "success"]
    job = conn.execute("SELECT status, error FROM jobs").fetchone()
    assert job["status"] == "done" and job["error"].startswith("describe: 1 files, risk medium; review: 1 comments")
    assert "### ✨ Summary by Redline" in fake.body and "> [!WARNING]" in fake.body  # medium risk: a yellow alert
    assert f"Updated for {head_sha[:7]}" in fake.body
    assert inline["body"].startswith("🟠 **Major** · Bug") and "<!-- redline:bug -->" in inline["body"]
    assert review_post["body"].startswith("### 🔍 Redline found 1 issue")
    assert f"https://github.com/octo/app/blob/{head_sha}/stats.py#L3" in review_post["body"]


def test_repo_config_turns_tools_off(conn, make_repo, tmp_path):
    repo, _, _ = make_repo(
        {"stats.py": BASE, ".redline.toml": "[review]\nauto = false\n[describe]\nauto = false\n"},
        {"stats.py": HEAD},
    )
    clone_base, base_sha, head_sha = serve_as_github(repo, tmp_path)
    fake = FakeGitHub(head_sha, base_sha)
    db.enqueue(conn, 99, "octo/app", 1, head_sha, base_sha, payload={"action": "opened"})
    make_worker(conn, fake, clone_base).run_once()
    assert fake.posted("/reviews") == [] and fake.body == "Author notes."
    assert conn.execute("SELECT error FROM jobs").fetchone()["error"] == "nothing enabled in .redline.toml"


def test_invalid_repo_config_is_reported(conn, make_repo, tmp_path):
    repo, _, _ = make_repo({"stats.py": BASE, ".redline.toml": '[review]\nmax_comments = "lots"\n'}, {"stats.py": HEAD})
    clone_base, base_sha, head_sha = serve_as_github(repo, tmp_path)
    fake = FakeGitHub(head_sha, base_sha)
    db.enqueue(conn, 99, "octo/app", 1, head_sha, base_sha, payload={"action": "synchronize"})
    make_worker(conn, fake, clone_base).run_once()

    [review_post] = fake.posted("/reviews")
    assert "Problems in `.redline.toml`" in review_post["body"] and "review.max_comments" in review_post["body"]
    assert fake.posted(head_sha)[-1]["description"].endswith("check .redline.toml")


def test_new_push_reviews_only_new_commits(conn, playground):
    repo, clone_base, base_sha, first_head, fake = playground
    worker = make_worker(conn, fake, clone_base)
    db.enqueue(conn, 99, "octo/app", 1, first_head, base_sha, payload={"action": "opened"})
    worker.run_once()

    # Second push changes mean() only.
    (repo / "stats.py").write_text(HEAD.replace("return total(items) / len(items)", "return total(items) / max(len(items), 1)"))
    subprocess.run(["git", "-C", str(repo), "commit", "-qam", "push 2"], check=True)
    subprocess.run(["git", "-C", str(repo), "update-ref", "refs/pull/1/head", "pr"], check=True)
    second_head = subprocess.run(["git", "-C", str(repo), "rev-parse", "pr"], capture_output=True, text=True).stdout.strip()
    fake.head_sha = second_head
    canned = {**CANNED, "comments": [comment(line=9, title="Division guard hides empty input").model_dump()]}
    worker = make_worker(conn, fake, clone_base, canned)
    db.enqueue(conn, 99, "octo/app", 1, second_head, base_sha, payload={"action": "synchronize"})
    worker.run_once()

    note = conn.execute("SELECT error FROM jobs ORDER BY id DESC LIMIT 1").fetchone()["error"]
    assert f"review (new commits since {first_head[:7]})" in note
    assert note.startswith("describe:")  # the description is refreshed on every push
    second_review = fake.posted("/reviews")[-1]
    assert second_review["body"].startswith(f"### 🔍 Redline found 1 issue in the new commits since `{first_head[:7]}`")


def test_ask_command_replies_in_conversation(conn, playground):
    repo, clone_base, base_sha, head_sha, fake = playground
    db.enqueue(
        conn,
        99,
        "octo/app",
        1,
        "",
        "",
        kind="command",
        dedupe_key="501",
        payload={"author": "octocat", "command": "ask", "args": "why +1?", "comment_id": 501, "source": "issue_comment"},
    )
    make_worker(conn, fake, clone_base).run_once()
    [reply] = fake.posted("/issues/1/comments")
    assert reply["body"] == (
        "> why +1?\n\nBecause `range(len(items) + 1)` goes one past the end.\n\n<sub>Answered by Redline · openai/gpt-4o-mini</sub>"
    )
    assert fake.posted("/issues/comments/501/reactions") == [{"content": "eyes"}]


def test_ask_in_inline_thread_replies_in_that_thread(conn, playground):
    repo, clone_base, base_sha, head_sha, fake = playground
    thread = {"reply_to": 400, "path": "stats.py", "line": 3, "diff_hunk": "@@ ..."}
    db.enqueue(
        conn,
        99,
        "octo/app",
        1,
        head_sha,
        "",
        kind="command",
        dedupe_key="502",
        payload={
            "author": "octocat",
            "command": "ask",
            "args": "is this safe?",
            "comment_id": 502,
            "source": "review_comment",
            "thread": thread,
        },
    )
    make_worker(conn, fake, clone_base).run_once()
    assert len(fake.posted("/pulls/1/comments/400/replies")) == 1
    assert fake.posted("/issues/1/comments") == []
    assert fake.posted("/pulls/comments/502/reactions") == [{"content": "eyes"}]


def test_help_and_changelog_commands(conn, playground):
    repo, clone_base, base_sha, head_sha, fake = playground
    worker = make_worker(conn, fake, clone_base)
    for i, name in enumerate(["help", "changelog"]):
        db.enqueue(
            conn,
            99,
            "octo/app",
            1,
            "",
            "",
            kind="command",
            dedupe_key=str(600 + i),
            payload={"author": "octocat", "command": name, "args": "", "comment_id": 600 + i, "source": "issue_comment"},
        )
        worker.run_once()
    help_reply, changelog_reply = [b["body"] for b in fake.posted("/issues/1/comments")]
    assert "| `/ask` |" in help_reply
    assert "### Fixed\n- Totals no longer crash on the last item (#1)" in changelog_reply


def test_worker_skips_outdated_push(conn, playground):
    repo, clone_base, base_sha, head_sha, fake = playground
    fake.head_sha = "f" * 40  # the PR moved on since this job was queued
    db.enqueue(conn, 99, "octo/app", 1, head_sha, base_sha, payload={"action": "opened"})
    make_worker(conn, fake, clone_base).run_once()
    assert conn.execute("SELECT status, error FROM jobs").fetchone() == {"status": "skipped", "error": "PR has newer commits"}
    assert fake.posted("/reviews") == []


def test_worker_stays_quiet_when_nothing_found(conn, playground):
    repo, clone_base, base_sha, head_sha, fake = playground
    db.enqueue(conn, 99, "octo/app", 1, head_sha, base_sha, payload={"action": "synchronize"})
    make_worker(conn, fake, clone_base, {**CANNED, "comments": []}).run_once()
    assert fake.posted("/reviews") == []
    final = [b for b in fake.posted(head_sha) if b and "state" in b][-1]
    assert final == {"state": "success", "description": "No issues found", "context": "redline"}


def test_improve_command_skips_lines_with_bug_comments(conn, playground):
    repo, clone_base, base_sha, head_sha, fake = playground
    fake.review_comments = [
        {
            "user": {"type": "Bot"},
            "path": "stats.py",
            "line": 3,
            "body": "🟠 **Loop overruns**\n\n<sub>bug · confidence 95% · Redline</sub>",
        }
    ]
    suggestion = {
        "path": "stats.py",
        "line": 3,
        "category": "simplification",
        "title": "Use >=",
        "body": "x",
        "suggested_fix": "    for i in range(len(items)):",
        "confidence": 0.9,
    }
    db.enqueue(
        conn,
        99,
        "octo/app",
        1,
        "",
        "",
        kind="command",
        dedupe_key="700",
        payload={"author": "octocat", "command": "improve", "args": "", "comment_id": 700, "source": "issue_comment"},
    )
    make_worker(conn, fake, clone_base, {**CANNED, "suggestions": [suggestion]}).run_once()
    assert fake.posted("/reviews") == []
    assert fake.posted("/issues/1/comments")[0]["body"] == "Redline has no improvements for this PR."


def test_test_command_posts_tests_marked_not_run(conn, playground, monkeypatch):
    monkeypatch.delenv("REDLINE_SANDBOX", raising=False)
    repo, clone_base, base_sha, head_sha, fake = playground
    db.enqueue(
        conn,
        99,
        "octo/app",
        1,
        "",
        "",
        kind="command",
        dedupe_key="800",
        payload={"author": "octocat", "command": "test", "args": "", "comment_id": 800, "source": "issue_comment"},
    )
    make_worker(conn, fake, clone_base).run_once()
    [reply] = fake.posted("/issues/1/comments")
    assert "Redline wrote tests for `total`" in reply["body"] and "Not run" in reply["body"]
    assert "def test_total():" in reply["body"]
    assert conn.execute("SELECT error FROM jobs").fetchone()["error"] == "test: tests/test_stats.py (not run)"


def test_test_command_runs_tests_in_sandbox(conn, playground, monkeypatch, tmp_path):
    script = tmp_path / "docker"
    script.write_text("#!/bin/sh\nls /dev/null >/dev/null\necho '1 passed'\nexit 0\n")
    script.chmod(0o755)
    monkeypatch.setenv("REDLINE_DOCKER", str(script))
    monkeypatch.setenv("REDLINE_SANDBOX", "docker")
    repo, clone_base, base_sha, head_sha, fake = playground
    db.enqueue(
        conn,
        99,
        "octo/app",
        1,
        "",
        "",
        kind="command",
        dedupe_key="801",
        payload={"author": "octocat", "command": "test", "args": "", "comment_id": 801, "source": "issue_comment"},
    )
    make_worker(conn, fake, clone_base).run_once()
    [reply] = fake.posted("/issues/1/comments")
    assert "all tests passed" in reply["body"]


# ------------------------------------------------------- bring your own key

SECRET = base64.b64encode(b"s" * 32).decode()


def test_installation_key_is_stored_encrypted_and_used(conn, monkeypatch):
    monkeypatch.setenv("REDLINE_SECRET_KEY", SECRET)
    installations.save(conn, 99, "octo", "anthropic/claude-sonnet-5-6", "sk-ant-user-key")
    stored = conn.execute("SELECT * FROM installations").fetchone()
    assert "sk-ant-user-key" not in json.dumps(stored, default=str)

    resolve = installations.config_resolver(conn, fallback_model="openai/server-model")
    job = db.Job(id=1, installation_id=99, repo="octo/app", pr_number=1, head_sha="h", base_sha="b", attempts=1)
    config = resolve(job)
    assert (config.model, config.api_key) == ("anthropic/claude-sonnet-5-6", "sk-ant-user-key")

    other = resolve(db.Job(id=2, installation_id=7, repo="x/y", pr_number=1, head_sha="h", base_sha="b", attempts=1))
    assert (other.model, other.api_key) == ("openai/server-model", None)  # no key of its own: the server's

    assert db.remove_key(conn, 99) and resolve(job).api_key is None
    assert db.list_installations(conn) == [] and not db.remove_key(conn, 99)


def test_no_model_anywhere_tells_the_account(conn, playground):
    repo, clone_base, base_sha, head_sha, fake = playground
    resolve = installations.config_resolver(conn, fallback_model="")
    worker = Worker(
        conn,
        lambda _id: "",
        resolve,
        api_base="https://api.github.test",
        clone_base=clone_base,
        transport=httpx.MockTransport(fake),
    )
    db.enqueue(conn, 99, "octo/app", 1, head_sha, base_sha, payload={"action": "opened"})
    worker.run_once()
    assert fake.posted("/reviews") == []
    [status] = [b for b in fake.posted(head_sha) if b and "state" in b]
    assert status["state"] == "error" and "No AI model" in status["description"]
    assert conn.execute("SELECT status FROM jobs").fetchone()["status"] == "skipped"


# ------------------------------------------------------------------ feedback


def test_closed_pr_records_reactions_and_committed_fixes(conn, playground):
    repo, clone_base, base_sha, head_sha, fake = playground
    worker = make_worker(conn, fake, clone_base)
    db.enqueue(conn, 99, "octo/app", 1, head_sha, base_sha, payload={"action": "opened"})
    worker.run_once()  # posts review 555 with model openai/gpt-4o-mini

    bot = {"login": "redline-app[bot]", "type": "Bot"}
    fake.review_comments = [
        {  # suggestion committed, two thumbs up
            "id": 1,
            "user": bot,
            "path": "stats.py",
            "original_line": 3,
            "pull_request_review_id": 555,
            "original_commit_id": "old",
            "reactions": {"+1": 2, "-1": 0},
            "body": "🟠 **Off by one**\n\nx\n\n````suggestion\n    for i in range(len(items)):\n````\n\n<sub>bug · confidence 90% · Redline</sub>",
        },
        {  # no suggestion, thumbs down
            "id": 2,
            "user": bot,
            "path": "stats.py",
            "original_line": 5,
            "pull_request_review_id": 555,
            "original_commit_id": "old",
            "reactions": {"+1": 0, "-1": 1},
            "body": "🟡 **Maybe slow**\n\ny\n\n<sub>bug · confidence 70% · Redline</sub>",
        },
        {"id": 3, "user": {"login": "octocat", "type": "User"}, "path": "stats.py", "body": "thanks", "reactions": {"+1": 5}},
    ]
    fake.files = {
        ("stats.py", "old"): "def total(items):\n    s = 0\n    for i in range(len(items) + 1):\n        s += items[i]\n",
        ("stats.py", "final"): "def total(items):\n    s = 0\n    for i in range(len(items)):\n        s += items[i]\n",
    }
    db.enqueue(conn, 99, "octo/app", 1, "final", base_sha, kind="feedback", payload={"action": "closed", "merged": True})
    worker.run_once()

    rows = conn.execute("SELECT * FROM comment_feedback ORDER BY github_comment_id").fetchall()
    assert [(r["github_comment_id"], r["thumbs_up"], r["thumbs_down"], r["suggestion_applied"]) for r in rows] == [
        (1, 2, 0, True),
        (2, 0, 1, None),
    ]
    assert all(r["model"] == "openai/gpt-4o-mini" and r["pr_merged"] for r in rows)
    [summary] = db.feedback_summary(conn)
    assert (summary["comments"], summary["thumbs_up"], summary["thumbs_down"], summary["suggestions"], summary["applied"]) == (
        2,
        2,
        1,
        1,
        1,
    )
    job = conn.execute("SELECT status, error FROM jobs WHERE kind = 'feedback'").fetchone()
    assert job["status"] == "done" and job["error"] == "feedback: 2 comments, +2/-1 reactions, 1 of 1 fixes committed"


def test_dashboard_schema_matches_the_database(conn):
    """The dashboard (web/src/lib/schema.ts) reads tables this worker creates; every column it names must exist."""
    import re
    from pathlib import Path

    source = (Path(__file__).resolve().parents[2] / "web" / "src" / "lib" / "schema.ts").read_text()
    tables = re.findall(r'pgTable\("(\w+)", \{(.*?)\n\}\)', source, re.S)
    assert tables, "no tables found in schema.ts"
    for table, body in tables:
        wanted = set(re.findall(r'\w+\("(\w+)"', body))
        found = {
            r["column_name"]
            for r in conn.execute("SELECT column_name FROM information_schema.columns WHERE table_name = %s", (table,)).fetchall()
        }
        assert wanted <= found, f"{table}: dashboard uses columns the database lacks: {sorted(wanted - found)}"


# ------------------------------------------------------ hosting on a free plan


def test_connection_reconnects_after_the_server_drops_it(conn):
    other = db.connect(TEST_DB)
    pid = other.execute("SELECT pg_backend_pid() AS pid").fetchone()["pid"]
    conn.execute("SELECT pg_terminate_backend(%s)", (pid,))  # what a paused Neon database does to idle connections
    assert other.execute("SELECT 1 AS one").fetchone() == {"one": 1}
    other.close()


def test_seconds_until_next_job(conn):
    assert db.seconds_until_next_job(conn) is None
    db.enqueue(conn, 1, "o/r", 1, "a", "b")
    assert db.seconds_until_next_job(conn) == 0.0
    conn.execute("UPDATE jobs SET run_after = now() + interval '90 seconds'")
    assert 80 < db.seconds_until_next_job(conn) <= 90


def test_sleeping_worker_wakes_for_a_new_job(conn, playground):
    import threading
    import time

    repo, clone_base, base_sha, head_sha, fake = playground
    worker = make_worker(conn, fake, clone_base)
    wake = threading.Event()
    thread = threading.Thread(target=worker.run_forever, kwargs={"wake": wake, "handle_signals": False}, daemon=True)
    thread.start()
    time.sleep(0.3)  # idle with nothing queued: asleep until woken (no polling)
    db.enqueue(db.connect(TEST_DB), 99, "octo/app", 1, head_sha, base_sha, payload={"action": "opened"})
    wake.set()
    for _ in range(100):
        if conn.execute("SELECT status FROM jobs").fetchone()["status"] == "done":
            break
        time.sleep(0.1)
    worker.stop()
    thread.join(timeout=5)
    assert conn.execute("SELECT status FROM jobs").fetchone()["status"] == "done"
    assert not thread.is_alive()


def test_comment_marked_fixed_when_its_suggestion_is_committed(conn, playground):
    repo, clone_base, base_sha, first_head, fake = playground
    worker = make_worker(conn, fake, clone_base)
    db.enqueue(conn, 99, "octo/app", 1, first_head, base_sha, payload={"action": "opened"})
    worker.run_once()
    [posted] = fake.posted("/reviews")[-1]["comments"]
    fake.review_comments = [
        {
            "id": 777,
            "user": {"login": "redline-app[bot]", "type": "Bot"},
            "path": "stats.py",
            "line": 3,
            "original_commit_id": first_head,
            "body": posted["body"],
        },
    ]

    # The author clicks "Commit suggestion": the next push contains Redline's fix (the PR's other change stays).
    (repo / "stats.py").write_text(BASE + "\n\ndef count(items):\n    return len(items)\n")
    subprocess.run(["git", "-C", str(repo), "commit", "-qam", "Apply suggestion"], check=True)
    subprocess.run(["git", "-C", str(repo), "update-ref", "refs/pull/1/head", "pr"], check=True)
    fixed_head = subprocess.run(["git", "-C", str(repo), "rev-parse", "pr"], capture_output=True, text=True).stdout.strip()
    fake.head_sha = fixed_head
    worker = make_worker(conn, fake, clone_base, {**CANNED, "comments": []})
    db.enqueue(conn, 99, "octo/app", 1, fixed_head, base_sha, payload={"action": "synchronize"})
    worker.run_once()

    [edit] = [b for m, path, b in fake.calls if m == "PATCH" and path.endswith("/pulls/comments/777")]
    assert f"✅ **Fixed** in {fixed_head[:7]}" in edit["body"] and edit["body"].rstrip().endswith("<!-- redline:bug -->")
    assert "fixed: 1" in conn.execute("SELECT error FROM jobs ORDER BY id DESC LIMIT 1").fetchone()["error"]


def test_review_command_says_so_when_nothing_is_found(conn, playground):
    repo, clone_base, base_sha, head_sha, fake = playground
    db.enqueue(
        conn,
        99,
        "octo/app",
        1,
        head_sha,
        base_sha,
        kind="command",
        payload={"author": "octocat", "command": "review", "args": "", "comment_id": 503, "source": "issue_comment"},
        dedupe_key="503",
    )
    make_worker(conn, fake, clone_base, {**CANNED, "comments": []}).run_once()
    assert fake.posted("/reviews") == []
    [reply] = fake.posted("/issues/1/comments")
    assert reply["body"].startswith("### 🔍 Redline found no issues\n\nReviewed 1 file in this pull request.")


def test_test_command_never_targets_a_test_file(conn, make_repo, tmp_path, monkeypatch):
    monkeypatch.delenv("REDLINE_SANDBOX", raising=False)
    big_test = "def test_a():\n" + "".join(f"    assert {i} == {i}\n" for i in range(40))
    repo, _, _ = make_repo({"stats.py": BASE}, {"stats.py": HEAD, "tests/test_stats.py": big_test})
    clone_base, base_sha, head_sha = serve_as_github(repo, tmp_path)
    fake = FakeGitHub(head_sha, base_sha)
    db.enqueue(
        conn,
        99,
        "octo/app",
        1,
        head_sha,
        base_sha,
        kind="command",
        payload={"author": "octocat", "command": "test", "args": "", "comment_id": 504, "source": "issue_comment"},
        dedupe_key="504",
    )
    make_worker(conn, fake, clone_base).run_once()
    note = conn.execute("SELECT error FROM jobs").fetchone()["error"]
    assert "test_test_" not in note and "tests/test_stats" in note  # tests for stats.py, not for the test file


def test_every_job_records_what_its_model_calls_cost(conn, playground):
    repo, clone_base, base_sha, head_sha, fake = playground
    db.enqueue(conn, 99, "octo/app", 1, head_sha, base_sha, payload={"action": "opened"})
    db.enqueue(
        conn,
        99,
        "octo/app",
        1,
        head_sha,
        base_sha,
        kind="command",
        payload={"author": "octocat", "command": "ask", "args": "why?", "comment_id": 505, "source": "issue_comment"},
        dedupe_key="505",
    )
    worker = make_worker(conn, fake, clone_base)
    worker.run_once()
    worker.run_once()
    rows = conn.execute("SELECT what, calls FROM model_usage ORDER BY id").fetchall()
    assert rows == [{"what": "opened", "calls": 2}, {"what": "ask", "calls": 1}]  # description + review, then the answer
    review = conn.execute("SELECT calls FROM reviews").fetchone()
    assert review["calls"] == 1  # the review counts its own call, not the description's


def test_past_review_costs_are_copied_into_usage_once(conn):
    job_id = db.enqueue(conn, 7, "o/r", 3, "h", "b")
    conn.execute(
        """INSERT INTO reviews (job_id, repo, pr_number, head_sha, model, comments, dropped, calls, cost_usd, latency_s)
           VALUES (%s, 'o/r', 3, 'h', 'm', '[]', '[]', 2, 0.25, 1)""",
        (job_id,),
    )
    db.init_schema(conn)
    db.init_schema(conn)  # runs on every start: must not copy twice
    assert conn.execute("SELECT count(*) AS n, sum(cost_usd) AS usd FROM model_usage").fetchone() == {"n": 1, "usd": 0.25}


# --------------------------------------------- one bad job never stops the rest


def test_a_file_that_is_not_utf8_is_reviewed(conn, playground):
    repo, clone_base, base_sha, _, fake = playground
    (repo / "stats.py").write_bytes((HEAD + "\nNAME = 'caf\u00e9'\n").encode("latin-1"))
    subprocess.run(["git", "-C", str(repo), "commit", "-qam", "latin-1"], check=True)
    subprocess.run(["git", "-C", str(repo), "update-ref", "refs/pull/1/head", "pr"], check=True)
    head_sha = subprocess.run(["git", "-C", str(repo), "rev-parse", "pr"], capture_output=True, text=True).stdout.strip()
    fake.head_sha = head_sha
    db.enqueue(conn, 99, "octo/app", 1, head_sha, base_sha, payload={"action": "opened"})
    make_worker(conn, fake, clone_base).run_once()
    assert conn.execute("SELECT status FROM jobs").fetchone()["status"] == "done"
    assert len(fake.posted("/reviews")) == 1


def test_an_unexpected_error_fails_one_job_and_the_worker_goes_on(conn, playground, monkeypatch):
    repo, clone_base, base_sha, head_sha, fake = playground
    db.enqueue(conn, 99, "octo/app", 1, head_sha, base_sha, payload={"action": "opened"})
    db.enqueue(
        conn,
        99,
        "octo/app",
        1,
        head_sha,
        base_sha,
        kind="command",
        payload={"author": "octocat", "command": "ask", "args": "why?", "comment_id": 600, "source": "issue_comment"},
        dedupe_key="600",
    )
    worker = make_worker(conn, fake, clone_base)
    process = worker.process

    def first_job_breaks(job):
        if job.kind == "pr_event":
            raise RuntimeError("internal detail")
        return process(job)

    monkeypatch.setattr(worker, "process", first_job_breaks)
    assert worker.run_once() and worker.run_once()
    broken, asked = conn.execute("SELECT status, error, attempts FROM jobs ORDER BY id").fetchall()
    assert broken == {"status": "failed", "error": "unexpected error: RuntimeError", "attempts": 1}  # not retried
    assert asked["status"] == "done"
    [status] = [b for b in fake.posted(head_sha) if b and b.get("state") == "error"]
    assert status["description"] == "Review failed: something went wrong on Redline's side"


def test_a_job_that_keeps_killing_the_worker_is_given_up(conn):
    db.enqueue(conn, 1, "o/r", 1, "a", "b")
    for attempt in range(1, db.MAX_ATTEMPTS + 1):
        assert db.claim(conn).attempts == attempt
        conn.execute("UPDATE jobs SET updated_at = now() - interval '1 hour'")  # the worker died mid-job
        db.recover_stuck(conn)
    assert conn.execute("SELECT status FROM jobs").fetchone()["status"] == "failed"
    assert db.claim(conn) is None


# ------------------------- only people with write access can spend the AI key

STRANGER = {"login": "stranger", "type": "User"}


def run_job(conn, fake, clone_base, base_sha, *, kind="pr_event", key="", **payload):
    """Queue one job, run it, and return (job row, number of paid model calls)."""
    db.enqueue(conn, 99, "octo/app", 1, fake.head_sha, base_sha, kind=kind, payload=payload, dedupe_key=key)
    make_worker(conn, fake, clone_base).run_once()
    job = conn.execute("SELECT id, status, error FROM jobs ORDER BY id DESC LIMIT 1").fetchone()
    calls = conn.execute("SELECT coalesce(sum(calls), 0) AS n FROM model_usage WHERE job_id = %s", (job["id"],)).fetchone()["n"]
    return job, calls


@pytest.mark.parametrize("command", ["ask", "review", "test", "describe", "improve", "docs", "changelog", "help"])
def test_commands_from_people_without_write_access_do_nothing(conn, playground, command):
    _, clone_base, base_sha, _, fake = playground
    job, calls = run_job(
        conn,
        fake,
        clone_base,
        base_sha,
        kind="command",
        key="700",
        command=command,
        args="why?",
        author="stranger",
        comment_id=700,
        source="issue_comment",
    )
    assert (job["status"], calls) == ("skipped", 0)
    assert fake.posted("/issues/1/comments") == [] and fake.posted("/reviews") == [] and fake.body == "Author notes."
    assert fake.posted("/issues/comments/700/reactions") == [{"content": "confused"}]


def test_a_strangers_pr_waits_for_someone_with_write_access(conn, playground):
    _, clone_base, base_sha, head_sha, fake = playground
    fake.author, fake.head_repo_id = STRANGER, 2
    job, calls = run_job(conn, fake, clone_base, base_sha, action="opened", sender="stranger", sender_type="User")
    assert (job["status"], calls) == ("skipped", 0)
    assert fake.body == "Author notes." and fake.posted("/reviews") == []
    [status] = fake.posted(f"/statuses/{head_sha}")
    assert (status["state"], status["description"]) == ("pending", "Waiting: someone with write access can comment /review")

    # A maintainer asks for the review...
    job, calls = run_job(
        conn,
        fake,
        clone_base,
        base_sha,
        kind="command",
        key="701",
        command="review",
        args="",
        author="octocat",
        comment_id=701,
        source="issue_comment",
    )
    assert (job["status"], calls) == ("done", 1) and len(fake.posted("/reviews")) == 1

    # ...which doesn't open the door for the stranger's next pushes.
    job, calls = run_job(
        conn, fake, clone_base, base_sha, key="push", action="synchronize", sender="stranger", sender_type="User"
    )
    assert (job["status"], calls) == ("skipped", 0)


def test_a_repo_with_automatic_reviews_off_is_not_shown_as_waiting(conn, playground):
    _, clone_base, base_sha, head_sha, fake = playground
    fake.author, fake.head_repo_id = STRANGER, 2
    fake.files = {(".redline.toml", base_sha): "[review]\nauto = false\n"}
    job, calls = run_job(conn, fake, clone_base, base_sha, action="opened", sender="stranger", sender_type="User")
    assert (job["status"], calls) == ("skipped", 0) and fake.posted(f"/statuses/{head_sha}") == []


@pytest.mark.parametrize(
    "author, sender, head_repo_id, reviewed",
    [
        ({"login": "octocat", "type": "User"}, ("octocat", "User"), 2, True),  # a maintainer working from their fork
        ({"login": "octocat", "type": "User"}, ("stranger", "User"), 2, False),  # someone else pushes to that fork
        (STRANGER, ("octocat", "User"), 2, False),  # a maintainer's push doesn't vouch for the stranger's PR
        (STRANGER, ("stranger", "User"), 1, False),  # a stranger proposing one of the repo's own branches
        ({"login": "dependabot[bot]", "type": "Bot"}, ("dependabot[bot]", "Bot"), 1, True),  # a bot the owner installed
        ({"login": "octocat", "type": "User"}, ("Copilot", "Bot"), 1, True),  # Copilot's agent pushing to your PR
        ({"login": "their-bot[bot]", "type": "Bot"}, ("their-bot[bot]", "Bot"), 2, False),  # a stranger's bot, from a fork
        ({"login": "their-bot[bot]", "type": "Bot"}, ("their-bot[bot]", "Bot"), None, False),  # the fork is gone
    ],
)
def test_automatic_reviews_need_a_trusted_author_and_pusher(conn, playground, author, sender, head_repo_id, reviewed):
    _, clone_base, base_sha, _, fake = playground
    fake.author, fake.head_repo_id = author, head_repo_id
    job, calls = run_job(conn, fake, clone_base, base_sha, action="synchronize", sender=sender[0], sender_type=sender[1])
    assert (job["status"] == "done", calls > 0) == (reviewed, reviewed), job


def test_nothing_runs_while_github_cannot_say_who_has_access(conn, playground):
    _, clone_base, base_sha, _, fake = playground
    fake.permissions = None
    job, calls = run_job(conn, fake, clone_base, base_sha, action="opened", sender="octocat", sender_type="User")
    assert (job["status"], calls) == ("queued", 0)  # tried again later, not run and not dropped


# ------------------------------------------------- an account's spending limit


def limited_worker(conn, fake, clone_base, limit, spent=0.0, model="openai/gpt-4o-mini"):
    """A worker whose account has a monthly limit; the canned answers cost a little, like real ones."""
    config = ReviewConfig(
        model=model, llm_kwargs={"mock_response": json.dumps(CANNED)}, budget=AccountBudget(limit, spent, "January 1")
    )
    return Worker(
        conn,
        lambda _id: "",
        lambda job: config,
        api_base="https://api.github.test",
        clone_base=clone_base,
        transport=httpx.MockTransport(fake),
    )


def test_the_accounts_limit_counts_this_months_spend_only(conn, monkeypatch):
    monkeypatch.setenv("REDLINE_SECRET_KEY", SECRET)
    installations.save(conn, 99, "octo", "anthropic/claude-sonnet-5-6", "sk-ant-user-key")
    job_id = db.enqueue(conn, 99, "octo/app", 1, "h", "b")
    job = db.Job(id=job_id, installation_id=99, repo="octo/app", pr_number=1, head_sha="h", base_sha="b", attempts=1)
    resolve = installations.config_resolver(conn)
    assert resolve(job).budget is None  # no limit unless the account sets one

    conn.execute("UPDATE installations SET monthly_limit_usd = 5")
    db.save_usage(conn, job, "opened", "m", 1, 2.0)
    db.save_usage(conn, job, "opened", "m", 1, 40.0)
    conn.execute(
        "UPDATE model_usage SET created_at = date_trunc('month', now(), 'UTC') - interval '1 second' WHERE cost_usd = 40"
    )
    db.save_usage(conn, db.Job(**{**vars(job), "installation_id": 7}), "opened", "m", 1, 30.0)  # another account's
    budget = resolve(job).budget
    assert (budget.limit_usd, budget.spent_usd) == (5.0, 2.0)

    # Removing the key and adding another keeps the limit the account chose.
    db.remove_key(conn, 99)
    installations.save(conn, 99, "octo", "openai/gpt-4o-mini", "sk-new-key")
    assert resolve(job).budget.limit_usd == 5.0


def test_a_reached_limit_pauses_reviews_before_any_call(conn, playground):
    _, clone_base, base_sha, head_sha, fake = playground
    db.enqueue(conn, 99, "octo/app", 1, head_sha, base_sha, payload={"action": "opened"})
    limited_worker(conn, fake, clone_base, limit=12.5, spent=12.51).run_once()
    [status] = fake.posted(f"/statuses/{head_sha}")
    assert (status["state"], status["description"]) == ("error", "Paused until January 1: monthly AI spending limit reached")

    db.enqueue(
        conn,
        99,
        "octo/app",
        1,
        head_sha,
        base_sha,
        kind="command",
        dedupe_key="800",
        payload={"author": "octocat", "command": "ask", "args": "why?", "comment_id": 800, "source": "issue_comment"},
    )
    limited_worker(conn, fake, clone_base, limit=12.5, spent=12.51).run_once()
    [reply] = fake.posted("/issues/1/comments")
    assert "paused until January 1" in reply["body"] and "Redline dashboard" in reply["body"]
    assert "12.5" not in reply["body"]  # pull requests can be public; the amounts aren't

    assert conn.execute("SELECT count(*) AS n FROM model_usage").fetchone()["n"] == 0
    assert [j["status"] for j in conn.execute("SELECT status FROM jobs").fetchall()] == ["skipped", "skipped"]


def test_a_limit_reached_partway_keeps_what_was_paid_for(conn, playground, monkeypatch):
    monkeypatch.setenv("REDLINE_CACHE", "off")  # as hosted; a cached answer is free, so the limit lets it through
    _, clone_base, base_sha, head_sha, fake = playground
    db.enqueue(conn, 99, "octo/app", 1, head_sha, base_sha, payload={"action": "opened"})
    limited_worker(conn, fake, clone_base, limit=0.000001).run_once()  # room for the description, not the review
    assert "### ✨ Summary by Redline" in fake.body and fake.posted("/reviews") == []
    assert fake.posted(f"/statuses/{head_sha}")[-1]["description"].startswith("Paused until January 1")
    usage = conn.execute("SELECT calls, cost_usd FROM model_usage").fetchone()
    assert usage["calls"] == 1 and usage["cost_usd"] > 0  # the call that did run still counts


def test_a_limit_needs_a_model_with_a_known_price(conn, playground):
    _, clone_base, base_sha, head_sha, fake = playground
    db.enqueue(conn, 99, "octo/app", 1, head_sha, base_sha, payload={"action": "opened"})
    limited_worker(conn, fake, clone_base, limit=10, model="openai/made-up-model").run_once()
    assert "price is unknown" in fake.posted(f"/statuses/{head_sha}")[-1]["description"]
    assert conn.execute("SELECT count(*) AS n FROM model_usage").fetchone()["n"] == 0


# ----------------------------------------------------------------- uninstalling


def rows_per_table(conn, installation_id):
    counts = {
        table: conn.execute(f"SELECT count(*) AS n FROM {table} WHERE installation_id = %s", (installation_id,)).fetchone()["n"]
        for table in ("installations", "jobs", "comment_feedback", "model_usage")
    }
    counts["reviews"] = conn.execute(
        "SELECT count(*) AS n FROM reviews r JOIN jobs j ON j.id = r.job_id WHERE j.installation_id = %s", (installation_id,)
    ).fetchone()["n"]
    return counts


def test_uninstalling_deletes_everything_for_that_account_only(conn, playground, monkeypatch):
    monkeypatch.setenv("REDLINE_SECRET_KEY", SECRET)
    _, clone_base, base_sha, head_sha, fake = playground
    for installation_id, pr in ((99, 1), (7, 1)):
        installations.save(conn, installation_id, f"account-{installation_id}", "openai/gpt-4o-mini", "sk-user-key")
        db.enqueue(
            conn,
            installation_id,
            "octo/app",
            pr,
            head_sha,
            base_sha,
            dedupe_key=str(installation_id),
            payload={"action": "opened"},
        )
        make_worker(conn, fake, clone_base).run_once()
        row = {
            "github_comment_id": installation_id,
            "installation_id": installation_id,
            "repo": "octo/app",
            "pr_number": pr,
            "path": "stats.py",
            "line": 3,
            "model": "m",
            "kind": "bug",
            "thumbs_up": 0,
            "thumbs_down": 0,
            "has_suggestion": True,
            "suggestion_applied": False,
            "pr_merged": False,
        }
        db.save_feedback(conn, [row])
    everything = {"installations": 1, "jobs": 1, "comment_feedback": 1, "model_usage": 1, "reviews": 1}
    assert rows_per_table(conn, 99) == rows_per_table(conn, 7) == everything

    db.forget_installation(conn, 99)
    assert rows_per_table(conn, 99) == dict.fromkeys(everything, 0)
    assert rows_per_table(conn, 7) == everything
    assert conn.execute("SELECT count(*) AS n FROM reviews").fetchone()["n"] == 1  # no orphans left behind
    db.forget_installation(conn, 99)  # a redelivered webhook is harmless


def test_uninstalling_during_a_review_leaves_nothing_and_the_worker_goes_on(conn, playground, monkeypatch):
    _, clone_base, base_sha, head_sha, fake = playground
    worker = make_worker(conn, fake, clone_base)
    other = db.connect(TEST_DB)
    monkeypatch.setattr(
        "redline.worker.review_files",
        lambda *args, **kwargs: db.forget_installation(other, 99) or ReviewResult(model="m"),
    )
    db.enqueue(conn, 99, "octo/app", 1, head_sha, base_sha, payload={"action": "opened"})
    db.enqueue(
        conn,
        7,
        "octo/app",
        1,
        head_sha,
        base_sha,
        kind="command",
        dedupe_key="900",
        payload={"author": "octocat", "command": "help", "comment_id": 900, "source": "issue_comment"},
    )
    assert worker.run_once()  # must not raise
    assert rows_per_table(conn, 99) == {"installations": 0, "jobs": 0, "comment_feedback": 0, "model_usage": 0, "reviews": 0}
    assert worker.run_once()
    assert conn.execute("SELECT status FROM jobs WHERE installation_id = 7").fetchone()["status"] == "done"
    other.close()
