"""Stage reminder rounds and CRO escalation (Stages 3 and 4).

One job == one *business* reminder round. Technical delivery retries happen per notification
in the dispatcher and never count as a round.
"""

from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modules.admin.attention import raise_attention
from app.modules.admin.policy import AutomationPolicy, get_policy
from app.modules.notifications import service as notify
from app.modules.notifications.models import Notification, NotificationStatus
from app.modules.onboarding.contacts import base_context, recipient_for_role
from app.modules.onboarding.models import Enrollment, Stage
from app.modules.onboarding.service import apk_link, lock_enrollment, schedule_reminder, send_registration_link
from app.modules.scheduling.models import Job, JobKind
from app.modules.scheduling.service import register

STAGE_TEMPLATES = {
    Stage.AWAITING_APP_INSTALL.value: "app_install_reminder",
    Stage.AWAITING_FIRST_LOGIN.value: "first_login_reminder",
}


@register(JobKind.STAGE_REMINDER.value)
def handle_stage_reminder(db: Session, job: Job, now: datetime) -> str:
    enr = lock_enrollment(db, job.enrollment_id)
    stage, round_ = job.payload["stage"], int(job.payload["round"])
    if enr.stage != stage:
        return f"skipped: student already moved to {enr.stage}"
    if enr.automation_paused:
        return "skipped: automation paused"
    policy = get_policy(db)

    if round_ > policy.max_reminders:
        escalate_stuck(db, enr, now, policy, rounds=round_ - 1)
        return f"escalated to CRO after {round_ - 1} reminders"

    key_base = f"enr{enr.id}:{stage}:reminder{round_}"
    ctx = dict(base_context(db, enr, now), reminder_round=round_, max_reminders=policy.max_reminders)
    sent = 0
    if stage == Stage.AWAITING_PARENT_REGISTRATION.value:
        sent += send_registration_link(db, enr, now=now, policy=policy, key_base=key_base,
                                       template_key="parent_registration_reminder",
                                       purpose="registration_reminder",
                                       extra={"reminder_round": round_, "max_reminders": policy.max_reminders})
    else:
        ctx_app = dict(ctx, apk_link=apk_link(enr))
        for role in ("parent", "student"):
            recipient = recipient_for_role(db, enr, role)
            if recipient:
                sent += len(notify.enqueue(db, recipient=recipient, enrollment_id=enr.id, purpose=f"{stage}_reminder",
                                           template_key=STAGE_TEMPLATES[stage], context=ctx_app, key_base=key_base,
                                           now=now, policy=policy, valid_for_stage=stage, reminder_round=round_))
    cro = recipient_for_role(db, enr, "cro")
    if cro:
        sent += len(notify.enqueue(db, recipient=cro, enrollment_id=enr.id, purpose="cro_stage_reminder",
                                   template_key="cro_stage_reminder", context=ctx, key_base=key_base, now=now,
                                   policy=policy, valid_for_stage=stage, reminder_round=round_))

    # After downtime an older round may still be queued; never deliver a burst of stale reminders.
    superseded = _supersede_older_rounds(db, enr.id, stage, round_, now)

    # Next round is counted from *now*, so a round deferred by quiet hours (or downtime) pushes
    # the following one out too instead of bunching them up at 8 AM.
    schedule_reminder(db, enr, stage, round_ + 1, now, policy)
    return f"sent round {round_} ({sent} notifications, {superseded} superseded)"


def _supersede_older_rounds(db: Session, enrollment_id: int, stage: str, round_: int, now: datetime) -> int:
    rows = db.execute(
        select(Notification).where(
            Notification.enrollment_id == enrollment_id,
            Notification.valid_for_stage == stage,
            Notification.reminder_round.is_not(None),
            Notification.reminder_round < round_,
            Notification.status.in_([NotificationStatus.PENDING.value, NotificationStatus.HELD.value]),
        )
    ).scalars()
    count = 0
    for n in rows:
        n.status = NotificationStatus.CANCELLED.value
        n.cancelled_reason = f"superseded by reminder round {round_}"
        n.updated_at = now
        count += 1
    return count


def escalate_stuck(db: Session, enr: Enrollment, now: datetime, policy: AutomationPolicy, rounds: int) -> None:
    """Reminders exhausted: stop chasing the family and hand over to a human with context."""
    failed = db.execute(
        select(func.count(Notification.id)).where(
            Notification.enrollment_id == enr.id, Notification.status == NotificationStatus.FAILED.value
        )
    ).scalar_one()
    last_failure = db.execute(
        select(Notification.last_error).where(
            Notification.enrollment_id == enr.id, Notification.status == NotificationStatus.FAILED.value
        ).order_by(Notification.failed_at.desc()).limit(1)
    ).scalar()
    hours = int((now - enr.stage_entered_at) / timedelta(hours=1))
    summary = f"{rounds} reminder rounds sent; {failed} failed deliveries."
    if last_failure:
        summary += f" Last failure: {last_failure}."

    enr.escalated_at = now
    enr.updated_at = now
    raise_attention(
        db,
        kind="escalation",
        severity="high",
        title=f"Stuck {enr.stage.replace('_', ' ')} for {hours}h",
        detail=summary,
        suggested_action="Call the parent. Use 'Resend' on the student page or pause automation if the family asked for time.",
        dedupe_key=f"escalation:{enr.id}:{enr.stage}",
        enrollment_id=enr.id,
        context={"stage": enr.stage, "hours_in_stage": hours, "reminder_rounds": rounds, "failed_notifications": failed},
        now=now,
    )
    cro = recipient_for_role(db, enr, "cro")
    if cro:
        notify.enqueue(db, recipient=cro, enrollment_id=enr.id, purpose="cro_escalation", template_key="cro_escalation",
                       context=dict(base_context(db, enr, now), context=summary),
                       key_base=f"enr{enr.id}:{enr.stage}:escalation", now=now, policy=policy,
                       valid_for_stage=enr.stage)
