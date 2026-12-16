"""Stage 6: missing daily study log -> student nudge -> parent nudge -> CRO escalation."""

from datetime import UTC, datetime, timedelta, timezone

from tests.conftest import enrollment
from tests.helpers import attention, jobs, notifications, register_parent, start_paid, student_login

IST = timezone(timedelta(hours=5, minutes=30))


def onboard(client, worker):
    start_paid(client, worker)
    register_parent(client, worker)
    student = student_login(client)
    answers = {"competitive_exam": "no", "interests": ["fitness"], "study_time": "morning"}
    for qid in ("competitive_exam", "interests", "study_time"):
        client.post("/api/app/questionnaire/answers", json={"question_id": qid, "value": answers[qid]}, headers=student)
    assert enrollment().stage == "onboarded"
    return student


def at(day, hour, minute=0):
    return datetime(2026, 3, day, hour, minute, tzinfo=IST).astimezone(UTC)


def test_missed_log_nudges_student_then_parent(client, clock, worker):
    onboard(client, worker)  # 10 Mar
    check = jobs(kind="study_log_check", status="pending")[0]
    assert check.payload["date"] == "2026-03-11" and check.run_at == at(11, 18)
    clock.set(at(11, 18, 1))
    worker.drain()
    assert [n.recipient_role for n in notifications(purpose="study_log_nudge_student", status="sent")] == ["student"]
    clock.set(at(11, 19, 32))
    worker.drain()
    parent = notifications(purpose="study_log_nudge_parent", status="sent")
    assert {n.channel for n in parent} == {"whatsapp", "email"}


def test_submitting_log_stops_followups(client, clock, worker):
    student = onboard(client, worker)
    clock.set(at(11, 18, 1))
    worker.drain()
    r = client.post("/api/app/study-logs", json={"log_date": "2026-03-11", "minutes": 45}, headers=student)
    assert r.status_code == 200
    clock.set(at(11, 19, 40))
    worker.drain()
    assert notifications(purpose="study_log_nudge_parent") == []
    assert [j.status for j in jobs(kind="study_log_parent_followup")] == ["cancelled"]


def test_log_before_deadline_means_no_nudge(client, clock, worker):
    student = onboard(client, worker)
    clock.set(at(11, 12))
    client.post("/api/app/study-logs", json={"log_date": "2026-03-11", "minutes": 30}, headers=student)
    clock.set(at(11, 18, 1))
    worker.drain()
    assert notifications(purpose="study_log_nudge_student") == []


def test_repeated_inactivity_escalates_to_cro_and_resolves_on_return(client, clock, worker):
    student = onboard(client, worker)
    for day in (11, 12, 13):
        clock.set(at(day, 18, 1))
        worker.drain()
    items = attention(kind="engagement_inactivity", status="open")
    assert len(items) == 1 and items[0].context["missed_streak"] == 3
    assert notifications(purpose="cro_engagement_escalation")
    clock.set(at(14, 10))
    client.post("/api/app/study-logs", json={"log_date": "2026-03-14", "minutes": 20}, headers=student)
    assert attention(kind="engagement_inactivity", status="open") == []
    assert enrollment().engagement_missed_streak == 0
