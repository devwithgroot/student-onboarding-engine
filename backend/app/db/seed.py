"""Reproducible seed: staff accounts, default policy/templates/questionnaire and demo leads.

Idempotent: safe to run on every container start.
"""

import os
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import hash_password, verify_password
from app.db import models  # noqa: F401  (register all tables)
from app.modules.admin.policy import POLICY_KEY, AutomationPolicy, save_policy
from app.modules.auth.models import User
from app.modules.notifications.templates import seed_templates
from app.modules.onboarding.models import Enrollment, Parent, Stage, Student
from app.modules.questionnaire.service import seed_questionnaire

# Local/CI defaults only. Hosted deployments must set DEMO_ADMIN_PASSWORD / DEMO_CRO_PASSWORD.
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


PASSWORD_ENV = {"admin": "DEMO_ADMIN_PASSWORD", "cro": "DEMO_CRO_PASSWORD"}


def staff_password(role: str, default: str) -> tuple[str, bool]:
    """(password, came_from_environment). Production refuses to fall back to the public defaults."""
    env_name = PASSWORD_ENV[role]
    value = os.environ.get(env_name, "")
    if value:
        if len(value) < 12:
            raise RuntimeError(f"{env_name} must be at least 12 characters")
        return value, True
    if get_settings().app_env == "production":
        raise RuntimeError(f"{env_name} must be set in production")
    return default, False


def seed_staff(db: Session, now: datetime) -> None:
    for email, name, role, default_password, phone in STAFF:
        password, from_env = staff_password(role, default_password)
        user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
        if user is None:
            db.add(User(email=email, full_name=name, role=role, phone=phone, password_hash=hash_password(password),
                        is_active=True, created_at=now))
        elif from_env and not verify_password(password, user.password_hash):
            user.password_hash = hash_password(password)  # rotating the env var rotates the password
    db.flush()


def seed(db: Session) -> None:
    now = datetime.now(UTC)
    seed_staff(db, now)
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
