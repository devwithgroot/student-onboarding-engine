from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.auth.models import User
from app.modules.notifications.service import Recipient
from app.modules.onboarding.models import Enrollment, Parent, Student

STAGE_LABELS = {
    "pending": "not started",
    "awaiting_parent_registration": "waiting for parent registration",
    "awaiting_app_install": "waiting for app install",
    "awaiting_first_login": "waiting for first login",
    "questionnaire_in_progress": "completing the onboarding questionnaire",
    "onboarded": "onboarded",
}


def recipient_for_role(db: Session, enrollment: Enrollment, role: str) -> Recipient | None:
    if role == "student":
        s = db.get(Student, enrollment.student_id)
        return Recipient("student", s.full_name, s.phone, s.email) if s else None
    if role == "parent":
        p = db.execute(select(Parent).where(Parent.student_id == enrollment.student_id)).scalar_one_or_none()
        return Recipient("parent", p.full_name, p.phone, p.email) if p else None
    if role == "cro":
        u = db.get(User, enrollment.cro_id) if enrollment.cro_id else None
        return Recipient("cro", u.full_name, u.phone, u.email) if u else None
    raise ValueError(role)


def base_context(db: Session, enrollment: Enrollment, now) -> dict:
    student = db.get(Student, enrollment.student_id)
    parent = db.execute(select(Parent).where(Parent.student_id == enrollment.student_id)).scalar_one_or_none()
    cro = db.get(User, enrollment.cro_id) if enrollment.cro_id else None
    hours = int((now - enrollment.stage_entered_at).total_seconds() // 3600)
    return {
        "student_name": student.full_name,
        "parent_name": parent.full_name if parent else "Parent",
        "parent_phone": parent.phone if parent else "-",
        "cro_name": cro.full_name if cro else "team",
        "enrollment_ref": enrollment.ref,
        "program": enrollment.program,
        "stage_label": STAGE_LABELS.get(enrollment.stage, enrollment.stage),
        "hours_in_stage": hours,
    }
