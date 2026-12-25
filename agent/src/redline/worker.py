"""Takes jobs from the queue and runs them. Start with `redline worker`.

Two kinds of jobs:
- pr_event: a PR was opened or got new commits. Runs the tools .redline.toml
  turns on automatically: describe (on open) and review (on open, and for each
  push only the new commits).
- command: someone typed /review, /describe, /ask, /improve, /docs, /changelog
  or /help in a PR comment or an inline comment thread.
- feedback: a PR closed. Records the reactions on Redline's comments and whether
  its suggested fixes were committed (GitHub sends no webhook for reactions).

Each job runs on its installation's own model and key when it has stored one
(see installations.py), otherwise on the server's. Because that key pays for every
model call, only people with write access to the repo can set one off: anyone else's
commands are ignored, and their PRs wait until someone with write access types /review.

Every job fetches just enough of the repo into a temp folder to diff the PR and
read related code, then posts its results to GitHub. Run several workers for
more throughput: the queue hands each one a different job.
"""

import base64
import logging
import os
import re
import signal
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path

import httpx
import psycopg

from redline import crypto, db, installations, sandbox
from redline.config import RepoConfig, parse_config
from redline.core.context import gather_context
from redline.core.diff import load_diff, restrict_to_new_changes
from redline.core.engine import ReviewConfig, review_files
from redline.core.lang import is_test_path
from redline.core.llm import LLM, LLMError, SpendLimitReached
from redline.core.models import ReviewResult
from redline.feedback import SUGGESTION, comment_kind, suggestion_applied
from redline.feedback import collect as collect_feedback
from redline.github.auth import API, AppCredentials, InstallationTokens
from redline.github.client import GitHubClient, GitHubError
from redline.github.commands import help_text
from redline.github.format import (
    comment_body,
    is_redline_comment,
    mark_fixed,
    not_reviewed,
    review_comments,
    review_summary,
    status_description,
)
from redline.tools import PRContext, ask, changelog, describe, improve, testgen

log = logging.getLogger("redline.worker")

GIT_TIMEOUT = 300  # seconds; a stuck fetch must not hold up every other account
# Providers quote part of a rejected key in their errors, and Redline posts those errors on pull requests.
KEY_LIKE = re.compile(r"\b(?:sk|gsk|xai|fw)[-_][\w*-]{4,}|\bAIza[\w*-]{4,}")


class Skip(Exception):
    """The job no longer needs doing."""


class Checkout:
    """A temp folder with the PR fetched into it. The token is sent as a one-off HTTP
    header, never put in the URL or git config, so it can't end up in logs or on disk."""

    def __init__(self, workdir: Path, clone_url: str, token: str | None, pr_number: int):
        self.workdir = workdir
        self.clone_url = clone_url
        self.token = token
        self.pr_number = pr_number
        self.head_ref = f"+refs/pull/{pr_number}/head:refs/redline/head"

    def git(self, *args: str, check: bool = True) -> str:
        auth = []
        if self.token:
            basic = base64.b64encode(f"x-access-token:{self.token}".encode()).decode()
            auth = ["-c", f"http.extraHeader=Authorization: Basic {basic}"]
        cmd = ["git", "-C", str(self.workdir), *auth, *args]
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, errors="replace", check=check, timeout=GIT_TIMEOUT)
        except subprocess.TimeoutExpired:
            # Reported as a plain git failure: the timeout's own message quotes the command, token included.
            raise subprocess.CalledProcessError(-1, "git", stderr=f"{args[0]} took longer than {GIT_TIMEOUT}s") from None
        return result.stdout.strip()

    def fetch(self, base_sha: str, head_sha: str) -> str:
        """Fetch base and PR head. Returns the merge base."""
        self.git("init", "-q")
        self.git("fetch", "-q", "--no-tags", "--depth=50", self.clone_url, base_sha, self.head_ref)
        if self.git("rev-parse", "refs/redline/head") != head_sha:
            raise Skip("PR has newer commits")
        for deepen in ("--deepen=200", "--deepen=2000", "--unshallow"):
            try:
                return self.git("merge-base", base_sha, head_sha)
            except subprocess.CalledProcessError:
                self.git("fetch", "-q", "--no-tags", deepen, self.clone_url, base_sha, self.head_ref)
        return self.git("merge-base", base_sha, head_sha)

    def has_commit(self, sha: str) -> bool:
        """Make sure `sha` is available locally (fetching it if needed)."""
        if self._exists(sha):
            return True
        try:
            self.git("fetch", "-q", "--no-tags", "--depth=50", self.clone_url, sha)
        except subprocess.CalledProcessError:
            return False
        return self._exists(sha)

    def _exists(self, sha: str) -> bool:
        return (
            subprocess.run(
                ["git", "-C", str(self.workdir), "cat-file", "-e", f"{sha}^{{commit}}"], capture_output=True
            ).returncode
            == 0
        )

    def is_ancestor(self, older: str, newer: str) -> bool:
        return (
            subprocess.run(
                ["git", "-C", str(self.workdir), "merge-base", "--is-ancestor", older, newer], capture_output=True
            ).returncode
            == 0
        )

    def read(self, ref: str, path: str) -> str | None:
        cmd = ["git", "-C", str(self.workdir), "show", f"{ref}:{path}"]
        result = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
        return result.stdout if result.returncode == 0 else None

    def materialize(self, ref: str) -> None:
        """Check out real files (only needed to run tests; everything else reads from git)."""
        self.git("checkout", "-q", "--force", "--detach", ref)

    def find_tests_for(self, ref: str, src_path: str) -> str | None:
        """An existing test file that mentions the changed module, to use as a style example."""
        stem = src_path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        result = subprocess.run(
            [
                "git",
                "-C",
                str(self.workdir),
                "grep",
                "-l",
                "-w",
                "-I",
                "-e",
                stem,
                ref,
                "--",
                "*test*",
                "*Test*",
                "*spec*",
                "*__tests__*",
            ],
            capture_output=True,
            text=True,
            errors="replace",
        )
        for row in result.stdout.splitlines():
            path = row.split(":", 1)[1]
            if path != src_path:
                return path
        return None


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

    # ------------------------------------------------------------------ loop

    def run_forever(
        self,
        idle_sleep: float = 2.0,
        *,
        wake: threading.Event | None = None,
        max_idle: float = 6 * 3600,
        handle_signals: bool = True,
    ) -> None:
        """Work through the queue until stopped.

        Without `wake`, an idle worker checks the queue every `idle_sleep` seconds. With it (the
        webhook server sets it when it queues a job), an idle worker sleeps until woken or until
        the next retry is due, so a database that pauses when idle (Neon's free plan) can pause.
        """
        if handle_signals:  # only possible on the main thread
            signal.signal(signal.SIGTERM, lambda *_: self.stop())
            signal.signal(signal.SIGINT, lambda *_: self.stop())
        self._wake = wake
        db.recover_stuck(self.conn)
        log.info("worker started")
        while not self.stopping:
            try:
                if self.run_once():
                    continue
                if wake is None:
                    time.sleep(idle_sleep)
                    continue
                due = db.seconds_until_next_job(self.conn)
                wake.wait(max_idle if due is None else min(max(due, 0.5), max_idle))
                wake.clear()
            except psycopg.OperationalError as exc:
                log.warning("database unavailable, retrying in 30s: %s", exc)
                time.sleep(30)
        log.info("worker stopped")

    def stop(self) -> None:
        self.stopping = True
        if getattr(self, "_wake", None) is not None:
            self._wake.set()

    def run_once(self) -> bool:
        job = db.claim(self.conn)
        if job is None:
            return False
        what = job.payload.get("command") or job.payload.get("action") or job.kind
        log.info("job %s: %s#%s %s (attempt %s)", job.id, job.repo, job.pr_number, what, job.attempts)
        try:
            outcome = self.process(job)
            db.finish(self.conn, job.id, "done", outcome)
            log.info("job %s: %s", job.id, outcome)
        except Skip as exc:
            db.finish(self.conn, job.id, "skipped", str(exc))
            log.info("job %s skipped: %s", job.id, exc)
        except (LLMError, GitHubError, subprocess.CalledProcessError, httpx.HTTPError, crypto.SecretError) as exc:
            message = _describe(exc)
            state = db.fail(self.conn, job, message)
            log.warning("job %s failed (%s): %s", job.id, state, message)
            if state == "failed":
                self._report_failure(job, message)
        except psycopg.OperationalError:
            raise  # the database is unreachable: run_forever waits for it to come back
        except Exception as exc:  # noqa: BLE001
            # An odd repository or a bug may cost one job, never the worker that every account shares.
            # Not retried: it would most likely fail the same way, and the account pays for each try.
            log.exception("job %s: unexpected error", job.id)
            db.finish(self.conn, job.id, "failed", f"unexpected error: {type(exc).__name__}")
            self._report_failure(job, "something went wrong on Redline's side")
        return True

    # --------------------------------------------------------------- dispatch

    def process(self, job: db.Job) -> str:
        gh = self._gh(job)
        if job.kind == "feedback":
            return collect_feedback(self.conn, gh, job)
        pr = gh.get_pull(job.repo, job.pr_number)
        if pr.get("state") != "open":
            raise Skip("PR is closed")
        head = pr["head"]["sha"]
        if job.kind == "pr_event" and head != job.head_sha:
            raise Skip("PR has newer commits")

        command = job.payload.get("command")
        if not self._may_spend(gh, job, pr):
            self._decline(gh, job, pr)
            raise Skip("needs someone with write access to the repo")
        if command:
            self._react(gh, job, "eyes")  # so the author knows it was picked up
        if command == "help":
            self._reply(gh, job, help_text())
            return "posted help"
        try:
            review_config = self.config(job)
            if review_config.budget is not None:
                review_config.budget.check(review_config.model)  # before fetching anything
        except installations.NoModelConfigured as exc:
            self._report_paused(gh, job, head, "No AI model set up for Redline on this account", str(exc))
            raise Skip("no model configured for this installation") from exc
        except SpendLimitReached as exc:
            self._report_paused(gh, job, head, exc.status, str(exc))
            raise Skip(exc.status) from exc

        with tempfile.TemporaryDirectory(prefix="redline-") as tmp:
            co = Checkout(Path(tmp), f"{self.clone_base}/{job.repo}.git", self.tokens(job.installation_id), job.pr_number)
            base = pr["base"]["sha"]
            merge_base = co.fetch(base, head)
            cfg = parse_config(co.read(base, ".redline.toml"))
            files = [f for f in load_diff(co.workdir, merge_base, head, base_is_merge_base=True) if not cfg.ignored(f.path)]
            if not files:
                raise Skip("no reviewable changes")
            run = _Run(self, gh, job, pr, head, co, cfg, files, review_config)
            try:
                if job.kind == "pr_event":
                    return run.automatic(job.payload.get("action", ""))
                return run.command(command, job.payload.get("args", ""))
            except SpendLimitReached as exc:  # reached partway through this job
                self._report_paused(gh, job, head, exc.status, str(exc))
                raise Skip(exc.status) from exc
            finally:
                # Every model call is billed to the account's key, even when a later GitHub step fails.
                if run.llm.usage.calls:
                    what = command or job.payload.get("action") or job.kind
                    db.save_usage(self.conn, job, what, run.llm.model, run.llm.usage.calls, run.llm.usage.cost_usd)

    # ----------------------------------------------------------------- helpers

    def _gh(self, job: db.Job) -> GitHubClient:
        return GitHubClient(self.tokens(job.installation_id), transport=self.transport, base_url=self.api_base)

    def _may_spend(self, gh: GitHubClient, job: db.Job, pr: dict) -> bool:
        """Whether everyone behind this job has write access to the repo.

        For a command that's whoever typed it. For an automatic review it's the PR's author and
        whoever pushed, who can differ: a maintainer can open a PR from a contributor's fork.
        """
        if job.payload.get("command"):
            return gh.can_write(job.repo, job.payload.get("author", ""))
        author = pr.get("user") or {}
        people = {author.get("login", ""): author.get("type")}
        if job.payload.get("sender"):
            people[job.payload["sender"]] = job.payload.get("sender_type")
        # GitHub has no permission level for bots. One the owner installed (Dependabot, Copilot's
        # agent) pushes to a branch of this repo; a stranger's bot can only work from a fork.
        head_repo, base_repo = pr["head"].get("repo") or {}, pr["base"].get("repo") or {}
        own_branch = head_repo.get("id") is not None and head_repo.get("id") == base_repo.get("id")
        return all(own_branch if kind == "Bot" else gh.can_write(job.repo, login) for login, kind in people.items())

    def _decline(self, gh: GitHubClient, job: db.Job, pr: dict) -> None:
        """Show that nothing ran, without a comment: strangers could make Redline spam the PR with those."""
        if job.payload.get("command"):
            self._react(gh, job, "confused")
            return
        # A repo that turned automatic reviews off isn't waiting for anything.
        if parse_config(gh.get_file_text(job.repo, ".redline.toml", pr["base"]["sha"])).review.auto:
            waiting = "Waiting: someone with write access can comment /review"
            gh.set_status(job.repo, pr["head"]["sha"], "pending", waiting)

    def _react(self, gh: GitHubClient, job: db.Job, emoji: str) -> None:
        """Answer the command comment with a reaction; not worth failing the job over."""
        try:
            gh.react(job.repo, job.payload["comment_id"], emoji, review_comment=job.payload.get("source") == "review_comment")
        except (GitHubError, httpx.HTTPError, KeyError):
            pass

    def _reply(self, gh: GitHubClient, job: db.Job, body: str) -> None:
        thread = job.payload.get("thread")
        if thread:
            gh.reply_in_thread(job.repo, job.pr_number, thread["reply_to"], body)
        else:
            gh.comment(job.repo, job.pr_number, body)

    def _report_paused(self, gh: GitHubClient, job: db.Job, head: str, status: str, reply: str) -> None:
        """The account has to change something before Redline can go on: say so on the check, or to whoever asked."""
        try:
            if job.kind == "pr_event":
                gh.set_status(job.repo, head, "error", status)
            else:
                self._reply(gh, job, f"⚠️ {reply}")
        except (GitHubError, httpx.HTTPError) as exc:
            log.warning("job %s: could not report %r: %s", job.id, status, exc)

    def _report_failure(self, job: db.Job, message: str) -> None:
        try:
            gh = self._gh(job)
            if job.kind == "pr_event":
                gh.set_status(job.repo, job.head_sha, "error", f"Review failed: {message}")
            else:
                self._reply(gh, job, f"⚠️ Redline couldn't run `/{job.payload.get('command')}`: {message}")
        except (GitHubError, httpx.HTTPError) as exc:
            log.warning("job %s: could not report failure: %s", job.id, exc)


class _Run:
    """Everything one job needs once the PR is checked out."""

    def __init__(
        self, w: Worker, gh: GitHubClient, job: db.Job, pr: dict, head: str, co: Checkout, cfg: RepoConfig, files, base_config
    ):
        self.w, self.gh, self.job, self.pr, self.head, self.co, self.cfg, self.files = w, gh, job, pr, head, co, cfg, files
        self.base_config = base_config
        self.llm = LLM(
            self.base_config.model,
            api_key=self.base_config.api_key,
            extra=self.base_config.llm_kwargs,
            budget=self.base_config.budget,
        )
        self._context: str | None = None

    @property
    def context(self) -> str:
        if self._context is None:
            self._context = gather_context(self.co.workdir, self.head, self.files)
        return self._context

    def pr_context(self, files=None) -> PRContext:
        return PRContext(
            self.pr.get("title", ""), self.pr.get("body") or "", files or self.files, self.context, self.cfg.extra_instructions
        )

    # -------------------------------------------------------------- automatic

    def automatic(self, action: str) -> str:
        done = []
        pushed = action == "synchronize"
        # Refreshed on every push too, so the description never describes a bug that's been fixed.
        if self.cfg.describe.auto and (pushed or action in ("opened", "ready_for_review", "reopened")):
            done.append(self.describe())
        if self.cfg.review.auto:
            if pushed:
                done.append(self.mark_fixed())
            done.append(self.review(incremental=pushed))
        return "; ".join(done) or "nothing enabled in .redline.toml"

    # --------------------------------------------------------------- commands

    def command(self, name: str, args: str) -> str:
        if name == "review":
            return self.review(incremental=False)
        if name == "describe":
            return self.describe()
        if name == "ask":
            return self.ask(args)
        if name in ("improve", "docs"):
            return self.improve(docs=name == "docs")
        if name == "changelog":
            return self.changelog()
        if name == "test":
            return self.test()
        raise Skip(f"unknown command {name}")

    # ------------------------------------------------------------------ tools

    def review(self, incremental: bool) -> str:
        files, since = self.files, None
        if incremental:
            files, since = self._new_changes()
            if not files:
                return "review: no new changes since last review"
        config = ReviewConfig(
            model=self.base_config.model,
            api_key=self.base_config.api_key,
            llm_kwargs=self.base_config.llm_kwargs,
            use_context=self.base_config.use_context,
            use_critique=self.cfg.review.critique,
            min_confidence=self.cfg.review.min_confidence,
            max_comments=self.cfg.review.max_comments,
            extra_instructions=self.cfg.extra_instructions,
        )
        self.gh.set_status(self.job.repo, self.head, "pending", "Reviewing…")
        result = review_files(files, config, self.llm, repo=self.co.workdir, head=self.head)
        n = len(files) - len(result.skipped_files)
        review_id = self._post_review(result, since, files_reviewed=n)
        if not result.comments and self.job.kind == "command":
            # Automatic reviews stay quiet when there's nothing to say; a /review someone typed gets an answer.
            self.w._reply(
                self.gh,
                self.job,
                f"### 🔍 Redline found no issues\n\nReviewed {n} file{'s' if n != 1 else ''} in this pull request"
                f"{not_reviewed(result)}.\n\n<sub>{self.llm.model} · {result.latency_s:.0f} s</sub>",
            )
        db.save_review(self.w.conn, self.job, result, review_id, head_sha=self.head)
        status = status_description(result)
        if self.cfg.warnings:
            status += " · check .redline.toml"  # the details are in the review summary
        self.gh.set_status(self.job.repo, self.head, "success", status)
        scope = f" (new commits since {since[:7]})" if since else ""
        return f"review{scope}: {len(result.comments)} comments, {len(result.dropped)} dropped"

    def _new_changes(self):
        """The part of the PR changed since Redline's last review, or the whole PR if that's unknown."""
        last = db.last_reviewed_head(self.w.conn, self.job.repo, self.job.pr_number)
        if not last or last == self.head:
            return self.files, None
        if not self.co.has_commit(last) or not self.co.is_ancestor(last, self.head):
            return self.files, None  # force-push or unknown history: review everything
        new = load_diff(self.co.workdir, last, self.head, base_is_merge_base=True)
        return restrict_to_new_changes(self.files, new), last

    def _post_review(self, result: ReviewResult, since: str | None, files_reviewed: int | None = None) -> int | None:
        if not result.comments:
            return None
        summary = review_summary(result, repo=self.job.repo, head=self.head, since=since, files_reviewed=files_reviewed)
        if self.cfg.warnings:
            summary += "\n\n> [!WARNING]\n> **Problems in `.redline.toml`** (defaults used instead):\n" + "\n".join(
                f"> - {w}" for w in self.cfg.warnings
            )
        try:
            return self.gh.create_review(self.job.repo, self.job.pr_number, self.head, summary, review_comments(result))["id"]
        except GitHubError as exc:
            if "422" not in str(exc):
                raise
            log.warning("job %s: inline comments rejected, posting as one comment: %s", self.job.id, exc)
            listing = "\n\n---\n\n".join(f"`{c.path}:{c.line}`\n\n{comment_body(c)}" for c in result.comments)
            return self.gh.create_review(self.job.repo, self.job.pr_number, self.head, summary + "\n\n" + listing, [])["id"]

    def mark_fixed(self) -> str:
        """Note "Fixed in <commit>" on Redline's comments whose suggested fix is now in the PR."""
        try:
            comments = self.gh.list_review_comments(self.job.repo, self.job.pr_number)
        except GitHubError:
            return "fixed: unknown"
        marked = 0
        for c in comments:
            body = c.get("body") or ""
            if not is_redline_comment(c) or comment_kind(body) != "bug" or "✅ **Fixed**" in body:
                continue
            match, reviewed = SUGGESTION.search(body), c.get("original_commit_id")
            if not match or not reviewed:
                continue
            if suggestion_applied(match.group(1), self.co.read(reviewed, c["path"]), self.co.read(self.head, c["path"])):
                self.gh.update_review_comment(self.job.repo, c["id"], mark_fixed(body, self.head))
                marked += 1
        return f"fixed: {marked}"

    def describe(self) -> str:
        d = describe.run(self.llm, self.pr_context())
        body = describe.merge_into_body(self.pr.get("body"), describe.render(d, head=self.head))
        self.gh.update_pull(self.job.repo, self.job.pr_number, body=body)
        return f"describe: {len(d.changes)} files, risk {d.risk}"

    def ask(self, question: str) -> str:
        if not question.strip():
            self.w._reply(self.gh, self.job, "Usage: `/ask <your question about this PR>`")
            return "ask: empty question"
        thread = dict(self.job.payload.get("thread") or {}) or None
        if thread and thread.get("reply_to") != self.job.payload.get("comment_id"):
            try:
                thread["parent_body"] = self.gh.get_review_comment(self.job.repo, thread["reply_to"]).get("body", "")
            except GitHubError:
                pass
        answer = ask.run(self.llm, self.pr_context(), question, thread)
        self.w._reply(self.gh, self.job, ask.render(question, answer, model=self.llm.model))
        return "ask: answered"

    def improve(self, docs: bool) -> str:
        suggestions = improve.run(self.llm, self.pr_context(), docs=docs, taken=self._redline_bug_lines())
        label = "documentation suggestion" if docs else "improvement"
        if not suggestions:
            self.w._reply(self.gh, self.job, f"Redline has no {label}s for this PR.")
            return f"{'docs' if docs else 'improve'}: none"
        n = len(suggestions)
        body = f"### 💡 Redline suggests {n} {label}{'s' if n != 1 else ''}\n\nEach one can be committed with one click."
        self.gh.create_review(self.job.repo, self.job.pr_number, self.head, body, improve.review_comments(suggestions))
        return f"{'docs' if docs else 'improve'}: {n} suggestions"

    def _redline_bug_lines(self) -> set[tuple[str, int]]:
        """Lines where Redline's bug review already commented, so /improve doesn't repeat it."""
        try:
            comments = self.gh.list_review_comments(self.job.repo, self.job.pr_number)
        except GitHubError:
            return set()
        lines = set()
        for c in comments:
            if not is_redline_comment(c) or comment_kind(c["body"]) != "bug":
                continue  # not Redline's, or an earlier /improve suggestion rather than a bug comment
            end = c.get("line") or c.get("original_line")
            start = c.get("start_line") or end
            if end:
                lines.update((c["path"], n) for n in range(start, end + 1))
        return lines

    def changelog(self) -> str:
        entry = changelog.run(self.llm, self.pr_context())
        has_changelog = self.co.read(self.head, "CHANGELOG.md") is not None
        self.w._reply(self.gh, self.job, changelog.render(entry, self.job.pr_number, has_changelog))
        return f"changelog: {entry.section}"

    def test(self) -> str:
        # Tests are for the code the PR changes, never for its test files.
        coded = [f for f in self.files if f.language and not is_test_path(f.path)]
        if not coded:
            self.w._reply(self.gh, self.job, "Redline found no changed source files in a supported language to write tests for.")
            return "test: no supported files"
        target = max(coded, key=lambda f: len(f.added_lines))  # the file the PR changes most
        lang = target.language if target.language != "tsx" else "typescript"
        framework = testgen.detect_framework(lang, lambda path: self.co.read(self.head, path))
        example_path = self.co.find_tests_for(self.head, target.path)
        example = None
        if example_path:
            example = "\n".join((self.co.read(self.head, example_path) or "").splitlines()[:80])
        pr = self.pr_context([target])
        tests = testgen.run(self.llm, pr, lang, framework, example)
        tests.path = testgen.safe_path(
            tests.path,
            testgen.default_path(target.path, lang),
            exists=lambda path: self.co.read(self.head, path) is not None,
        )
        result = None
        if sandbox.enabled():
            self.co.materialize(self.head)
            result = sandbox.run_tests(self.co.workdir, lang, tests.path, tests.code, framework=framework)
        self.w._reply(self.gh, self.job, testgen.render(tests, lang, result))
        return f"test: {tests.path} ({result.status if result else 'not run'})"


def _describe(exc: Exception) -> str:
    if isinstance(exc, subprocess.CalledProcessError):
        return f"git failed: {(exc.stderr or '').strip()[:200]}"
    return KEY_LIKE.sub("<key>", str(exc))[:300]


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    conn = db.connect()
    db.init_schema(conn)
    tokens = InstallationTokens(AppCredentials.from_env())
    if not os.environ.get("REDLINE_MODEL"):
        log.info("REDLINE_MODEL is not set: only accounts with their own key (redline keys set) get reviews")
    Worker(conn, tokens.get, installations.config_resolver(conn)).run_forever()
