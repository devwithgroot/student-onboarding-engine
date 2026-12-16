"""Notification delivery: retries, fallback, failure visibility, crash safety, concurrency."""

import threading
from datetime import timedelta

from sqlalchemy import select

from app.db.session import SessionLocal
from app.integrations.providers import FAULTS_KEY, MockProvider
from app.modules.admin.models import AppSetting
from app.modules.notifications.dispatcher import Dispatcher
from app.modules.notifications.models import DeliveryAttempt
from tests.conftest import T0, Worker, enrollment, webhook
from tests.helpers import attention, count, notifications, provider_messages


def set_fault(channel, mode, remaining=None):
    with SessionLocal() as db:
        row = db.get(AppSetting, FAULTS_KEY)
        value = dict(row.value) if row else {}
        value[channel] = {"mode": mode, "remaining": remaining}
        if row:
            row.value = value
        else:
            db.add(AppSetting(key=FAULTS_KEY, value=value, updated_at=T0))
        db.commit()


def test_temporary_failure_is_retried_and_succeeds(client, clock, worker):
    set_fault("whatsapp", "temporary", remaining=1)
    webhook(client, "ENR-DEMO01")
    worker.drain()
    wa = notifications(channel="whatsapp")[0]
    assert wa.status == "pending" and wa.attempt_count == 1 and wa.error_kind == "temporary"
    assert wa.next_attempt_at == T0 + timedelta(seconds=60)  # backoff, not an immediate hammer
    clock.advance(timedelta(seconds=61))
    worker.drain()
    wa = notifications(channel="whatsapp")[0]
    assert wa.status == "sent" and wa.attempt_count == 2
    assert len(provider_messages(channel="whatsapp")) == 1
    assert attention() == []


def test_permanent_provider_failure_falls_back_to_next_channel(client, worker):
    set_fault("whatsapp", "permanent")
    webhook(client, "ENR-DEMO01")
    worker.drain()
    wa = notifications(channel="whatsapp")[0]
    sms = notifications(channel="sms")[0]
    assert wa.status == "failed" and wa.attempt_count == 1  # permanent: no pointless retries
    assert sms.status == "sent" and sms.fallback_of_id == wa.id
    assert attention() == []  # recovered automatically, nothing for ops to do


def test_invalid_number_skips_phone_fallback_and_needs_attention(client, worker):
    webhook(client, "ENR-DEMO04")  # parent phone +91000... is unreachable
    worker.drain()
    enr = enrollment("ENR-DEMO04")
    parent_msgs = notifications(enrollment_id=enr.id, recipient_role="parent")
    assert {(n.channel, n.status) for n in parent_msgs} == {("whatsapp", "failed"), ("email", "sent")}
    items = attention(kind="invalid_contact")
    assert len(items) == 1 and items[0].enrollment_id == enr.id


def test_bounced_email_needs_attention(client, worker):
    webhook(client, "ENR-DEMO05")
    worker.drain()
    assert [a.kind for a in attention()] == ["bounced_email"]


def test_retry_exhaustion_creates_needs_attention_item(client, clock, worker):
    set_fault("email", "temporary")  # email provider down indefinitely
    webhook(client, "ENR-DEMO01")
    for _ in range(4):
        worker.drain()
        clock.advance(timedelta(minutes=5))
    cro = notifications(recipient_role="cro")[0]
    assert cro.status == "failed" and cro.attempt_count == 3
    kinds = sorted(a.kind for a in attention())
    assert kinds == ["retries_exhausted", "retries_exhausted"]  # parent email + CRO email
    assert count(DeliveryAttempt, DeliveryAttempt.notification_id == cro.id) == 3


def test_admin_retry_of_failed_notification(client, clock, worker, admin):
    set_fault("email", "temporary")
    webhook(client, "ENR-DEMO01")
    for _ in range(4):
        worker.drain()
        clock.advance(timedelta(minutes=5))
    set_fault("email", "none")
    cro = notifications(recipient_role="cro")[0]
    r = client.post(f"/api/admin/notifications/{cro.id}/retry", headers=admin)
    assert r.json()["result"] == "retry_scheduled"
    worker.drain()
    assert notifications(id=cro.id)[0].status == "sent"
    assert len(attention(status="open")) == 1  # only the parent email item is still open


def test_crash_after_provider_send_does_not_duplicate_delivery(client, clock):
    webhook(client, "ENR-DEMO01")
    provider = MockProvider(SessionLocal, clock)
    crashed = Dispatcher(SessionLocal, provider, clock, "worker-A", lease_seconds=30)
    target = notifications(channel="email", recipient_role="parent")[0]
    ids = crashed.claim(limit=10)
    assert target.id in ids
    prepared = crashed._prepare(target.id)
    attempt_no, channel, to, subject, body, key = prepared
    provider.send(channel=channel, to=to, subject=subject, body=body, idempotency_key=key)
    # ... worker-A dies here, before recording the outcome.

    clock.advance(timedelta(seconds=31))  # lease expires
    Worker(clock, worker_id="worker-B").drain()
    n = notifications(id=target.id)[0]
    assert n.status == "sent"
    assert len(provider_messages(idempotency_key=key)) == 1
    with SessionLocal() as db:
        outcomes = [a.outcome for a in db.execute(select(DeliveryAttempt).where(
            DeliveryAttempt.notification_id == target.id).order_by(DeliveryAttempt.attempt_no)).scalars()]
    assert outcomes == ["abandoned", "sent"]


def test_provider_timeout_after_acceptance_is_not_delivered_twice(client, clock, worker):
    set_fault("email", "timeout", remaining=1)
    webhook(client, "ENR-DEMO01")
    worker.drain()
    clock.advance(timedelta(seconds=61))
    worker.drain()
    first_email = [n for n in notifications(channel="email") if n.attempt_count == 2]
    assert first_email and first_email[0].status == "sent"
    assert len(provider_messages(idempotency_key=first_email[0].idempotency_key)) == 1


def test_multiple_workers_claim_atomically(client, clock):
    for ref in ("ENR-DEMO01", "ENR-DEMO02", "ENR-DEMO03"):
        webhook(client, ref)
    total = len(notifications())
    workers = [Dispatcher(SessionLocal, MockProvider(SessionLocal, clock), clock, f"w{i}") for i in range(4)]
    barrier = threading.Barrier(len(workers))

    def run(d):
        barrier.wait()
        while d.run_once(limit=2):
            pass

    threads = [threading.Thread(target=run, args=(d,)) for d in workers]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert all(n.status == "sent" and n.attempt_count == 1 for n in notifications())
    assert count(DeliveryAttempt) == total
    assert len(provider_messages()) == total


def test_worker_restart_recovers_persisted_jobs(client, clock):
    webhook(client, "ENR-DEMO01")
    Worker(clock).drain()
    # The worker process is gone; only the database remembers what is due.
    clock.advance(timedelta(hours=4, minutes=1))
    Worker(clock, worker_id="fresh-process").drain()
    purposes = [n.purpose for n in notifications(status="sent")]
    assert "registration_reminder" in purposes and "cro_stage_reminder" in purposes


def test_failed_notifications_are_visible_in_admin_attention_api(client, worker, admin):
    webhook(client, "ENR-DEMO04")
    worker.drain()
    items = client.get("/api/admin/attention", headers=admin).json()
    assert any(i["kind"] == "invalid_contact" and i["suggested_action"] for i in items)
