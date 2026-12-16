"""Injectable clock shared by the API and the worker.

In demo mode the business clock is `real UTC now + offset`, where the offset is persisted in
PostgreSQL (app_settings['clock']). Fast-forwarding only changes the offset; jobs become due
and the real worker executes them, nothing is fabricated. Because the offset lives in the DB
both processes agree on "now" and it survives restarts.

Auth token expiry deliberately uses real wall-clock time, not the business clock, so jumping
three days ahead in a demo does not log the admin out.
"""

import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

CLOCK_SETTING_KEY = "clock"


class Clock(Protocol):
    def now(self) -> datetime: ...


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


class FrozenClock:
    """Deterministic clock for tests."""

    def __init__(self, at: datetime):
        self._at = at

    def now(self) -> datetime:
        return self._at

    def set(self, at: datetime) -> None:
        self._at = at

    def advance(self, delta: timedelta) -> None:
        self._at += delta


class PersistedOffsetClock:
    def __init__(self, session_factory: Callable[[], Session], cache_seconds: float = 0.5):
        self._session_factory = session_factory
        self._cache_seconds = cache_seconds
        self._lock = threading.Lock()
        self._offset = timedelta(0)
        self._loaded_at = 0.0

    def _load_offset(self) -> timedelta:
        from app.modules.admin.models import AppSetting

        with self._session_factory() as db:
            row = db.execute(select(AppSetting.value).where(AppSetting.key == CLOCK_SETTING_KEY)).scalar()
        return timedelta(seconds=float((row or {}).get("offset_seconds", 0)))

    def offset(self) -> timedelta:
        with self._lock:
            if time.monotonic() - self._loaded_at > self._cache_seconds:
                self._offset = self._load_offset()
                self._loaded_at = time.monotonic()
            return self._offset

    def invalidate(self) -> None:
        with self._lock:
            self._loaded_at = 0.0

    def now(self) -> datetime:
        return datetime.now(UTC) + self.offset()


_clock: Clock | None = None


def get_clock() -> Clock:
    global _clock
    if _clock is None:
        from app.core.config import get_settings
        from app.db.session import SessionLocal

        _clock = PersistedOffsetClock(SessionLocal) if get_settings().demo_mode else SystemClock()
    return _clock


def set_clock(clock: Clock) -> None:
    global _clock
    _clock = clock
