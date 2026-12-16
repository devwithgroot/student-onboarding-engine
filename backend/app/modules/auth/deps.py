from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import Depends, Header
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import Forbidden, Unauthorized
from app.core.security import sign_session, verify_session
from app.db.session import get_db
from app.modules.auth.models import User
from app.modules.onboarding.models import Enrollment


@dataclass
class Principal:
    kind: str  # staff | student
    role: str  # admin | cro | student
    id: int
    label: str

    @property
    def actor(self) -> str:
        return f"{self.role}:{self.label}"


def issue_token(kind: str, role: str, subject_id: int, hours: int) -> str:
    # Real wall-clock time on purpose: demo fast-forwarding must not expire sessions.
    return sign_session({"kind": kind, "role": role, "sub": subject_id}, get_settings().secret_key,
                        datetime.now(UTC) + timedelta(hours=hours))


def _principal(authorization: str | None, db: Session) -> Principal:
    if not authorization or not authorization.startswith("Bearer "):
        raise Unauthorized("Missing bearer token")
    claims = verify_session(authorization.removeprefix("Bearer "), get_settings().secret_key, datetime.now(UTC))
    if claims["kind"] == "staff":
        user = db.get(User, claims["sub"])
        if user is None or not user.is_active:
            raise Unauthorized("Account disabled")
        return Principal("staff", user.role, user.id, user.email)
    if claims["kind"] == "student":
        enr = db.get(Enrollment, claims["sub"])
        if enr is None:
            raise Unauthorized("Unknown student")
        return Principal("student", "student", enr.id, enr.ref)
    raise Unauthorized("Unknown token kind")


def current_principal(authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> Principal:
    return _principal(authorization, db)


def require_staff(p: Principal = Depends(current_principal)) -> Principal:
    if p.kind != "staff":
        raise Forbidden("Staff only")
    return p


def require_admin(p: Principal = Depends(current_principal)) -> Principal:
    if p.kind != "staff" or p.role != "admin":
        raise Forbidden("Admin only")
    return p


def require_student(p: Principal = Depends(current_principal)) -> Principal:
    if p.kind != "student":
        raise Forbidden("Student session required")
    return p
