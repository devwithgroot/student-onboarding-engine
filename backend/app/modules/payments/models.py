from datetime import datetime

from sqlalchemy import JSON, BigInteger, CheckConstraint, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class WebhookEvent(Base):
    """Inbox of every *authenticated* webhook delivery, keyed by the provider's event id.

    The unique (provider, event_id) constraint is the idempotency guarantee; the payload hash
    detects a provider (or attacker with the secret) re-using an id for different content.
    Unsigned/invalid deliveries are rejected before they reach this table so they cannot
    squat on event ids.
    """

    __tablename__ = "webhook_events"
    __table_args__ = (UniqueConstraint("provider", "event_id", name="uq_webhook_events_provider_event"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    provider: Mapped[str] = mapped_column(String(30))
    event_id: Mapped[str] = mapped_column(String(100))
    event_type: Mapped[str] = mapped_column(String(60))
    payload_sha256: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20))  # processed | ignored | rejected
    outcome: Mapped[str] = mapped_column(Text)
    enrollment_id: Mapped[int | None] = mapped_column(ForeignKey("enrollments.id", ondelete="SET NULL"))
    received_at: Mapped[datetime]


class Payment(Base):
    """One provider payment. Unique provider_payment_id stops the same payment being
    applied twice even if it arrives under several different webhook event ids."""

    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint("status IN ('created','authorized','captured','failed')", name="status_valid"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    enrollment_id: Mapped[int] = mapped_column(ForeignKey("enrollments.id", ondelete="CASCADE"), index=True)
    provider_payment_id: Mapped[str] = mapped_column(String(100), unique=True)
    amount_paise: Mapped[int] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3))
    status: Mapped[str] = mapped_column(String(20))
    failure_reason: Mapped[str | None] = mapped_column(Text)
    provider_created_at: Mapped[datetime]  # provider-side event time, used to ignore stale updates
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]
