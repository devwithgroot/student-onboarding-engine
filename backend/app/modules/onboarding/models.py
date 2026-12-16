from datetime import datetime
from enum import StrEnum

from sqlalchemy import JSON, Boolean, CheckConstraint, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class Stage(StrEnum):
    """Lifecycle of one enrollment. Pause/escalation are orthogonal flags, not stages."""

    PENDING = "pending"  # lead exists, no payment or trial yet
    AWAITING_PARENT_REGISTRATION = "awaiting_parent_registration"
    AWAITING_APP_INSTALL = "awaiting_app_install"
    AWAITING_FIRST_LOGIN = "awaiting_first_login"
    QUESTIONNAIRE_IN_PROGRESS = "questionnaire_in_progress"
    ONBOARDED = "onboarded"


# Stages where the engine is actively chasing someone with reminders.
REMINDER_STAGES = (
    Stage.AWAITING_PARENT_REGISTRATION,
    Stage.AWAITING_APP_INSTALL,
    Stage.AWAITING_FIRST_LOGIN,
)
ACTIVE_STAGES = REMINDER_STAGES + (Stage.QUESTIONNAIRE_IN_PROGRESS,)

ALLOWED_TRANSITIONS: dict[Stage, set[Stage]] = {
    Stage.PENDING: {Stage.AWAITING_PARENT_REGISTRATION},
    Stage.AWAITING_PARENT_REGISTRATION: {Stage.AWAITING_APP_INSTALL},
    Stage.AWAITING_APP_INSTALL: {Stage.AWAITING_FIRST_LOGIN},
    Stage.AWAITING_FIRST_LOGIN: {Stage.QUESTIONNAIRE_IN_PROGRESS},
    Stage.QUESTIONNAIRE_IN_PROGRESS: {Stage.ONBOARDED},
    Stage.ONBOARDED: set(),
}

_STAGE_SQL = ",".join(f"'{s.value}'" for s in Stage)


class Student(Base):
    __tablename__ = "students"

    id: Mapped[int] = mapped_column(primary_key=True)
    full_name: Mapped[str] = mapped_column(String(200))
    phone: Mapped[str | None] = mapped_column(String(20))
    email: Mapped[str | None] = mapped_column(String(255))
    grade: Mapped[str | None] = mapped_column(String(20))
    created_at: Mapped[datetime]

    parent: Mapped["Parent"] = relationship(back_populates="student", uselist=False)


class Parent(Base):
    __tablename__ = "parents"

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id", ondelete="CASCADE"), unique=True)
    full_name: Mapped[str] = mapped_column(String(200))
    phone: Mapped[str | None] = mapped_column(String(20))
    email: Mapped[str | None] = mapped_column(String(255))
    relationship_to_student: Mapped[str | None] = mapped_column(String(50))
    registered_at: Mapped[datetime | None]
    created_at: Mapped[datetime]

    student: Mapped[Student] = relationship(back_populates="parent")


class Enrollment(Base):
    """One student's enrollment in a program == one onboarding workflow.

    `ref` is the stable business identifier that the checkout/payment carries, so we never
    match payments to students by phone or email. All workflow mutations lock this row
    (SELECT ... FOR UPDATE), which serialises concurrent webhooks, admin clicks and app events.
    """

    __tablename__ = "enrollments"
    __table_args__ = (
        CheckConstraint(f"stage IN ({_STAGE_SQL})", name="stage_valid"),
        CheckConstraint("access_kind IS NULL OR access_kind IN ('trial','paid')", name="access_kind_valid"),
        # A student can have only one enrollment that is still being onboarded. Re-enrolling
        # later (e.g. next academic year) is allowed once the previous one is complete.
        Index(
            "uq_enrollments_one_open_per_student",
            "student_id",
            unique=True,
            postgresql_where=text("stage <> 'onboarded'"),
        ),
        Index("ix_enrollments_stage_entered", "stage", "stage_entered_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ref: Mapped[str] = mapped_column(String(40), unique=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"))
    cro_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    program: Mapped[str] = mapped_column(String(100))
    stage: Mapped[str] = mapped_column(String(40), default=Stage.PENDING.value)
    stage_entered_at: Mapped[datetime]
    access_kind: Mapped[str | None] = mapped_column(String(10))
    automation_paused: Mapped[bool] = mapped_column(Boolean, default=False)
    paused_at: Mapped[datetime | None]
    escalated_at: Mapped[datetime | None]  # set when the current stage was escalated to the CRO

    triggered_at: Mapped[datetime | None]
    trial_granted_at: Mapped[datetime | None]
    paid_at: Mapped[datetime | None]
    registered_at: Mapped[datetime | None]
    apk_requested_at: Mapped[datetime | None]
    installed_at: Mapped[datetime | None]
    first_login_at: Mapped[datetime | None]
    onboarded_at: Mapped[datetime | None]

    # Student app login code: only the hash is stored; the raw code is delivered once by message.
    access_code_hash: Mapped[str | None] = mapped_column(String(64))

    engagement_missed_streak: Mapped[int] = mapped_column(Integer, default=0)

    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]

    student: Mapped[Student] = relationship()


class StateTransition(Base):
    __tablename__ = "state_transitions"

    id: Mapped[int] = mapped_column(primary_key=True)
    enrollment_id: Mapped[int] = mapped_column(ForeignKey("enrollments.id", ondelete="CASCADE"), index=True)
    from_stage: Mapped[str | None] = mapped_column(String(40))
    to_stage: Mapped[str] = mapped_column(String(40))
    reason: Mapped[str] = mapped_column(Text)
    actor: Mapped[str] = mapped_column(String(80))
    occurred_at: Mapped[datetime]


class OnboardingToken(Base):
    """Parent registration link. Only the SHA-256 of the token is stored."""

    __tablename__ = "onboarding_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    enrollment_id: Mapped[int] = mapped_column(ForeignKey("enrollments.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]
    created_at: Mapped[datetime]


class AppEvent(Base):
    """Telemetry from the student app: APK link opened, install reported, logins."""

    __tablename__ = "app_events"
    __table_args__ = (
        Index(
            "uq_app_events_client_event",
            "enrollment_id",
            "client_event_id",
            unique=True,
            postgresql_where=text("client_event_id IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    enrollment_id: Mapped[int] = mapped_column(ForeignKey("enrollments.id", ondelete="CASCADE"), index=True)
    event_type: Mapped[str] = mapped_column(String(40))
    client_event_id: Mapped[str | None] = mapped_column(String(80))
    effect: Mapped[str] = mapped_column(String(200))  # what the engine did with it, for the timeline
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    occurred_at: Mapped[datetime]
    received_at: Mapped[datetime]
