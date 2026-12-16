"""Read models for the admin panel. Everything is computed from source tables at read time,
so what the panel shows is always what the database says (no cached copies to drift)."""

from datetime import datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, aliased

from app.modules.admin.models import AttentionItem, AuditLog
from app.modules.admin.policy import get_policy
from app.modules.auth.models import User
from app.modules.engagement.models import StudyLog
from app.modules.notifications.models import DeliveryAttempt, Notification, NotificationStatus
from app.modules.onboarding.contacts import STAGE_LABELS
from app.modules.onboarding.models import (
    ACTIVE_STAGES,
    AppEvent,
    Enrollment,
    OnboardingToken,
    Parent,
    Stage,
    StateTransition,
    Student,
)
from app.modules.payments.models import Payment
from app.modules.questionnaire.service import answers_for_admin
from app.modules.scheduling.models import Job, JobStatus

ACTIVE = [s.value for s in ACTIVE_STAGES]


def _next_action_subqueries():
    next_job = (
        select(Job.enrollment_id, func.min(Job.run_at).label("at"))
        .where(Job.status == JobStatus.PENDING.value)
        .group_by(Job.enrollment_id)
        .subquery()
    )
    next_msg = (
        select(Notification.enrollment_id, func.min(Notification.next_attempt_at).label("at"))
        .where(Notification.status == NotificationStatus.PENDING.value)
        .group_by(Notification.enrollment_id)
        .subquery()
    )
    open_items = (
        select(AttentionItem.enrollment_id, func.count().label("n"))
        .where(AttentionItem.status == "open")
        .group_by(AttentionItem.enrollment_id)
        .subquery()
    )
    return next_job, next_msg, open_items


def pipeline(db: Session, *, now: datetime, search: str | None, stage: str | None, flag: str | None,
             cro_id: int | None, page: int, page_size: int) -> dict:
    policy = get_policy(db)
    stuck_before = now - timedelta(hours=policy.stuck_after_hours)
    next_job, next_msg, open_items = _next_action_subqueries()
    cro = aliased(User)
    q = (
        select(Enrollment, Student, Parent, cro.full_name, next_job.c.at, next_msg.c.at,
               func.coalesce(open_items.c.n, 0))
        .join(Student, Student.id == Enrollment.student_id)
        .outerjoin(Parent, Parent.student_id == Student.id)
        .outerjoin(cro, cro.id == Enrollment.cro_id)
        .outerjoin(next_job, next_job.c.enrollment_id == Enrollment.id)
        .outerjoin(next_msg, next_msg.c.enrollment_id == Enrollment.id)
        .outerjoin(open_items, open_items.c.enrollment_id == Enrollment.id)
    )
    if search:
        like = f"%{search.strip()}%"
        q = q.where(or_(Student.full_name.ilike(like), Enrollment.ref.ilike(like), Parent.full_name.ilike(like),
                        Parent.phone.ilike(like)))
    if stage:
        q = q.where(Enrollment.stage == stage)
    if cro_id:
        q = q.where(Enrollment.cro_id == cro_id)
    if flag == "paused":
        q = q.where(Enrollment.automation_paused.is_(True))
    elif flag == "escalated":
        q = q.where(Enrollment.escalated_at.is_not(None))
    elif flag == "attention":
        q = q.where(open_items.c.n > 0)
    elif flag == "stuck":
        q = q.where(Enrollment.stage.in_(ACTIVE), Enrollment.stage_entered_at < stuck_before)
    total = db.execute(select(func.count()).select_from(q.subquery())).scalar_one()
    rows = db.execute(
        q.order_by(Enrollment.stage_entered_at.asc()).offset((page - 1) * page_size).limit(page_size)
    ).all()
    items = []
    for enr, student, parent, cro_name, job_at, msg_at, n_open in rows:
        next_at = min([t for t in (job_at, msg_at) if t is not None], default=None)
        items.append({
            "id": enr.id,
            "ref": enr.ref,
            "student_name": student.full_name,
            "parent_name": parent.full_name if parent else None,
            "cro_name": cro_name,
            "program": enr.program,
            "stage": enr.stage,
            "stage_label": STAGE_LABELS[enr.stage],
            "stage_entered_at": enr.stage_entered_at,
            "hours_in_stage": round((now - enr.stage_entered_at).total_seconds() / 3600, 1),
            "is_stuck": enr.stage in ACTIVE and enr.stage_entered_at < stuck_before,
            "access_kind": enr.access_kind,
            "automation_paused": enr.automation_paused,
            "escalated": enr.escalated_at is not None,
            "next_action_at": next_at,
            "open_attention": n_open,
        })
    return {"items": items, "total": total, "page": page, "page_size": page_size}


def dashboard(db: Session, now: datetime) -> dict:
    policy = get_policy(db)
    stuck_before = now - timedelta(hours=policy.stuck_after_hours)
    by_stage = dict(db.execute(select(Enrollment.stage, func.count()).group_by(Enrollment.stage)).all())
    total = sum(by_stage.values())
    funnel = db.execute(select(
        func.count(Enrollment.triggered_at), func.count(Enrollment.registered_at), func.count(Enrollment.installed_at),
        func.count(Enrollment.first_login_at), func.count(Enrollment.onboarded_at),
    )).one()
    stuck = db.execute(select(func.count()).where(Enrollment.stage.in_(ACTIVE),
                                                  Enrollment.stage_entered_at < stuck_before)).scalar_one()
    n_status = dict(db.execute(select(Notification.status, func.count()).group_by(Notification.status)).all())
    fallback_recovered = db.execute(select(func.count()).where(
        Notification.fallback_of_id.is_not(None), Notification.status == NotificationStatus.SENT.value)).scalar_one()
    retried_then_sent = db.execute(select(func.count()).where(
        Notification.status == NotificationStatus.SENT.value, Notification.attempt_count > 1)).scalar_one()
    sent, failed = n_status.get("sent", 0), n_status.get("failed", 0)
    open_attention = db.execute(select(func.count()).where(AttentionItem.status == "open")).scalar_one()
    students_needing_attention = db.execute(select(func.count(func.distinct(AttentionItem.enrollment_id))).where(
        AttentionItem.status == "open")).scalar_one()
    escalations = db.execute(select(func.count()).where(AttentionItem.kind == "escalation")).scalar_one()
    oldest_job = db.execute(select(func.min(Job.run_at)).where(Job.status == JobStatus.PENDING.value,
                                                                Job.run_at <= now)).scalar()
    oldest_msg = db.execute(select(func.min(Notification.next_attempt_at)).where(
        Notification.status == NotificationStatus.PENDING.value, Notification.next_attempt_at <= now)).scalar()
    lags = [(now - t).total_seconds() for t in (oldest_job, oldest_msg) if t]
    avg_hours = db.execute(select(func.avg(func.extract("epoch", Enrollment.onboarded_at - Enrollment.triggered_at)))
                           .where(Enrollment.onboarded_at.is_not(None))).scalar()
    manual_enrollments = db.execute(select(func.count(func.distinct(AuditLog.enrollment_id))).where(
        AuditLog.action.in_(["manual_resend", "retry_notification", "update_contacts"]))).scalar_one()
    onboarded = by_stage.get(Stage.ONBOARDED.value, 0)
    yesterday = policy.send_window().local_date(now) - timedelta(days=1)
    logged_yesterday = db.execute(select(func.count(func.distinct(StudyLog.enrollment_id))).where(
        StudyLog.log_date == yesterday)).scalar_one()

    def rate(a: int, b: int) -> float | None:
        return round(100 * a / b, 1) if b else None

    return {
        "now": now,
        "totals": {
            "students": total,
            "not_started": by_stage.get(Stage.PENDING.value, 0),
            "active_onboarding": sum(by_stage.get(s, 0) for s in ACTIVE),
            "onboarded": onboarded,
            "stuck": stuck,
            "failed_notifications": failed,
            "open_attention_items": open_attention,
            "students_needing_attention": students_needing_attention,
            "paused": db.execute(select(func.count()).where(Enrollment.automation_paused.is_(True))).scalar_one(),
        },
        "by_stage": [{"stage": s.value, "label": STAGE_LABELS[s.value], "count": by_stage.get(s.value, 0)} for s in Stage],
        "funnel": [
            {"step": "Triggered (paid/trial)", "count": funnel[0]},
            {"step": "Parent registered", "count": funnel[1]},
            {"step": "App installed", "count": funnel[2]},
            {"step": "First login", "count": funnel[3]},
            {"step": "Onboarded", "count": funnel[4]},
        ],
        "metrics": {
            "payment_to_registration_pct": rate(funnel[1], funnel[0]),
            "registration_to_first_login_pct": rate(funnel[3], funnel[1]),
            "avg_hours_to_onboard": round(float(avg_hours) / 3600, 1) if avg_hours else None,
            "delivery_success_pct": rate(sent, sent + failed),
            "notifications": {k: n_status.get(k, 0) for k in ("pending", "sending", "held", "sent", "failed", "cancelled")},
            "fallback_recoveries": fallback_recovered,
            "retry_recoveries": retried_then_sent,
            "escalation_rate_pct": rate(escalations, funnel[0]),
            "manual_intervention_pct": rate(manual_enrollments, funnel[0]),
            "queue_lag_seconds": round(max(lags), 1) if lags else 0,
            "engagement_logged_yesterday_pct": rate(logged_yesterday, onboarded),
        },
    }


def attention(db: Session, *, now: datetime, status: str) -> list[dict]:
    policy = get_policy(db)
    rows = db.execute(
        select(AttentionItem, Enrollment.ref, Student.full_name)
        .outerjoin(Enrollment, Enrollment.id == AttentionItem.enrollment_id)
        .outerjoin(Student, Student.id == Enrollment.student_id)
        .where(AttentionItem.status == status)
        .order_by(AttentionItem.created_at.desc())
        .limit(500)
    ).all()
    items = [{
        "id": a.id, "kind": a.kind, "severity": a.severity, "title": a.title, "detail": a.detail,
        "suggested_action": a.suggested_action, "context": a.context, "status": a.status,
        "enrollment_id": a.enrollment_id, "enrollment_ref": ref, "student_name": name,
        "notification_id": a.notification_id, "created_at": a.created_at, "resolved_at": a.resolved_at,
        "resolved_by": a.resolved_by, "resolution_note": a.resolution_note, "computed": False,
    } for a, ref, name in rows]
    if status == "open":
        # Stuck students are derived live from the enrollment table, never stored, so they
        # disappear the moment the student progresses.
        stuck_before = now - timedelta(hours=policy.stuck_after_hours)
        for enr, name in db.execute(
            select(Enrollment, Student.full_name).join(Student, Student.id == Enrollment.student_id)
            .where(Enrollment.stage.in_(ACTIVE), Enrollment.stage_entered_at < stuck_before)
            .order_by(Enrollment.stage_entered_at)
        ).all():
            hours = int((now - enr.stage_entered_at).total_seconds() // 3600)
            items.append({
                "id": None, "kind": "stuck_student", "severity": "medium",
                "title": f"Stuck {STAGE_LABELS[enr.stage]} for {hours}h",
                "detail": ("Automation paused." if enr.automation_paused else
                           "Escalated to CRO." if enr.escalated_at else "Reminders still running."),
                "suggested_action": "Open the student and decide: resend, call the family or pause.",
                "context": {"hours_in_stage": hours}, "status": "open", "enrollment_id": enr.id,
                "enrollment_ref": enr.ref, "student_name": name, "notification_id": None,
                "created_at": enr.stage_entered_at, "computed": True,
            })
    return items


def _notification_dict(n: Notification, attempts: list[DeliveryAttempt] | None = None) -> dict:
    d = {c: getattr(n, c) for c in (
        "id", "enrollment_id", "recipient_role", "recipient_name", "recipient_address", "channel", "purpose",
        "subject", "body", "status", "desired_at", "next_attempt_at", "attempt_count", "max_attempts",
        "fallback_of_id", "valid_for_stage", "reminder_round", "is_manual", "requested_by", "provider_message_id",
        "last_error", "error_kind", "cancelled_reason", "sent_at", "failed_at", "created_at", "idempotency_key")}
    d["deferred_by_quiet_hours"] = n.next_attempt_at > n.desired_at and n.attempt_count == 0
    if attempts is not None:
        d["attempts"] = [{c: getattr(a, c) for c in ("attempt_no", "channel", "worker_id", "outcome", "error",
                                                       "provider_message_id", "started_at", "finished_at")}
                         for a in attempts]
    return d


def notifications(db: Session, *, status: str | None, channel: str | None, purpose: str | None,
                  enrollment_id: int | None, page: int, page_size: int) -> dict:
    q = select(Notification, Enrollment.ref).outerjoin(Enrollment, Enrollment.id == Notification.enrollment_id)
    if status:
        q = q.where(Notification.status == status)
    if channel:
        q = q.where(Notification.channel == channel)
    if purpose:
        q = q.where(Notification.purpose == purpose)
    if enrollment_id:
        q = q.where(Notification.enrollment_id == enrollment_id)
    total = db.execute(select(func.count()).select_from(q.subquery())).scalar_one()
    rows = db.execute(q.order_by(Notification.created_at.desc(), Notification.id.desc())
                      .offset((page - 1) * page_size).limit(page_size)).all()
    ids = [n.id for n, _ in rows]
    attempts: dict[int, list] = {}
    if ids:
        for a in db.execute(select(DeliveryAttempt).where(DeliveryAttempt.notification_id.in_(ids))
                            .order_by(DeliveryAttempt.attempt_no)).scalars():
            attempts.setdefault(a.notification_id, []).append(a)
    items = [dict(_notification_dict(n, attempts.get(n.id, [])), enrollment_ref=ref) for n, ref in rows]
    return {"items": items, "total": total, "page": page, "page_size": page_size}


def jobs(db: Session, *, status: str | None, kind: str | None, page: int, page_size: int) -> dict:
    q = select(Job, Enrollment.ref).outerjoin(Enrollment, Enrollment.id == Job.enrollment_id)
    if status:
        q = q.where(Job.status == status)
    if kind:
        q = q.where(Job.kind == kind)
    total = db.execute(select(func.count()).select_from(q.subquery())).scalar_one()
    order = Job.run_at.asc() if status == "pending" else Job.updated_at.desc()
    rows = db.execute(q.order_by(order, Job.id.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    return {
        "items": [{
            "id": j.id, "kind": j.kind, "enrollment_id": j.enrollment_id, "enrollment_ref": ref, "payload": j.payload,
            "run_at": j.run_at, "status": j.status, "attempts": j.attempts, "last_error": j.last_error,
            "result": j.result, "created_at": j.created_at, "finished_at": j.finished_at,
        } for j, ref in rows],
        "total": total, "page": page, "page_size": page_size,
    }


def enrollment_detail(db: Session, enrollment_id: int, now: datetime) -> dict | None:
    enr = db.get(Enrollment, enrollment_id)
    if enr is None:
        return None
    student = db.get(Student, enr.student_id)
    parent = db.execute(select(Parent).where(Parent.student_id == student.id)).scalar_one_or_none()
    cro = db.get(User, enr.cro_id) if enr.cro_id else None
    policy = get_policy(db)
    notifs = list(db.execute(select(Notification).where(Notification.enrollment_id == enr.id)
                             .order_by(Notification.created_at.desc(), Notification.id.desc())).scalars())
    attempts: dict[int, list] = {}
    if notifs:
        for a in db.execute(select(DeliveryAttempt).where(DeliveryAttempt.notification_id.in_([n.id for n in notifs]))
                            .order_by(DeliveryAttempt.attempt_no)).scalars():
            attempts.setdefault(a.notification_id, []).append(a)
    tokens = list(db.execute(select(OnboardingToken).where(OnboardingToken.enrollment_id == enr.id)).scalars())
    timeline = []
    for t in db.execute(select(StateTransition).where(StateTransition.enrollment_id == enr.id)).scalars():
        timeline.append({"at": t.occurred_at, "type": "stage", "title": f"{t.from_stage} -> {t.to_stage}",
                         "detail": t.reason, "actor": t.actor})
    for e in db.execute(select(AppEvent).where(AppEvent.enrollment_id == enr.id)).scalars():
        timeline.append({"at": e.received_at, "type": "app_event", "title": e.event_type, "detail": e.effect,
                         "actor": "student_app"})
    audit_rows = list(db.execute(select(AuditLog).where(AuditLog.enrollment_id == enr.id)
                                 .order_by(AuditLog.created_at.desc())).scalars())
    for a in audit_rows:
        timeline.append({"at": a.created_at, "type": "admin", "title": a.action, "detail": str(a.details or ""),
                         "actor": a.actor})
    payments = list(db.execute(select(Payment).where(Payment.enrollment_id == enr.id)).scalars())
    for p in payments:
        timeline.append({"at": p.updated_at, "type": "payment", "title": f"payment {p.status}",
                         "detail": f"{p.provider_payment_id} {p.amount_paise / 100:.2f} {p.currency}",
                         "actor": "razorpay"})
    timeline.sort(key=lambda x: x["at"], reverse=True)
    jobs_rows = list(db.execute(select(Job).where(Job.enrollment_id == enr.id)
                                .order_by(Job.run_at.desc(), Job.id.desc()).limit(50)).scalars())
    items = list(db.execute(select(AttentionItem).where(AttentionItem.enrollment_id == enr.id)
                            .order_by(AttentionItem.created_at.desc())).scalars())
    logs = list(db.execute(select(StudyLog).where(StudyLog.enrollment_id == enr.id)
                           .order_by(StudyLog.log_date.desc()).limit(14)).scalars())
    from app.modules.onboarding.service import reminder_rounds_sent

    return {
        "enrollment": {
            "id": enr.id, "ref": enr.ref, "program": enr.program, "stage": enr.stage,
            "stage_label": STAGE_LABELS[enr.stage], "stage_entered_at": enr.stage_entered_at,
            "hours_in_stage": round((now - enr.stage_entered_at).total_seconds() / 3600, 1),
            "access_kind": enr.access_kind, "automation_paused": enr.automation_paused, "paused_at": enr.paused_at,
            "escalated_at": enr.escalated_at,
            "reminder_rounds_in_stage": reminder_rounds_sent(db, enr.id, enr.stage),
            "max_reminders": policy.max_reminders,
            "engagement_missed_streak": enr.engagement_missed_streak,
            **{k: getattr(enr, k) for k in ("triggered_at", "trial_granted_at", "paid_at", "registered_at",
                                            "apk_requested_at", "installed_at", "first_login_at", "onboarded_at",
                                            "created_at")},
        },
        "student": {"name": student.full_name, "phone": student.phone, "email": student.email, "grade": student.grade},
        "parent": {"name": parent.full_name, "phone": parent.phone, "email": parent.email,
                   "relationship": parent.relationship_to_student, "registered_at": parent.registered_at} if parent else None,
        "cro": {"id": cro.id, "name": cro.full_name, "email": cro.email} if cro else None,
        "payments": [{"provider_payment_id": p.provider_payment_id, "amount": p.amount_paise / 100, "currency": p.currency,
                      "status": p.status, "failure_reason": p.failure_reason, "updated_at": p.updated_at} for p in payments],
        "registration": {
            "links_issued": len(tokens),
            "links_active": sum(1 for t in tokens if t.used_at is None and t.revoked_at is None and t.expires_at > now),
            "latest_link_expires_at": max((t.expires_at for t in tokens), default=None),
            "submitted_at": enr.registered_at,
        },
        "timeline": timeline,
        "notifications": [_notification_dict(n, attempts.get(n.id, [])) for n in notifs],
        "jobs": [{"id": j.id, "kind": j.kind, "payload": j.payload, "run_at": j.run_at, "status": j.status,
                  "attempts": j.attempts, "result": j.result, "last_error": j.last_error} for j in jobs_rows],
        "attention": [{"id": a.id, "kind": a.kind, "severity": a.severity, "title": a.title, "detail": a.detail,
                       "status": a.status, "created_at": a.created_at, "resolved_at": a.resolved_at,
                       "resolution_note": a.resolution_note} for a in items],
        "questionnaire": answers_for_admin(db, enr.id),
        "study_logs": [{"log_date": s.log_date, "minutes": s.minutes, "submitted_at": s.submitted_at} for s in logs],
        "audit": [{"at": a.created_at, "actor": a.actor, "action": a.action, "details": a.details} for a in audit_rows],
    }

