from datetime import datetime

from sqlalchemy import text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.modules.admin.models import AttentionItem


def raise_attention(
    db: Session,
    *,
    kind: str,
    severity: str,
    title: str,
    detail: str,
    dedupe_key: str,
    now: datetime,
    enrollment_id: int | None = None,
    notification_id: int | None = None,
    suggested_action: str | None = None,
    context: dict | None = None,
) -> None:
    """Open an attention item unless an identical one is already open (dedupe on open items)."""
    stmt = (
        insert(AttentionItem)
        .values(
            kind=kind,
            severity=severity,
            title=title,
            detail=detail,
            dedupe_key=dedupe_key,
            enrollment_id=enrollment_id,
            notification_id=notification_id,
            suggested_action=suggested_action,
            context=context or {},
            status="open",
            created_at=now,
        )
        .on_conflict_do_nothing(index_elements=["dedupe_key"], index_where=text("status = 'open'"))
    )
    db.execute(stmt)


def auto_resolve(db: Session, *, dedupe_prefix: str, note: str, now: datetime) -> None:
    db.execute(
        update(AttentionItem)
        .where(AttentionItem.status == "open", AttentionItem.dedupe_key.startswith(dedupe_prefix))
        .values(status="resolved", resolved_at=now, resolved_by="system", resolution_note=note)
    )
