"""The web server GitHub sends webhooks to. It only verifies and queues; the worker does the work.

Run it with `redline serve`. Answering fast matters: GitHub gives up on a
delivery after 10 seconds, and a review takes much longer than that.
"""

import json
import os
from collections.abc import Callable

from fastapi import FastAPI, Header, HTTPException, Request

from redline import db
from redline.github.webhook import Task, parse_event, verify_signature


def create_app(webhook_secret: str | None = None, enqueue: Callable[[Task], int | None] | None = None) -> FastAPI:
    secret = webhook_secret or os.environ.get("GITHUB_WEBHOOK_SECRET")
    if not secret:
        raise RuntimeError("Set GITHUB_WEBHOOK_SECRET.")

    if enqueue is None:
        conn = db.connect()
        db.init_schema(conn)

        def enqueue(t: Task) -> int | None:
            return db.enqueue(
                conn,
                t.installation_id,
                t.repo,
                t.pr_number,
                t.head_sha,
                t.base_sha,
                kind=t.kind,
                payload=t.payload,
                dedupe_key=t.dedupe_key,
            )

    app = FastAPI(title="Redline")

    @app.get("/healthz")
    def healthz() -> dict:
        return {"ok": True}

    @app.post("/webhooks/github")
    async def github_webhook(
        request: Request,
        x_github_event: str = Header(default=""),
        x_hub_signature_256: str | None = Header(default=None),
    ) -> dict:
        body = await request.body()
        if not verify_signature(secret, body, x_hub_signature_256):
            raise HTTPException(status_code=401, detail="bad signature")
        if x_github_event == "ping":
            return {"ok": True, "pong": True}
        task = parse_event(x_github_event, json.loads(body))
        if task is None:
            return {"ok": True, "queued": False}
        job_id = enqueue(task)
        return {"ok": True, "queued": job_id is not None, "job_id": job_id}

    return app
