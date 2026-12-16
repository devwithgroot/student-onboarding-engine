from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import Unauthorized
from app.core.security import verify_password
from app.db.session import get_db
from app.modules.auth.deps import Principal, issue_token, require_staff
from app.modules.auth.models import User

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginIn(BaseModel):
    email: str
    password: str


@router.post("/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    user = db.execute(select(User).where(User.email == body.email.lower().strip())).scalar_one_or_none()
    if user is None or not user.is_active or not verify_password(body.password, user.password_hash):
        raise Unauthorized("Invalid email or password")
    token = issue_token("staff", user.role, user.id, get_settings().admin_token_ttl_hours)
    return {"token": token, "user": {"id": user.id, "email": user.email, "name": user.full_name, "role": user.role}}


@router.get("/me")
def me(p: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    user = db.get(User, p.id)
    return {"id": user.id, "email": user.email, "name": user.full_name, "role": user.role,
            "demo_mode": get_settings().demo_mode}
