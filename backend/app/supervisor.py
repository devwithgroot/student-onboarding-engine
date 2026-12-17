"""Run the API and the background worker in one container.

Render's free plan has no background-worker service type, so the hosted deployment runs both
processes here (local Docker Compose still runs them as separate containers):

* migrations and the idempotent seed run first; if either fails the container exits;
* if the worker crashes it is restarted with exponential backoff (the API keeps serving);
* if the API exits, the whole container exits so the platform restarts it;
* SIGTERM/SIGINT are forwarded to both children, which get a grace period to finish the
  current batch before being killed. Unfinished work is safe in PostgreSQL either way.
"""

import logging
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Sequence

from app.core.config import get_settings
from app.core.logging import configure_logging

log = logging.getLogger("supervisor")

PYTHON = sys.executable


def api_command() -> list[str]:
    port = os.environ.get("PORT", "8000")
    return [PYTHON, "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", port,
            "--proxy-headers", "--forwarded-allow-ips", "*"]


WORKER_COMMAND = [PYTHON, "-m", "app.worker.main"]
SETUP_COMMANDS = [[PYTHON, "-m", "alembic", "upgrade", "head"], [PYTHON, "-m", "app.db.seed"]]


class Supervisor:
    def __init__(self, api_cmd: Sequence[str], worker_cmd: Sequence[str], *, grace_seconds: float = 25,
                 max_backoff: float = 30, poll: float = 0.5, clock: Callable[[], float] = time.monotonic):
        self.api_cmd, self.worker_cmd = list(api_cmd), list(worker_cmd)
        self.grace_seconds, self.max_backoff, self.poll, self.clock = grace_seconds, max_backoff, poll, clock
        self.stopping = False
        self.worker_restarts = 0

    def request_stop(self, *_) -> None:
        self.stopping = True

    def run(self) -> int:
        api = subprocess.Popen(self.api_cmd)
        worker: subprocess.Popen | None = subprocess.Popen(self.worker_cmd)
        log.info("started", extra={"ctx": {"api_pid": api.pid, "worker_pid": worker.pid}})
        failures, restart_at = 0, 0.0
        exit_code = 0
        while not self.stopping:
            if api.poll() is not None:
                log.error("api exited; stopping container", extra={"ctx": {"code": api.returncode}})
                exit_code = api.returncode or 1
                break
            if worker is not None and worker.poll() is not None:
                failures += 1
                delay = min(self.max_backoff, 2 ** (failures - 1))
                log.error("worker exited; restarting", extra={"ctx": {"code": worker.returncode, "in_seconds": delay}})
                worker, restart_at = None, self.clock() + delay
            if worker is None and self.clock() >= restart_at:
                worker = subprocess.Popen(self.worker_cmd)
                self.worker_restarts += 1
                started_at = self.clock()
            if worker is not None and failures and self.clock() - started_at > 60:
                failures = 0  # stayed up for a minute: reset the backoff
            time.sleep(self.poll)
        self._shutdown([p for p in (api, worker) if p is not None])
        return exit_code

    def _shutdown(self, procs: list[subprocess.Popen]) -> None:
        log.info("shutting down", extra={"ctx": {"grace_seconds": self.grace_seconds}})
        for p in procs:
            if p.poll() is None:
                p.terminate()  # SIGTERM: uvicorn drains requests, the worker finishes its batch
        deadline = self.clock() + self.grace_seconds
        for p in procs:
            try:
                p.wait(timeout=max(0.0, deadline - self.clock()))
            except subprocess.TimeoutExpired:
                log.warning("did not stop in time; killing", extra={"ctx": {"pid": p.pid}})
                p.kill()
                p.wait()


def main() -> None:
    configure_logging(get_settings().log_level)
    for cmd in SETUP_COMMANDS:
        if (code := subprocess.call(cmd)) != 0:
            log.error("startup step failed", extra={"ctx": {"step": cmd[2], "code": code}})
            sys.exit(code)
    sup = Supervisor(api_command(), WORKER_COMMAND)
    signal.signal(signal.SIGTERM, sup.request_stop)
    signal.signal(signal.SIGINT, sup.request_stop)
    sys.exit(sup.run())


if __name__ == "__main__":
    main()
