"""Rule-based adaptive questionnaire: schema, validator and deterministic engine.

Model
-----
* The tree is a DAG of questions starting at `start`.
* Each question has ordered `branches` ({when: condition, goto: id}); the first matching branch
  wins, otherwise `default_next` (null means "end").
* Optional `show_if` guard: if false when the engine reaches the question, it is skipped via its
  `default_next`. This is the safety net that makes contradictions impossible: an exam question
  guarded by `q_exam == yes` can never be shown to someone who answered "no", whatever the
  branches say.
* Conditions are data, not code: {"question", "op", "value"} leaves combined with all/any.

Next-question selection always replays from `start` over the stored answers, so the result is
a pure function of (definition, answers) and the same inputs always give the same screen.
"""

from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError, model_validator

Operator = Literal["eq", "neq", "in", "not_in", "contains", "gte", "lte", "answered"]
QuestionType = Literal["single_choice", "multi_choice", "text", "number"]


class Condition(BaseModel):
    question: str | None = None
    op: Operator | None = None
    value: Any = None
    all: list["Condition"] | None = None
    any: list["Condition"] | None = None

    @model_validator(mode="after")
    def _shape(self):
        is_leaf = self.question is not None or self.op is not None
        is_group = self.all is not None or self.any is not None
        if is_leaf == is_group:
            raise ValueError("A condition is either {question, op, value} or {all|any: [...]}")
        if is_leaf and (self.question is None or self.op is None):
            raise ValueError("Leaf condition needs both 'question' and 'op'")
        if self.all is not None and self.any is not None:
            raise ValueError("Use either 'all' or 'any', not both")
        return self

    def leaves(self) -> list["Condition"]:
        if self.question is not None:
            return [self]
        return [leaf for c in (self.all or self.any or []) for leaf in c.leaves()]


class Option(BaseModel):
    value: str = Field(min_length=1, max_length=60)
    label: str = Field(min_length=1, max_length=200)


class Branch(BaseModel):
    when: Condition
    goto: str


class Question(BaseModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,59}$")
    text: str = Field(min_length=3, max_length=500)
    help: str | None = None
    type: QuestionType
    options: list[Option] = Field(default_factory=list)
    required: bool = True
    min: float | None = None
    max: float | None = None
    show_if: Condition | None = None
    branches: list[Branch] = Field(default_factory=list)
    default_next: str | None = None


class Definition(BaseModel):
    start: str
    questions: list[Question] = Field(min_length=1)
    completion_message: str = "You're all set!"

    def by_id(self) -> dict[str, Question]:
        return {q.id: q for q in self.questions}


def normalize_definition(raw: dict) -> dict:
    """Fill in omitted optional fields so API clients always get the documented shape.

    Works on invalid drafts too, so it only touches missing/null fields and leaves wrongly typed
    values for `validate_definition` to report. Returns a new dict; the stored one is not changed.
    """
    questions = raw.get("questions") or []
    if isinstance(questions, list):
        questions = [_normalize_question(q) if isinstance(q, dict) else q for q in questions]
    return {**raw, "questions": questions}


def _normalize_question(q: dict) -> dict:
    return {
        **q,
        "options": [] if q.get("options") is None else q["options"],
        "required": True if q.get("required") is None else q["required"],
        "branches": [] if q.get("branches") is None else q["branches"],
        "default_next": q.get("default_next"),
    }


class DefinitionError(Exception):
    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


# ------------------------------------------------------------------------------------ validation


def _successors(q: Question) -> list[str]:
    nxt = [b.goto for b in q.branches]
    if q.default_next:
        nxt.append(q.default_next)
    return nxt


def validate_definition(raw: dict) -> Definition:
    """Parse and check a tree. Raises DefinitionError listing every problem found."""
    try:
        d = Definition.model_validate(raw)
    except ValidationError as exc:
        raise DefinitionError([f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()]) from exc

    errors: list[str] = []
    qs = d.by_id()
    if len(qs) != len(d.questions):
        errors.append("Duplicate question ids")
    if d.start not in qs:
        errors.append(f"start '{d.start}' is not a question")

    for q in d.questions:
        if q.type in ("single_choice", "multi_choice"):
            values = [o.value for o in q.options]
            if len(values) < 2:
                errors.append(f"{q.id}: choice questions need at least 2 options")
            if len(set(values)) != len(values):
                errors.append(f"{q.id}: duplicate option values")
        elif q.options:
            errors.append(f"{q.id}: only choice questions can have options")
        for target in _successors(q):
            if target not in qs:
                errors.append(f"{q.id}: points to unknown question '{target}'")
    if errors:
        raise DefinitionError(errors)

    # Cycles (would loop forever) via DFS colouring.
    WHITE, GREY, BLACK = 0, 1, 2
    colour = {qid: WHITE for qid in qs}

    def dfs(qid: str, path: list[str]) -> None:
        colour[qid] = GREY
        for nxt in _successors(qs[qid]):
            if colour[nxt] == GREY:
                errors.append(f"Circular branch: {' -> '.join(path + [qid, nxt])}")
            elif colour[nxt] == WHITE:
                dfs(nxt, path + [qid])
        colour[qid] = BLACK

    dfs(d.start, [])
    unreachable = [qid for qid, c in colour.items() if c == WHITE]
    if unreachable:
        errors.append(f"Unreachable questions: {', '.join(unreachable)}")
    if errors:
        raise DefinitionError(errors)

    # With no cycles every path ends, but make sure at least one question actually ends the flow.
    if not any(q.default_next is None for q in d.questions):
        errors.append("No question ends the questionnaire (set default_next to null on the last one)")

    # Conditions may only reference questions that are always asked *before* this point on
    # some path (ancestors), use valid option values and not contradict themselves.
    ancestors = _ancestors(d)
    for q in d.questions:
        conds = [(f"{q.id}.show_if", q.show_if)] if q.show_if else []
        conds += [(f"{q.id}.branches[{i}]", b.when) for i, b in enumerate(q.branches)]
        for label, cond in conds:
            errors.extend(_check_condition(label, cond, q, qs, ancestors[q.id], is_show_if=label.endswith("show_if")))
    if errors:
        raise DefinitionError(errors)
    return d


def _ancestors(d: Definition) -> dict[str, set[str]]:
    qs = d.by_id()
    preds: dict[str, set[str]] = {qid: set() for qid in qs}
    for q in d.questions:
        for nxt in _successors(q):
            preds[nxt].add(q.id)
    memo: dict[str, set[str]] = {}

    def anc(qid: str) -> set[str]:
        if qid not in memo:
            memo[qid] = set()
            result: set[str] = set()
            for p in preds[qid]:
                result |= {p} | anc(p)
            memo[qid] = result
        return memo[qid]

    return {qid: anc(qid) for qid in qs}


def _check_condition(label: str, cond: Condition, owner: Question, qs: dict[str, Question],
                     ancestors: set[str], is_show_if: bool) -> list[str]:
    errors: list[str] = []
    allowed = ancestors if is_show_if else ancestors | {owner.id}
    for leaf in cond.leaves():
        ref = qs.get(leaf.question)
        if ref is None:
            errors.append(f"{label}: references unknown question '{leaf.question}'")
            continue
        if leaf.question not in allowed:
            errors.append(f"{label}: '{leaf.question}' is not asked before this point")
            continue
        if leaf.op == "answered":
            continue
        if ref.type in ("single_choice", "multi_choice"):
            if leaf.op in ("gte", "lte"):
                errors.append(f"{label}: operator '{leaf.op}' is not valid for choice question '{ref.id}'")
                continue
            values = leaf.value if isinstance(leaf.value, list) else [leaf.value]
            options = {o.value for o in ref.options}
            bad = [v for v in values if v not in options]
            if bad:
                errors.append(f"{label}: {bad} not an option of '{ref.id}'")
            if leaf.op in ("in", "not_in") and not isinstance(leaf.value, list):
                errors.append(f"{label}: operator '{leaf.op}' needs a list value")
            if leaf.op == "contains" and ref.type != "multi_choice":
                errors.append(f"{label}: 'contains' only applies to multi_choice")
        elif ref.type == "number":
            if leaf.op not in ("eq", "neq", "gte", "lte") or not isinstance(leaf.value, int | float):
                errors.append(f"{label}: number question '{ref.id}' needs eq/neq/gte/lte with a numeric value")
        elif ref.type == "text" and leaf.op not in ("eq", "neq"):
            errors.append(f"{label}: text question '{ref.id}' supports eq/neq/answered only")
    # Detectable contradiction: all-of with two different required values for one single choice.
    if cond.all:
        required: dict[str, set] = {}
        for c in cond.all:
            if c.question and c.op == "eq":
                required.setdefault(c.question, set()).add(str(c.value))
        for qid, vals in required.items():
            if len(vals) > 1 and qs.get(qid) and qs[qid].type == "single_choice":
                errors.append(f"{label}: requires '{qid}' to equal {sorted(vals)} at once (never true)")
    return errors


# ------------------------------------------------------------------------------------ evaluation


def evaluate(cond: Condition, answers: dict[str, Any]) -> bool:
    if cond.all is not None:
        return all(evaluate(c, answers) for c in cond.all)
    if cond.any is not None:
        return any(evaluate(c, answers) for c in cond.any)
    if cond.question not in answers:
        return False  # unanswered/skipped never satisfies a rule
    actual = answers[cond.question]
    v = cond.value
    match cond.op:
        case "answered":
            return actual not in (None, "", [])
        case "eq":
            return actual == v
        case "neq":
            return actual != v
        case "in":
            return actual in v
        case "not_in":
            return actual not in v
        case "contains":
            return isinstance(actual, list) and v in actual
        case "gte":
            return isinstance(actual, int | float) and actual >= v
        case "lte":
            return isinstance(actual, int | float) and actual <= v
    return False


def _follow(q: Question, answers: dict[str, Any]) -> str | None:
    for b in q.branches:
        if evaluate(b.when, answers):
            return b.goto
    return q.default_next


def walk(d: Definition, answers: dict[str, Any]) -> tuple[str | None, list[str]]:
    """Replay the tree from the start over the answers.

    Returns (next question to ask or None when complete, ids on the active path).
    """
    qs = d.by_id()
    current: str | None = d.start
    path: list[str] = []
    for _ in range(len(qs) + 1):  # DAG guarantees termination; the bound is belt-and-braces
        if current is None:
            return None, path
        q = qs[current]
        if q.show_if is not None and not evaluate(q.show_if, answers):
            current = q.default_next
            continue
        if q.id not in answers:
            return q.id, path
        path.append(q.id)
        current = _follow(q, answers)
    raise RuntimeError("Questionnaire did not terminate")


def coerce_answer(q: Question, value: Any) -> Any:
    """Server-side validation of a submitted answer against the question type."""
    if value in (None, "", []):
        if q.required:
            raise ValueError("An answer is required")
        return None
    if q.type == "single_choice":
        if value not in {o.value for o in q.options}:
            raise ValueError("Pick one of the listed options")
        return value
    if q.type == "multi_choice":
        if not isinstance(value, list) or not value:
            raise ValueError("Pick at least one option")
        options = {o.value for o in q.options}
        if any(v not in options for v in value):
            raise ValueError("Pick only listed options")
        return sorted(set(value), key=[o.value for o in q.options].index)
    if q.type == "number":
        try:
            num = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError("Enter a number") from exc
        if (q.min is not None and num < q.min) or (q.max is not None and num > q.max):
            raise ValueError(f"Enter a number between {q.min} and {q.max}")
        return int(num) if num.is_integer() else num
    text = str(value).strip()
    if len(text) > 1000:
        raise ValueError("Answer is too long")
    return text


DEFAULT_DEFINITION: dict = {
    "start": "competitive_exam",
    "completion_message": "Thanks! Your mentor will use this to plan your first week.",
    "questions": [
        {
            "id": "competitive_exam",
            "text": "Are you preparing for a competitive examination?",
            "type": "single_choice",
            "options": [{"value": "yes", "label": "Yes"}, {"value": "no", "label": "No"}],
            "branches": [{"when": {"question": "competitive_exam", "op": "eq", "value": "yes"}, "goto": "which_exam"}],
            "default_next": "interests",
        },
        {
            "id": "which_exam",
            "text": "Which examination are you preparing for?",
            "type": "single_choice",
            "options": [
                {"value": "jee", "label": "JEE"},
                {"value": "neet", "label": "NEET"},
                {"value": "cuet", "label": "CUET"},
                {"value": "olympiad", "label": "Olympiads"},
                {"value": "other", "label": "Other"},
            ],
            "show_if": {"question": "competitive_exam", "op": "eq", "value": "yes"},
            "default_next": "exam_hours",
        },
        {
            "id": "exam_hours",
            "text": "How many hours a week do you currently spend on exam preparation?",
            "type": "number",
            "min": 0,
            "max": 80,
            "show_if": {"question": "competitive_exam", "op": "eq", "value": "yes"},
            "branches": [{"when": {"question": "exam_hours", "op": "gte", "value": 25}, "goto": "coaching"}],
            "default_next": "study_time",
        },
        {
            "id": "coaching",
            "text": "Do you attend a coaching institute?",
            "type": "single_choice",
            "options": [{"value": "yes", "label": "Yes"}, {"value": "no", "label": "No"}],
            "show_if": {"question": "competitive_exam", "op": "eq", "value": "yes"},
            "default_next": "study_time",
        },
        {
            "id": "interests",
            "text": "Which areas would you like to grow in?",
            "type": "multi_choice",
            "options": [
                {"value": "entrepreneurship", "label": "Starting a business"},
                {"value": "communication", "label": "Communication & public speaking"},
                {"value": "fitness", "label": "Health & fitness"},
                {"value": "creativity", "label": "Arts & creativity"},
            ],
            "branches": [
                {"when": {"question": "interests", "op": "contains", "value": "entrepreneurship"}, "goto": "business_idea"}
            ],
            "default_next": "study_time",
        },
        {
            "id": "business_idea",
            "text": "Do you already have a business idea you'd like to try?",
            "type": "text",
            "required": False,
            "default_next": "study_time",
        },
        {
            "id": "study_time",
            "text": "When do you usually study?",
            "type": "single_choice",
            "options": [
                {"value": "morning", "label": "Morning"},
                {"value": "afternoon", "label": "Afternoon"},
                {"value": "evening", "label": "Evening"},
            ],
            "default_next": None,
        },
    ],
}
