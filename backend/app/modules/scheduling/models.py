from datetime import datetime
from enum import StrEnum

from sqlalchemy import JSON, CheckConstraint, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class JobKind(StrEnum):
    STAGE_REMINDER = "stage_reminder"
    STUDY_LOG_CHECK = "study_log_check"
    STUDY_LOG_PARENT_FOLLOWUP = "study_log_parent_followup"


class JobStatus(StrEnum):
    PENDING = "pending"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


class Job(Base):
    """Durable scheduled business step (e.g. "reminder round 2 for enrollment 7").

    Handlers only touch the database, so a job is claimed with FOR UPDATE SKIP LOCKED and
    executed inside that same transaction: a crash rolls the claim back and another worker
    picks it up. No lease is needed. Anything external (sending) is enqueued as a
    Notification and delivered separately.
    """

    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint("status IN ('pending','done','failed','cancelled')", name="status_valid"),
        Index("ix_jobs_due", "status", "run_at"),
        Index("ix_jobs_enrollment", "enrollment_id", "status"),
        # Only one *pending* job per business step; a cancelled step may be scheduled again later.
        Index("uq_jobs_pending_dedupe", "dedupe_key", unique=True, postgresql_where=text("status = 'pending'")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(40))
    enrollment_id: Mapped[int | None] = mapped_column(ForeignKey("enrollments.id", ondelete="CASCADE"))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    # Business key ("reminder:7:awaiting_app_install:2") so the same step can't be queued twice.
    dedupe_key: Mapped[str | None] = mapped_column(String(200))
    run_at: Mapped[datetime]
    status: Mapped[str] = mapped_column(String(20), default=JobStatus.PENDING.value)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=5)
    last_error: Mapped[str | None] = mapped_column(Text)
    result: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]
    finished_at: Mapped[datetime | None]
