from datetime import datetime

from sqlalchemy import JSON, CheckConstraint, ForeignKey, Index, Integer, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class QuestionnaireVersion(Base):
    """An immutable-once-published question tree.

    The whole tree is stored as one validated JSON document: questions and rules are always
    edited, validated and published together, and versioning a single document is far simpler
    than versioning several related tables.
    """

    __tablename__ = "questionnaire_versions"
    __table_args__ = (
        CheckConstraint("status IN ('draft','published','archived')", name="status_valid"),
        Index("uq_questionnaire_one_published", "status", unique=True, postgresql_where=text("status = 'published'")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    version: Mapped[int] = mapped_column(Integer, unique=True)
    title: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20))
    definition: Mapped[dict] = mapped_column(JSON)
    created_by: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]
    published_at: Mapped[datetime | None]


class QuestionnaireSession(Base):
    """A student's progress, pinned to the version that was live when they started."""

    __tablename__ = "questionnaire_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    enrollment_id: Mapped[int] = mapped_column(ForeignKey("enrollments.id", ondelete="CASCADE"), unique=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("questionnaire_versions.id"))
    status: Mapped[str] = mapped_column(String(20), default="in_progress")
    started_at: Mapped[datetime]
    completed_at: Mapped[datetime | None]


class QuestionnaireAnswer(Base):
    __tablename__ = "questionnaire_answers"
    __table_args__ = (UniqueConstraint("session_id", "question_id", name="uq_answer_per_question"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("questionnaire_sessions.id", ondelete="CASCADE"))
    question_id: Mapped[str] = mapped_column(String(60))
    value: Mapped[dict] = mapped_column(JSON)  # {"v": <answer>} to allow scalars and lists
    answered_at: Mapped[datetime]
