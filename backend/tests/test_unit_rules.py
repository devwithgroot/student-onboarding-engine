"""Pure business-rule tests: quiet hours, backoff, policy, templates, questionnaire engine."""

import copy
import json
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.core.errors import ValidationFailed
from app.modules.admin.policy import AutomationPolicy
from app.modules.notifications.templates import validate_template
from app.modules.questionnaire.engine import (
    DEFAULT_DEFINITION,
    Definition,
    DefinitionError,
    normalize_definition,
    validate_definition,
    walk,
)
from app.modules.scheduling.timing import SendWindow, backoff_delay

IST = timezone(timedelta(hours=5, minutes=30))
W = SendWindow("Asia/Kolkata", "08:00", "20:00")


def ist(y, mo, d, h, mi=0):
    return datetime(y, mo, d, h, mi, tzinfo=IST)


# ------------------------------------------------------------------ quiet hours


def test_reminder_due_at_10pm_is_deferred_to_8am_next_day():
    assert W.next_open(ist(2026, 3, 10, 22, 0)) == ist(2026, 3, 11, 8, 0)


def test_early_morning_defers_to_same_day_8am():
    assert W.next_open(ist(2026, 3, 10, 6, 30)) == ist(2026, 3, 10, 8, 0)


def test_window_edges_8pm_is_quiet_and_8am_is_open():
    assert W.is_open(ist(2026, 3, 10, 8, 0))
    assert W.is_open(ist(2026, 3, 10, 19, 59))
    assert not W.is_open(ist(2026, 3, 10, 20, 0))
    assert W.next_open(ist(2026, 3, 10, 20, 0)) == ist(2026, 3, 11, 8, 0)


def test_open_time_is_unchanged():
    t = ist(2026, 3, 10, 14, 0)
    assert W.next_open(t) == t


def test_quiet_hours_independent_of_input_timezone():
    # 16:30 UTC == 22:00 IST: a server running in UTC (or anywhere) must still defer it.
    as_utc = datetime(2026, 3, 10, 16, 30, tzinfo=UTC)
    assert W.next_open(as_utc) == ist(2026, 3, 11, 8, 0)
    pst = timezone(timedelta(hours=-8))
    assert W.next_open(as_utc.astimezone(pst)) == ist(2026, 3, 11, 8, 0)


def test_naive_datetimes_are_rejected():
    with pytest.raises(ValueError):
        W.next_open(datetime(2026, 3, 10, 22, 0))


def test_backoff_is_exponential_and_capped():
    assert [backoff_delay(n, 60, 300).total_seconds() for n in (1, 2, 3, 4, 5)] == [60, 120, 240, 300, 300]


# ------------------------------------------------------------------ policy & templates


def test_policy_rejects_inverted_or_tiny_window_and_bad_routes():
    with pytest.raises(ValueError):
        AutomationPolicy(send_window_start="20:00", send_window_end="08:00")
    with pytest.raises(ValueError):
        AutomationPolicy(send_window_start="08:00", send_window_end="08:30")
    with pytest.raises(ValueError):
        AutomationPolicy(routes={"parent": [["sms", "sms"]], "student": [["sms"]], "cro": [["email"]]})
    with pytest.raises(ValueError):
        AutomationPolicy(timezone="Mars/Olympus")
    assert AutomationPolicy().reminder_interval_minutes == 240


def test_template_placeholders_are_whitelisted():
    validate_template("Hi {parent_name}", "Link: {onboarding_link}")
    with pytest.raises(ValidationFailed):
        validate_template("Hi", "Hello {parent_password}")
    with pytest.raises(ValidationFailed):
        validate_template("Hi", "Broken {brace")


# ------------------------------------------------------------------ questionnaire


def test_default_questionnaire_is_valid():
    validate_definition(DEFAULT_DEFINITION)


def test_answering_no_never_reaches_exam_questions():
    d = Definition.model_validate(DEFAULT_DEFINITION)
    exam_qs = {"which_exam", "exam_hours", "coaching"}
    answers = {"competitive_exam": "no"}
    seen = []
    nxt, _ = walk(d, answers)
    sample = {"interests": ["communication"], "study_time": "evening"}
    while nxt:
        seen.append(nxt)
        answers[nxt] = sample[nxt]
        nxt, _ = walk(d, answers)
    assert not exam_qs & set(seen)
    assert seen == ["interests", "study_time"]


def test_yes_path_branches_on_numeric_answer_deterministically():
    d = Definition.model_validate(DEFAULT_DEFINITION)
    base = {"competitive_exam": "yes", "which_exam": "jee"}
    assert walk(d, {**base, "exam_hours": 30})[0] == "coaching"
    assert walk(d, {**base, "exam_hours": 10})[0] == "study_time"
    assert walk(d, {**base, "exam_hours": 10}) == walk(d, {**base, "exam_hours": 10})


def test_show_if_guard_blocks_contradictory_question_even_if_branch_points_to_it():
    bad = copy.deepcopy(DEFAULT_DEFINITION)
    # Misconfigured: every answer, including "no", now branches into the exam questions.
    bad["questions"][0]["branches"][0]["when"] = {"question": "competitive_exam", "op": "answered"}
    d = validate_definition(bad)
    nxt, _ = walk(d, {"competitive_exam": "no"})
    assert nxt not in {"which_exam", "exam_hours", "coaching"}


def _errors(defn) -> str:
    with pytest.raises(DefinitionError) as exc:
        validate_definition(defn)
    return " | ".join(exc.value.errors)


def test_invalid_reference_rejected():
    d = copy.deepcopy(DEFAULT_DEFINITION)
    d["questions"][0]["default_next"] = "nope"
    assert "unknown question 'nope'" in _errors(d)


def test_cycle_rejected():
    d = copy.deepcopy(DEFAULT_DEFINITION)
    d["questions"][-1]["default_next"] = "competitive_exam"
    assert "Circular branch" in _errors(d)


def test_unreachable_rejected():
    d = copy.deepcopy(DEFAULT_DEFINITION)
    d["questions"].append({"id": "orphan", "text": "Never asked?", "type": "text", "default_next": None})
    assert "Unreachable questions: orphan" in _errors(d)


def test_invalid_operator_rejected():
    d = copy.deepcopy(DEFAULT_DEFINITION)
    d["questions"][0]["branches"][0]["when"]["op"] = "matches_regex"
    assert "op" in _errors(d)


def test_condition_on_later_question_rejected():
    d = copy.deepcopy(DEFAULT_DEFINITION)
    d["questions"][0]["branches"][0]["when"] = {"question": "study_time", "op": "eq", "value": "morning"}
    assert "not asked before this point" in _errors(d)


def test_unknown_option_value_and_contradiction_rejected():
    d = copy.deepcopy(DEFAULT_DEFINITION)
    d["questions"][0]["branches"][0]["when"]["value"] = "maybe"
    assert "not an option" in _errors(d)
    d = copy.deepcopy(DEFAULT_DEFINITION)
    d["questions"][1]["show_if"] = {"all": [
        {"question": "competitive_exam", "op": "eq", "value": "yes"},
        {"question": "competitive_exam", "op": "eq", "value": "no"},
    ]}
    assert "never true" in _errors(d)


def test_missing_termination_rejected():
    d = {"start": "a", "questions": [
        {"id": "a", "text": "Question A?", "type": "text", "default_next": "b"},
        {"id": "b", "text": "Question B?", "type": "text", "default_next": "a"},
    ]}
    errors = _errors(d)
    assert "Circular" in errors


# The seeded tree omits optional fields, which once crashed the admin editor. The frontend tests
# render this exact data, so the copy they use must not drift from the real seed.
FRONTEND_FIXTURE = Path(__file__).parents[2] / "frontend/tests/fixtures/seeded-questionnaire.json"


def test_frontend_fixture_matches_the_seed():
    assert json.loads(FRONTEND_FIXTURE.read_text(encoding="utf-8")) == DEFAULT_DEFINITION


def test_normalize_fills_optional_fields_without_changing_the_rules():
    before = copy.deepcopy(DEFAULT_DEFINITION)
    out = normalize_definition(DEFAULT_DEFINITION)
    assert DEFAULT_DEFINITION == before
    for q in out["questions"]:
        assert isinstance(q["options"], list) and isinstance(q["branches"], list)
        assert "default_next" in q and isinstance(q["required"], bool)
    assert validate_definition(out) == validate_definition(DEFAULT_DEFINITION)


@pytest.mark.parametrize("raw", [{}, {"questions": None}, {"questions": ["x"]}, {"questions": [{"branches": None}]}])
def test_normalize_tolerates_broken_drafts(raw):
    assert isinstance(normalize_definition(raw)["questions"], list)
    with pytest.raises(DefinitionError):
        validate_definition(normalize_definition(raw))
