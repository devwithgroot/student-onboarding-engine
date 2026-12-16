"""Test fixtures. Tests run against a real PostgreSQL database (TEST_DATABASE_URL); the DB is
never mocked because its constraints and locks are what the guarantees rest on."""

import os

os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://alcovia:alcovia@localhost:5432/alcovia_test"
)
os.environ.setdefault("DEMO_MODE", "true")
os.environ.setdefault("LOG_LEVEL", "WARNING")

import json  # noqa: E402
import uuid  # noqa: E402
from datetime import UTC, datetime  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select, text  # noqa: E402

from app.core.clock import FrozenClock, get_clock, set_clock  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.security import sign_webhook  # noqa: E402
from app.db import models  # noqa: E402,F401
from app.db.base import Base  # noqa: E402
from app.db.seed import seed  # noqa: E402
from app.db.session import SessionLocal, engine  # noqa: E402
from app.integrations.providers import MockProvider  # noqa: E402
from app.main import app  # noqa: E402
from app.modules.auth.models import User  # noqa: E402
from app.modules.notifications.dispatcher import Dispatcher  # noqa: E402
from app.modules.onboarding.models import Enrollment  # noqa: E402
from app.modules.scheduling.service import JobRunner  # noqa: E402

# 2026-03-10 10:00 IST (04:30 UTC): inside the sending window.
T0 = datetime(2026, 3, 10, 4, 30, tzinfo=UTC)


@pytest.fixture(scope="session", autouse=True)
def _schema():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        seed(db)  # creates staff users once (password hashing is deliberately slow)
        db.commit()
    yield


@pytest.fixture(autouse=True)
def clean_db(_schema):
    keep = {"users"}
    tables = ", ".join(t.name for t in Base.metadata.sorted_tables if t.name not in keep)
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    with SessionLocal() as db:
        seed(db)
        db.commit()
    yield


@pytest.fixture
def clock():
    c = FrozenClock(T0)
    set_clock(c)
    app.dependency_overrides[get_clock] = lambda: c
    yield c
    app.dependency_overrides.pop(get_clock, None)


@pytest.fixture
def client(clock):
    with TestClient(app) as c:
        yield c


def _login(client, email, password):
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture
def admin(client):
    return _login(client, "admin@alcovia.test", "admin123")


@pytest.fixture
def cro_headers(client):
    return _login(client, "priya.cro@alcovia.test", "cro123")


class Worker:
    """Drives the real JobRunner and Dispatcher until nothing is due at the current clock."""

    def __init__(self, clock, worker_id="test-worker", lease_seconds=60):
        self.clock = clock
        self.runner = JobRunner(SessionLocal, clock)
        self.dispatcher = Dispatcher(SessionLocal, MockProvider(SessionLocal, clock), clock, worker_id, lease_seconds)

    def drain(self, max_loops=50):
        for _ in range(max_loops):
            if self.runner.run_once() == 0 and self.dispatcher.run_once() == 0:
                return
        raise AssertionError("worker did not become idle")


@pytest.fixture
def worker(clock):
    return Worker(clock)


def webhook(client, ref, *, event_id=None, payment_id=None, event="payment.captured", status="captured",
            amount=4999900, secret=None, created_at=None):
    body = {
        "entity": "event", "event": event, "created_at": int((created_at or T0).timestamp()),
        "payload": {"payment": {"entity": {
            "id": payment_id or f"pay_{uuid.uuid4().hex[:10]}", "amount": amount, "currency": "INR", "status": status,
            "notes": {"enrollment_ref": ref}, "created_at": int((created_at or T0).timestamp()),
        }}},
    }
    raw = json.dumps(body).encode()
    sig = sign_webhook(raw, secret or get_settings().razorpay_webhook_secret)
    return client.post("/api/webhooks/razorpay", content=raw, headers={
        "X-Razorpay-Signature": sig, "X-Razorpay-Event-Id": event_id or f"evt_{uuid.uuid4().hex[:10]}",
        "Content-Type": "application/json"})


def enrollment(ref="ENR-DEMO01") -> Enrollment:
    with SessionLocal() as db:
        return db.execute(select(Enrollment).where(Enrollment.ref == ref)).scalar_one()


def db_session():
    return SessionLocal()


def cro_user() -> User:
    with SessionLocal() as db:
        return db.execute(select(User).where(User.role == "cro").order_by(User.id)).scalars().first()
