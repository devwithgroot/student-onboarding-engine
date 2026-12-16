"""Secure links, access control, the full journey to onboarded, questionnaire versioning."""

from datetime import timedelta

from sqlalchemy import select

from app.db.session import SessionLocal
from app.modules.onboarding.models import OnboardingToken
from tests.conftest import enrollment
from tests.helpers import (
    REGISTRATION_FORM,
    latest_link_token,
    register_parent,
    start_paid,
    student_login,
)

EXAM_QUESTIONS = {"which_exam", "exam_hours", "coaching"}


# ------------------------------------------------------------------ links & access control


def test_link_shows_only_minimal_data_and_tokens_are_stored_hashed(client, worker):
    start_paid(client, worker)
    token = latest_link_token()
    body = client.get(f"/api/public/onboarding/{token}").json()
    assert set(body) == {"status", "student_first_name", "parent_name", "program", "expires_at"}
    assert body["student_first_name"] == "Aarav"
    with SessionLocal() as db:
        hashes = list(db.execute(select(OnboardingToken.token_hash)).scalars())
    assert token not in hashes and len(hashes[0]) == 64


def test_expired_link_is_rejected(client, clock, worker):
    start_paid(client, worker)
    token = latest_link_token()
    clock.advance(timedelta(hours=72, minutes=1))
    assert client.get(f"/api/public/onboarding/{token}").status_code == 410
    r = client.post(f"/api/public/onboarding/{token}", json=REGISTRATION_FORM)
    assert r.status_code == 410 and r.json()["error"]["code"] == "link_expired"
    assert enrollment().stage == "awaiting_parent_registration"


def test_unknown_or_guessed_link_is_rejected(client, worker):
    start_paid(client, worker)
    assert client.get("/api/public/onboarding/not-a-real-token").status_code == 404
    assert client.post("/api/public/onboarding/not-a-real-token", json=REGISTRATION_FORM).status_code == 404


def test_link_cannot_be_replayed_after_submission(client, worker):
    start_paid(client, worker)
    token = register_parent(client, worker)
    r = client.post(f"/api/public/onboarding/{token}", json=REGISTRATION_FORM)
    assert r.status_code == 409 and r.json()["error"]["code"] == "already_submitted"
    assert client.get(f"/api/public/onboarding/{token}").json() == {"status": "already_submitted",
                                                                    "student_first_name": "Aarav"}


def test_form_is_validated_server_side(client, worker):
    start_paid(client, worker)
    token = latest_link_token()
    bad = dict(REGISTRATION_FORM, parent_phone="12345", consent=False)
    r = client.post(f"/api/public/onboarding/{token}", json=bad)
    assert r.status_code == 422
    assert enrollment().stage == "awaiting_parent_registration"


def test_admin_api_requires_staff_and_role(client, admin, cro_headers, worker):
    assert client.get("/api/admin/enrollments").status_code == 401
    assert client.get("/api/admin/enrollments", headers={"Authorization": "Bearer forged.token"}).status_code == 401
    assert client.get("/api/admin/enrollments", headers=cro_headers).status_code == 200
    assert client.post("/api/demo/reset", headers=cro_headers).status_code == 403
    start_paid(client, worker)
    register_parent(client, worker)
    student = student_login(client)
    assert client.get("/api/admin/dashboard", headers=student).status_code == 403


def test_student_session_is_scoped_to_their_own_enrollment(client, worker):
    start_paid(client, worker)
    register_parent(client, worker)
    student = student_login(client)
    me = client.get("/api/app/me", headers=student).json()
    assert me["enrollment_ref"] == "ENR-DEMO01"
    wrong = client.post("/api/app/login", json={"enrollment_ref": "ENR-DEMO02", "access_code": "ABCDEFGH"})
    assert wrong.status_code == 401


# ------------------------------------------------------------------ app events & journey


def test_install_events_are_idempotent_and_order_tolerant(client, worker):
    start_paid(client, worker)
    # Install reported before the parent registered: recorded, stage unchanged.
    r = client.post("/api/app/events/install", json={"enrollment_ref": "ENR-DEMO01", "client_event_id": "evt-early-1"})
    assert r.json()["effect"].startswith("ignored")
    register_parent(client, worker)
    event = {"enrollment_ref": "ENR-DEMO01", "client_event_id": "install-0001"}
    assert client.post("/api/app/events/install", json=event).json()["effect"] == "moved to awaiting_first_login"
    assert client.post("/api/app/events/install", json=event).json()["effect"] == "duplicate"
    assert enrollment().stage == "awaiting_first_login"


def test_login_without_install_event_implies_install(client, worker):
    start_paid(client, worker)
    register_parent(client, worker)
    student_login(client)
    enr = enrollment()
    assert enr.stage == "questionnaire_in_progress" and enr.installed_at is not None


def _answer_all(client, headers, answers):
    shown = []
    screen = client.get("/api/app/me", headers=headers).json()["questionnaire"]
    while screen["status"] == "in_progress":
        qid = screen["question"]["id"]
        shown.append(qid)
        r = client.post("/api/app/questionnaire/answers", json={"question_id": qid, "value": answers[qid]}, headers=headers)
        assert r.status_code == 200, r.text
        screen = r.json()
    return shown, screen


def test_full_journey_no_exam_path_never_shows_exam_questions(client, worker):
    start_paid(client, worker)
    register_parent(client, worker)
    student = student_login(client)
    shown, final = _answer_all(client, student, {
        "competitive_exam": "no", "interests": ["entrepreneurship"], "business_idea": "Bake sale app",
        "study_time": "evening"})
    assert not EXAM_QUESTIONS & set(shown)
    assert shown == ["competitive_exam", "interests", "business_idea", "study_time"]
    assert final["status"] == "completed"
    assert enrollment().stage == "onboarded"


def test_questionnaire_rejects_out_of_order_and_invalid_answers(client, worker):
    start_paid(client, worker)
    register_parent(client, worker)
    student = student_login(client)
    r = client.post("/api/app/questionnaire/answers", json={"question_id": "which_exam", "value": "jee"}, headers=student)
    assert r.status_code == 409 and r.json()["error"]["code"] == "unexpected_question"
    r = client.post("/api/app/questionnaire/answers", json={"question_id": "competitive_exam", "value": "maybe"},
                    headers=student)
    assert r.status_code == 422


def test_invalid_questionnaire_cannot_be_published(client, admin):
    draft = client.post("/api/admin/questionnaires/drafts", headers=admin).json()
    definition = draft["definition"]
    definition["questions"][0]["default_next"] = "ghost"
    saved = client.put(f"/api/admin/questionnaires/{draft['id']}", json={"title": "Broken", "definition": definition},
                       headers=admin).json()
    assert any("ghost" in e for e in saved["errors"])
    r = client.post(f"/api/admin/questionnaires/{draft['id']}/publish", headers=admin)
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_questionnaire"


def test_in_progress_session_stays_pinned_to_its_version(client, worker, admin):
    start_paid(client, worker)
    register_parent(client, worker)
    student = student_login(client)
    draft = client.post("/api/admin/questionnaires/drafts", headers=admin).json()
    definition = draft["definition"]
    definition["questions"][0]["text"] = "CHANGED: exam?"
    client.put(f"/api/admin/questionnaires/{draft['id']}", json={"title": "v2", "definition": definition}, headers=admin)
    assert client.post(f"/api/admin/questionnaires/{draft['id']}/publish", headers=admin).status_code == 200
    screen = client.get("/api/app/me", headers=student).json()["questionnaire"]
    assert screen["version"] == 1 and not screen["question"]["text"].startswith("CHANGED")


def test_admin_questionnaire_api_always_returns_complete_questions(client, admin):
    def check(version):
        assert version["definition"]["questions"]
        for q in version["definition"]["questions"]:
            assert isinstance(q["options"], list) and isinstance(q["branches"], list), q["id"]
            assert {"required", "default_next"} <= q.keys()

    check(client.get("/api/admin/questionnaires", headers=admin).json()[0])
    draft = client.post("/api/admin/questionnaires/drafts", headers=admin).json()
    check(draft)
    sparse = {"start": "q_one", "questions": [{"id": "q_one", "text": "Anything?", "type": "text"}]}
    saved = client.put(f"/api/admin/questionnaires/{draft['id']}", json={"title": "Sparse", "definition": sparse},
                       headers=admin).json()
    assert saved["errors"] == []
    check(saved)
    check(client.post(f"/api/admin/questionnaires/{draft['id']}/publish", headers=admin).json())
