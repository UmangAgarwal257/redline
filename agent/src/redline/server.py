"""`redline run`: the webhook server and a worker in one process.

For hosts whose free plan runs a single web service (Render). The server queues jobs as
before and wakes the worker thread when it does, so the worker needs no polling loop and
an idle database can pause. A second thread asks GitHub to resend webhooks that failed
while the service was asleep or restarting.
"""

import logging
import os
import threading
from datetime import timedelta

from redline import db, installations
from redline.api import create_app
from redline.github.auth import AppCredentials, InstallationTokens
from redline.github.redeliver import redeliver_missed
from redline.worker import Worker

log = logging.getLogger("redline.server")

REDELIVER_EVERY = 15 * 60  # seconds


def _redeliver_loop(creds: AppCredentials, stop: threading.Event) -> None:
    stop.wait(20)  # let the server start listening before GitHub resends anything to it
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
        threading.Thread(target=_redeliver_loop, args=(creds, stop), name="redeliver", daemon=True),
    ]
    for t in threads:
        t.start()
    try:
        uvicorn.run(create_app(on_queued=wake.set), host=host, port=port, proxy_headers=True, forwarded_allow_ips="*")
    finally:  # uvicorn returns on SIGTERM; let a job in progress finish if it can
        stop.set()
        worker.stop()
        threads[0].join(timeout=25)
