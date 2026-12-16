"""Reproducible seed: staff accounts, default policy/templates/questionnaire and demo leads.

Idempotent: safe to run on every container start.
"""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.db import models  # noqa: F401  (register all tables)
from app.modules.admin.policy import POLICY_KEY, AutomationPolicy, save_policy
from app.modules.auth.models import User
from app.modules.notifications.templates import seed_templates
from app.modules.onboarding.models import Enrollment, Parent, Stage, Student
from app.modules.questionnaire.service import seed_questionnaire

STAFF = [
    ("admin@alcovia.test", "Asha Admin", "admin", "admin123", "+919800000001"),
    ("priya.cro@alcovia.test", "Priya Sharma", "cro", "cro123", "+919800000002"),
    ("rahul.cro@alcovia.test", "Rahul Verma", "cro", "cro123", "+919800000003"),
]

# (ref, student, student phone, parent, parent phone, parent email, cro index)
LEADS = [
    ("ENR-DEMO01", "Aarav Mehta", "+919811111101", "Neha Mehta", "+919822222201", "neha.mehta@example.com", 1),
    ("ENR-DEMO02", "Diya Iyer", None, "Ravi Iyer", "+919822222202", "ravi.iyer@example.com", 1),
    ("ENR-DEMO03", "Kabir Singh", "+919811111103", "Simran Singh", "+919822222203", "simran@example.com", 2),
    # Unreachable parent number (+91000...) to demo permanent failure -> email fallback + attention.
    ("ENR-DEMO04", "Ishaan Rao", None, "Meera Rao", "+910001234567", "meera.rao@example.com", 2),
    # Parent email hard-bounces to demo the bounced-email path.
    ("ENR-DEMO05", "Anaya Gupta", "+919811111105", "Vikram Gupta", "+919822222205", "vikram@bounce.test", 1),
]


def seed(db: Session) -> None:
    now = datetime.now(UTC)
    if db.execute(select(User.id).limit(1)).first() is None:
        for email, name, role, password, phone in STAFF:
            db.add(User(email=email, full_name=name, role=role, phone=phone, password_hash=hash_password(password),
                        is_active=True, created_at=now))
        db.flush()
    from app.modules.admin.models import AppSetting

    if db.get(AppSetting, POLICY_KEY) is None:
        save_policy(db, AutomationPolicy(), actor="seed", now=now)
    seed_templates(db, now)
    seed_questionnaire(db, now)

    if db.execute(select(Enrollment.id).limit(1)).first() is None:
        cros = list(db.execute(select(User).where(User.role == "cro").order_by(User.id)).scalars())
        for ref, s_name, s_phone, p_name, p_phone, p_email, cro_idx in LEADS:
            student = Student(full_name=s_name, phone=s_phone, created_at=now)
            db.add(student)
            db.flush()
            db.add(Parent(student_id=student.id, full_name=p_name, phone=p_phone, email=p_email, created_at=now))
            db.add(Enrollment(ref=ref, student_id=student.id, cro_id=cros[cro_idx - 1].id,
                              program="Alcovia Year Program", stage=Stage.PENDING.value, stage_entered_at=now,
                              automation_paused=False, engagement_missed_streak=0, created_at=now, updated_at=now))


if __name__ == "__main__":
    from app.db.session import SessionLocal

    with SessionLocal() as session:
        seed(session)
        session.commit()
    print("seed complete")
