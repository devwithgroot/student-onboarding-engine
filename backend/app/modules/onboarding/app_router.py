"""Endpoints the Android app would call. The demo "student app" page uses the same ones."""

from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.clock import Clock, get_clock
from app.db.session import get_db
from app.modules.admin.policy import get_policy
from app.modules.auth.deps import Principal, issue_token, require_student
from app.modules.engagement import service as engagement
from app.modules.engagement.models import StudyLog
from app.modules.onboarding import service
from app.modules.onboarding.models import Enrollment, Student
from app.modules.questionnaire import service as questionnaire

router = APIRouter(prefix="/api/app", tags=["student-app"])


class InstallEventIn(BaseModel):
    enrollment_ref: str
    client_event_id: str = Field(min_length=6, max_length=80)
    occurred_at: datetime | None = None
    device: str | None = Field(default=None, max_length=120)


@router.post("/events/install")
def report_install(body: InstallEventIn, db: Session = Depends(get_db), clock: Clock = Depends(get_clock)):
    """First-open telemetry (install referrer carries the enrollment ref). A weak signal on its
    own; the authenticated first login below is what proves activation."""
    effect = service.record_install(db, body.enrollment_ref, now=clock.now(), client_event_id=body.client_event_id,
                                    occurred_at=body.occurred_at, device=body.device)
    db.commit()
    return {"effect": effect}


class LoginIn(BaseModel):
    enrollment_ref: str
    access_code: str = Field(min_length=4, max_length=20)
    client_event_id: str | None = None


def student_session(enr: Enrollment) -> str:
    return issue_token("student", "student", enr.id, hours=24 * 30)


@router.post("/login")
def login(body: LoginIn, db: Session = Depends(get_db), clock: Clock = Depends(get_clock)):
    enr = service.student_login(db, body.enrollment_ref.strip().upper(), body.access_code, now=clock.now(),
                                client_event_id=body.client_event_id)
    db.commit()
    return {"token": student_session(enr), "stage": enr.stage}


@router.get("/me")
def me(p: Principal = Depends(require_student), db: Session = Depends(get_db), clock: Clock = Depends(get_clock)):
    enr = db.get(Enrollment, p.id)
    student = db.get(Student, enr.student_id)
    logs = db.query(StudyLog).filter(StudyLog.enrollment_id == enr.id).order_by(StudyLog.log_date.desc()).limit(7).all()
    return {
        "enrollment_ref": enr.ref,
        "student_first_name": student.full_name.split()[0],
        "stage": enr.stage,
        "today": get_policy(db).send_window().local_date(clock.now()),  # business date (demo clock aware)
        "questionnaire": questionnaire.screen(db, enr),
        "recent_logs": [{"log_date": log.log_date, "minutes": log.minutes} for log in logs],
    }


class AnswerIn(BaseModel):
    question_id: str
    value: Any = None


@router.post("/questionnaire/answers")
def answer(body: AnswerIn, p: Principal = Depends(require_student), db: Session = Depends(get_db),
           clock: Clock = Depends(get_clock)):
    result = questionnaire.answer(db, db.get(Enrollment, p.id), body.question_id, body.value, clock.now())
    db.commit()
    return result


class StudyLogIn(BaseModel):
    log_date: date
    minutes: int = Field(ge=1, le=1440)
    note: str | None = Field(default=None, max_length=1000)


@router.post("/study-logs")
def submit_study_log(body: StudyLogIn, p: Principal = Depends(require_student), db: Session = Depends(get_db),
                     clock: Clock = Depends(get_clock)):
    entry = engagement.submit_log(db, db.get(Enrollment, p.id), log_date=body.log_date, minutes=body.minutes,
                                  note=body.note, now=clock.now())
    db.commit()
    return {"id": entry.id, "log_date": entry.log_date}
