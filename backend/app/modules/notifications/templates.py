"""Message templates: defaults, safe rendering and placeholder validation.

Templates use `{placeholder}` syntax. Only whitelisted placeholders are allowed, so an admin
typo is rejected at save time instead of crashing a send at 8 AM.
"""

import string
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ValidationFailed
from app.modules.notifications.models import MessageTemplate

ALLOWED_PLACEHOLDERS = {
    "recipient_name",
    "student_name",
    "parent_name",
    "parent_phone",
    "cro_name",
    "enrollment_ref",
    "program",
    "onboarding_link",
    "link_ttl_hours",
    "apk_link",
    "access_code",
    "reminder_round",
    "max_reminders",
    "stage_label",
    "hours_in_stage",
    "trigger",
    "context",
    "log_date",
    "missed_days",
}

DEFAULT_TEMPLATES: dict[str, tuple[str, str, str]] = {
    # key: (description, subject, body)
    "parent_onboarding_link": (
        "Sent to the parent when onboarding starts (and on manual resend).",
        "Complete {student_name}'s Alcovia registration",
        "Hi {parent_name}, welcome to Alcovia! Please complete {student_name}'s registration here: "
        "{onboarding_link} (valid for {link_ttl_hours} hours).",
    ),
    "cro_new_student": (
        "Tells the assigned CRO that a student entered onboarding.",
        "New student in onboarding: {student_name}",
        "Hi {cro_name}, {student_name} ({enrollment_ref}, {program}) just entered onboarding via "
        "{trigger}. Parent: {parent_name}, {parent_phone}. Registration link sent automatically.",
    ),
    "parent_registration_reminder": (
        "Reminder to the parent while the registration form is incomplete.",
        "Reminder: {student_name}'s registration is pending",
        "Hi {parent_name}, a gentle reminder ({reminder_round}/{max_reminders}) to complete "
        "{student_name}'s Alcovia registration: {onboarding_link}",
    ),
    "cro_stage_reminder": (
        "Copy of each reminder round to the CRO so they know who is lagging.",
        "{student_name} still {stage_label}",
        "Hi {cro_name}, {student_name} ({enrollment_ref}) is still {stage_label} after {hours_in_stage}h. "
        "Reminder {reminder_round}/{max_reminders} sent to the family.",
    ),
    "apk_link": (
        "Sent to parent and student once the form is submitted.",
        "Download the Alcovia app",
        "Hi {recipient_name}, {student_name} is registered! Install the Alcovia app: {apk_link} "
        "then log in with ID {enrollment_ref} and code {access_code}.",
    ),
    "app_install_reminder": (
        "Reminder while the app has not been installed.",
        "Reminder: install the Alcovia app",
        "Hi {recipient_name}, {student_name} hasn't installed the Alcovia app yet "
        "({reminder_round}/{max_reminders}). Download: {apk_link}",
    ),
    "first_login_reminder": (
        "Reminder while the app is installed but the student has not logged in.",
        "Reminder: log in to Alcovia",
        "Hi {recipient_name}, the app is installed - {student_name} just needs to log in with ID "
        "{enrollment_ref} and the code from the welcome message ({reminder_round}/{max_reminders}).",
    ),
    "cro_escalation": (
        "Escalation to the CRO after reminders are exhausted.",
        "ACTION NEEDED: {student_name} stuck {stage_label}",
        "Hi {cro_name}, automatic reminders are exhausted. {student_name} ({enrollment_ref}) has been "
        "{stage_label} for {hours_in_stage}h. {context} Please call the parent ({parent_name}, {parent_phone}).",
    ),
    "study_log_nudge_student": (
        "Nudge to the student when today's study log is missing.",
        "Don't forget today's study log",
        "Hi {student_name}, your study log for {log_date} isn't in yet. Take 2 minutes to log it in the app!",
    ),
    "study_log_nudge_parent": (
        "Follow-up to the parent if the student still has not logged.",
        "{student_name} hasn't logged today's study",
        "Hi {parent_name}, {student_name} hasn't submitted the study log for {log_date} yet. "
        "A quick check-in would help keep the streak going.",
    ),
    "cro_engagement_escalation": (
        "Escalation to the CRO after repeated missed study logs.",
        "Inactivity: {student_name} missed {missed_days} study logs",
        "Hi {cro_name}, {student_name} ({enrollment_ref}) has missed {missed_days} consecutive daily "
        "study logs (latest {log_date}). Student and parent were nudged. Please reach out.",
    ),
}


def placeholders_in(text: str) -> set[str]:
    names = set()
    for _, field, _, _ in string.Formatter().parse(text):
        if field is not None:
            if not field.isidentifier():
                raise ValidationFailed(f"Invalid placeholder {{{field}}}")
            names.add(field)
    return names


def validate_template(subject: str, body: str) -> None:
    if not body.strip():
        raise ValidationFailed("Template body cannot be empty")
    try:
        unknown = (placeholders_in(subject) | placeholders_in(body)) - ALLOWED_PLACEHOLDERS
    except ValueError as exc:  # unbalanced braces
        raise ValidationFailed(f"Template syntax error: {exc}") from exc
    if unknown:
        raise ValidationFailed(
            f"Unknown placeholders: {', '.join(sorted(unknown))}",
            details={"allowed": sorted(ALLOWED_PLACEHOLDERS)},
        )


class _Default(dict):
    def __missing__(self, key: str) -> str:
        return "-"


def render(db: Session, key: str, context: dict) -> tuple[str, str]:
    tpl = db.execute(select(MessageTemplate).where(MessageTemplate.key == key)).scalar_one_or_none()
    if tpl is None:
        _, subject, body = DEFAULT_TEMPLATES[key]
    else:
        subject, body = tpl.subject, tpl.body
    values = _Default({k: ("" if v is None else v) for k, v in context.items()})
    return subject.format_map(values), body.format_map(values)


def seed_templates(db: Session, now: datetime) -> None:
    existing = set(db.execute(select(MessageTemplate.key)).scalars())
    for key, (description, subject, body) in DEFAULT_TEMPLATES.items():
        if key not in existing:
            db.add(MessageTemplate(key=key, description=description, subject=subject, body=body, updated_at=now))
