from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.admin.models import AuditLog


def find_by_key(db: Session, idempotency_key: str | None) -> AuditLog | None:
    if not idempotency_key:
        return None
    return db.execute(select(AuditLog).where(AuditLog.idempotency_key == idempotency_key)).scalar_one_or_none()


def record(
    db: Session,
    *,
    actor: str,
    action: str,
    now: datetime,
    enrollment_id: int | None = None,
    details: dict | None = None,
    idempotency_key: str | None = None,
) -> AuditLog:
    entry = AuditLog(
        actor=actor,
        action=action,
        enrollment_id=enrollment_id,
        details=details or {},
        idempotency_key=idempotency_key,
        created_at=now,
    )
    db.add(entry)
    db.flush()  # surfaces a unique-key race on idempotency_key inside the caller's transaction
    return entry
