"""Durable job queue on PostgreSQL."""

import logging
from collections.abc import Callable
from datetime import datetime

from sqlalchemy import select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.modules.admin.attention import raise_attention
from app.modules.scheduling.models import Job, JobStatus
from app.modules.scheduling.timing import backoff_delay

log = logging.getLogger("jobs")

# kind -> handler(db, job, now) -> result string. Registered by feature modules at import time.
JobHandler = Callable[[Session, Job, datetime], str]
HANDLERS: dict[str, JobHandler] = {}


def register(kind: str):
    def deco(fn: JobHandler) -> JobHandler:
        HANDLERS[kind] = fn
        return fn

    return deco


def schedule_job(
    db: Session,
    *,
    kind: str,
    run_at: datetime,
    now: datetime,
    enrollment_id: int | None = None,
    payload: dict | None = None,
    dedupe_key: str | None = None,
) -> int | None:
    """Insert a job; returns None if an identical pending step already exists."""
    stmt = (
        insert(Job)
        .values(
            kind=kind,
            enrollment_id=enrollment_id,
            payload=payload or {},
            dedupe_key=dedupe_key,
            run_at=run_at,
            status=JobStatus.PENDING.value,
            attempts=0,
            max_attempts=5,
            created_at=now,
            updated_at=now,
        )
        .on_conflict_do_nothing(index_elements=["dedupe_key"], index_where=text("status = 'pending'"))
        .returning(Job.id)
    )
    return db.execute(stmt).scalar()


def cancel_jobs(
    db: Session, *, enrollment_id: int, kinds: list[str], reason: str, now: datetime,
    payload_filter: dict | None = None,
) -> int:
    stmt = update(Job).where(
        Job.enrollment_id == enrollment_id, Job.status == JobStatus.PENDING.value, Job.kind.in_(kinds)
    )
    for key, value in (payload_filter or {}).items():
        stmt = stmt.where(Job.payload[key].as_string() == str(value))
    result = db.execute(
        stmt.values(status=JobStatus.CANCELLED.value, result=reason, updated_at=now, finished_at=now)
    )
    return result.rowcount or 0


class JobRunner:
    """Claims due jobs one at a time and runs each inside the claiming transaction."""

    def __init__(self, session_factory: Callable[[], Session], clock: Clock):
        self.session_factory = session_factory
        self.clock = clock

    def run_once(self, limit: int = 20) -> int:
        processed = 0
        while processed < limit and self._run_next():
            processed += 1
        return processed

    def _run_next(self) -> bool:
        now = self.clock.now()
        with self.session_factory() as db:
            job = db.execute(
                select(Job)
                .where(Job.status == JobStatus.PENDING.value, Job.run_at <= now)
                .order_by(Job.run_at, Job.id)
                .limit(1)
                .with_for_update(skip_locked=True)
            ).scalar_one_or_none()
            if job is None:
                return False
            handler = HANDLERS.get(job.kind)
            job.attempts += 1
            try:
                with db.begin_nested():  # savepoint: a handler error must not lose the claim
                    if handler is None:
                        raise RuntimeError(f"No handler registered for job kind {job.kind}")
                    result = handler(db, job, now)
                job.status = JobStatus.DONE.value
                job.result = result
                job.finished_at = now
                job.updated_at = now
            except Exception as exc:
                log.exception("job failed", extra={"ctx": {"job_id": job.id, "kind": job.kind}})
                job.last_error = f"{type(exc).__name__}: {exc}"
                job.updated_at = now
                if job.attempts >= job.max_attempts:
                    job.status = JobStatus.FAILED.value
                    job.finished_at = now
                    raise_attention(
                        db,
                        kind="job_failed",
                        severity="high",
                        title=f"Automation step '{job.kind}' failed permanently",
                        detail=job.last_error,
                        suggested_action="Inspect the job on the Jobs page and retry once the cause is fixed.",
                        dedupe_key=f"job_failed:{job.id}",
                        enrollment_id=job.enrollment_id,
                        now=now,
                    )
                else:
                    job.run_at = now + backoff_delay(job.attempts, 30, 1800)
            db.commit()
            return True
