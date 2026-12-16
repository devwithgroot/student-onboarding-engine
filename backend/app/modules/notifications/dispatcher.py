"""Delivers outbox rows. Three short transactions per message, provider call in between:

  A. claim (SKIP LOCKED + lease)  ->  B. revalidate & open attempt  ->  provider.send()  ->  C. record

No DB transaction or row lock is held during the provider call. If the worker dies after the
provider accepted the message but before C commits, the lease expires, another worker reclaims
the row and calls the provider again with the same idempotency key, and gets the original
receipt back instead of a second message.
"""

import logging
from collections.abc import Callable
from datetime import datetime, timedelta

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.integrations.providers import NotificationProvider, ProviderError
from app.modules.admin.attention import auto_resolve, raise_attention
from app.modules.admin.policy import get_policy
from app.modules.notifications.models import DeliveryAttempt, Notification, NotificationStatus
from app.modules.notifications.service import PHONE_CHANNELS
from app.modules.onboarding.models import Enrollment
from app.modules.scheduling.timing import backoff_delay

log = logging.getLogger("dispatcher")

_CLAIM_SQL = text(
    """
    UPDATE notifications SET status = 'sending', locked_by = :worker, lease_expires_at = :lease,
           updated_at = :now
    WHERE id IN (
        SELECT id FROM notifications
        WHERE (status = 'pending' AND next_attempt_at <= :now)
           OR (status = 'sending' AND lease_expires_at < :now)   -- recover crashed workers
        ORDER BY next_attempt_at
        LIMIT :limit
        FOR UPDATE SKIP LOCKED
    )
    RETURNING id
    """
)


class Dispatcher:
    def __init__(
        self,
        session_factory: Callable[[], Session],
        provider: NotificationProvider,
        clock: Clock,
        worker_id: str,
        lease_seconds: int = 60,
    ):
        self.session_factory = session_factory
        self.provider = provider
        self.clock = clock
        self.worker_id = worker_id
        self.lease = timedelta(seconds=lease_seconds)

    # -- A ---------------------------------------------------------------------------------
    def claim(self, limit: int) -> list[int]:
        now = self.clock.now()
        with self.session_factory() as db:
            ids = list(
                db.execute(
                    _CLAIM_SQL, {"worker": self.worker_id, "lease": now + self.lease, "now": now, "limit": limit}
                ).scalars()
            )
            db.commit()
        return ids

    def run_once(self, limit: int = 20) -> int:
        ids = self.claim(limit)
        for notification_id in ids:
            try:
                self.deliver(notification_id)
            except Exception:  # never let one bad row stop the loop; the lease will expire
                log.exception("delivery crashed", extra={"ctx": {"notification_id": notification_id}})
        return len(ids)

    def deliver(self, notification_id: int) -> str:
        prepared = self._prepare(notification_id)
        if prepared is None:
            return "skipped"
        attempt_no, channel, to, subject, body, key = prepared
        try:
            result = self.provider.send(channel=channel, to=to, subject=subject, body=body, idempotency_key=key)
            return self._record(notification_id, attempt_no, provider_id=result.provider_message_id)
        except ProviderError as err:
            return self._record(notification_id, attempt_no, error=err)
        except Exception as err:  # unknown errors are treated as temporary
            return self._record(
                notification_id, attempt_no, error=ProviderError(str(err), permanent=False, code="unexpected")
            )

    # -- B ---------------------------------------------------------------------------------
    def _prepare(self, notification_id: int):
        now = self.clock.now()
        with self.session_factory() as db:
            n = db.execute(
                select(Notification).where(Notification.id == notification_id).with_for_update()
            ).scalar_one()
            if n.status != NotificationStatus.SENDING.value or n.locked_by != self.worker_id:
                return None
            policy = get_policy(db)

            # Any attempt still "in flight" belongs to a worker that died mid-send.
            for stale in db.execute(
                select(DeliveryAttempt).where(
                    DeliveryAttempt.notification_id == n.id, DeliveryAttempt.outcome == "in_flight"
                )
            ).scalars():
                stale.outcome = "abandoned"
                stale.error = "worker lease expired before outcome was recorded"
                stale.finished_at = now

            enrollment = db.get(Enrollment, n.enrollment_id) if n.enrollment_id else None
            if enrollment and n.valid_for_stage and enrollment.stage != n.valid_for_stage:
                self._finish(n, NotificationStatus.CANCELLED, now, cancelled_reason=f"stage moved on to {enrollment.stage}")
                db.commit()
                return None
            if enrollment and enrollment.automation_paused and not n.is_manual:
                self._finish(n, NotificationStatus.HELD, now)
                db.commit()
                return None
            window = policy.send_window()
            if not window.is_open(now):
                # Quiet hours are checked again here (and for retries) because policy or time may
                # have changed since the row was scheduled. Deferral does not consume an attempt.
                n.next_attempt_at = window.next_open(now)
                self._finish(n, NotificationStatus.PENDING, now)
                db.commit()
                return None
            if n.attempt_count >= n.max_attempts:
                self._fail_terminal(db, n, now, "Delivery attempts exhausted (worker crashes)", permanent=False)
                db.commit()
                return None

            n.attempt_count += 1
            n.updated_at = now
            db.add(
                DeliveryAttempt(
                    notification_id=n.id,
                    attempt_no=n.attempt_count,
                    channel=n.channel,
                    worker_id=self.worker_id,
                    outcome="in_flight",
                    started_at=now,
                )
            )
            db.commit()
            return n.attempt_count, n.channel, n.recipient_address, n.subject, n.body, n.idempotency_key

    # -- C ---------------------------------------------------------------------------------
    def _record(self, notification_id: int, attempt_no: int, *, provider_id: str | None = None,
                error: ProviderError | None = None) -> str:
        now = self.clock.now()
        with self.session_factory() as db:
            n = db.execute(
                select(Notification).where(Notification.id == notification_id).with_for_update()
            ).scalar_one()
            attempt = db.execute(
                select(DeliveryAttempt).where(
                    DeliveryAttempt.notification_id == n.id, DeliveryAttempt.attempt_no == attempt_no
                )
            ).scalar_one()
            attempt.finished_at = now
            if error is None:
                attempt.outcome = "sent"
                attempt.provider_message_id = provider_id
            else:
                attempt.outcome = "permanent_failure" if error.permanent else "temporary_failure"
                attempt.error = f"{error.code}: {error}"

            if n.status != NotificationStatus.SENDING.value or n.locked_by != self.worker_id:
                # Our lease expired and someone else took over; they own the outcome now.
                db.commit()
                return "lease_lost"

            outcome: str
            if error is None:
                n.provider_message_id = provider_id
                n.sent_at = now
                n.last_error = None
                n.error_kind = None
                self._finish(n, NotificationStatus.SENT, now)
                if n.fallback_of_id:
                    auto_resolve(db, dedupe_prefix=f"notif_exhausted:{n.fallback_of_id}", note=f"Delivered via fallback {n.channel}", now=now)
                outcome = "sent"
            elif not error.permanent and n.attempt_count < n.max_attempts:
                policy = get_policy(db)
                delay = backoff_delay(n.attempt_count, policy.retry.backoff_base_seconds, policy.retry.backoff_max_seconds)
                n.next_attempt_at = policy.send_window().next_open(now + delay)
                n.last_error = f"{error.code}: {error}"
                n.error_kind = "temporary"
                self._finish(n, NotificationStatus.PENDING, now)
                outcome = "retry_scheduled"
            else:
                reason = f"{error.code}: {error}"
                if not error.permanent:
                    reason = f"Retries exhausted after {n.attempt_count} attempts. Last error {reason}"
                self._fail_terminal(db, n, now, reason, permanent=error.permanent, code=error.code)
                outcome = "failed"
            db.commit()
            log.info(
                "delivery recorded",
                extra={"ctx": {"notification_id": n.id, "channel": n.channel, "attempt": attempt_no, "outcome": outcome}},
            )
            return outcome

    # -- helpers -----------------------------------------------------------------------------
    @staticmethod
    def _finish(n: Notification, status: NotificationStatus, now: datetime, cancelled_reason: str | None = None):
        n.status = status.value
        n.locked_by = None
        n.lease_expires_at = None
        n.updated_at = now
        if cancelled_reason:
            n.cancelled_reason = cancelled_reason

    def _fail_terminal(self, db: Session, n: Notification, now: datetime, reason: str, *,
                       permanent: bool, code: str | None = None) -> None:
        n.last_error = reason
        n.error_kind = "permanent" if permanent else "temporary"
        n.failed_at = now
        self._finish(n, NotificationStatus.FAILED, now)

        # A bad phone number fails on every phone channel; only fall back to a channel that
        # uses a different address.
        fallbacks = list(n.fallback_channels or [])
        if code == "invalid_number":
            fallbacks = [c for c in fallbacks if c not in PHONE_CHANNELS]
        fallback = self._create_fallback(db, n, fallbacks, now) if fallbacks else None

        who = f"{n.recipient_role} {n.recipient_name}"
        if code in ("invalid_number", "bounced"):
            kind = "invalid_contact" if code == "invalid_number" else "bounced_email"
            raise_attention(
                db,
                kind=kind,
                severity="high",
                title=f"{'Invalid phone number' if kind == 'invalid_contact' else 'Email bounced'} for {who}",
                detail=f"{n.channel} to {n.recipient_address} failed: {reason}",
                suggested_action="Correct the contact details on the student page, then retry the failed notification.",
                dedupe_key=f"{kind}:{n.enrollment_id}:{n.recipient_role}:{n.recipient_address}",
                enrollment_id=n.enrollment_id,
                notification_id=n.id,
                context={"purpose": n.purpose, "fallback_channel": fallback.channel if fallback else None},
                now=now,
            )
        elif fallback is None:
            raise_attention(
                db,
                kind="retries_exhausted" if not permanent else "notification_failed",
                severity="high",
                title=f"Could not deliver '{n.purpose}' to {who}",
                detail=f"{n.channel} to {n.recipient_address}: {reason}. No fallback channel left.",
                suggested_action="Check provider status, then use 'Retry' on the notification or contact the family directly.",
                dedupe_key=f"notif_exhausted:{n.id}",
                enrollment_id=n.enrollment_id,
                notification_id=n.id,
                context={"purpose": n.purpose, "attempts": n.attempt_count},
                now=now,
            )

    @staticmethod
    def _create_fallback(db: Session, n: Notification, fallbacks: list[str], now: datetime) -> Notification | None:
        channel, rest = fallbacks[0], fallbacks[1:]
        address = _address_for(db, n, channel)
        if not address:
            return None
        fb = Notification(
            enrollment_id=n.enrollment_id,
            recipient_role=n.recipient_role,
            recipient_name=n.recipient_name,
            recipient_address=address,
            channel=channel,
            purpose=n.purpose,
            template_key=n.template_key,
            subject=n.subject,
            body=n.body,
            idempotency_key=f"{n.idempotency_key}>{channel}",
            status=NotificationStatus.PENDING.value,
            desired_at=now,
            next_attempt_at=now,
            attempt_count=0,
            max_attempts=n.max_attempts,
            fallback_channels=rest,
            fallback_of_id=n.id,
            valid_for_stage=n.valid_for_stage,
            reminder_round=n.reminder_round,
            is_manual=n.is_manual,
            requested_by=n.requested_by,
            created_at=now,
            updated_at=now,
        )
        db.add(fb)
        db.flush()
        return fb


def _address_for(db: Session, n: Notification, channel: str) -> str | None:
    from app.modules.onboarding.contacts import recipient_for_role

    if n.enrollment_id is None:
        return None
    recipient = recipient_for_role(db, db.get(Enrollment, n.enrollment_id), n.recipient_role)
    return recipient.address_for(channel) if recipient else None
