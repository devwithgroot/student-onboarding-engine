"""Admin write operations. Every one is validated, audited and safe to double-submit."""

import secrets
from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.errors import Conflict, NotFound, ValidationFailed
from app.modules.admin import audit
from app.modules.admin.models import AttentionItem
from app.modules.admin.policy import AutomationPolicy, get_policy, save_policy
from app.modules.auth.models import User
from app.modules.notifications.models import Notification, NotificationStatus
from app.modules.notifications.service import reschedule_for_policy
from app.modules.notifications.templates import validate_template
from app.modules.onboarding import service as onboarding
from app.modules.onboarding.contacts import recipient_for_role
from app.modules.onboarding.models import Enrollment, Parent, Stage, Student
from app.modules.scheduling.models import Job, JobKind, JobStatus


def _new_ref() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "ENR-" + "".join(secrets.choice(alphabet) for _ in range(6))


def create_enrollment(db: Session, data: dict, *, actor: str, now: datetime, idempotency_key: str | None) -> dict:
    """Register a lead (as sales/checkout would) and optionally grant a trial in the same step."""
    previous = audit.find_by_key(db, idempotency_key)
    if previous:
        return dict(previous.details, duplicate=True)
    if data.get("cro_id"):
        cro = db.get(User, data["cro_id"])
        if cro is None or cro.role != "cro":
            raise ValidationFailed("Assigned CRO not found")
    ref = (data.get("ref") or _new_ref()).upper()
    if db.execute(select(Enrollment.id).where(Enrollment.ref == ref)).first():
        raise Conflict(f"Enrollment {ref} already exists", code="duplicate_ref")
    student = Student(full_name=data["student_name"], phone=data.get("student_phone"), email=data.get("student_email"),
                      created_at=now)
    db.add(student)
    db.flush()
    db.add(Parent(student_id=student.id, full_name=data["parent_name"], phone=data["parent_phone"],
                  email=data.get("parent_email"), created_at=now))
    enr = Enrollment(ref=ref, student_id=student.id, cro_id=data.get("cro_id"), program=data["program"],
                     stage=Stage.PENDING.value, stage_entered_at=now, automation_paused=False,
                     engagement_missed_streak=0, created_at=now, updated_at=now)
    db.add(enr)
    db.flush()
    result = {"enrollment_id": enr.id, "ref": ref, "trial": None}
    if data.get("grant_trial"):
        result["trial"] = onboarding.grant_trial(db, enr.id, actor=actor, now=now)
    audit.record(db, actor=actor, action="create_enrollment", enrollment_id=enr.id, details=result,
                 idempotency_key=idempotency_key, now=now)
    return result


def grant_trial(db: Session, enrollment_id: int, *, actor: str, now: datetime) -> str:
    result = onboarding.grant_trial(db, enrollment_id, actor=actor, now=now)
    if result == "started":
        audit.record(db, actor=actor, action="grant_trial", enrollment_id=enrollment_id, now=now)
    return result


def update_contacts(db: Session, enrollment_id: int, data: dict, *, actor: str, now: datetime) -> None:
    enr = onboarding.lock_enrollment(db, enrollment_id)
    parent = db.execute(select(Parent).where(Parent.student_id == enr.student_id)).scalar_one()
    student = db.get(Student, enr.student_id)
    changes = {}
    for field, obj, attr in (("parent_phone", parent, "phone"), ("parent_email", parent, "email"),
                             ("student_phone", student, "phone"), ("student_email", student, "email")):
        if field in data and data[field] != getattr(obj, attr):
            changes[field] = "updated"
            setattr(obj, attr, data[field])
    if not changes:
        return
    # Messages that haven't gone out yet should go to the corrected address.
    for n in db.execute(select(Notification).where(
        Notification.enrollment_id == enr.id,
        Notification.status.in_([NotificationStatus.PENDING.value, NotificationStatus.HELD.value]),
    )).scalars():
        recipient = recipient_for_role(db, enr, n.recipient_role)
        address = recipient.address_for(n.channel) if recipient else None
        if address:
            n.recipient_address = address
    audit.record(db, actor=actor, action="update_contacts", enrollment_id=enr.id, details=changes, now=now)


def retry_notification(db: Session, notification_id: int, *, actor: str, now: datetime) -> str:
    n = db.execute(select(Notification).where(Notification.id == notification_id).with_for_update()).scalar_one_or_none()
    if n is None:
        raise NotFound("Notification not found")
    if n.status != NotificationStatus.FAILED.value:
        return f"not retried: notification is {n.status}"
    enr = db.get(Enrollment, n.enrollment_id) if n.enrollment_id else None
    if enr and n.valid_for_stage and enr.stage != n.valid_for_stage:
        raise Conflict("This message is no longer relevant: the student has moved on", code="stale_notification")
    policy = get_policy(db)
    if enr:
        recipient = recipient_for_role(db, enr, n.recipient_role)
        if recipient and recipient.address_for(n.channel):
            n.recipient_address = recipient.address_for(n.channel)
    n.status = NotificationStatus.PENDING.value
    n.next_attempt_at = policy.send_window().next_open(now)
    n.max_attempts = n.attempt_count + policy.retry.max_attempts_per_channel
    n.error_kind = None
    n.failed_at = None
    n.updated_at = now
    db.execute(update(AttentionItem).where(AttentionItem.notification_id == n.id, AttentionItem.status == "open")
               .values(status="resolved", resolved_at=now, resolved_by=actor, resolution_note="Retried by admin"))
    audit.record(db, actor=actor, action="retry_notification", enrollment_id=n.enrollment_id,
                 details={"notification_id": n.id, "channel": n.channel}, now=now)
    return "retry_scheduled"


def retry_job(db: Session, job_id: int, *, actor: str, now: datetime) -> str:
    job = db.execute(select(Job).where(Job.id == job_id).with_for_update()).scalar_one_or_none()
    if job is None:
        raise NotFound("Job not found")
    if job.status != JobStatus.FAILED.value:
        return f"not retried: job is {job.status}"
    job.status = JobStatus.PENDING.value
    job.run_at = now
    job.attempts = 0
    job.finished_at = None
    job.updated_at = now
    audit.record(db, actor=actor, action="retry_job", enrollment_id=job.enrollment_id, details={"job_id": job.id}, now=now)
    return "retry_scheduled"


def resolve_attention(db: Session, item_id: int, note: str, *, actor: str, now: datetime) -> str:
    item = db.execute(select(AttentionItem).where(AttentionItem.id == item_id).with_for_update()).scalar_one_or_none()
    if item is None:
        raise NotFound("Attention item not found")
    if item.status == "resolved":
        return "already_resolved"
    item.status = "resolved"
    item.resolved_at = now
    item.resolved_by = actor
    item.resolution_note = note
    audit.record(db, actor=actor, action="resolve_attention", enrollment_id=item.enrollment_id,
                 details={"item_id": item.id, "kind": item.kind, "note": note}, now=now)
    return "resolved"


def update_policy(db: Session, new: AutomationPolicy, *, actor: str, now: datetime) -> dict:
    """Policy change semantics (also shown in the UI):
    * pending notifications are re-placed against the new quiet hours;
    * pending reminder rounds are re-timed with the new interval from when they were scheduled;
    * max_reminders is read when each round runs, so it applies to everyone immediately;
    * sent/failed history and running questionnaire sessions are untouched.
    """
    old = get_policy(db)
    save_policy(db, new, actor=actor, now=now)
    db.flush()
    moved_notifications = reschedule_for_policy(db, new, now)
    moved_jobs = 0
    if (old.reminder_interval_minutes, old.send_window_start, old.send_window_end, old.timezone) != (
        new.reminder_interval_minutes, new.send_window_start, new.send_window_end, new.timezone
    ):
        window = new.send_window()
        for job in db.execute(select(Job).where(Job.status == JobStatus.PENDING.value,
                                                Job.kind == JobKind.STAGE_REMINDER.value)).scalars():
            base = datetime.fromisoformat(job.payload["base_at"])
            due_at = max(now, base + timedelta(minutes=new.reminder_interval_minutes))
            job.payload = dict(job.payload, due_at=due_at.isoformat())
            job.run_at = window.next_open(due_at)
            job.updated_at = now
            moved_jobs += 1
    details = {"rescheduled_notifications": moved_notifications, "rescheduled_reminders": moved_jobs}
    audit.record(db, actor=actor, action="update_policy", details=dict(details, policy=new.model_dump()), now=now)
    return details


def update_template(db: Session, key: str, subject: str, body: str, *, actor: str, now: datetime) -> None:
    from app.modules.notifications.models import MessageTemplate

    tpl = db.execute(select(MessageTemplate).where(MessageTemplate.key == key)).scalar_one_or_none()
    if tpl is None:
        raise NotFound("Template not found")
    validate_template(subject, body)
    tpl.subject, tpl.body, tpl.updated_at, tpl.updated_by = subject, body, now, actor
    audit.record(db, actor=actor, action="update_template", details={"key": key}, now=now)

