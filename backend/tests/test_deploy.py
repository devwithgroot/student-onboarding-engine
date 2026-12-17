"""Hosting support: URL/secret configuration, env-based demo passwords, the process supervisor."""

import sys
import threading
import time

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.core.config import Settings
from app.core.security import verify_password
from app.db.seed import seed_staff
from app.db.session import SessionLocal
from app.modules.auth.models import User
from app.supervisor import Supervisor

STRONG = "x" * 40


@pytest.mark.parametrize("given", ["postgres://u:p@h:5432/db", "postgresql://u:p@h:5432/db"])
def test_provider_database_urls_get_the_psycopg_driver(given):
    assert Settings(database_url=given).database_url == "postgresql+psycopg://u:p@h:5432/db"


def test_production_refuses_development_secrets():
    with pytest.raises(ValidationError, match="SECRET_KEY"):
        Settings(app_env="production", razorpay_webhook_secret=STRONG)
    with pytest.raises(ValidationError, match="RAZORPAY_WEBHOOK_SECRET"):
        Settings(app_env="production", secret_key=STRONG, razorpay_webhook_secret="short")
    assert Settings(app_env="production", secret_key=STRONG, razorpay_webhook_secret=STRONG).app_env == "production"


def _admin_hash():
    with SessionLocal() as db:
        return db.execute(select(User.password_hash).where(User.email == "admin@alcovia.test")).scalar_one()


def test_demo_passwords_come_from_the_environment_and_rotate(monkeypatch):
    try:
        monkeypatch.setenv("DEMO_ADMIN_PASSWORD", "first-Secret-123")
        with SessionLocal() as db:
            seed_staff(db, time_now())
            db.commit()
        assert verify_password("first-Secret-123", _admin_hash())
        assert not verify_password("admin123", _admin_hash())
        monkeypatch.setenv("DEMO_ADMIN_PASSWORD", "second-Secret-456")
        with SessionLocal() as db:
            seed_staff(db, time_now())
            db.commit()
        assert verify_password("second-Secret-456", _admin_hash())
    finally:
        monkeypatch.delenv("DEMO_ADMIN_PASSWORD")
        with SessionLocal() as db:  # other tests log in with the local default
            from app.core.security import hash_password

            db.execute(select(User).where(User.email == "admin@alcovia.test")).scalar_one().password_hash = (
                hash_password("admin123"))
            db.commit()


def test_production_requires_demo_passwords(monkeypatch):
    from app.db import seed as seed_module

    monkeypatch.delenv("DEMO_ADMIN_PASSWORD", raising=False)
    monkeypatch.setattr(seed_module, "get_settings", lambda: Settings(
        app_env="production", secret_key=STRONG, razorpay_webhook_secret=STRONG))
    with pytest.raises(RuntimeError, match="DEMO_ADMIN_PASSWORD must be set"):
        seed_module.staff_password("admin", "admin123")
    monkeypatch.setenv("DEMO_ADMIN_PASSWORD", "short")
    with pytest.raises(RuntimeError, match="at least 12"):
        seed_module.staff_password("admin", "admin123")


def time_now():
    from datetime import UTC, datetime

    return datetime.now(UTC)


SLEEPER = [sys.executable, "-c", "import time; time.sleep(60)"]
CRASHER = [sys.executable, "-c", "raise SystemExit(3)"]


def test_supervisor_restarts_a_crashing_worker_and_stops_cleanly():
    sup = Supervisor(SLEEPER, CRASHER, grace_seconds=5, max_backoff=0.2, poll=0.05)
    threading.Timer(2.0, sup.request_stop).start()
    started = time.monotonic()
    assert sup.run() == 0
    assert sup.worker_restarts >= 2
    assert time.monotonic() - started < 10  # children were stopped, not waited out


def test_supervisor_exits_when_the_api_dies():
    sup = Supervisor([sys.executable, "-c", "raise SystemExit(7)"], SLEEPER, grace_seconds=5, poll=0.05)
    assert sup.run() == 7
