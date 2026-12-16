from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Channel(StrEnum):
    SMS = "sms"
    WHATSAPP = "whatsapp"
    EMAIL = "email"


class NotificationStatus(StrEnum):
    PENDING = "pending"  # waiting for next_attempt_at
    SENDING = "sending"  # claimed by a worker under a lease
    HELD = "held"  # automation paused for this enrollment
    SENT = "sent"
    FAILED = "failed"  # terminal; always paired with fallback or an attention item
    CANCELLED = "cancelled"  # no longer relevant (stage moved on, superseded, ...)


class Notification(Base):
    """Transactional outbox row: one message to one recipient on one channel.

    Rows are written in the same transaction as the business change that causes them, and
    delivered later by the worker. `idempotency_key` is unique and is also passed to the
    provider, so neither our retries nor a crash-and-replay can deliver twice.
    """

    __tablename__ = "notifications"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending','sending','held','sent','failed','cancelled')", name="status_valid"
        ),
        CheckConstraint("channel IN ('sms','whatsapp','email')", name="channel_valid"),
        Index("ix_notifications_due", "status", "next_attempt_at"),
        Index("ix_notifications_enrollment", "enrollment_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    enrollment_id: Mapped[int | None] = mapped_column(ForeignKey("enrollments.id", ondelete="CASCADE"))
    recipient_role: Mapped[str] = mapped_column(String(20))  # parent | student | cro
    recipient_name: Mapped[str] = mapped_column(String(200))
    recipient_address: Mapped[str] = mapped_column(String(255))
    channel: Mapped[str] = mapped_column(String(20))
    purpose: Mapped[str] = mapped_column(String(60))
    template_key: Mapped[str] = mapped_column(String(60))
    subject: Mapped[str | None] = mapped_column(String(255))
    body: Mapped[str] = mapped_column(Text)
    idempotency_key: Mapped[str] = mapped_column(String(200), unique=True)

    status: Mapped[str] = mapped_column(String(20), default=NotificationStatus.PENDING.value)
    desired_at: Mapped[datetime]  # when the business logic wanted it sent (pre quiet-hours)
    next_attempt_at: Mapped[datetime]
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    lease_expires_at: Mapped[datetime | None]
    locked_by: Mapped[str | None] = mapped_column(String(80))

    # Remaining channels to fall back to if this one fails terminally, e.g. ["sms"].
    fallback_channels: Mapped[list] = mapped_column(JSON, default=list)
    fallback_of_id: Mapped[int | None] = mapped_column(ForeignKey("notifications.id"))

    # If set, the message is only valid while the enrollment is still in this stage.
    valid_for_stage: Mapped[str | None] = mapped_column(String(40))
    reminder_round: Mapped[int | None] = mapped_column(Integer)
    is_manual: Mapped[bool] = mapped_column(Boolean, default=False)
    requested_by: Mapped[str | None] = mapped_column(String(80))

    provider_message_id: Mapped[str | None] = mapped_column(String(100))
    last_error: Mapped[str | None] = mapped_column(Text)
    error_kind: Mapped[str | None] = mapped_column(String(20))  # temporary | permanent
    cancelled_reason: Mapped[str | None] = mapped_column(Text)
    sent_at: Mapped[datetime | None]
    failed_at: Mapped[datetime | None]
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]


class DeliveryAttempt(Base):
    """Every provider call, including ones whose outcome we never learned (abandoned)."""

    __tablename__ = "delivery_attempts"
    __table_args__ = (UniqueConstraint("notification_id", "attempt_no", name="uq_delivery_attempt_no"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    notification_id: Mapped[int] = mapped_column(
        ForeignKey("notifications.id", ondelete="CASCADE"), index=True
    )
    attempt_no: Mapped[int] = mapped_column(Integer)
    channel: Mapped[str] = mapped_column(String(20))
    worker_id: Mapped[str] = mapped_column(String(80))
    outcome: Mapped[str] = mapped_column(String(30))  # in_flight|sent|temporary_failure|permanent_failure|abandoned
    error: Mapped[str | None] = mapped_column(Text)
    provider_message_id: Mapped[str | None] = mapped_column(String(100))
    started_at: Mapped[datetime]
    finished_at: Mapped[datetime | None]


class MessageTemplate(Base):
    """Admin-editable copy. Placeholders like {student_name} are validated on save."""

    __tablename__ = "message_templates"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(60), unique=True)
    description: Mapped[str] = mapped_column(Text)
    subject: Mapped[str] = mapped_column(String(255))
    body: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime]
    updated_by: Mapped[str | None] = mapped_column(String(80))


class ProviderMessage(Base):
    """State owned by the *mock provider*, standing in for the vendor's own records.

    It dedupes on (channel, idempotency_key) the way Twilio/Gupshup/SES idempotency headers do,
    so a resend after a crash returns the original receipt instead of a second message.
    This table is the "what would have been sent" view.
    """

    __tablename__ = "provider_messages"
    __table_args__ = (UniqueConstraint("channel", "idempotency_key", name="uq_provider_messages_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    channel: Mapped[str] = mapped_column(String(20))
    idempotency_key: Mapped[str] = mapped_column(String(200))
    provider_message_id: Mapped[str] = mapped_column(String(100), unique=True)
    to_address: Mapped[str] = mapped_column(String(255))
    subject: Mapped[str | None] = mapped_column(String(255))
    body: Mapped[str] = mapped_column(Text)
    accepted_at: Mapped[datetime]
