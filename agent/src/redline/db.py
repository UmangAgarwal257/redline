"""Postgres: the job queue and stored reviews.

Why a Postgres table instead of Redis or a queue service: one less thing to run,
and `SELECT ... FOR UPDATE SKIP LOCKED` lets any number of workers each claim a
different job safely. A job that fails is retried with growing delays.
"""

import json
import os
from dataclasses import dataclass, field
from datetime import datetime

import psycopg
from psycopg.rows import dict_row

MAX_ATTEMPTS = 3

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id              BIGSERIAL PRIMARY KEY,
    installation_id BIGINT      NOT NULL,
    repo            TEXT        NOT NULL,          -- owner/name
    pr_number       INTEGER     NOT NULL,
    head_sha        TEXT        NOT NULL,
    base_sha        TEXT        NOT NULL,
    status          TEXT        NOT NULL DEFAULT 'queued',  -- queued | running | done | skipped | failed
    attempts        INTEGER     NOT NULL DEFAULT 0,
    error           TEXT,
    run_after       TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS jobs_ready ON jobs (status, run_after);

-- Stage 5: jobs are either automatic PR events or commands typed in comments.
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'pr_event';   -- pr_event | command
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS payload JSONB NOT NULL DEFAULT '{}';
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS dedupe_key TEXT NOT NULL DEFAULT '';
ALTER TABLE jobs DROP CONSTRAINT IF EXISTS jobs_repo_pr_number_head_sha_key;
-- The same push, or the same command comment, never queues twice.
CREATE UNIQUE INDEX IF NOT EXISTS jobs_dedupe ON jobs (repo, pr_number, head_sha, kind, dedupe_key);

CREATE TABLE IF NOT EXISTS reviews (
    id              BIGSERIAL PRIMARY KEY,
    job_id          BIGINT      NOT NULL REFERENCES jobs(id),
    repo            TEXT        NOT NULL,
    pr_number       INTEGER     NOT NULL,
    head_sha        TEXT        NOT NULL,
    model           TEXT        NOT NULL,
    comments        JSONB       NOT NULL,
    dropped         JSONB       NOT NULL,
    calls           INTEGER     NOT NULL,
    cost_usd        DOUBLE PRECISION NOT NULL,
    latency_s       DOUBLE PRECISION NOT NULL,
    github_review_id BIGINT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE reviews ADD COLUMN IF NOT EXISTS tool TEXT NOT NULL DEFAULT 'review';

-- Bring your own key: each installation's model and encrypted API key (see crypto.py).
CREATE TABLE IF NOT EXISTS installations (
    installation_id   BIGINT PRIMARY KEY,
    account           TEXT        NOT NULL DEFAULT '',
    model             TEXT,
    api_key_encrypted TEXT,
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- The most this account wants to spend per calendar month (UTC). NULL: no limit.
ALTER TABLE installations ADD COLUMN IF NOT EXISTS monthly_limit_usd DOUBLE PRECISION;

-- What every job's model calls cost (descriptions, reviews, /ask, /test, ...), billed to the
-- installation's own key. Reviews also keep their own cost; this is the complete total.
CREATE TABLE IF NOT EXISTS model_usage (
    id              BIGSERIAL PRIMARY KEY,
    job_id          BIGINT      NOT NULL REFERENCES jobs(id),
    installation_id BIGINT      NOT NULL,
    repo            TEXT        NOT NULL,
    pr_number       INTEGER     NOT NULL,
    what            TEXT        NOT NULL,  -- opened, synchronize, ask, test, ...
    model           TEXT        NOT NULL,
    calls           INTEGER     NOT NULL,
    cost_usd        DOUBLE PRECISION NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS model_usage_installation ON model_usage (installation_id, created_at);
-- Once: jobs from before model_usage existed count with their recorded review cost.
INSERT INTO model_usage (job_id, installation_id, repo, pr_number, what, model, calls, cost_usd, created_at)
SELECT r.job_id, j.installation_id, r.repo, r.pr_number, r.tool, r.model, r.calls, r.cost_usd, r.created_at
FROM reviews r JOIN jobs j ON j.id = r.job_id
WHERE NOT EXISTS (SELECT 1 FROM model_usage u WHERE u.job_id = r.job_id);

-- Feedback on Redline's inline comments, collected when a PR closes
-- (GitHub sends no webhook for reactions).
CREATE TABLE IF NOT EXISTS comment_feedback (
    github_comment_id  BIGINT PRIMARY KEY,
    installation_id    BIGINT      NOT NULL,
    repo               TEXT        NOT NULL,
    pr_number          INTEGER     NOT NULL,
    path               TEXT        NOT NULL,
    line               INTEGER,
    model              TEXT,                  -- from the review that posted it, when known
    kind               TEXT        NOT NULL,  -- bug | improve
    thumbs_up          INTEGER     NOT NULL DEFAULT 0,
    thumbs_down        INTEGER     NOT NULL DEFAULT 0,
    has_suggestion     BOOLEAN     NOT NULL DEFAULT false,
    suggestion_applied BOOLEAN,               -- null: no suggestion, or can't tell
    pr_merged          BOOLEAN     NOT NULL DEFAULT false,
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""


@dataclass
class Job:
    id: int
    installation_id: int
    repo: str
    pr_number: int
    head_sha: str
    base_sha: str
    attempts: int
    kind: str = "pr_event"
    payload: dict = field(default_factory=dict)
    status: str = "queued"
    error: str | None = None
    created_at: datetime | None = None


class Connection:
    """A Postgres connection that reconnects once if the server closed it.

    Hosted free databases (Neon) pause when idle and drop their connections; the next
    query would otherwise fail. Statements here are single autocommit statements, so
    running one again on a fresh connection is safe.
    """

    def __init__(self, url: str):
        self.url = url
        self._conn = self._open()

    def _open(self) -> psycopg.Connection:
        return psycopg.connect(self.url, autocommit=True, row_factory=dict_row)

    def execute(self, query, params=None):
        try:
            return self._conn.execute(query, params)
        except psycopg.OperationalError:
            if not (self._conn.closed or self._conn.broken):
                raise  # a real error from a live connection, not a dropped one
            self._conn.close()
            self._conn = self._open()
            return self._conn.execute(query, params)

    def close(self) -> None:
        self._conn.close()

    def __getattr__(self, name):
        # Everything else (transaction(), closed, ...) goes to the current psycopg connection.
        return getattr(self._conn, name)


def connect(url: str | None = None) -> Connection:
    url = url or os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("Set DATABASE_URL (run scripts/dev-db.sh start for a local one).")
    return Connection(url)


def init_schema(conn) -> None:
    conn.execute(SCHEMA)


def enqueue(
    conn,
    installation_id: int,
    repo: str,
    pr_number: int,
    head_sha: str,
    base_sha: str,
    *,
    kind: str = "pr_event",
    payload: dict | None = None,
    dedupe_key: str = "",
) -> int | None:
    """Queue a job. Returns its id, or None if the same push or comment was already queued."""
    row = conn.execute(
        """INSERT INTO jobs (installation_id, repo, pr_number, head_sha, base_sha, kind, payload, dedupe_key)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
           ON CONFLICT (repo, pr_number, head_sha, kind, dedupe_key) DO NOTHING
           RETURNING id""",
        (installation_id, repo, pr_number, head_sha, base_sha, kind, json.dumps(payload or {}), dedupe_key),
    ).fetchone()
    return row["id"] if row else None


def claim(conn) -> Job | None:
    """Take the oldest ready job. Jobs other workers hold are skipped, not waited on."""
    row = conn.execute(
        """UPDATE jobs SET status = 'running', attempts = attempts + 1, updated_at = now()
           WHERE id = (
               SELECT id FROM jobs
               WHERE status = 'queued' AND run_after <= now()
               ORDER BY id
               FOR UPDATE SKIP LOCKED
               LIMIT 1
           )
           RETURNING id, installation_id, repo, pr_number, head_sha, base_sha, attempts,
                     kind, payload, status, error, created_at"""
    ).fetchone()
    return Job(**row) if row else None


def seconds_until_next_job(conn) -> float | None:
    """How long until the next queued job is ready (0 if one is ready now), or None if none are queued."""
    row = conn.execute("SELECT EXTRACT(EPOCH FROM min(run_after) - now()) AS s FROM jobs WHERE status = 'queued'").fetchone()
    return None if row["s"] is None else max(0.0, float(row["s"]))


def finish(conn, job_id: int, status: str = "done", note: str | None = None) -> None:
    conn.execute("UPDATE jobs SET status = %s, error = %s, updated_at = now() WHERE id = %s", (status, note, job_id))


def fail(conn, job: Job, error: str) -> str:
    """Record a failure: retry later (1 min, then 4 min) or give up after MAX_ATTEMPTS."""
    if job.attempts >= MAX_ATTEMPTS:
        finish(conn, job.id, "failed", error)
        return "failed"
    delay_minutes = 4 ** (job.attempts - 1)
    conn.execute(
        """UPDATE jobs SET status = 'queued', error = %s, updated_at = now(),
                  run_after = now() + make_interval(mins => %s)
           WHERE id = %s""",
        (error, delay_minutes, job.id),
    )
    return "retry"


def recover_stuck(conn, older_than_minutes: int = 15) -> int:
    """Requeue jobs left 'running' by a worker that died, and return how many.

    A job that was running every time the worker died (say, a PR too big for its memory) is
    given up after MAX_ATTEMPTS, so it can't keep taking the worker down.
    """
    rows = conn.execute(
        """UPDATE jobs
           SET status = CASE WHEN attempts >= %(max)s THEN 'failed' ELSE 'queued' END,
               error = CASE WHEN attempts >= %(max)s THEN 'gave up: the worker died on every attempt' ELSE error END,
               updated_at = now()
           WHERE status = 'running' AND updated_at < now() - make_interval(mins => %(minutes)s)
           RETURNING status""",
        {"max": MAX_ATTEMPTS, "minutes": older_than_minutes},
    ).fetchall()
    return sum(r["status"] == "queued" for r in rows)


def save_review(
    conn, job: Job, result, github_review_id: int | None, *, head_sha: str | None = None, tool: str = "review"
) -> int:
    row = conn.execute(
        """INSERT INTO reviews (job_id, repo, pr_number, head_sha, model, comments, dropped,
                                calls, cost_usd, latency_s, github_review_id, tool)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
        (
            job.id,
            job.repo,
            job.pr_number,
            head_sha or job.head_sha,
            result.model,
            json.dumps([c.model_dump() for c in result.comments]),
            json.dumps([d.model_dump() for d in result.dropped]),
            result.calls,
            result.cost_usd,
            result.latency_s,
            github_review_id,
            tool,
        ),
    ).fetchone()
    return row["id"]


def last_reviewed_head(conn, repo: str, pr_number: int) -> str | None:
    """The commit Redline last reviewed on this PR, for incremental reviews."""
    row = conn.execute(
        "SELECT head_sha FROM reviews WHERE repo = %s AND pr_number = %s AND tool = 'review' ORDER BY id DESC LIMIT 1",
        (repo, pr_number),
    ).fetchone()
    return row["head_sha"] if row else None


# ------------------------------------------------------------- installations


def save_installation(conn, installation_id: int, account: str, model: str, api_key_encrypted: str) -> None:
    conn.execute(
        """INSERT INTO installations (installation_id, account, model, api_key_encrypted)
           VALUES (%s, %s, %s, %s)
           ON CONFLICT (installation_id) DO UPDATE
           SET account = EXCLUDED.account, model = EXCLUDED.model,
               api_key_encrypted = EXCLUDED.api_key_encrypted, updated_at = now()""",
        (installation_id, account, model, api_key_encrypted),
    )


def get_installation(conn, installation_id: int) -> dict | None:
    return conn.execute("SELECT * FROM installations WHERE installation_id = %s", (installation_id,)).fetchone()


def list_installations(conn) -> list[dict]:
    """Accounts with their own key."""
    return conn.execute(
        """SELECT installation_id, account, model, updated_at FROM installations
           WHERE api_key_encrypted IS NOT NULL ORDER BY account"""
    ).fetchall()


def remove_key(conn, installation_id: int) -> bool:
    """Delete an account's model and key; its spending limit and history stay."""
    row = conn.execute(
        """UPDATE installations SET model = NULL, api_key_encrypted = NULL, updated_at = now()
           WHERE installation_id = %s AND api_key_encrypted IS NOT NULL RETURNING 1""",
        (installation_id,),
    ).fetchone()
    return row is not None


def forget_installation(conn, installation_id: int) -> None:
    """Delete everything kept for an account that uninstalled Redline: its key and settings, and its
    jobs, reviews, feedback and usage. Reviews quote the account's code, so none of it may stay.

    One statement, so it's all or nothing. A review still running for the account can't be saved
    afterwards, because its job is gone.
    """
    conn.execute(
        """WITH usage AS (DELETE FROM model_usage WHERE installation_id = %(id)s),
                past AS (DELETE FROM reviews USING jobs WHERE jobs.id = reviews.job_id AND jobs.installation_id = %(id)s),
                feedback AS (DELETE FROM comment_feedback WHERE installation_id = %(id)s),
                settings AS (DELETE FROM installations WHERE installation_id = %(id)s)
           DELETE FROM jobs WHERE installation_id = %(id)s""",
        {"id": installation_id},
    )


# ------------------------------------------------------------------ feedback


def save_feedback(conn, rows: list[dict]) -> None:
    for r in rows:
        conn.execute(
            """INSERT INTO comment_feedback (github_comment_id, installation_id, repo, pr_number, path, line, model, kind,
                                            thumbs_up, thumbs_down, has_suggestion, suggestion_applied, pr_merged)
               VALUES (%(github_comment_id)s, %(installation_id)s, %(repo)s, %(pr_number)s, %(path)s, %(line)s, %(model)s,
                       %(kind)s, %(thumbs_up)s, %(thumbs_down)s, %(has_suggestion)s, %(suggestion_applied)s, %(pr_merged)s)
               ON CONFLICT (github_comment_id) DO UPDATE
               SET thumbs_up = EXCLUDED.thumbs_up, thumbs_down = EXCLUDED.thumbs_down,
                   suggestion_applied = EXCLUDED.suggestion_applied, pr_merged = EXCLUDED.pr_merged,
                   model = COALESCE(EXCLUDED.model, comment_feedback.model), updated_at = now()""",
            r,
        )


def model_for_review(conn, github_review_id: int | None) -> str | None:
    if github_review_id is None:
        return None
    row = conn.execute("SELECT model FROM reviews WHERE github_review_id = %s LIMIT 1", (github_review_id,)).fetchone()
    return row["model"] if row else None


def feedback_summary(conn, installation_id: int | None = None) -> list[dict]:
    """Per model: comments, reactions and how many suggested fixes were committed."""
    return conn.execute(
        """SELECT COALESCE(model, 'unknown') AS model, kind,
                  count(*) AS comments,
                  sum(thumbs_up) AS thumbs_up, sum(thumbs_down) AS thumbs_down,
                  count(*) FILTER (WHERE has_suggestion) AS suggestions,
                  count(*) FILTER (WHERE suggestion_applied) AS applied
           FROM comment_feedback
           WHERE %(inst)s::bigint IS NULL OR installation_id = %(inst)s::bigint
           GROUP BY 1, 2 ORDER BY 1, 2""",
        {"inst": installation_id},
    ).fetchall()


def month_spend(conn, installation_id: int) -> float:
    """What the account's model calls have cost since the start of this month (UTC)."""
    row = conn.execute(
        """SELECT coalesce(sum(cost_usd), 0) AS usd FROM model_usage
           WHERE installation_id = %s AND created_at >= date_trunc('month', now(), 'UTC')""",
        (installation_id,),
    ).fetchone()
    return float(row["usd"])


def save_usage(conn, job: Job, what: str, model: str, calls: int, cost_usd: float) -> None:
    conn.execute(
        """INSERT INTO model_usage (job_id, installation_id, repo, pr_number, what, model, calls, cost_usd)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
        (job.id, job.installation_id, job.repo, job.pr_number, what, model, calls, cost_usd),
    )
