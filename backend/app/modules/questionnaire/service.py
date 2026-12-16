from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import Conflict, NotFound, ValidationFailed
from app.modules.onboarding.models import Enrollment, Stage
from app.modules.questionnaire.engine import (
    DEFAULT_DEFINITION,
    Definition,
    DefinitionError,
    coerce_answer,
    validate_definition,
    walk,
)
from app.modules.questionnaire.models import QuestionnaireAnswer, QuestionnaireSession, QuestionnaireVersion

# --------------------------------------------------------------------------------- student side


def published_version(db: Session) -> QuestionnaireVersion:
    v = db.execute(select(QuestionnaireVersion).where(QuestionnaireVersion.status == "published")).scalar_one_or_none()
    if v is None:
        raise Conflict("No questionnaire has been published", code="no_published_questionnaire")
    return v


def ensure_session(db: Session, enr: Enrollment, now: datetime) -> QuestionnaireSession:
    s = db.execute(select(QuestionnaireSession).where(QuestionnaireSession.enrollment_id == enr.id)).scalar_one_or_none()
    if s is None:
        # Pinned to the version live *now*; later admin edits never change this student's flow.
        s = QuestionnaireSession(enrollment_id=enr.id, version_id=published_version(db).id, status="in_progress",
                                 started_at=now)
        db.add(s)
        db.flush()
    return s


def _answers(db: Session, session_id: int) -> dict:
    rows = db.execute(select(QuestionnaireAnswer).where(QuestionnaireAnswer.session_id == session_id)).scalars()
    return {r.question_id: r.value.get("v") for r in rows}


def screen(db: Session, enr: Enrollment) -> dict:
    """What the student app should render now."""
    s = db.execute(select(QuestionnaireSession).where(QuestionnaireSession.enrollment_id == enr.id)).scalar_one_or_none()
    if s is None:
        return {"status": "not_started"}
    version = db.get(QuestionnaireVersion, s.version_id)
    d = Definition.model_validate(version.definition)
    answers = _answers(db, s.id)
    next_id, path = walk(d, answers)
    progress = {"answered": len(path)}
    if next_id is None:
        return {"status": "completed", "message": d.completion_message, "progress": progress, "version": version.version}
    q = d.by_id()[next_id]
    return {
        "status": "in_progress",
        "version": version.version,
        "progress": progress,
        "question": q.model_dump(include={"id", "text", "help", "type", "options", "required", "min", "max"}),
    }


def answer(db: Session, enr: Enrollment, question_id: str, value, now: datetime) -> dict:
    from app.modules.onboarding.service import complete_onboarding, lock_enrollment

    enr = lock_enrollment(db, enr.id)
    if enr.stage != Stage.QUESTIONNAIRE_IN_PROGRESS.value:
        raise Conflict("The questionnaire is not open for this student", code="questionnaire_closed")
    s = ensure_session(db, enr, now)
    d = Definition.model_validate(db.get(QuestionnaireVersion, s.version_id).definition)
    answers = _answers(db, s.id)
    expected, _ = walk(d, answers)
    # Only the question the engine chose may be answered: the client can't skip ahead or answer
    # a question that the rules have excluded.
    if question_id != expected:
        raise Conflict("That question is not the current one", code="unexpected_question",
                       details={"expected": expected})
    try:
        clean = coerce_answer(d.by_id()[question_id], value)
    except ValueError as exc:
        raise ValidationFailed(str(exc)) from exc
    db.add(QuestionnaireAnswer(session_id=s.id, question_id=question_id, value={"v": clean}, answered_at=now))
    db.flush()
    answers[question_id] = clean
    next_id, _ = walk(d, answers)
    if next_id is None:
        s.status = "completed"
        s.completed_at = now
        complete_onboarding(db, enr, now=now)
    return screen(db, enr)


def answers_for_admin(db: Session, enrollment_id: int) -> dict | None:
    s = db.execute(select(QuestionnaireSession).where(QuestionnaireSession.enrollment_id == enrollment_id)).scalar_one_or_none()
    if s is None:
        return None
    version = db.get(QuestionnaireVersion, s.version_id)
    d = Definition.model_validate(version.definition)
    rows = db.execute(select(QuestionnaireAnswer).where(QuestionnaireAnswer.session_id == s.id)
                      .order_by(QuestionnaireAnswer.answered_at, QuestionnaireAnswer.id)).scalars()
    qs = d.by_id()
    next_id, _ = walk(d, _answers(db, s.id))
    return {
        "status": s.status,
        "version": version.version,
        "started_at": s.started_at,
        "completed_at": s.completed_at,
        "current_question": qs[next_id].text if next_id else None,
        "answers": [
            {"question_id": r.question_id, "question": qs[r.question_id].text if r.question_id in qs else r.question_id,
             "value": r.value.get("v"), "answered_at": r.answered_at}
            for r in rows
        ],
    }


# --------------------------------------------------------------------------------- admin side


def list_versions(db: Session) -> list[QuestionnaireVersion]:
    return list(db.execute(select(QuestionnaireVersion).order_by(QuestionnaireVersion.version.desc())).scalars())


def get_version(db: Session, version_id: int) -> QuestionnaireVersion:
    v = db.get(QuestionnaireVersion, version_id)
    if v is None:
        raise NotFound("Questionnaire version not found")
    return v


def create_draft(db: Session, *, actor: str, now: datetime, from_version_id: int | None = None) -> QuestionnaireVersion:
    existing = db.execute(select(QuestionnaireVersion).where(QuestionnaireVersion.status == "draft")).scalar_one_or_none()
    if existing:
        return existing  # one draft at a time keeps editing simple and avoids lost updates
    source = get_version(db, from_version_id) if from_version_id else published_version(db)
    next_no = (db.execute(select(func.max(QuestionnaireVersion.version))).scalar() or 0) + 1
    v = QuestionnaireVersion(version=next_no, title=source.title, status="draft", definition=source.definition,
                             created_by=actor, created_at=now, updated_at=now)
    db.add(v)
    db.flush()
    return v


def update_draft(db: Session, version_id: int, *, title: str, definition: dict, now: datetime) -> QuestionnaireVersion:
    v = get_version(db, version_id)
    if v.status != "draft":
        raise Conflict("Published versions are immutable; create a draft instead", code="not_draft")
    v.title = title
    v.definition = definition  # drafts may be invalid while being edited; publishing validates
    v.updated_at = now
    return v


def check(definition: dict) -> list[str]:
    try:
        validate_definition(definition)
        return []
    except DefinitionError as exc:
        return exc.errors


def publish(db: Session, version_id: int, *, now: datetime) -> QuestionnaireVersion:
    v = get_version(db, version_id)
    if v.status != "draft":
        raise Conflict("Only drafts can be published", code="not_draft")
    errors = check(v.definition)
    if errors:
        raise ValidationFailed("Questionnaire has errors and was not published", code="invalid_questionnaire",
                               details={"errors": errors})
    current = db.execute(select(QuestionnaireVersion).where(QuestionnaireVersion.status == "published")
                         .with_for_update()).scalar_one_or_none()
    if current:
        current.status = "archived"
        db.flush()  # free the "one published" unique slot before taking it
    v.status = "published"
    v.published_at = now
    v.updated_at = now
    return v


def seed_questionnaire(db: Session, now: datetime) -> None:
    if db.execute(select(QuestionnaireVersion.id).limit(1)).first():
        return
    validate_definition(DEFAULT_DEFINITION)
    db.add(QuestionnaireVersion(version=1, title="Student onboarding v1", status="published",
                                definition=DEFAULT_DEFINITION, created_by="seed", created_at=now,
                                updated_at=now, published_at=now))
