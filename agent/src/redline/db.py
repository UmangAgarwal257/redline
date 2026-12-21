"""Postgres: the job queue and stored reviews.

Why a Postgres table instead of Redis or a queue service: one less thing to run,
and `SELECT ... FOR UPDATE SKIP LOCKED` lets any number of workers each claim a
different job safely. A job that fails is retried with growing delays.
"""

import json
import os
from dataclasses import dataclass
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
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (repo, pr_number, head_sha)              -- the same push never queues twice
);
CREATE INDEX IF NOT EXISTS jobs_ready ON jobs (status, run_after);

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


def enqueue(conn, installation_id: int, repo: str, pr_number: int, head_sha: str, base_sha: str) -> int | None:
    """Queue a review. Returns the job id, or None if this exact push was already queued."""
    row = conn.execute(
        """INSERT INTO jobs (installation_id, repo, pr_number, head_sha, base_sha)
           VALUES (%s, %s, %s, %s, %s)
           ON CONFLICT (repo, pr_number, head_sha) DO NOTHING
           RETURNING id""",
        (installation_id, repo, pr_number, head_sha, base_sha),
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
           RETURNING id, installation_id, repo, pr_number, head_sha, base_sha, attempts, status, error, created_at"""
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


def save_review(conn, job: Job, result, github_review_id: int | None) -> int:
    row = conn.execute(
        """INSERT INTO reviews (job_id, repo, pr_number, head_sha, model, comments, dropped,
                                calls, cost_usd, latency_s, github_review_id)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
        (
            job.id, job.repo, job.pr_number, job.head_sha, result.model,
            json.dumps([c.model_dump() for c in result.comments]),
            json.dumps([d.model_dump() for d in result.dropped]),
            result.calls, result.cost_usd, result.latency_s, github_review_id,
        ),
    ).fetchone()
    return row["id"]
