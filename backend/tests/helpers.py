import re
from datetime import timedelta

from sqlalchemy import func, select

from app.db.session import SessionLocal
from app.modules.admin.models import AttentionItem
from app.modules.notifications.models import Notification, ProviderMessage
from app.modules.scheduling.models import Job
from tests.conftest import enrollment, webhook

REGISTRATION_FORM = {
    "parent_name": "Neha Mehta",
    "parent_phone": "+919822222201",
    "parent_email": "neha.mehta@example.com",
    "relationship": "mother",
    "student_phone": "+919811111101",
    "student_grade": "10",
    "consent": True,
}


def notifications(**filters) -> list[Notification]:
    with SessionLocal() as db:
        q = select(Notification)
        for k, v in filters.items():
            q = q.where(getattr(Notification, k) == v)
        return list(db.execute(q.order_by(Notification.id)).scalars())


def provider_messages(**filters) -> list[ProviderMessage]:
    with SessionLocal() as db:
        q = select(ProviderMessage)
        for k, v in filters.items():
            q = q.where(getattr(ProviderMessage, k) == v)
        return list(db.execute(q.order_by(ProviderMessage.id)).scalars())


def jobs(**filters) -> list[Job]:
    with SessionLocal() as db:
        q = select(Job)
        for k, v in filters.items():
            q = q.where(getattr(Job, k) == v)
        return list(db.execute(q.order_by(Job.id)).scalars())


def attention(**filters) -> list[AttentionItem]:
    with SessionLocal() as db:
        q = select(AttentionItem)
        for k, v in filters.items():
            q = q.where(getattr(AttentionItem, k) == v)
        return list(db.execute(q).scalars())


def count(model, *where) -> int:
    with SessionLocal() as db:
        return db.execute(select(func.count()).select_from(model).where(*where)).scalar_one()


def latest_link_token(ref="ENR-DEMO01") -> str:
    """Pull the raw token out of the newest parent message, as the parent would click it."""
    enr = enrollment(ref)
    msgs = [n for n in notifications(enrollment_id=enr.id, recipient_role="parent") if "/onboard/" in n.body]
    return re.search(r"/onboard/([A-Za-z0-9_\-]+)", msgs[-1].body).group(1)


def access_code(ref="ENR-DEMO01") -> str:
    enr = enrollment(ref)
    msgs = [n for n in notifications(enrollment_id=enr.id, purpose="apk_link")]
    return re.search(r"code ([A-Z0-9]{8})", msgs[-1].body).group(1)


def start_paid(client, worker, ref="ENR-DEMO01"):
    r = webhook(client, ref)
    assert r.status_code == 200, r.text
    worker.drain()
    return enrollment(ref)


def register_parent(client, worker, ref="ENR-DEMO01", **overrides):
    token = latest_link_token(ref)
    r = client.post(f"/api/public/onboarding/{token}", json={**REGISTRATION_FORM, **overrides})
    assert r.status_code == 200, r.text
    worker.drain()
    return token


def student_login(client, ref="ENR-DEMO01"):
    r = client.post("/api/app/login", json={"enrollment_ref": ref, "access_code": access_code(ref)})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def advance(clock, worker, **kwargs):
    clock.advance(timedelta(**kwargs))
    worker.drain()
