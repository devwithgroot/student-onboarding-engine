import logging

from fastapi import APIRouter, Depends, Header, Request
from sqlalchemy.orm import Session

from app.core.clock import Clock, get_clock
from app.core.config import get_settings
from app.core.errors import AppError, Unauthorized
from app.core.security import verify_webhook_signature
from app.db.session import get_db
from app.modules.payments.service import process_webhook

router = APIRouter(prefix="/api/webhooks", tags=["webhooks"])
log = logging.getLogger("payments")


@router.post("/razorpay")
async def razorpay_webhook(
    request: Request,
    x_razorpay_signature: str | None = Header(default=None),
    x_razorpay_event_id: str | None = Header(default=None),
    db: Session = Depends(get_db),
    clock: Clock = Depends(get_clock),
):
    raw = await request.body()
    if not verify_webhook_signature(raw, x_razorpay_signature, get_settings().razorpay_webhook_secret):
        log.warning("webhook signature invalid")
        raise Unauthorized("Invalid webhook signature", code="invalid_signature")
    if not x_razorpay_event_id:
        raise AppError("Missing X-Razorpay-Event-Id header", code="missing_event_id")
    try:
        result = process_webhook(db, event_id=x_razorpay_event_id, raw_body=raw, now=clock.now())
        db.commit()
    except Exception:
        db.rollback()  # nothing half-applied; the provider will retry
        raise
    return result
