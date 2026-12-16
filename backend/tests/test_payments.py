"""Stage 1: payment and trial triggers are idempotent and converge on one workflow."""

import threading

from sqlalchemy import select

from app.core.security import sign_webhook
from app.modules.admin.models import AttentionItem
from app.modules.onboarding.models import Enrollment, StateTransition
from app.modules.payments.models import Payment, WebhookEvent
from tests.conftest import T0, enrollment, webhook
from tests.helpers import count, notifications, register_parent


def _started_transitions(enr_id: int) -> int:
    return count(StateTransition, StateTransition.enrollment_id == enr_id,
                 StateTransition.to_stage == "awaiting_parent_registration")


def test_successful_payment_starts_onboarding_and_notifies_parent_and_cro(client):
    r = webhook(client, "ENR-DEMO01")
    assert r.json() == {"status": "processed", "outcome": "onboarding_started"}
    enr = enrollment()
    assert enr.stage == "awaiting_parent_registration" and enr.access_kind == "paid"
    sent = {(n.recipient_role, n.channel, n.purpose) for n in notifications(enrollment_id=enr.id)}
    assert sent == {("parent", "whatsapp", "parent_onboarding_link"), ("parent", "email", "parent_onboarding_link"),
                    ("cro", "email", "cro_new_student")}


def test_same_webhook_delivered_twice_creates_one_workflow(client):
    first = webhook(client, "ENR-DEMO01", event_id="evt_same", payment_id="pay_same")
    again = webhook(client, "ENR-DEMO01", event_id="evt_same", payment_id="pay_same")
    assert first.status_code == again.status_code == 200
    assert again.json()["status"] == "duplicate"
    enr = enrollment()
    assert _started_transitions(enr.id) == 1
    assert len(notifications(enrollment_id=enr.id)) == 3


def test_same_payment_under_different_event_ids_is_applied_once(client):
    webhook(client, "ENR-DEMO01", event_id="evt_a", payment_id="pay_x")
    r = webhook(client, "ENR-DEMO01", event_id="evt_b", payment_id="pay_x", event="order.paid")
    assert r.json()["status"] == "ignored"
    assert count(Payment) == 1
    assert len(notifications(enrollment_id=enrollment().id)) == 3


def test_concurrent_duplicate_webhooks_yield_one_logical_notification_per_recipient_channel(client):
    results = []

    def fire(event_id):
        results.append(webhook(client, "ENR-DEMO01", event_id=event_id, payment_id="pay_race").json())

    threads = [threading.Thread(target=fire, args=(f"evt_race_{i % 2}",)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    enr = enrollment()
    assert _started_transitions(enr.id) == 1
    keys = [(n.recipient_role, n.channel) for n in notifications(enrollment_id=enr.id)]
    assert sorted(keys) == sorted(set(keys)) and len(keys) == 3
    assert sum(r["status"] == "processed" and r["outcome"] == "onboarding_started" for r in results) == 1
    assert sum(r["status"] == "duplicate" for r in results) == 6


def test_invalid_signature_is_rejected_and_not_stored(client):
    r = webhook(client, "ENR-DEMO01", secret="wrong-secret")
    assert r.status_code == 401
    assert count(WebhookEvent) == 0 and enrollment().stage == "pending"


def test_malformed_payload_is_rejected(client):
    from app.core.config import get_settings

    raw = b'{"event": "payment.captured", "created_at": 1, "payload": {"payment": {"entity": {"id": "p"}}}}'
    r = client.post("/api/webhooks/razorpay", content=raw, headers={
        "X-Razorpay-Signature": sign_webhook(raw, get_settings().razorpay_webhook_secret), "X-Razorpay-Event-Id": "e1"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "malformed_event"


def test_conflicting_payload_for_same_event_id_is_rejected(client):
    webhook(client, "ENR-DEMO01", event_id="evt_c", payment_id="pay_c", amount=100)
    r = webhook(client, "ENR-DEMO01", event_id="evt_c", payment_id="pay_c", amount=999)
    assert r.status_code == 409 and r.json()["error"]["code"] == "conflicting_duplicate"


def test_unknown_enrollment_is_rejected_and_flagged_for_reconciliation(client):
    r = webhook(client, "ENR-NOPE99")
    assert r.json()["status"] == "rejected"
    items = [a.kind for a in _attention()]
    assert items == ["unmatched_payment"]


def test_failed_payment_does_not_start_onboarding(client):
    r = webhook(client, "ENR-DEMO01", event="payment.failed", status="failed")
    assert "onboarding not started" in r.json()["outcome"]
    assert enrollment().stage == "pending"
    assert notifications() == []


def test_stale_authorized_after_captured_is_ignored(client):
    webhook(client, "ENR-DEMO01", payment_id="pay_o")
    r = webhook(client, "ENR-DEMO01", payment_id="pay_o", event="payment.authorized", status="authorized")
    assert r.json()["status"] == "ignored"
    with _db() as db:
        assert db.execute(select(Payment.status)).scalar_one() == "captured"


def test_duplicate_trial_clicks_start_one_workflow(client, admin):
    enr_id = enrollment().id
    r1 = client.post(f"/api/admin/enrollments/{enr_id}/trial", headers=admin)
    r2 = client.post(f"/api/admin/enrollments/{enr_id}/trial", headers=admin)
    assert [r1.json()["result"], r2.json()["result"]] == ["started", "already_started"]
    assert _started_transitions(enr_id) == 1
    assert len(notifications(enrollment_id=enr_id)) == 3


def test_trial_then_payment_converts_and_preserves_workflow(client, admin, worker):
    enr_id = enrollment().id
    client.post(f"/api/admin/enrollments/{enr_id}/trial", headers=admin)
    worker.drain()
    register_parent(client, worker)
    before = len(notifications(enrollment_id=enr_id))
    r = webhook(client, "ENR-DEMO01")
    assert r.json()["outcome"] == "trial_converted_to_paid"
    enr = enrollment()
    assert enr.access_kind == "paid" and enr.stage == "awaiting_app_install"
    assert len(notifications(enrollment_id=enr_id)) == before


def test_payment_after_onboarding_completed_does_not_restart(client):
    with _db() as db:
        enr = db.execute(select(Enrollment).where(Enrollment.ref == "ENR-DEMO02")).scalar_one()
        enr.stage = "onboarded"
        enr.onboarded_at = T0
        db.commit()
    r = webhook(client, "ENR-DEMO02")
    assert r.json()["outcome"] == "already_onboarding"
    assert notifications() == []


def test_rolled_back_processing_leaves_nothing_behind_and_retry_succeeds(client, monkeypatch):
    import app.modules.payments.service as svc

    def boom(*a, **k):
        raise RuntimeError("db went away mid-transaction")

    monkeypatch.setattr(svc, "apply_captured_payment", boom)
    try:
        webhook(client, "ENR-DEMO01", event_id="evt_retry", payment_id="pay_retry")
    except RuntimeError:
        pass
    assert count(WebhookEvent) == 0 and count(Payment) == 0
    monkeypatch.undo()
    r = webhook(client, "ENR-DEMO01", event_id="evt_retry", payment_id="pay_retry")
    assert r.json()["outcome"] == "onboarding_started"


def test_demo_payment_endpoint_uses_signed_webhook_path(client, admin):
    r = client.post("/api/demo/payments", json={"enrollment_ref": "ENR-DEMO03"}, headers=admin)
    assert r.json()["result"]["outcome"] == "onboarding_started"
    replay = client.post("/api/demo/payments/replay", json={"mode": "same_event"}, headers=admin)
    assert replay.json()["result"]["status"] == "duplicate"
    other = client.post("/api/demo/payments/replay", json={"mode": "new_event_id"}, headers=admin)
    assert other.json()["result"]["status"] == "ignored"
    conflict = client.post("/api/demo/payments/replay", json={"mode": "conflicting_payload"}, headers=admin)
    assert conflict.json()["result"]["status"] == "rejected"
    assert _started_transitions(enrollment("ENR-DEMO03").id) == 1


def _db():
    from app.db.session import SessionLocal

    return SessionLocal()


def _attention():
    with _db() as db:
        return list(db.execute(select(AttentionItem)).scalars())

