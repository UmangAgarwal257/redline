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


def connect(url: str | None = None) -> psycopg.Connection:
    url = url or os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("Set DATABASE_URL (run scripts/dev-db.sh start for a local one).")
    return psycopg.connect(url, autocommit=True, row_factory=dict_row)


def init_schema(conn: psycopg.Connection) -> None:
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
    """Requeue jobs left 'running' by a worker that crashed."""
    rows = conn.execute(
        """UPDATE jobs SET status = 'queued', updated_at = now()
           WHERE status = 'running' AND updated_at < now() - make_interval(mins => %s)
           RETURNING id""",
        (older_than_minutes,),
    ).fetchall()
    return len(rows)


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
