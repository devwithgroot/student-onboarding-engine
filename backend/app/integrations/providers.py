"""Notification provider interface + a mock implementation backed by PostgreSQL.

A real SMS/WhatsApp/email vendor slots in by implementing `NotificationProvider.send`.
The contract we rely on: the vendor accepts an idempotency key and returns the original
receipt when it sees the same key again. Without that (or reconciliation via the vendor's
message-status API) exactly-once delivery is impossible after a crash between "vendor accepted"
and "we recorded it"; with it, our at-least-once retries become effectively-once.
"""

import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.clock import Clock
from app.modules.admin.models import AppSetting
from app.modules.notifications.models import ProviderMessage

FAULTS_KEY = "provider_faults"
_E164 = re.compile(r"^\+[1-9]\d{7,14}$")


class ProviderError(Exception):
    def __init__(self, message: str, *, permanent: bool, code: str):
        super().__init__(message)
        self.permanent = permanent
        self.code = code  # e.g. invalid_number, bounced, rate_limited, timeout


@dataclass(frozen=True)
class SendResult:
    provider_message_id: str


class NotificationProvider(Protocol):
    def send(
        self, *, channel: str, to: str, subject: str | None, body: str, idempotency_key: str
    ) -> SendResult: ...


class MockProvider:
    """Behaves like a vendor: validates addresses, dedupes on idempotency key, can be told to fail.

    Demo conventions (documented in README):
      * phone numbers starting +91000 are unreachable  -> permanent invalid_number
      * emails at bounce.test hard-bounce               -> permanent bounced
      * app_settings['provider_faults'] = {"sms": {"mode": "temporary", "remaining": 2}, ...}
        modes: temporary | permanent | timeout (accepted but response lost)
    """

    def __init__(self, session_factory: Callable[[], Session], clock: Clock):
        self._session_factory = session_factory
        self._clock = clock

    def _take_fault(self, db: Session, channel: str) -> str | None:
        row = db.execute(select(AppSetting).where(AppSetting.key == FAULTS_KEY).with_for_update()).scalar()
        if row is None:
            return None
        faults = dict(row.value or {})
        fault = faults.get(channel)
        if not fault or fault.get("mode", "none") == "none":
            return None
        remaining = fault.get("remaining")
        if remaining is not None:
            if remaining <= 0:
                return None
            faults[channel] = dict(fault, remaining=remaining - 1)
            row.value = faults
        return fault["mode"]

    def send(
        self, *, channel: str, to: str, subject: str | None, body: str, idempotency_key: str
    ) -> SendResult:
        with self._session_factory() as db:
            # A replay of an already-accepted message returns the original receipt first,
            # before any fault injection: this is the vendor-side idempotency guarantee.
            existing = db.execute(
                select(ProviderMessage.provider_message_id).where(
                    ProviderMessage.channel == channel, ProviderMessage.idempotency_key == idempotency_key
                )
            ).scalar()
            if existing:
                return SendResult(existing)

            if channel in ("sms", "whatsapp"):
                if not _E164.match(to) or to.startswith("+91000"):
                    raise ProviderError(f"Invalid or unreachable number {to}", permanent=True, code="invalid_number")
            elif channel == "email" and to.lower().endswith("@bounce.test"):
                raise ProviderError(f"Hard bounce from {to}", permanent=True, code="bounced")

            mode = self._take_fault(db, channel)
            db.commit()
            if mode == "temporary":
                raise ProviderError(f"{channel} provider unavailable (simulated 503)", permanent=False, code="unavailable")
            if mode == "permanent":
                raise ProviderError(f"{channel} provider rejected message (simulated)", permanent=True, code="rejected")

            msg_id = f"mock_{channel}_{uuid.uuid4().hex[:16]}"
            db.execute(
                insert(ProviderMessage)
                .values(
                    channel=channel,
                    idempotency_key=idempotency_key,
                    provider_message_id=msg_id,
                    to_address=to,
                    subject=subject,
                    body=body,
                    accepted_at=self._clock.now(),
                )
                .on_conflict_do_nothing(constraint="uq_provider_messages_key")
            )
            db.commit()
            stored = db.execute(
                select(ProviderMessage.provider_message_id).where(
                    ProviderMessage.channel == channel, ProviderMessage.idempotency_key == idempotency_key
                )
            ).scalar_one()
            if mode == "timeout":
                # The message WAS delivered; only our view of the response is lost.
                raise ProviderError(f"{channel} provider timed out (simulated)", permanent=False, code="timeout")
            return SendResult(stored)
