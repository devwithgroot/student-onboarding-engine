"""Background worker: runs due jobs and delivers due notifications.

Stateless: all state lives in PostgreSQL, so it can be restarted, killed or scaled to N
replicas at any time (`docker compose restart worker`). Concurrency safety comes from
SKIP LOCKED claims, not from there being only one worker.
"""

import logging
import os
import signal
import socket
import time
from datetime import UTC, datetime

import app.modules.handlers  # noqa: F401
from app.core.clock import get_clock
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.session import SessionLocal
from app.integrations.providers import MockProvider
from app.modules.admin.models import AppSetting
from app.modules.notifications.dispatcher import Dispatcher
from app.modules.scheduling.service import JobRunner

log = logging.getLogger("worker")
_running = True


def _stop(*_):
    global _running
    _running = False


def _heartbeat(worker_id: str, stats: dict) -> None:
    with SessionLocal() as db:
        now = datetime.now(UTC)
        row = db.get(AppSetting, "worker_heartbeat")
        value = {"worker_id": worker_id, "last_seen": now.isoformat(), **stats}
        if row is None:
            db.add(AppSetting(key="worker_heartbeat", value=value, updated_at=now, updated_by=worker_id))
        else:
            row.value, row.updated_at = value, now
        db.commit()


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    worker_id = f"{socket.gethostname()}-{os.getpid()}"
    clock = get_clock()
    runner = JobRunner(SessionLocal, clock)
    dispatcher = Dispatcher(SessionLocal, MockProvider(SessionLocal, clock), clock, worker_id,
                            lease_seconds=settings.notification_lease_seconds)
    log.info("worker started", extra={"ctx": {"worker_id": worker_id}})
    stats = {"jobs": 0, "notifications": 0}
    last_beat = 0.0
    while _running:
        try:
            jobs = runner.run_once(settings.worker_batch_size)
            sent = dispatcher.run_once(settings.worker_batch_size)
            stats["jobs"] += jobs
            stats["notifications"] += sent
            if time.monotonic() - last_beat > 5:
                _heartbeat(worker_id, stats)
                last_beat = time.monotonic()
            if jobs == 0 and sent == 0:
                time.sleep(settings.worker_poll_seconds)
        except Exception:
            log.exception("worker loop error; backing off")
            time.sleep(5)
    log.info("worker stopped", extra={"ctx": {"worker_id": worker_id}})


if __name__ == "__main__":
    main()
