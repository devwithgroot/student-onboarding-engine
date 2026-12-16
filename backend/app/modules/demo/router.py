"""Demo-only controls. Mounted only when DEMO_MODE=true and always admin-protected.

Every control drives the *real* code paths: payments are signed webhooks processed by the
webhook service, time travel only moves the persisted clock offset (the worker still does the
work), and app events go through the same onboarding service as the student app.
"""

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.clock import CLOCK_SETTING_KEY, Clock, PersistedOffsetClock, get_clock
from app.core.config import get_settings
from app.core.errors import AppError, NotFound
from app.core.security import sign_webhook, verify_webhook_signature
from app.db.base import Base
from app.db.session import get_db
from app.integrations.providers import FAULTS_KEY
from app.modules.admin.models import AppSetting
from app.modules.admin.policy import get_policy
from app.modules.auth.deps import Principal, require_admin
from app.modules.notifications.models import Notification, ProviderMessage
from app.modules.onboarding import service as onboarding
from app.modules.onboarding.app_router import student_session
from app.modules.onboarding.models import Enrollment
from app.modules.payments.service import process_webhook
from app.modules.scheduling.models import Job
from app.modules.scheduling.timing import parse_hhmm

router = APIRouter(prefix="/api/demo", tags=["demo"], dependencies=[Depends(require_admin)])
LAST_WEBHOOK_KEY = "demo_last_webhook"


def _set(db: Session, key: str, value: dict, now: datetime, actor: str) -> None:
    row = db.get(AppSetting, key)
    if row is None:
        db.add(AppSetting(key=key, value=value, updated_at=now, updated_by=actor))
    else:
        row.value, row.updated_at, row.updated_by = value, now, actor


def _get(db: Session, key: str) -> dict:
    row = db.get(AppSetting, key)
    return dict(row.value) if row else {}


@router.get("/state")
def state(db: Session = Depends(get_db), clock: Clock = Depends(get_clock)):
    now = clock.now()
    policy = get_policy(db)
    heartbeat = _get(db, "worker_heartbeat")
    return {
        "now_utc": now,
        "now_local": now.astimezone(policy.send_window().tz).isoformat(),
        "timezone": policy.timezone,
        "send_window_open": policy.send_window().is_open(now),
        "offset_seconds": _get(db, CLOCK_SETTING_KEY).get("offset_seconds", 0),
        "faults": _get(db, FAULTS_KEY),
        "worker": heartbeat,
        "due_jobs": db.execute(select(func.count()).where(Job.status == "pending", Job.run_at <= now)).scalar_one(),
        "pending_jobs": db.execute(select(func.count()).where(Job.status == "pending")).scalar_one(),
        "due_notifications": db.execute(select(func.count()).where(
            Notification.status == "pending", Notification.next_attempt_at <= now)).scalar_one(),
        "pending_notifications": db.execute(select(func.count()).where(Notification.status == "pending")).scalar_one(),
        "next_job_at": db.execute(select(func.min(Job.run_at)).where(Job.status == "pending")).scalar(),
        "next_notification_at": db.execute(select(func.min(Notification.next_attempt_at)).where(
            Notification.status == "pending")).scalar(),
    }


class AdvanceIn(BaseModel):
    minutes: int | None = Field(default=None, ge=1, le=60 * 24 * 14)
    to_local_time: str | None = None  # "22:00" -> next occurrence of 22:00 in the policy timezone
    to_next_event: bool = False

    @model_validator(mode="after")
    def _one(self):
        if sum(x is not None and x is not False for x in (self.minutes, self.to_local_time, self.to_next_event or None)) != 1:
            raise ValueError("Give exactly one of minutes, to_local_time, to_next_event")
        if self.to_local_time:
            parse_hhmm(self.to_local_time)
        return self


@router.post("/clock/advance")
def advance_clock(body: AdvanceIn, p: Principal = Depends(require_admin), db: Session = Depends(get_db),
                  clock: Clock = Depends(get_clock)):
    """Forward-only time travel. Moving backwards would make history inconsistent."""
    now = clock.now()
    if body.minutes:
        target = now + timedelta(minutes=body.minutes)
    elif body.to_local_time:
        tz = get_policy(db).send_window().tz
        local = now.astimezone(tz)
        candidate = datetime.combine(local.date(), parse_hhmm(body.to_local_time), tzinfo=tz)
        if candidate <= local:
            candidate += timedelta(days=1)
        target = candidate.astimezone(UTC)
    else:
        nexts = [t for t in (
            db.execute(select(func.min(Job.run_at)).where(Job.status == "pending")).scalar(),
            db.execute(select(func.min(Notification.next_attempt_at)).where(Notification.status == "pending")).scalar(),
        ) if t]
        if not nexts:
            raise AppError("Nothing is scheduled", code="nothing_scheduled")
        target = max(min(nexts), now) + timedelta(seconds=1)
    current = float(_get(db, CLOCK_SETTING_KEY).get("offset_seconds", 0))
    new_offset = current + (target - now).total_seconds()
    _set(db, CLOCK_SETTING_KEY, {"offset_seconds": new_offset}, now, p.actor)
    db.commit()
    if isinstance(clock, PersistedOffsetClock):
        clock.invalidate()
    return {"now_utc": clock.now(), "advanced_seconds": round((target - now).total_seconds())}


class PaymentIn(BaseModel):
    enrollment_ref: str
    outcome: Literal["captured", "failed", "authorized"] = "captured"
    amount_rupees: int = Field(49999, ge=1)


def _deliver(db: Session, raw: bytes, event_id: str, signature: str, now: datetime) -> dict:
    # Same checks the public webhook route performs.
    if not verify_webhook_signature(raw, signature, get_settings().razorpay_webhook_secret):
        raise AppError("Invalid signature", code="invalid_signature")
    result = process_webhook(db, event_id=event_id, raw_body=raw, now=now)
    return result


@router.post("/payments")
def simulate_payment(body: PaymentIn, p: Principal = Depends(require_admin), db: Session = Depends(get_db),
                     clock: Clock = Depends(get_clock)):
    now = clock.now()
    pay_id = f"pay_{uuid.uuid4().hex[:14]}"
    event_type = {"captured": "payment.captured", "failed": "payment.failed", "authorized": "payment.authorized"}[body.outcome]
    payload = {
        "entity": "event", "event": event_type, "created_at": int(now.timestamp()), "contains": ["payment"],
        "payload": {"payment": {"entity": {
            "id": pay_id, "amount": body.amount_rupees * 100, "currency": "INR", "status": body.outcome,
            "notes": {"enrollment_ref": body.enrollment_ref}, "created_at": int(now.timestamp()),
            "error_description": "Card declined by issuing bank" if body.outcome == "failed" else None,
        }}},
    }
    raw = json.dumps(payload, separators=(",", ":")).encode()
    event_id = f"evt_{uuid.uuid4().hex[:14]}"
    signature = sign_webhook(raw, get_settings().razorpay_webhook_secret)
    result = _deliver(db, raw, event_id, signature, now)
    _set(db, LAST_WEBHOOK_KEY, {"raw": raw.decode(), "event_id": event_id, "signature": signature}, now, p.actor)
    db.commit()
    return {"event_id": event_id, "payment_id": pay_id, "result": result}


class ReplayIn(BaseModel):
    mode: Literal["same_event", "new_event_id", "conflicting_payload"] = "same_event"


@router.post("/payments/replay")
def replay_payment(body: ReplayIn, p: Principal = Depends(require_admin), db: Session = Depends(get_db),
                   clock: Clock = Depends(get_clock)):
    """same_event: Razorpay redelivers the identical webhook.
    new_event_id: the same payment arrives again as a different event (order.paid).
    conflicting_payload: an event id is reused with different content (rejected)."""
    last = _get(db, LAST_WEBHOOK_KEY)
    if not last:
        raise AppError("Simulate a payment first", code="no_webhook")
    raw, event_id = last["raw"].encode(), last["event_id"]
    if body.mode == "new_event_id":
        data = json.loads(raw)
        data["event"] = "order.paid"
        raw, event_id = json.dumps(data, separators=(",", ":")).encode(), f"evt_{uuid.uuid4().hex[:14]}"
    elif body.mode == "conflicting_payload":
        data = json.loads(raw)
        data["payload"]["payment"]["entity"]["amount"] += 100
        raw = json.dumps(data, separators=(",", ":")).encode()
    signature = sign_webhook(raw, get_settings().razorpay_webhook_secret)
    try:
        result = _deliver(db, raw, event_id, signature, clock.now())
        db.commit()
    except AppError as exc:
        db.rollback()
        return {"event_id": event_id, "result": {"status": "rejected", "outcome": exc.message, "code": exc.code}}
    return {"event_id": event_id, "result": result}


class FaultIn(BaseModel):
    channel: Literal["sms", "whatsapp", "email"]
    mode: Literal["none", "temporary", "permanent", "timeout"]
    remaining: int | None = Field(default=None, ge=0, le=100)


@router.post("/faults")
def set_fault(body: FaultIn, p: Principal = Depends(require_admin), db: Session = Depends(get_db),
              clock: Clock = Depends(get_clock)):
    faults = _get(db, FAULTS_KEY)
    faults[body.channel] = {"mode": body.mode, "remaining": body.remaining}
    _set(db, FAULTS_KEY, faults, clock.now(), p.actor)
    db.commit()
    return faults


def _enrollment(db: Session, enrollment_id: int) -> Enrollment:
    enr = db.get(Enrollment, enrollment_id)
    if enr is None:
        raise NotFound("Enrollment not found")
    return enr


@router.post("/enrollments/{enrollment_id}/install")
def simulate_install(enrollment_id: int, db: Session = Depends(get_db), clock: Clock = Depends(get_clock)):
    enr = _enrollment(db, enrollment_id)
    effect = onboarding.record_install(db, enr.ref, now=clock.now(), client_event_id=f"demo-{uuid.uuid4().hex[:10]}",
                                       device="Demo Android 14")
    db.commit()
    return {"effect": effect}


@router.post("/enrollments/{enrollment_id}/login")
def simulate_login(enrollment_id: int, db: Session = Depends(get_db), clock: Clock = Depends(get_clock)):
    """Shortcut for the walkthrough: skips typing the access code (the real /api/app/login checks it)."""
    enr = onboarding.lock_enrollment(db, enrollment_id)
    if enr.access_code_hash is None:
        raise AppError("The parent has not registered yet, so the student has no app access", code="no_app_access")
    result = onboarding.complete_first_login(db, enr, now=clock.now(), client_event_id=f"demo-{uuid.uuid4().hex[:10]}")
    db.commit()
    return {"result": result, "stage": enr.stage, "student_token": student_session(enr)}


@router.get("/provider-messages")
def provider_messages(limit: int = 100, db: Session = Depends(get_db)):
    rows = db.execute(select(ProviderMessage).order_by(ProviderMessage.accepted_at.desc(), ProviderMessage.id.desc())
                      .limit(min(limit, 500))).scalars()
    return [{"channel": m.channel, "to": m.to_address, "subject": m.subject, "body": m.body,
             "provider_message_id": m.provider_message_id, "idempotency_key": m.idempotency_key,
             "accepted_at": m.accepted_at} for m in rows]


@router.post("/reset")
def reset(db: Session = Depends(get_db), clock: Clock = Depends(get_clock)):
    from app.db.seed import seed

    tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
    db.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    db.commit()
    seed(db)
    db.commit()
    if isinstance(clock, PersistedOffsetClock):
        clock.invalidate()
    return {"result": "reset"}
