"""Automation policy: every business knob an admin can turn without a deploy.

Stored as one validated JSON document in app_settings so a change is atomic and auditable.
"""

from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.admin.models import AppSetting
from app.modules.scheduling.timing import SendWindow, parse_hhmm

POLICY_KEY = "automation_policy"
ChannelName = Literal["sms", "whatsapp", "email"]
RecipientRole = Literal["parent", "student", "cro"]


class RetryPolicy(BaseModel):
    # Technical delivery retries per channel. These never count as business reminders.
    max_attempts_per_channel: int = Field(3, ge=1, le=10)
    backoff_base_seconds: int = Field(60, ge=5, le=3600)
    backoff_max_seconds: int = Field(1800, ge=5, le=86400)

    @model_validator(mode="after")
    def _cap(self):
        if self.backoff_max_seconds < self.backoff_base_seconds:
            raise ValueError("backoff_max_seconds must be >= backoff_base_seconds")
        return self


class EngagementPolicy(BaseModel):
    study_log_enabled: bool = True
    study_log_deadline: str = "18:00"  # local time by which the day's log is expected
    parent_followup_after_minutes: int = Field(90, ge=15, le=720)
    escalate_after_consecutive_misses: int = Field(3, ge=1, le=14)

    @field_validator("study_log_deadline")
    @classmethod
    def _hhmm(cls, v: str) -> str:
        parse_hhmm(v)
        return v


class AutomationPolicy(BaseModel):
    timezone: str = "Asia/Kolkata"
    send_window_start: str = "08:00"
    send_window_end: str = "20:00"  # quiet hours start here
    reminder_interval_minutes: int = Field(240, ge=15, le=2880)
    # Reminder rounds per stage before escalating to the CRO. 3 rounds x 4h covers one working
    # day of chasing: enough for a busy parent, short enough that a human steps in within ~16h.
    max_reminders: int = Field(3, ge=0, le=10)
    link_ttl_hours: int = Field(72, ge=1, le=720)
    stuck_after_hours: int = Field(24, ge=1, le=720)
    # Ordered delivery routes per recipient. Each inner list is one route: first channel is
    # primary, the rest are fallbacks. Separate routes are sent in parallel (phone + email).
    routes: dict[RecipientRole, list[list[ChannelName]]] = Field(
        default_factory=lambda: {
            "parent": [["whatsapp", "sms"], ["email"]],
            "student": [["whatsapp", "sms"]],
            "cro": [["email"]],
        }
    )
    retry: RetryPolicy = Field(default_factory=RetryPolicy)
    engagement: EngagementPolicy = Field(default_factory=EngagementPolicy)

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v: str) -> str:
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"Unknown timezone {v!r}") from exc
        return v

    @field_validator("routes")
    @classmethod
    def _routes(cls, v: dict) -> dict:
        for role in ("parent", "student", "cro"):
            if not v.get(role):
                raise ValueError(f"At least one delivery route is required for {role}")
        for role, routes in v.items():
            seen: set[str] = set()
            for route in routes:
                if not route:
                    raise ValueError(f"Empty route for {role}")
                if seen & set(route) or len(set(route)) != len(route):
                    raise ValueError(f"A channel appears twice in {role} routes")
                seen |= set(route)
        return v

    @model_validator(mode="after")
    def _window(self):
        window = SendWindow(self.timezone, self.send_window_start, self.send_window_end)
        span = (window.end.hour * 60 + window.end.minute) - (window.start.hour * 60 + window.start.minute)
        if span < 60:
            raise ValueError("The sending window must be at least one hour long")
        return self

    def send_window(self) -> SendWindow:
        return SendWindow(self.timezone, self.send_window_start, self.send_window_end)


def get_policy(db: Session) -> AutomationPolicy:
    row = db.execute(select(AppSetting).where(AppSetting.key == POLICY_KEY)).scalar_one_or_none()
    return AutomationPolicy.model_validate(row.value) if row else AutomationPolicy()


def save_policy(db: Session, policy: AutomationPolicy, *, actor: str, now: datetime) -> None:
    row = db.get(AppSetting, POLICY_KEY)
    if row is None:
        db.add(AppSetting(key=POLICY_KEY, value=policy.model_dump(), updated_at=now, updated_by=actor))
    else:
        row.value = policy.model_dump()
        row.updated_at = now
        row.updated_by = actor
