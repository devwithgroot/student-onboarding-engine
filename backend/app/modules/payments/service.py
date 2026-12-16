"""Razorpay webhook processing.

Layers of protection against double onboarding:
  1. Signature check on the raw body (forged events never reach the DB).
  2. Unique (provider, event_id) inbox row: a redelivered event is a no-op.
  3. Unique provider_payment_id: the same payment under a different event id
     (payment.captured AND order.paid) is applied once.
  4. Enrollment row lock + stage check: payment and trial can't both start a workflow.
All of it runs in one transaction; if anything fails we return 5xx, nothing is committed,
and Razorpay's own retry re-runs it cleanly.
"""

import hashlib
import json
import logging
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.errors import AppError, Conflict
from app.modules.admin.attention import raise_attention
from app.modules.onboarding.service import apply_captured_payment, lock_enrollment_by_ref
from app.modules.payments.models import Payment, WebhookEvent

log = logging.getLogger("payments")

STATUS_RANK = {"created": 0, "authorized": 1, "failed": 2, "captured": 3}
HANDLED_EVENTS = {"payment.captured": "captured", "order.paid": "captured",
                  "payment.failed": "failed", "payment.authorized": "authorized"}


class PaymentEntity(BaseModel):
    id: str = Field(min_length=3)
    amount: int = Field(ge=0)
    currency: str = Field(min_length=3, max_length=3)
    status: str
    notes: dict[str, Any] = Field(default_factory=dict)
    error_description: str | None = None
    created_at: int


class RazorpayEvent(BaseModel):
    event: str
    created_at: int
    payload: dict[str, Any]

    def payment(self) -> PaymentEntity | None:
        entity = (self.payload.get("payment") or {}).get("entity")
        return PaymentEntity.model_validate(entity) if entity else None


class MalformedEvent(AppError):
    status_code = 400
    code = "malformed_event"


def parse_event(raw_body: bytes) -> tuple[RazorpayEvent, dict]:
    try:
        data = json.loads(raw_body)
        event = RazorpayEvent.model_validate(data)
        if event.event in HANDLED_EVENTS:
            if event.payment() is None:
                raise MalformedEvent("Missing payload.payment.entity")
        return event, data
    except (ValueError, ValidationError) as exc:
        raise MalformedEvent(f"Malformed webhook payload: {exc}") from exc


def process_webhook(db: Session, *, event_id: str, raw_body: bytes, now: datetime) -> dict:
    event, data = parse_event(raw_body)
    payload_hash = hashlib.sha256(raw_body).hexdigest()

    inserted = db.execute(
        insert(WebhookEvent)
        .values(provider="razorpay", event_id=event_id, event_type=event.event, payload_sha256=payload_hash,
                payload=data, status="processing", outcome="", received_at=now)
        .on_conflict_do_nothing(constraint="uq_webhook_events_provider_event")
        .returning(WebhookEvent.id)
    ).scalar()
    if inserted is None:
        existing = db.execute(select(WebhookEvent).where(
            WebhookEvent.provider == "razorpay", WebhookEvent.event_id == event_id)).scalar_one()
        if existing.payload_sha256 != payload_hash:
            log.warning("webhook event id reused with different payload", extra={"ctx": {"event_id": event_id}})
            raise Conflict("Event id already processed with a different payload", code="conflicting_duplicate")
        return {"status": "duplicate", "outcome": existing.outcome}

    inbox = db.get(WebhookEvent, inserted)
    status, outcome = _apply(db, event, inbox, now)
    inbox.status = status
    inbox.outcome = outcome
    log.info("webhook processed", extra={"ctx": {"event_id": event_id, "type": event.event, "outcome": outcome}})
    return {"status": status, "outcome": outcome}


def _apply(db: Session, event: RazorpayEvent, inbox: WebhookEvent, now: datetime) -> tuple[str, str]:
    new_status = HANDLED_EVENTS.get(event.event)
    if new_status is None:
        return "ignored", f"event type {event.event} not handled"
    pay = event.payment()
    ref = str(pay.notes.get("enrollment_ref") or "")
    enr = lock_enrollment_by_ref(db, ref) if ref else None
    if enr is None:
        # Money may have been taken for someone we can't identify: a human must reconcile.
        if new_status == "captured":
            raise_attention(db, kind="unmatched_payment", severity="high",
                            title=f"Payment {pay.id} has no matching enrollment",
                            detail=f"Captured {pay.amount / 100:.2f} {pay.currency} with enrollment_ref={ref or 'missing'}.",
                            suggested_action="Find the student, create the enrollment with this ref, or refund.",
                            dedupe_key=f"unmatched_payment:{pay.id}", context={"payment_id": pay.id}, now=now)
        return "rejected", f"unknown enrollment_ref {ref or '(missing)'}"
    inbox.enrollment_id = enr.id

    provider_time = datetime.fromtimestamp(pay.created_at, UTC)
    payment = db.execute(select(Payment).where(Payment.provider_payment_id == pay.id).with_for_update()).scalar_one_or_none()
    if payment is None:
        payment = Payment(enrollment_id=enr.id, provider_payment_id=pay.id, amount_paise=pay.amount,
                          currency=pay.currency, status=new_status, provider_created_at=provider_time,
                          failure_reason=pay.error_description if new_status == "failed" else None,
                          created_at=now, updated_at=now)
        db.add(payment)
        previous_status = None
    else:
        if payment.enrollment_id != enr.id:
            raise Conflict("Payment already linked to a different enrollment", code="payment_enrollment_mismatch")
        previous_status = payment.status
        if STATUS_RANK[new_status] <= STATUS_RANK[payment.status]:
            # Stale or out-of-order (e.g. 'authorized' arriving after 'captured'): never downgrade.
            return "ignored", f"stale {new_status} for payment already {payment.status}"
        payment.status = new_status
        payment.updated_at = now
        if new_status == "failed":
            payment.failure_reason = pay.error_description

    if new_status == "failed":
        return "processed", f"payment failed ({pay.error_description or 'no reason'}); onboarding not started"
    if new_status == "authorized":
        return "processed", "payment authorized, waiting for capture; onboarding not started"
    if previous_status == "captured":
        return "ignored", "payment already captured"
    return "processed", apply_captured_payment(db, enr, now=now)
