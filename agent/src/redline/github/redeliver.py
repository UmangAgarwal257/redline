"""Ask GitHub to resend webhooks that failed while Redline was asleep or restarting.

On a free host that sleeps when idle, the webhook that wakes Redline arrives before it
can answer, and GitHub gives up after 10 seconds without retrying. GitHub keeps a log
of every delivery, so after starting (and every so often) Redline asks for the ones
that never got through to be sent again. Jobs are de-duplicated, so a resent event
that was in fact queued is harmless.
"""

from datetime import UTC, datetime, timedelta

import httpx

from redline.github.auth import API, AppCredentials, app_jwt

MAX_ATTEMPTS = 3  # stop asking for a delivery that keeps failing


def missed(deliveries: list[dict], now: datetime, window: timedelta) -> list[int]:
    """Delivery ids worth resending: the newest attempt of each event that never succeeded."""
    by_guid: dict[str, list[dict]] = {}
    for d in deliveries:
        by_guid.setdefault(d["guid"], []).append(d)
    out = []
    for attempts in by_guid.values():
        if any(200 <= (a.get("status_code") or 0) < 300 for a in attempts) or len(attempts) >= MAX_ATTEMPTS:
            continue
        latest = max(attempts, key=lambda a: a["delivered_at"])
        if now - datetime.fromisoformat(latest["delivered_at"].replace("Z", "+00:00")) <= window:
            out.append(latest["id"])
    return out


def redeliver_missed(
    creds: AppCredentials, window: timedelta = timedelta(hours=6), transport: httpx.BaseTransport | None = None
) -> int:
    headers = {
        "Authorization": f"Bearer {app_jwt(creds)}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    with httpx.Client(base_url=API, transport=transport, timeout=30, headers=headers) as http:
        resp = http.get("/app/hook/deliveries", params={"per_page": 100})
        resp.raise_for_status()
        ids = missed(resp.json(), datetime.now(UTC), window)
        for delivery_id in ids:
            http.post(f"/app/hook/deliveries/{delivery_id}/attempts").raise_for_status()
    return len(ids)
