"""Outbox writer: turns "tell the parent X" into concrete per-channel notification rows.

Always called inside the caller's business transaction, which is what makes this a
transactional outbox: the state change and the intent to notify commit (or roll back) together.
"""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.modules.admin.policy import AutomationPolicy
from app.modules.notifications.models import Notification, NotificationStatus
from app.modules.notifications.templates import render

PHONE_CHANNELS = {"sms", "whatsapp"}


@dataclass(frozen=True)
class Recipient:
    role: str  # parent | student | cro
    name: str
    phone: str | None
    email: str | None

    def address_for(self, channel: str) -> str | None:
        return self.email if channel == "email" else self.phone


def enqueue(
    db: Session,
    *,
    recipient: Recipient,
    enrollment_id: int | None,
    purpose: str,
    template_key: str,
    context: dict,
    key_base: str,
    now: datetime,
    policy: AutomationPolicy,
    valid_for_stage: str | None = None,
    reminder_round: int | None = None,
    is_manual: bool = False,
    requested_by: str | None = None,
) -> list[Notification]:
    """Create one notification per configured route that the recipient can be reached on.

    The idempotency key is derived from the business event (key_base), the recipient role and
    the route, never from a timestamp, so re-running the same business step is a no-op.
    """
    window = policy.send_window()
    subject, body = render(db, template_key, dict(context, recipient_name=recipient.name))
    created: list[Notification] = []
    for route_index, route in enumerate(policy.routes[recipient.role]):
        usable = [ch for ch in route if recipient.address_for(ch)]
        if not usable:
            continue  # e.g. no student phone given; nothing to send on this route
        channel, fallbacks = usable[0], usable[1:]
        key = f"{key_base}:{recipient.role}:r{route_index}"
        stmt = (
            insert(Notification)
            .values(
                enrollment_id=enrollment_id,
                recipient_role=recipient.role,
                recipient_name=recipient.name,
                recipient_address=recipient.address_for(channel),
                channel=channel,
                purpose=purpose,
                template_key=template_key,
                subject=subject,
                body=body,
                idempotency_key=key,
                status=NotificationStatus.PENDING.value,
                desired_at=now,
                next_attempt_at=window.next_open(now),
                attempt_count=0,
                max_attempts=policy.retry.max_attempts_per_channel,
                fallback_channels=fallbacks,
                valid_for_stage=valid_for_stage,
                reminder_round=reminder_round,
                is_manual=is_manual,
                requested_by=requested_by,
                created_at=now,
                updated_at=now,
            )
            .on_conflict_do_nothing(index_elements=["idempotency_key"])
            .returning(Notification.id)
        )
        new_id = db.execute(stmt).scalar()
        if new_id is not None:
            created.append(db.get(Notification, new_id))
    return created


def cancel_pending(
    db: Session,
    *,
    enrollment_id: int,
    reason: str,
    now: datetime,
    valid_for_stage: str | None = None,
    purposes: list[str] | None = None,
    exclude_ids: list[int] | None = None,
) -> int:
    """Cancel not-yet-sent notifications. In-flight ('sending') rows are left alone; the worker
    re-checks the stage right before calling the provider."""
    stmt = update(Notification).where(
        Notification.enrollment_id == enrollment_id,
        Notification.status.in_([NotificationStatus.PENDING.value, NotificationStatus.HELD.value]),
    )
    if valid_for_stage is not None:
        stmt = stmt.where(Notification.valid_for_stage == valid_for_stage)
    if purposes:
        stmt = stmt.where(Notification.purpose.in_(purposes))
    if exclude_ids:
        stmt = stmt.where(Notification.id.not_in(exclude_ids))
    result = db.execute(
        stmt.values(status=NotificationStatus.CANCELLED.value, cancelled_reason=reason, updated_at=now)
    )
    return result.rowcount or 0


def hold_for_pause(db: Session, enrollment_id: int, now: datetime) -> int:
    result = db.execute(
        update(Notification)
        .where(
            Notification.enrollment_id == enrollment_id,
            Notification.status == NotificationStatus.PENDING.value,
            Notification.is_manual.is_(False),
        )
        .values(status=NotificationStatus.HELD.value, updated_at=now)
    )
    return result.rowcount or 0


def release_held(db: Session, enrollment_id: int, now: datetime, policy: AutomationPolicy) -> int:
    window = policy.send_window()
    rows = db.execute(
        select(Notification).where(
            Notification.enrollment_id == enrollment_id, Notification.status == NotificationStatus.HELD.value
        )
    ).scalars()
    count = 0
    for n in rows:
        n.status = NotificationStatus.PENDING.value
        n.next_attempt_at = window.next_open(max(now, n.next_attempt_at))
        n.updated_at = now
        count += 1
    return count


def reschedule_for_policy(db: Session, policy: AutomationPolicy, now: datetime) -> int:
    """After a quiet-hours change, re-place pending first attempts against the new window.

    Retries keep their backoff time (only re-checked against the window). Sent/failed history is
    never touched.
    """
    window = policy.send_window()
    rows = db.execute(
        select(Notification).where(Notification.status == NotificationStatus.PENDING.value)
    ).scalars()
    count = 0
    for n in rows:
        base = n.desired_at if n.attempt_count == 0 else n.next_attempt_at
        new_time = window.next_open(max(now, base))
        if new_time != n.next_attempt_at:
            n.next_attempt_at = new_time
            n.updated_at = now
            count += 1
    return count
