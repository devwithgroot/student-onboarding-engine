import { inputClass } from "../../components/ui";
import type { Condition, Question } from "../../types/api";

const OPS: { value: NonNullable<Condition["op"]>; label: string }[] = [
  { value: "eq", label: "is" },
  { value: "neq", label: "is not" },
  { value: "contains", label: "includes (multi)" },
  { value: "in", label: "is one of" },
  { value: "not_in", label: "is none of" },
  { value: "gte", label: "≥" },
  { value: "lte", label: "≤" },
  { value: "answered", label: "was answered" },
];

/** Edits a single {question, op, value} condition. Compound (all/any) conditions are edited in JSON. */
export function ConditionEditor({ value, onChange, questions, label }: {
  value: Condition;
  onChange: (c: Condition) => void;
  questions: Question[];
  label: string;
}) {
  if (value.all || value.any) {
    return <div className="text-xs text-slate-500">Compound condition ({value.all ? "all of" : "any of"}). Edit it in the JSON tab.</div>;
  }
  const ref = questions.find((q) => q.id === value.question);
  const isChoice = ref && (ref.type === "single_choice" || ref.type === "multi_choice");
  const listOp = value.op === "in" || value.op === "not_in";

  return (
    <div className="flex flex-wrap items-center gap-1.5" aria-label={label}>
      <select aria-label={`${label} question`} className={`${inputClass} w-auto`} value={value.question ?? ""}
        onChange={(e) => onChange({ question: e.target.value, op: value.op ?? "eq", value: undefined })}>
        <option value="">— question —</option>
        {questions.map((q) => (
          <option key={q.id} value={q.id}>{q.id}</option>
        ))}
      </select>
      <select aria-label={`${label} operator`} className={`${inputClass} w-auto`} value={value.op ?? "eq"}
        onChange={(e) => onChange({ ...value, op: e.target.value as Condition["op"], value: undefined })}>
        {OPS.map((o) => (
          <option key={o.value} value={o.value}>{o.label}</option>
        ))}
      </select>
      {value.op !== "answered" &&
        (isChoice && !listOp ? (
          <select aria-label={`${label} value`} className={`${inputClass} w-auto`} value={String(value.value ?? "")}
            onChange={(e) => onChange({ ...value, value: e.target.value })}>
            <option value="">— option —</option>
            {ref!.options.map((o) => (
              <option key={o.value} value={o.value}>{o.label}</option>
            ))}
          </select>
        ) : listOp ? (
          <input aria-label={`${label} values`} className={`${inputClass} w-48`} placeholder="a, b, c"
            value={Array.isArray(value.value) ? value.value.join(", ") : ""}
            onChange={(e) => onChange({ ...value, value: e.target.value.split(",").map((s) => s.trim()).filter(Boolean) })} />
        ) : (
          <input aria-label={`${label} value`} className={`${inputClass} w-32`}
            type={ref?.type === "number" ? "number" : "text"}
            value={value.value === undefined || value.value === null ? "" : String(value.value)}
            onChange={(e) => onChange({ ...value, value: ref?.type === "number" ? Number(e.target.value) : e.target.value })} />
        ))}
    </div>
  );
}
