"""Pure time calculations: quiet hours and retry backoff. No I/O, fully unit-tested."""

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo


def parse_hhmm(value: str) -> time:
    hours, minutes = value.split(":")
    return time(int(hours), int(minutes))


class SendWindow:
    """Allowed sending window in a local timezone, e.g. 08:00-20:00 Asia/Kolkata.

    The end is exclusive: 20:00 itself is already quiet time. Everything is computed in the
    configured timezone, so the server's own timezone never matters.
    """

    def __init__(self, tz_name: str, start: str, end: str):
        self.tz = ZoneInfo(tz_name)
        self.start = parse_hhmm(start)
        self.end = parse_hhmm(end)
        if not self.start < self.end:
            raise ValueError("Send window start must be before end (windows crossing midnight unsupported)")

    def is_open(self, at: datetime) -> bool:
        local = at.astimezone(self.tz).time()
        return self.start <= local < self.end

    def next_open(self, at: datetime) -> datetime:
        """Return `at` if sending is allowed then, otherwise the next window opening (UTC).

        Deferred, never dropped: a 22:00 IST reminder becomes 08:00 IST the next day.
        """
        if at.tzinfo is None:
            raise ValueError("naive datetime")
        local = at.astimezone(self.tz)
        if self.is_open(at):
            return at
        day = local.date() if local.time() < self.start else local.date() + timedelta(days=1)
        return datetime.combine(day, self.start, tzinfo=self.tz).astimezone(UTC)

    def local_date(self, at: datetime) -> date:
        return at.astimezone(self.tz).date()

    def at_local(self, day: date, hhmm: str) -> datetime:
        return datetime.combine(day, parse_hhmm(hhmm), tzinfo=self.tz).astimezone(UTC)


def backoff_delay(attempt_no: int, base_seconds: int, max_seconds: int) -> timedelta:
    """Exponential backoff after the Nth failed attempt: base, 2*base, 4*base... capped."""
    return timedelta(seconds=min(base_seconds * (2 ** max(attempt_no - 1, 0)), max_seconds))
