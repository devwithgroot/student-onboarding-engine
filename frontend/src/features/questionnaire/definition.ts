import type { Condition, Question, QuestionnaireDefinition } from "../../types/api";

type Obj = Record<string, unknown>;

const isObj = (v: unknown): v is Obj => typeof v === "object" && v !== null && !Array.isArray(v);
const list = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);
const str = (v: unknown): string => (typeof v === "string" ? v : "");
const EMPTY_CONDITION: Condition = { question: "", op: "eq" };

/**
 * Optional fields may be absent in a stored definition (the seeded one omits most of them).
 * Everything that renders a definition goes through here first, so components can rely on the
 * `QuestionnaireDefinition` type. Defaults match the backend's `normalize_definition`.
 */
export function normalizeDefinition(raw: unknown): QuestionnaireDefinition {
  const d = isObj(raw) ? raw : {};
  return {
    ...d,
    start: str(d.start),
    questions: list(d.questions)
      .filter(isObj)
      .map(
        (q) =>
          ({
            ...q,
            id: str(q.id),
            text: str(q.text),
            required: q.required ?? true,
            options: list(q.options).filter(isObj).map((o) => ({ ...o, value: str(o.value), label: str(o.label) })),
            branches: list(q.branches).filter(isObj).map((b) => ({
              ...b,
              when: isObj(b.when) ? b.when : EMPTY_CONDITION,
              goto: str(b.goto),
            })),
            default_next: q.default_next ?? null,
          }) as Question,
      ),
  };
}

/**
 * Checks hand-typed JSON for problems that would otherwise be silently "repaired" by
 * normalizing. Rule errors (loops, unknown questions...) are left to the server's validator.
 */
export function shapeError(raw: unknown): string | null {
  if (!isObj(raw)) return "The questionnaire must be an object";
  if (!Array.isArray(raw.questions)) return '"questions" must be a list';
  for (const [i, q] of raw.questions.entries()) {
    const at = `questions[${i}]`;
    if (!isObj(q)) return `${at} must be an object`;
    if (typeof q.id !== "string") return `${at}.id must be text`;
    if (q.text != null && typeof q.text !== "string") return `${at}.text must be text`;
    for (const key of ["options", "branches"] as const) {
      const items = q[key];
      if (items == null) continue;
      if (!Array.isArray(items)) return `${at}.${key} must be a list`;
      if (!items.every(isObj)) return `${at}.${key} must only contain objects`;
    }
    if (list(q.options).some((o) => typeof (o as Obj).value !== "string" || typeof (o as Obj).label !== "string"))
      return `${at}.options need a text value and label`;
    if (list(q.branches).some((b) => !isObj((b as Obj).when) || typeof (b as Obj).goto !== "string"))
      return `${at}.branches need "when" and "goto"`;
    if (q.show_if != null && !isObj(q.show_if)) return `${at}.show_if must be a condition`;
  }
  return null;
}
