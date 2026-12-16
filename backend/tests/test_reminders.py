"""Stages 3-4: reminder cadence, quiet hours, escalation, pause/resume, policy changes."""

from datetime import UTC, datetime, timedelta, timezone

from app.modules.notifications.models import Notification
from tests.conftest import T0, enrollment, webhook
from tests.helpers import (
    advance,
    attention,
    count,
    jobs,
    notifications,
    register_parent,
    start_paid,
    student_login,
)

IST = timezone(timedelta(hours=5, minutes=30))


def ist(d, h, m=0):
    return datetime(2026, 3, d, h, m, tzinfo=IST).astimezone(UTC)


def rounds_sent(stage="awaiting_parent_registration"):
    return sorted({n.reminder_round for n in notifications(status="sent") if n.reminder_round and n.valid_for_stage == stage})


def test_parent_and_cro_reminded_every_four_hours(client, clock, worker):
    start_paid(client, worker)  # 10:00 IST
    advance(clock, worker, hours=3, minutes=59)
    assert rounds_sent() == []
    advance(clock, worker, minutes=2)  # 14:01
    assert rounds_sent() == [1]
    round1 = [n for n in notifications(status="sent") if n.reminder_round == 1]
    assert {(n.recipient_role, n.channel) for n in round1} == {("parent", "whatsapp"), ("parent", "email"), ("cro", "email")}
    advance(clock, worker, hours=4)  # 18:01
    assert rounds_sent() == [1, 2]


def test_reminder_due_at_10pm_ist_goes_out_at_8am(client, clock, worker):
    clock.set(ist(10, 18, 0))
    start_paid(client, worker)
    job = jobs(kind="stage_reminder", status="pending")[0]
    assert job.run_at == ist(11, 8, 0)  # due 22:00 -> deferred, not dropped
    advance(clock, worker, hours=4, minutes=30)  # 22:30 IST
    assert rounds_sent() == []
    clock.set(ist(11, 7, 59))
    worker.drain()
    assert rounds_sent() == []
    clock.set(ist(11, 8, 0))
    worker.drain()
    assert rounds_sent() == [1]
    sent_at = {n.sent_at for n in notifications(status="sent") if n.reminder_round == 1}
    assert sent_at == {ist(11, 8, 0)}
    # The next round counts from 08:00, so rounds don't bunch up in the morning.
    assert jobs(kind="stage_reminder", status="pending")[0].run_at == ist(11, 12, 0)


def test_message_created_during_quiet_hours_is_deferred(client, clock, worker):
    clock.set(ist(10, 21, 15))
    webhook(client, "ENR-DEMO01")
    worker.drain()
    pending = notifications()
    assert pending and all(n.status == "pending" and n.next_attempt_at == ist(11, 8, 0) for n in pending)


def test_escalates_to_cro_after_max_reminders_and_stops(client, clock, worker):
    start_paid(client, worker)  # 10:00
    for _ in range(3):
        clock.set(jobs(kind="stage_reminder", status="pending")[0].run_at)
        worker.drain()
    assert rounds_sent() == [1, 2, 3]
    clock.set(jobs(kind="stage_reminder", status="pending")[0].run_at)
    worker.drain()
    assert [a.kind for a in attention()] == ["escalation"]
    assert any(n.purpose == "cro_escalation" and n.status == "sent" for n in notifications())
    assert jobs(kind="stage_reminder", status="pending") == []
    assert enrollment().escalated_at is not None


def test_parent_submission_cancels_registration_reminders(client, clock, worker):
    start_paid(client, worker)
    register_parent(client, worker)
    reg_jobs = [j for j in jobs(kind="stage_reminder") if j.payload["stage"] == "awaiting_parent_registration"]
    assert [j.status for j in reg_jobs] == ["cancelled"]
    advance(clock, worker, hours=24)
    assert rounds_sent() == []
    apk = notifications(purpose="apk_link")
    assert {n.recipient_role for n in apk} == {"parent", "student"}


def test_submission_racing_a_due_reminder_cancels_it(client, clock, worker):
    start_paid(client, worker)
    clock.advance(timedelta(hours=4, minutes=1))
    worker.runner.run_once()  # reminder round 1 created, not yet dispatched
    assert notifications(status="pending", purpose="registration_reminder")
    register_parent(client, worker)
    assert notifications(purpose="registration_reminder", status="sent") == []
    assert {n.cancelled_reason for n in notifications(purpose="registration_reminder")} == {
        "awaiting_parent_registration completed"}


def test_first_login_stops_install_and_login_followups(client, clock, worker):
    start_paid(client, worker)
    register_parent(client, worker)
    advance(clock, worker, hours=4, minutes=1)
    assert rounds_sent("awaiting_app_install") == [1]
    student_login(client)
    worker.drain()
    assert enrollment().stage == "questionnaire_in_progress"
    assert all(j.status != "pending" for j in jobs(kind="stage_reminder"))
    advance(clock, worker, hours=24)
    assert rounds_sent("awaiting_app_install") == [1]
    assert rounds_sent("awaiting_first_login") == []


def test_paused_automation_suppresses_sends_and_resume_restarts(client, clock, worker, admin):
    enr_id = start_paid(client, worker).id
    r = client.post(f"/api/admin/enrollments/{enr_id}/pause", headers=admin)
    assert r.json()["result"] == "paused"
    advance(clock, worker, hours=5)  # 15:00: round 1 (due 14:00) was suppressed
    assert rounds_sent() == []
    assert client.post(f"/api/admin/enrollments/{enr_id}/pause", headers=admin).json()["result"] == "already_paused"
    r = client.post(f"/api/admin/enrollments/{enr_id}/resume", headers=admin)
    assert r.json()["result"] == "resumed"
    advance(clock, worker, hours=4, minutes=1)  # 19:01: one interval after resuming
    assert rounds_sent() == [1]


def test_pause_holds_already_queued_messages(client, clock, worker, admin):
    clock.set(ist(10, 21, 0))  # messages wait for 08:00
    webhook(client, "ENR-DEMO01")
    enr_id = enrollment().id
    client.post(f"/api/admin/enrollments/{enr_id}/pause", headers=admin)
    clock.set(ist(11, 9, 0))
    worker.drain()
    assert {n.status for n in notifications()} == {"held"}
    client.post(f"/api/admin/enrollments/{enr_id}/resume", headers=admin)
    worker.drain()
    assert {n.status for n in notifications()} == {"sent"}


def test_policy_change_reschedules_pending_reminders(client, clock, worker, admin):
    start_paid(client, worker)
    policy = client.get("/api/admin/config/policy", headers=admin).json()
    policy["reminder_interval_minutes"] = 60
    r = client.put("/api/admin/config/policy", json=policy, headers=admin)
    assert r.status_code == 200 and r.json()["rescheduled_reminders"] == 1
    assert jobs(kind="stage_reminder", status="pending")[0].run_at == T0 + timedelta(hours=1)
    advance(clock, worker, hours=1, minutes=1)
    assert rounds_sent() == [1]


def test_quiet_hours_change_moves_deferred_messages(client, clock, worker, admin):
    clock.set(ist(10, 21, 0))
    webhook(client, "ENR-DEMO01")
    policy = client.get("/api/admin/config/policy", headers=admin).json()
    policy["send_window_start"] = "07:00"
    client.put("/api/admin/config/policy", json=policy, headers=admin)
    assert {n.next_attempt_at for n in notifications()} == {ist(11, 7, 0)}


def test_invalid_policy_is_rejected(client, admin, cro_headers):
    policy = client.get("/api/admin/config/policy", headers=admin).json()
    policy["send_window_end"] = "07:00"
    assert client.put("/api/admin/config/policy", json=policy, headers=admin).status_code == 422
    assert client.put("/api/admin/config/policy", json=client.get(
        "/api/admin/config/policy", headers=admin).json(), headers=cro_headers).status_code == 403


def test_long_downtime_does_not_burst_stale_reminders(client, clock, worker):
    start_paid(client, worker)
    advance(clock, worker, hours=30)  # worker was down; several rounds "missed"
    assert rounds_sent() == [1]
    assert count(Notification, Notification.reminder_round.is_not(None)) == 3


def test_manual_resend_is_idempotent_per_click_and_marked_manual(client, worker, admin):
    enr_id = start_paid(client, worker).id
    h = dict(admin, **{"Idempotency-Key": "click-0001"})
    first = client.post(f"/api/admin/enrollments/{enr_id}/resend", headers=h).json()
    again = client.post(f"/api/admin/enrollments/{enr_id}/resend", headers=h).json()
    assert again.get("duplicate") is True and first["notifications"] == 2
    second = client.post(f"/api/admin/enrollments/{enr_id}/resend",
                         headers=dict(admin, **{"Idempotency-Key": "click-0002"})).json()
    assert "duplicate" not in second
    manual = notifications(is_manual=True)
    assert len(manual) == 4 and all(n.requested_by.startswith("admin:") for n in manual)
