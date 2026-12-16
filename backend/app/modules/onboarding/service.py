"""Onboarding workflow: the single place that moves an enrollment through its lifecycle.

Every public function here expects to run inside one DB transaction owned by the caller and
locks the enrollment row first, so payments, admin clicks, parent submissions and app events
for the same student are serialised and each sees the latest state.
"""

import hmac
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import Conflict, Gone, NotFound, Unauthorized
from app.core.security import hash_token, new_access_code, new_opaque_token
from app.modules.admin import audit
from app.modules.admin.attention import auto_resolve
from app.modules.admin.policy import AutomationPolicy, get_policy
from app.modules.notifications import service as notify
from app.modules.onboarding.contacts import base_context, recipient_for_role
from app.modules.onboarding.models import (
    ALLOWED_TRANSITIONS,
    REMINDER_STAGES,
    AppEvent,
    Enrollment,
    OnboardingToken,
    Parent,
    Stage,
    StateTransition,
    Student,
)
from app.modules.scheduling.models import Job, JobKind, JobStatus
from app.modules.scheduling.service import cancel_jobs, schedule_job

# ---------------------------------------------------------------------------- locking & state


def lock_enrollment(db: Session, enrollment_id: int) -> Enrollment:
    enr = db.execute(select(Enrollment).where(Enrollment.id == enrollment_id).with_for_update()).scalar_one_or_none()
    if enr is None:
        raise NotFound("Enrollment not found")
    return enr


def lock_enrollment_by_ref(db: Session, ref: str) -> Enrollment | None:
    return db.execute(select(Enrollment).where(Enrollment.ref == ref).with_for_update()).scalar_one_or_none()


def transition(db: Session, enr: Enrollment, to: Stage, *, reason: str, actor: str, now: datetime,
               policy: AutomationPolicy) -> None:
    current = Stage(enr.stage)
    if to not in ALLOWED_TRANSITIONS[current]:
        raise Conflict(f"Cannot move from {current.value} to {to.value}", code="invalid_transition")
    db.add(StateTransition(enrollment_id=enr.id, from_stage=current.value, to_stage=to.value,
                           reason=reason, actor=actor, occurred_at=now))
    # Leaving a stage immediately stops everything that was chasing it.
    cancel_jobs(db, enrollment_id=enr.id, kinds=[JobKind.STAGE_REMINDER.value], reason=f"{current.value} completed", now=now)
    notify.cancel_pending(db, enrollment_id=enr.id, valid_for_stage=current.value, reason=f"{current.value} completed", now=now)
    auto_resolve(db, dedupe_prefix=f"escalation:{enr.id}:{current.value}", note=f"Student moved to {to.value}", now=now)

    enr.stage = to.value
    enr.stage_entered_at = now
    enr.escalated_at = None
    enr.updated_at = now
    if to in REMINDER_STAGES and not enr.automation_paused:
        schedule_reminder(db, enr, to.value, 1, now, policy)


def schedule_reminder(db: Session, enr: Enrollment, stage: str, round_: int, now: datetime,
                      policy: AutomationPolicy) -> None:
    due_at = now + timedelta(minutes=policy.reminder_interval_minutes)
    run_at = policy.send_window().next_open(due_at)  # quiet hours defer, never drop
    schedule_job(
        db,
        kind=JobKind.STAGE_REMINDER.value,
        enrollment_id=enr.id,
        payload={"stage": stage, "round": round_, "base_at": now.isoformat(), "due_at": due_at.isoformat()},
        dedupe_key=f"reminder:{enr.id}:{stage}:{round_}",
        run_at=run_at,
        now=now,
    )


def reminder_rounds_sent(db: Session, enrollment_id: int, stage: str) -> int:
    return db.execute(
        select(func.count(Job.id)).where(
            Job.enrollment_id == enrollment_id,
            Job.kind == JobKind.STAGE_REMINDER.value,
            Job.status == JobStatus.DONE.value,
            Job.payload["stage"].as_string() == stage,
            Job.result.startswith("sent"),
        )
    ).scalar_one()


# ---------------------------------------------------------------------------- Stage 1: trigger


def start_onboarding(db: Session, enr: Enrollment, *, trigger: str, actor: str, now: datetime) -> None:
    """Shared entry point for payment and trial. Caller must hold the row lock and have
    verified the enrollment is PENDING."""
    policy = get_policy(db)
    transition(db, enr, Stage.AWAITING_PARENT_REGISTRATION, reason=f"Onboarding started by {trigger}",
               actor=actor, now=now, policy=policy)
    enr.triggered_at = now
    send_registration_link(db, enr, now=now, policy=policy, key_base=f"enr{enr.id}:registration_link")
    cro = recipient_for_role(db, enr, "cro")
    if cro:
        notify.enqueue(db, recipient=cro, enrollment_id=enr.id, purpose="cro_new_student",
                       template_key="cro_new_student", context=dict(base_context(db, enr, now), trigger=trigger),
                       key_base=f"enr{enr.id}:cro_new_student", now=now, policy=policy)


def grant_trial(db: Session, enrollment_id: int, *, actor: str, now: datetime) -> str:
    """Idempotent: a second click (or a click after payment) is a no-op, not a second workflow."""
    enr = lock_enrollment(db, enrollment_id)
    if enr.stage != Stage.PENDING.value:
        return "already_started"
    enr.access_kind = "trial"
    enr.trial_granted_at = now
    start_onboarding(db, enr, trigger="trial", actor=actor, now=now)
    return "started"


def apply_captured_payment(db: Session, enr: Enrollment, *, now: datetime) -> str:
    """Caller holds the lock. Returns what happened, for the webhook inbox and the timeline."""
    enr.paid_at = enr.paid_at or now
    enr.updated_at = now
    if enr.stage == Stage.PENDING.value:
        enr.access_kind = "paid"
        start_onboarding(db, enr, trigger="payment", actor="razorpay_webhook", now=now)
        return "onboarding_started"
    if enr.access_kind == "trial":
        # Trial -> paid conversion keeps the running workflow exactly where it is.
        enr.access_kind = "paid"
        audit.record(db, actor="razorpay_webhook", action="trial_converted_to_paid", enrollment_id=enr.id, now=now)
        return "trial_converted_to_paid"
    return "already_onboarding"


# ---------------------------------------------------------------------------- Stage 2-3: parent link


def onboarding_link(raw_token: str) -> str:
    return f"{get_settings().public_app_url}/onboard/{raw_token}"


def issue_registration_token(db: Session, enr: Enrollment, now: datetime, policy: AutomationPolicy) -> str:
    raw = new_opaque_token()
    db.add(OnboardingToken(enrollment_id=enr.id, token_hash=hash_token(raw),
                           expires_at=now + timedelta(hours=policy.link_ttl_hours), created_at=now))
    return raw


def send_registration_link(db: Session, enr: Enrollment, *, now: datetime, policy: AutomationPolicy,
                           key_base: str, template_key: str = "parent_onboarding_link",
                           purpose: str = "parent_onboarding_link", extra: dict | None = None,
                           is_manual: bool = False, requested_by: str | None = None) -> int:
    parent = recipient_for_role(db, enr, "parent")
    if parent is None:
        return 0
    # Each message carries a fresh token: we only store hashes, so an old link can't be re-rendered.
    # Every issued token stays valid until it expires or the form is submitted.
    raw = issue_registration_token(db, enr, now, policy)
    ctx = dict(base_context(db, enr, now), onboarding_link=onboarding_link(raw),
               link_ttl_hours=policy.link_ttl_hours, **(extra or {}))
    created = notify.enqueue(db, recipient=parent, enrollment_id=enr.id, purpose=purpose, template_key=template_key,
                             context=ctx, key_base=key_base, now=now, policy=policy,
                             valid_for_stage=Stage.AWAITING_PARENT_REGISTRATION.value,
                             reminder_round=(extra or {}).get("reminder_round"),
                             is_manual=is_manual, requested_by=requested_by)
    return len(created)


def _find_token(db: Session, raw_token: str) -> OnboardingToken:
    tok = db.execute(select(OnboardingToken).where(OnboardingToken.token_hash == hash_token(raw_token))).scalar_one_or_none()
    if tok is None:
        raise NotFound("This link is not valid.", code="invalid_link")
    return tok


def registration_context(db: Session, raw_token: str, now: datetime) -> dict:
    """What the parent form may show. Deliberately minimal: first names only, no contact data
    of anyone else, nothing beyond this one enrollment."""
    tok = _find_token(db, raw_token)
    enr = db.get(Enrollment, tok.enrollment_id)
    student = db.get(Student, enr.student_id)
    parent = db.execute(select(Parent).where(Parent.student_id == enr.student_id)).scalar_one()
    if enr.registered_at is not None:
        return {"status": "already_submitted", "student_first_name": student.full_name.split()[0]}
    if tok.revoked_at is not None:
        raise Gone("This link has been replaced. Please use the most recent message.", code="link_revoked")
    if tok.expires_at <= now:
        raise Gone("This link has expired. Ask your Alcovia contact for a new one.", code="link_expired")
    return {
        "status": "open",
        "student_first_name": student.full_name.split()[0],
        "parent_name": parent.full_name,
        "program": enr.program,
        "expires_at": tok.expires_at,
    }


def submit_registration(db: Session, raw_token: str, form: dict, *, now: datetime) -> str:
    tok = _find_token(db, raw_token)
    enr = lock_enrollment(db, tok.enrollment_id)
    db.refresh(tok)  # re-read under the enrollment lock
    if enr.registered_at is not None or enr.stage != Stage.AWAITING_PARENT_REGISTRATION.value:
        # Safe replay: a double submit or a late tab never re-runs side effects.
        raise Conflict("This registration has already been completed.", code="already_submitted")
    if tok.revoked_at is not None:
        raise Gone("This link has been replaced.", code="link_revoked")
    if tok.expires_at <= now:
        raise Gone("This link has expired.", code="link_expired")

    policy = get_policy(db)
    student = db.get(Student, enr.student_id)
    parent = db.execute(select(Parent).where(Parent.student_id == enr.student_id)).scalar_one()
    parent.full_name = form["parent_name"]
    parent.phone = form["parent_phone"]
    parent.email = form["parent_email"]
    parent.relationship_to_student = form["relationship"]
    parent.registered_at = now
    student.phone = form.get("student_phone") or student.phone
    student.email = form.get("student_email") or student.email
    student.grade = form["student_grade"]

    tok.used_at = now
    for other in db.execute(select(OnboardingToken).where(
        OnboardingToken.enrollment_id == enr.id, OnboardingToken.id != tok.id,
        OnboardingToken.used_at.is_(None), OnboardingToken.revoked_at.is_(None),
    )).scalars():
        other.revoked_at = now
    enr.registered_at = now
    transition(db, enr, Stage.AWAITING_APP_INSTALL, reason="Parent submitted registration form",
               actor="parent", now=now, policy=policy)
    send_app_access(db, enr, now=now, policy=policy, key_base=f"enr{enr.id}:apk_link")
    return "registered"


# ---------------------------------------------------------------------------- Stage 4: app


def apk_link(enr: Enrollment) -> str:
    return f"{get_settings().public_api_url}/api/public/apk/{enr.ref}"


def send_app_access(db: Session, enr: Enrollment, *, now: datetime, policy: AutomationPolicy, key_base: str,
                    is_manual: bool = False, requested_by: str | None = None) -> int:
    """Issue (or rotate) the student's login code and send it with the APK link."""
    code = new_access_code()
    enr.access_code_hash = hash_token(code)
    ctx = dict(base_context(db, enr, now), apk_link=apk_link(enr), access_code=code)
    count = 0
    for role in ("parent", "student"):
        recipient = recipient_for_role(db, enr, role)
        if recipient:
            count += len(notify.enqueue(db, recipient=recipient, enrollment_id=enr.id, purpose="apk_link",
                                        template_key="apk_link", context=ctx, key_base=key_base, now=now,
                                        policy=policy, is_manual=is_manual, requested_by=requested_by))
    return count


def _record_app_event(db: Session, enr: Enrollment, event_type: str, effect: str, now: datetime,
                      occurred_at: datetime | None = None, client_event_id: str | None = None,
                      meta: dict | None = None) -> bool:
    if client_event_id and db.execute(select(AppEvent.id).where(
        AppEvent.enrollment_id == enr.id, AppEvent.client_event_id == client_event_id
    )).first():
        return False  # duplicate delivery of the same app event
    db.add(AppEvent(enrollment_id=enr.id, event_type=event_type, client_event_id=client_event_id, effect=effect,
                    meta=meta or {}, occurred_at=occurred_at or now, received_at=now))
    return True


def record_apk_request(db: Session, ref: str, *, now: datetime) -> None:
    """Clicking the APK link is intent, not installation: recorded for funnel metrics only."""
    enr = lock_enrollment_by_ref(db, ref)
    if enr is None:
        return
    enr.apk_requested_at = enr.apk_requested_at or now
    _record_app_event(db, enr, "apk_download_requested", "recorded (does not change stage)", now)


def record_install(db: Session, ref: str, *, now: datetime, client_event_id: str | None,
                   occurred_at: datetime | None = None, device: str | None = None) -> str:
    enr = lock_enrollment_by_ref(db, ref)
    if enr is None:
        raise NotFound("Unknown enrollment")
    stage = enr.stage
    if stage == Stage.AWAITING_APP_INSTALL.value:
        effect = "moved to awaiting_first_login"
    elif stage in (Stage.PENDING.value, Stage.AWAITING_PARENT_REGISTRATION.value):
        effect = "ignored: install reported before registration (kept for audit)"
    else:
        effect = "ignored: already past install"
    if not _record_app_event(db, enr, "app_installed", effect, now, occurred_at, client_event_id, {"device": device}):
        return "duplicate"
    if stage == Stage.AWAITING_APP_INSTALL.value:
        enr.installed_at = occurred_at or now
        transition(db, enr, Stage.AWAITING_FIRST_LOGIN, reason="App install reported by device",
                   actor="student_app", now=now, policy=get_policy(db))
    return effect


def student_login(db: Session, ref: str, access_code: str, *, now: datetime, client_event_id: str | None = None) -> Enrollment:
    enr = lock_enrollment_by_ref(db, ref)
    supplied = hash_token(access_code.strip().upper())
    if enr is None or not enr.access_code_hash or not hmac.compare_digest(enr.access_code_hash, supplied):
        raise Unauthorized("Invalid ID or login code")
    complete_first_login(db, enr, now=now, client_event_id=client_event_id)
    return enr


def complete_first_login(db: Session, enr: Enrollment, *, now: datetime, client_event_id: str | None = None) -> str:
    """An authenticated login is the strongest activation signal; it also implies install."""
    policy = get_policy(db)
    if enr.stage == Stage.AWAITING_APP_INSTALL.value:
        enr.installed_at = enr.installed_at or now
        transition(db, enr, Stage.AWAITING_FIRST_LOGIN, reason="Login implies install (no install event received)",
                   actor="student_app", now=now, policy=policy)
    if enr.stage == Stage.AWAITING_FIRST_LOGIN.value:
        enr.first_login_at = now
        _record_app_event(db, enr, "first_login", "moved to questionnaire_in_progress", now, client_event_id=client_event_id)
        transition(db, enr, Stage.QUESTIONNAIRE_IN_PROGRESS, reason="Student logged in for the first time",
                   actor="student_app", now=now, policy=policy)
        from app.modules.questionnaire.service import ensure_session

        ensure_session(db, enr, now)
        return "first_login"
    _record_app_event(db, enr, "login", "recorded", now, client_event_id=client_event_id)
    return "login"


def complete_onboarding(db: Session, enr: Enrollment, *, now: datetime) -> None:
    policy = get_policy(db)
    enr.onboarded_at = now
    transition(db, enr, Stage.ONBOARDED, reason="Onboarding questionnaire completed", actor="student_app",
               now=now, policy=policy)
    from app.modules.engagement.service import start_monitoring

    start_monitoring(db, enr, now, policy)


# ---------------------------------------------------------------------------- admin overrides


def pause(db: Session, enrollment_id: int, *, actor: str, now: datetime) -> str:
    enr = lock_enrollment(db, enrollment_id)
    if enr.automation_paused:
        return "already_paused"
    enr.automation_paused = True
    enr.paused_at = now
    enr.updated_at = now
    cancel_jobs(db, enrollment_id=enr.id, kinds=[JobKind.STAGE_REMINDER.value], reason="automation paused", now=now)
    held = notify.hold_for_pause(db, enr.id, now)
    audit.record(db, actor=actor, action="pause_automation", enrollment_id=enr.id, details={"held": held}, now=now)
    return "paused"


def resume(db: Session, enrollment_id: int, *, actor: str, now: datetime) -> str:
    enr = lock_enrollment(db, enrollment_id)
    if not enr.automation_paused:
        return "not_paused"
    policy = get_policy(db)
    enr.automation_paused = False
    enr.paused_at = None
    enr.updated_at = now
    released = notify.release_held(db, enr.id, now, policy)
    if enr.stage in [s.value for s in REMINDER_STAGES] and enr.escalated_at is None:
        next_round = reminder_rounds_sent(db, enr.id, enr.stage) + 1
        schedule_reminder(db, enr, enr.stage, next_round, now, policy)
    audit.record(db, actor=actor, action="resume_automation", enrollment_id=enr.id, details={"released": released}, now=now)
    return "resumed"


def resend_current_step(db: Session, enrollment_id: int, *, actor: str, idempotency_key: str, now: datetime) -> dict:
    """Manual override. Keyed by the admin's idempotency key: a double click reuses the key and
    is a no-op; a deliberate second resend uses a new key and is visibly marked as manual."""
    previous = audit.find_by_key(db, idempotency_key)
    if previous:
        return dict(previous.details, duplicate=True)
    enr = lock_enrollment(db, enrollment_id)
    policy = get_policy(db)
    key_base = f"manual:{idempotency_key}"
    if enr.stage == Stage.AWAITING_PARENT_REGISTRATION.value:
        count = send_registration_link(db, enr, now=now, policy=policy, key_base=key_base, is_manual=True, requested_by=actor)
        step = "parent_onboarding_link"
    elif enr.stage in (Stage.AWAITING_APP_INSTALL.value, Stage.AWAITING_FIRST_LOGIN.value):
        count = send_app_access(db, enr, now=now, policy=policy, key_base=key_base, is_manual=True, requested_by=actor)
        step = "apk_link (login code rotated)"
    else:
        raise Conflict(f"Nothing to resend while the student is {enr.stage}", code="nothing_to_resend")
    details = {"step": step, "notifications": count}
    audit.record(db, actor=actor, action="manual_resend", enrollment_id=enr.id, details=details,
                 idempotency_key=idempotency_key, now=now)
    return details
