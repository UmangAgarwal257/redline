"""`redline run`: the webhook server and a worker in one process.

For hosts whose free plan runs a single web service (Render). The server queues jobs as
before and wakes the worker thread when it does, so the worker needs no polling loop and
an idle database can pause. A second thread asks GitHub to resend webhooks that failed
while the service was asleep or restarting.
"""

import logging
import os
import threading
import time
from datetime import timedelta

import httpx

from redline import db, installations
from redline.api import create_app
from redline.github.auth import AppCredentials, InstallationTokens
from redline.github.redeliver import redeliver_missed
from redline.worker import Worker

log = logging.getLogger("redline.server")

REDELIVER_EVERY = 15 * 60  # seconds


def _wait_until_listening(port: int, stop: threading.Event, timeout: float = 120) -> None:
    """Return once this process answers /healthz, so resent webhooks aren't sent before it can take them."""
    deadline = time.monotonic() + timeout
    while not stop.is_set() and time.monotonic() < deadline:
        try:
            if httpx.get(f"http://127.0.0.1:{port}/healthz", timeout=1).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        stop.wait(0.5)


def _redeliver_loop(creds: AppCredentials, port: int, stop: threading.Event) -> None:
    # Right after a wake-up: the webhook that woke the service timed out at GitHub, so resend it now.
    _wait_until_listening(port, stop)
    while not stop.is_set():
        try:
            if n := redeliver_missed(creds, window=timedelta(hours=6)):
                log.info("asked GitHub to resend %s missed webhook%s", n, "s" if n != 1 else "")
        except Exception as exc:  # noqa: BLE001  never let this take the server down
            log.warning("could not check for missed webhooks: %s", exc)
        stop.wait(REDELIVER_EVERY)


def main(host: str = "0.0.0.0", port: int | None = None) -> None:
    import uvicorn

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    port = port or int(os.environ.get("PORT", "8000"))
    if os.environ.get("REDLINE_MODEL"):
        log.warning("REDLINE_MODEL is set: accounts without their own key are reviewed on this server's key")

    creds = AppCredentials.from_env()
    worker_conn = db.connect()
    db.init_schema(worker_conn)
    wake, stop = threading.Event(), threading.Event()
    worker = Worker(worker_conn, InstallationTokens(creds).get, installations.config_resolver(worker_conn))

    threads = [
        threading.Thread(target=worker.run_forever, kwargs={"wake": wake, "handle_signals": False}, name="worker", daemon=True),
        threading.Thread(target=_redeliver_loop, args=(creds, port, stop), name="redeliver", daemon=True),
    ]
    for t in threads:
        t.start()
    try:
        uvicorn.run(create_app(on_queued=wake.set), host=host, port=port, proxy_headers=True, forwarded_allow_ips="*")
    finally:  # uvicorn returns on SIGTERM; let a job in progress finish if it can
        stop.set()
        worker.stop()
        threads[0].join(timeout=25)
