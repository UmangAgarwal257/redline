"""Takes review jobs from the queue and runs them. Start with `redline worker`.

For each job:
1. Skip it if the PR was closed or has newer commits (a newer job covers those).
2. Fetch just enough of the repo into a temp folder to diff the PR and read context.
3. Run the same review engine the eval uses.
4. Post one GitHub review with all inline comments, and set a `redline` commit status.
Run several workers for more throughput: the queue hands each one a different job.
"""

import base64
import logging
import os
import signal
import subprocess
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

import httpx

from redline import db
from redline.core.engine import ReviewConfig, review
from redline.core.llm import LLMError
from redline.core.models import ReviewResult
from redline.github.auth import API, AppCredentials, InstallationTokens
from redline.github.client import GitHubClient, GitHubError
from redline.github.format import review_comments, review_summary, status_description

log = logging.getLogger("redline.worker")


class Skip(Exception):
    """The job no longer needs doing."""


def checkout(workdir: Path, clone_url: str, token: str | None, base_sha: str, pr_number: int, head_sha: str) -> str:
    """Fetch the PR head and base into `workdir`. Returns the merge base.

    The token goes in a one-off HTTP header, never into the URL or git config, so it
    can't end up in logs or on disk.
    """
    def git(*args: str) -> str:
        auth = []
        if token:
            basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
            auth = ["-c", f"http.extraHeader=Authorization: Basic {basic}"]
        return subprocess.run(
            ["git", "-C", str(workdir), *auth, *args], capture_output=True, text=True, check=True
        ).stdout.strip()

    git("init", "-q")
    git("fetch", "-q", "--no-tags", "--depth=50", clone_url, base_sha, f"+refs/pull/{pr_number}/head:refs/redline/head")
    if git("rev-parse", "refs/redline/head") != head_sha:
        raise Skip("PR has newer commits")
    # Find where the PR branched off. Deepen the shallow history until git can see it.
    for deepen in ("--deepen=200", "--deepen=2000", "--unshallow"):
        try:
            return git("merge-base", base_sha, head_sha)
        except subprocess.CalledProcessError:
            git("fetch", "-q", "--no-tags", deepen, clone_url, base_sha, f"+refs/pull/{pr_number}/head:refs/redline/head")
    return git("merge-base", base_sha, head_sha)


class Worker:
    def __init__(
        self,
        conn,
        tokens: Callable[[int], str],
        config: Callable[[db.Job], ReviewConfig],
        *,
        api_base: str = API,
        clone_base: str = "https://github.com",
        transport: httpx.BaseTransport | None = None,
    ):
        self.conn = conn
        self.tokens = tokens
        self.config = config
        self.api_base = api_base
        self.clone_base = clone_base
        self.transport = transport
        self.stopping = False

    def run_forever(self, idle_sleep: float = 2.0) -> None:
        signal.signal(signal.SIGTERM, lambda *_: setattr(self, "stopping", True))
        signal.signal(signal.SIGINT, lambda *_: setattr(self, "stopping", True))
        db.recover_stuck(self.conn)
        log.info("worker started")
        while not self.stopping:
            if not self.run_once():
                time.sleep(idle_sleep)
        log.info("worker stopped")

    def run_once(self) -> bool:
        job = db.claim(self.conn)
        if job is None:
            return False
        log.info("job %s: %s#%s @ %s (attempt %s)", job.id, job.repo, job.pr_number, job.head_sha[:8], job.attempts)
        try:
            outcome = self.process(job)
            db.finish(self.conn, job.id, "done", outcome)
            log.info("job %s: %s", job.id, outcome)
        except Skip as exc:
            db.finish(self.conn, job.id, "skipped", str(exc))
            log.info("job %s skipped: %s", job.id, exc)
        except (LLMError, GitHubError, subprocess.CalledProcessError, httpx.HTTPError) as exc:
            message = _describe(exc)
            state = db.fail(self.conn, job, message)
            log.warning("job %s failed (%s): %s", job.id, state, message)
            if state == "failed":
                self._status(job, "error", f"Review failed: {message}")
        return True

    def process(self, job: db.Job) -> str:
        gh = GitHubClient(self.tokens(job.installation_id), transport=self.transport, base_url=self.api_base)
        pr = gh.get_pull(job.repo, job.pr_number)
        if pr.get("state") != "open":
            raise Skip("PR is closed")
        if pr["head"]["sha"] != job.head_sha:
            raise Skip("PR has newer commits")

        self._status(job, "pending", "Reviewing…", gh)
        with tempfile.TemporaryDirectory(prefix="redline-") as tmp:
            workdir = Path(tmp)
            token = self.tokens(job.installation_id)
            merge_base = checkout(workdir, f"{self.clone_base}/{job.repo}.git", token, job.base_sha, job.pr_number, job.head_sha)
            result = review(workdir, merge_base, job.head_sha, self.config(job), base_is_merge_base=True)

        review_id = self._post(gh, job, result)
        db.save_review(self.conn, job, result, review_id)
        gh.set_status(job.repo, job.head_sha, "success", status_description(result))
        return f"{len(result.comments)} comments, {len(result.dropped)} dropped, {result.latency_s:.0f}s"

    def _post(self, gh: GitHubClient, job: db.Job, result: ReviewResult) -> int | None:
        if not result.comments:
            return None  # stay quiet: the commit status says "No issues found"
        try:
            return gh.create_review(job.repo, job.pr_number, job.head_sha, review_summary(result), review_comments(result))["id"]
        except GitHubError as exc:
            if "422" not in str(exc):
                raise
            # GitHub rejected an inline position. Don't lose the findings: post them in the review body.
            log.warning("job %s: inline comments rejected, posting as one comment: %s", job.id, exc)
            listing = "\n\n".join(f"**{c.path}:{c.line}** · " + c.title + "\n\n" + c.body for c in result.comments)
            return gh.create_review(job.repo, job.pr_number, job.head_sha, review_summary(result) + "\n\n" + listing, [])["id"]

    def _status(self, job: db.Job, state: str, description: str, gh: GitHubClient | None = None) -> None:
        try:
            gh = gh or GitHubClient(self.tokens(job.installation_id), transport=self.transport, base_url=self.api_base)
            gh.set_status(job.repo, job.head_sha, state, description)
        except (GitHubError, httpx.HTTPError) as exc:
            log.warning("job %s: could not set status: %s", job.id, exc)


def _describe(exc: Exception) -> str:
    if isinstance(exc, subprocess.CalledProcessError):
        return f"git {exc.cmd[3:5] if len(exc.cmd) > 4 else ''} failed: {(exc.stderr or '').strip()[:200]}"
    return str(exc)[:300]


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    conn = db.connect()
    db.init_schema(conn)
    tokens = InstallationTokens(AppCredentials.from_env())
    model = os.environ.get("REDLINE_MODEL")
    if not model:
        raise RuntimeError("Set REDLINE_MODEL.")
    Worker(conn, tokens.get, lambda job: ReviewConfig(model=model)).run_forever()
