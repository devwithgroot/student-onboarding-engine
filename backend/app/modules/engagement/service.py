"""Stage 6 slice: missing daily study log -> nudge student -> nudge parent -> escalate to CRO.

Built entirely on the onboarding machinery (jobs, outbox, quiet hours, retries, attention
items). A missed-mentor-session rule would be another job kind with the same shape: a check
job at the session time, a nudge, a follow-up job and an escalation threshold.
"""

from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import Conflict, ValidationFailed
from app.modules.admin.attention import auto_resolve, raise_attention
from app.modules.admin.policy import AutomationPolicy, get_policy
from app.modules.engagement.models import StudyLog
from app.modules.notifications import service as notify
from app.modules.onboarding.contacts import base_context, recipient_for_role
from app.modules.onboarding.models import Enrollment, Stage
from app.modules.scheduling.models import Job, JobKind
from app.modules.scheduling.service import cancel_jobs, register, schedule_job

NUDGE_PURPOSES = ["study_log_nudge_student", "study_log_nudge_parent"]


def schedule_check(db: Session, enr: Enrollment, day: date, now: datetime, policy: AutomationPolicy) -> None:
    window = policy.send_window()
    run_at = window.at_local(day, policy.engagement.study_log_deadline)
    schedule_job(db, kind=JobKind.STUDY_LOG_CHECK.value, enrollment_id=enr.id, payload={"date": day.isoformat()},
                 dedupe_key=f"studylog:{enr.id}:{day.isoformat()}", run_at=run_at, now=now)


def start_monitoring(db: Session, enr: Enrollment, now: datetime, policy: AutomationPolicy) -> None:
    # The first expected log is tomorrow's: nobody should be nudged on onboarding day.
    schedule_check(db, enr, policy.send_window().local_date(now) + timedelta(days=1), now, policy)


def _has_log(db: Session, enrollment_id: int, day: date) -> bool:
    return db.execute(select(StudyLog.id).where(StudyLog.enrollment_id == enrollment_id, StudyLog.log_date == day)).first() is not None


@register(JobKind.STUDY_LOG_CHECK.value)
def handle_study_log_check(db: Session, job: Job, now: datetime) -> str:
    from app.modules.onboarding.service import lock_enrollment

    enr = lock_enrollment(db, job.enrollment_id)
    if enr.stage != Stage.ONBOARDED.value:
        return "skipped: not onboarded"
    policy = get_policy(db)
    day = date.fromisoformat(job.payload["date"])
    schedule_check(db, enr, day + timedelta(days=1), now, policy)  # keep watching every day
    if not policy.engagement.study_log_enabled:
        return "skipped: study log monitoring disabled"
    if enr.automation_paused:
        return "skipped: automation paused"
    if _has_log(db, enr.id, day):
        enr.engagement_missed_streak = 0
        return "log present"

    enr.engagement_missed_streak += 1
    enr.updated_at = now
    ctx = dict(base_context(db, enr, now), log_date=day.strftime("%d %b"), missed_days=enr.engagement_missed_streak)
    student = recipient_for_role(db, enr, "student")
    sent = 0
    if student:
        sent = len(notify.enqueue(db, recipient=student, enrollment_id=enr.id, purpose="study_log_nudge_student",
                                  template_key="study_log_nudge_student", context=ctx,
                                  key_base=f"enr{enr.id}:studylog:{day}", now=now, policy=policy))
    schedule_job(db, kind=JobKind.STUDY_LOG_PARENT_FOLLOWUP.value, enrollment_id=enr.id,
                 payload={"date": day.isoformat()}, dedupe_key=f"studylog_parent:{enr.id}:{day}",
                 run_at=now + timedelta(minutes=policy.engagement.parent_followup_after_minutes), now=now)

    escalated = ""
    if enr.engagement_missed_streak >= policy.engagement.escalate_after_consecutive_misses:
        raise_attention(
            db, kind="engagement_inactivity", severity="medium",
            title=f"Missed {enr.engagement_missed_streak} study logs in a row",
            detail=f"No study log since before {day:%d %b}. Student and parent were nudged automatically.",
            suggested_action="CRO to call the student/parent and understand what's blocking them.",
            dedupe_key=f"engagement:{enr.id}", enrollment_id=enr.id,
            context={"missed_streak": enr.engagement_missed_streak, "last_missed": day.isoformat()}, now=now,
        )
        cro = recipient_for_role(db, enr, "cro")
        if cro:
            notify.enqueue(db, recipient=cro, enrollment_id=enr.id, purpose="cro_engagement_escalation",
                           template_key="cro_engagement_escalation", context=ctx,
                           key_base=f"enr{enr.id}:studylog:{day}:escalation", now=now, policy=policy)
        escalated = ", escalated to CRO"
    return f"log missing for {day} (streak {enr.engagement_missed_streak}); nudged student ({sent}){escalated}"


@register(JobKind.STUDY_LOG_PARENT_FOLLOWUP.value)
def handle_parent_followup(db: Session, job: Job, now: datetime) -> str:
    from app.modules.onboarding.service import lock_enrollment

    enr = lock_enrollment(db, job.enrollment_id)
    day = date.fromisoformat(job.payload["date"])
    if enr.automation_paused:
        return "skipped: automation paused"
    if _has_log(db, enr.id, day):
        return "skipped: student logged"
    policy = get_policy(db)
    parent = recipient_for_role(db, enr, "parent")
    if parent is None:
        return "skipped: no parent contact"
    ctx = dict(base_context(db, enr, now), log_date=day.strftime("%d %b"))
    n = notify.enqueue(db, recipient=parent, enrollment_id=enr.id, purpose="study_log_nudge_parent",
                       template_key="study_log_nudge_parent", context=ctx,
                       key_base=f"enr{enr.id}:studylog:{day}", now=now, policy=policy)
    return f"nudged parent ({len(n)})"


def submit_log(db: Session, enr: Enrollment, *, log_date: date, minutes: int, note: str | None, now: datetime) -> StudyLog:
    from app.modules.onboarding.service import lock_enrollment

    enr = lock_enrollment(db, enr.id)
    if enr.stage != Stage.ONBOARDED.value:
        raise Conflict("Study logs open after onboarding", code="not_onboarded")
    today = get_policy(db).send_window().local_date(now)
    if log_date > today or log_date < today - timedelta(days=7):
        raise ValidationFailed("Log date must be within the last 7 days")
    if _has_log(db, enr.id, log_date):
        raise Conflict("A log for that day already exists", code="already_logged")
    entry = StudyLog(enrollment_id=enr.id, log_date=log_date, minutes=minutes, note=note, submitted_at=now)
    db.add(entry)
    # The student is active again: stop chasing and close the inactivity escalation.
    cancel_jobs(db, enrollment_id=enr.id, kinds=[JobKind.STUDY_LOG_PARENT_FOLLOWUP.value],
                reason="student submitted study log", now=now)
    notify.cancel_pending(db, enrollment_id=enr.id, purposes=NUDGE_PURPOSES, reason="student submitted study log", now=now)
    enr.engagement_missed_streak = 0
    enr.updated_at = now
    auto_resolve(db, dedupe_prefix=f"engagement:{enr.id}", note="Student submitted a study log", now=now)
    return entry
