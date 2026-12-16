from typing import Literal

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import Clock, get_clock
from app.core.errors import NotFound
from app.db.session import get_db
from app.modules.admin import commands, queries
from app.modules.admin.models import AuditLog
from app.modules.admin.policy import AutomationPolicy, get_policy
from app.modules.auth.deps import Principal, require_admin, require_staff
from app.modules.auth.models import User
from app.modules.notifications.models import MessageTemplate
from app.modules.notifications.templates import ALLOWED_PLACEHOLDERS
from app.modules.onboarding import service as onboarding
from app.modules.onboarding.public_router import _phone
from app.modules.questionnaire import service as questionnaire
from app.modules.questionnaire.engine import normalize_definition

router = APIRouter(prefix="/api/admin", tags=["admin"])


def _page(page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100)) -> tuple[int, int]:
    return page, page_size


# ------------------------------------------------------------------------------- overview


@router.get("/dashboard")
def dashboard(_: Principal = Depends(require_staff), db: Session = Depends(get_db), clock: Clock = Depends(get_clock)):
    return queries.dashboard(db, clock.now())


@router.get("/users")
def users(role: str | None = None, _: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    q = select(User).where(User.is_active.is_(True))
    if role:
        q = q.where(User.role == role)
    return [{"id": u.id, "name": u.full_name, "email": u.email, "role": u.role} for u in db.execute(q).scalars()]


# ------------------------------------------------------------------------------- enrollments


@router.get("/enrollments")
def list_enrollments(search: str | None = None, stage: str | None = None,
                     flag: Literal["paused", "escalated", "attention", "stuck"] | None = None,
                     cro_id: int | None = None, paging: tuple[int, int] = Depends(_page),
                     _: Principal = Depends(require_staff), db: Session = Depends(get_db),
                     clock: Clock = Depends(get_clock)):
    return queries.pipeline(db, now=clock.now(), search=search, stage=stage, flag=flag, cro_id=cro_id,
                            page=paging[0], page_size=paging[1])


class EnrollmentIn(BaseModel):
    student_name: str = Field(min_length=2, max_length=200)
    student_phone: str | None = None
    student_email: EmailStr | None = None
    parent_name: str = Field(min_length=2, max_length=200)
    parent_phone: str
    parent_email: EmailStr | None = None
    program: str = Field(min_length=2, max_length=100)
    cro_id: int | None = None
    ref: str | None = Field(default=None, pattern=r"^[A-Za-z0-9\-]{4,40}$")
    grant_trial: bool = False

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


@router.post("/enrollments")
def create_enrollment(body: EnrollmentIn, idempotency_key: str | None = Header(default=None),
                      p: Principal = Depends(require_admin), db: Session = Depends(get_db),
                      clock: Clock = Depends(get_clock)):
    result = commands.create_enrollment(db, body.model_dump(mode="json"), actor=p.actor, now=clock.now(),
                                        idempotency_key=idempotency_key)
    db.commit()
    return result


@router.get("/enrollments/{enrollment_id}")
def enrollment_detail(enrollment_id: int, _: Principal = Depends(require_staff), db: Session = Depends(get_db),
                      clock: Clock = Depends(get_clock)):
    detail = queries.enrollment_detail(db, enrollment_id, clock.now())
    if detail is None:
        raise NotFound("Enrollment not found")
    return detail


@router.post("/enrollments/{enrollment_id}/trial")
def grant_trial(enrollment_id: int, p: Principal = Depends(require_admin), db: Session = Depends(get_db),
                clock: Clock = Depends(get_clock)):
    result = commands.grant_trial(db, enrollment_id, actor=p.actor, now=clock.now())
    db.commit()
    return {"result": result}


@router.post("/enrollments/{enrollment_id}/pause")
def pause(enrollment_id: int, p: Principal = Depends(require_staff), db: Session = Depends(get_db),
          clock: Clock = Depends(get_clock)):
    result = onboarding.pause(db, enrollment_id, actor=p.actor, now=clock.now())
    db.commit()
    return {"result": result}


@router.post("/enrollments/{enrollment_id}/resume")
def resume(enrollment_id: int, p: Principal = Depends(require_staff), db: Session = Depends(get_db),
           clock: Clock = Depends(get_clock)):
    result = onboarding.resume(db, enrollment_id, actor=p.actor, now=clock.now())
    db.commit()
    return {"result": result}


@router.post("/enrollments/{enrollment_id}/resend")
def resend(enrollment_id: int, idempotency_key: str = Header(..., min_length=8),
           p: Principal = Depends(require_staff), db: Session = Depends(get_db), clock: Clock = Depends(get_clock)):
    result = onboarding.resend_current_step(db, enrollment_id, actor=p.actor, idempotency_key=idempotency_key,
                                            now=clock.now())
    db.commit()
    return result


class ContactsIn(BaseModel):
    parent_phone: str | None = None
    parent_email: EmailStr | None = None
    student_phone: str | None = None
    student_email: EmailStr | None = None

    @field_validator("parent_phone", "student_phone")
    @classmethod
    def _ph(cls, v: str | None) -> str | None:
        return _phone(v)


@router.patch("/enrollments/{enrollment_id}/contacts")
def update_contacts(enrollment_id: int, body: ContactsIn, p: Principal = Depends(require_staff),
                    db: Session = Depends(get_db), clock: Clock = Depends(get_clock)):
    commands.update_contacts(db, enrollment_id, body.model_dump(exclude_unset=True, mode="json"), actor=p.actor,
                             now=clock.now())
    db.commit()
    return {"result": "updated"}


# ------------------------------------------------------------------------------- outbox & jobs


@router.get("/notifications")
def list_notifications(status: str | None = None, channel: str | None = None, purpose: str | None = None,
                       enrollment_id: int | None = None, paging: tuple[int, int] = Depends(_page),
                       _: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    return queries.notifications(db, status=status, channel=channel, purpose=purpose, enrollment_id=enrollment_id,
                                 page=paging[0], page_size=paging[1])


@router.post("/notifications/{notification_id}/retry")
def retry_notification(notification_id: int, p: Principal = Depends(require_staff), db: Session = Depends(get_db),
                       clock: Clock = Depends(get_clock)):
    result = commands.retry_notification(db, notification_id, actor=p.actor, now=clock.now())
    db.commit()
    return {"result": result}


@router.get("/jobs")
def list_jobs(status: str | None = None, kind: str | None = None, paging: tuple[int, int] = Depends(_page),
              _: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    return queries.jobs(db, status=status, kind=kind, page=paging[0], page_size=paging[1])


@router.post("/jobs/{job_id}/retry")
def retry_job(job_id: int, p: Principal = Depends(require_admin), db: Session = Depends(get_db),
              clock: Clock = Depends(get_clock)):
    result = commands.retry_job(db, job_id, actor=p.actor, now=clock.now())
    db.commit()
    return {"result": result}


# ------------------------------------------------------------------------------- attention


@router.get("/attention")
def attention(status: Literal["open", "resolved"] = "open", _: Principal = Depends(require_staff),
              db: Session = Depends(get_db), clock: Clock = Depends(get_clock)):
    return queries.attention(db, now=clock.now(), status=status)


class ResolveIn(BaseModel):
    note: str = Field(min_length=3, max_length=1000)


@router.post("/attention/{item_id}/resolve")
def resolve(item_id: int, body: ResolveIn, p: Principal = Depends(require_staff), db: Session = Depends(get_db),
            clock: Clock = Depends(get_clock)):
    result = commands.resolve_attention(db, item_id, body.note, actor=p.actor, now=clock.now())
    db.commit()
    return {"result": result}


# ------------------------------------------------------------------------------- configuration


@router.get("/config/policy")
def read_policy(_: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    return get_policy(db)


@router.put("/config/policy")
def write_policy(body: AutomationPolicy, p: Principal = Depends(require_admin), db: Session = Depends(get_db),
                 clock: Clock = Depends(get_clock)):
    result = commands.update_policy(db, body, actor=p.actor, now=clock.now())
    db.commit()
    return result


@router.get("/config/templates")
def templates(_: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    rows = db.execute(select(MessageTemplate).order_by(MessageTemplate.key)).scalars()
    return {
        "placeholders": sorted(ALLOWED_PLACEHOLDERS),
        "items": [{"key": t.key, "description": t.description, "subject": t.subject, "body": t.body,
                   "updated_at": t.updated_at, "updated_by": t.updated_by} for t in rows],
    }


class TemplateIn(BaseModel):
    subject: str = Field(min_length=1, max_length=255)
    body: str = Field(min_length=1, max_length=1600)


@router.put("/config/templates/{key}")
def update_template(key: str, body: TemplateIn, p: Principal = Depends(require_admin), db: Session = Depends(get_db),
                    clock: Clock = Depends(get_clock)):
    commands.update_template(db, key, body.subject, body.body, actor=p.actor, now=clock.now())
    db.commit()
    return {"result": "saved"}


# ------------------------------------------------------------------------------- questionnaire


def _version_dict(v) -> dict:
    return {"id": v.id, "version": v.version, "title": v.title, "status": v.status,
            "definition": normalize_definition(v.definition),
            "created_by": v.created_by, "created_at": v.created_at, "updated_at": v.updated_at,
            "published_at": v.published_at}


@router.get("/questionnaires")
def list_questionnaires(_: Principal = Depends(require_staff), db: Session = Depends(get_db)):
    return [_version_dict(v) for v in questionnaire.list_versions(db)]


@router.post("/questionnaires/drafts")
def create_draft(p: Principal = Depends(require_admin), db: Session = Depends(get_db),
                 clock: Clock = Depends(get_clock)):
    v = questionnaire.create_draft(db, actor=p.actor, now=clock.now())
    db.commit()
    return _version_dict(v)


class DraftIn(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    definition: dict


@router.put("/questionnaires/{version_id}")
def save_draft(version_id: int, body: DraftIn, p: Principal = Depends(require_admin), db: Session = Depends(get_db),
               clock: Clock = Depends(get_clock)):
    v = questionnaire.update_draft(db, version_id, title=body.title, definition=body.definition, now=clock.now())
    db.commit()
    return dict(_version_dict(v), errors=questionnaire.check(v.definition))


@router.post("/questionnaires/validate")
def validate(body: DraftIn, _: Principal = Depends(require_staff)):
    return {"errors": questionnaire.check(body.definition)}


@router.post("/questionnaires/{version_id}/publish")
def publish(version_id: int, p: Principal = Depends(require_admin), db: Session = Depends(get_db),
            clock: Clock = Depends(get_clock)):
    now = clock.now()
    v = questionnaire.publish(db, version_id, now=now)
    db.add(AuditLog(actor=p.actor, action="publish_questionnaire", details={"version": v.version}, created_at=now))
    db.commit()
    return _version_dict(v)


@router.get("/audit")
def audit_log(limit: int = Query(100, ge=1, le=500), _: Principal = Depends(require_admin),
              db: Session = Depends(get_db)):
    rows = db.execute(select(AuditLog).order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(limit)).scalars()
    return [{"at": a.created_at, "actor": a.actor, "action": a.action, "enrollment_id": a.enrollment_id,
             "details": a.details} for a in rows]

