"""Unauthenticated endpoints, reachable only with an unguessable link token."""

import re

from fastapi import APIRouter, Depends
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy.orm import Session

from app.core.clock import Clock, get_clock
from app.db.session import get_db
from app.modules.onboarding import service

router = APIRouter(prefix="/api/public", tags=["public"])
PHONE_RE = re.compile(r"^\+[1-9]\d{7,14}$")


def _phone(v: str | None) -> str | None:
    if v is None or v.strip() == "":
        return None
    v = re.sub(r"[\s\-()]", "", v)
    if not PHONE_RE.match(v):
        raise ValueError("Use international format, e.g. +919876543210")
    return v


class RegistrationIn(BaseModel):
    parent_name: str = Field(min_length=2, max_length=200)
    parent_phone: str
    parent_email: EmailStr
    relationship: str = Field(pattern="^(mother|father|guardian|other)$")
    student_phone: str | None = None
    student_email: EmailStr | None = None
    student_grade: str = Field(pattern="^(6|7|8|9|10|11|12)$")
    consent: bool

    @field_validator("parent_phone")
    @classmethod
    def _pp(cls, v: str) -> str:
        out = _phone(v)
        if out is None:
            raise ValueError("Parent phone is required")
        return out

    @field_validator("student_phone")
    @classmethod
    def _sp(cls, v: str | None) -> str | None:
        return _phone(v)

    @field_validator("consent")
    @classmethod
    def _consent(cls, v: bool) -> bool:
        if not v:
            raise ValueError("Consent is required to continue")
        return v


@router.get("/onboarding/{token}")
def get_form(token: str, db: Session = Depends(get_db), clock: Clock = Depends(get_clock)):
    return service.registration_context(db, token, clock.now())


@router.post("/onboarding/{token}")
def submit_form(token: str, body: RegistrationIn, db: Session = Depends(get_db), clock: Clock = Depends(get_clock)):
    result = service.submit_registration(db, token, body.model_dump(mode="json"), now=clock.now())
    db.commit()
    return {"status": result}


@router.get("/apk/{ref}", response_class=PlainTextResponse)
def download_apk(ref: str, db: Session = Depends(get_db), clock: Clock = Depends(get_clock)):
    """Stand-in for the APK download. Records intent only; it is not proof of installation."""
    service.record_apk_request(db, ref, now=clock.now())
    db.commit()
    return "This is where the Alcovia APK would download. (Demo build: no binary.)"
