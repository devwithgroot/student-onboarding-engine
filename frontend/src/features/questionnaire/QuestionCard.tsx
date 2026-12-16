import { Button, Field, inputClass } from "../../components/ui";
import type { Question } from "../../types/api";
import { ConditionEditor } from "./ConditionEditor";

export function QuestionCard({ q, index, all, onChange, onRemove, onMove, readOnly }: {
  q: Question;
  index: number;
  all: Question[];
  onChange: (q: Question) => void;
  onRemove: () => void;
  onMove: (delta: number) => void;
  readOnly: boolean;
}) {
  const others = all.filter((o) => o.id !== q.id);
  const isChoice = q.type === "single_choice" || q.type === "multi_choice";
  return (
    <fieldset disabled={readOnly} className="space-y-3 rounded-lg border border-slate-200 bg-white p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <legend className="text-sm font-semibold">
          {index + 1}. <code className="rounded bg-slate-100 px-1">{q.id}</code>
        </legend>
        {!readOnly && (
          <div className="flex gap-1">
            <Button size="sm" variant="ghost" onClick={() => onMove(-1)} aria-label="Move up">↑</Button>
            <Button size="sm" variant="ghost" onClick={() => onMove(1)} aria-label="Move down">↓</Button>
            <Button size="sm" variant="ghost" onClick={onRemove}>Remove</Button>
          </div>
        )}
      </div>
      <div className="grid gap-3 sm:grid-cols-[1fr,12rem]">
        <Field label="Question text" htmlFor={`t-${q.id}`}>
          <input id={`t-${q.id}`} className={inputClass} value={q.text} onChange={(e) => onChange({ ...q, text: e.target.value })} />
        </Field>
        <Field label="Answer type" htmlFor={`ty-${q.id}`}>
          <select id={`ty-${q.id}`} className={inputClass} value={q.type}
            onChange={(e) => onChange({ ...q, type: e.target.value as Question["type"], options: e.target.value.includes("choice") ? q.options : [] })}>
            <option value="single_choice">Single choice</option>
            <option value="multi_choice">Multiple choice</option>
            <option value="number">Number</option>
            <option value="text">Free text</option>
          </select>
        </Field>
      </div>
      {isChoice && (
        <div className="space-y-1.5">
          <div className="text-sm font-medium text-slate-700">Options</div>
          {q.options.map((o, i) => (
            <div key={i} className="flex gap-2">
              <input aria-label="Option value" className={`${inputClass} w-40`} placeholder="value" value={o.value}
                onChange={(e) => onChange({ ...q, options: q.options.map((x, j) => (j === i ? { ...x, value: e.target.value } : x)) })} />
              <input aria-label="Option label" className={inputClass} placeholder="label shown to student" value={o.label}
                onChange={(e) => onChange({ ...q, options: q.options.map((x, j) => (j === i ? { ...x, label: e.target.value } : x)) })} />
              {!readOnly && <Button size="sm" variant="ghost" onClick={() => onChange({ ...q, options: q.options.filter((_, j) => j !== i) })}>✕</Button>}
            </div>
          ))}
          {!readOnly && <Button size="sm" onClick={() => onChange({ ...q, options: [...q.options, { value: "", label: "" }] })}>+ Option</Button>}
        </div>
      )}
      {q.type === "number" && (
        <div className="flex gap-3">
          <Field label="Min" htmlFor={`min-${q.id}`}>
            <input id={`min-${q.id}`} type="number" className={`${inputClass} w-28`} value={q.min ?? ""} onChange={(e) => onChange({ ...q, min: e.target.value === "" ? null : Number(e.target.value) })} />
          </Field>
          <Field label="Max" htmlFor={`max-${q.id}`}>
            <input id={`max-${q.id}`} type="number" className={`${inputClass} w-28`} value={q.max ?? ""} onChange={(e) => onChange({ ...q, max: e.target.value === "" ? null : Number(e.target.value) })} />
          </Field>
        </div>
      )}
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={q.required ?? true} onChange={(e) => onChange({ ...q, required: e.target.checked })} /> Required
      </label>

      <div className="space-y-1.5 rounded-md bg-slate-50 p-3">
        <div className="text-sm font-medium text-slate-700">Only show if (safety guard against contradictions)</div>
        {q.show_if ? (
          <div className="flex flex-wrap items-center gap-2">
            <ConditionEditor label="Show if" value={q.show_if} questions={others} onChange={(c) => onChange({ ...q, show_if: c })} />
            {!readOnly && <Button size="sm" variant="ghost" onClick={() => onChange({ ...q, show_if: null })}>✕</Button>}
          </div>
        ) : (
          !readOnly && <Button size="sm" onClick={() => onChange({ ...q, show_if: { question: "", op: "eq" } })}>+ Add condition</Button>
        )}
      </div>

      <div className="space-y-1.5 rounded-md bg-slate-50 p-3">
        <div className="text-sm font-medium text-slate-700">After answering (first matching rule wins)</div>
        {q.branches.map((b, i) => (
          <div key={i} className="flex flex-wrap items-center gap-2 text-sm">
            <span className="text-slate-500">If</span>
            <ConditionEditor label={`Rule ${i + 1}`} value={b.when} questions={all}
              onChange={(c) => onChange({ ...q, branches: q.branches.map((x, j) => (j === i ? { ...x, when: c } : x)) })} />
            <span className="text-slate-500">go to</span>
            <select aria-label={`Rule ${i + 1} target`} className={`${inputClass} w-auto`} value={b.goto}
              onChange={(e) => onChange({ ...q, branches: q.branches.map((x, j) => (j === i ? { ...x, goto: e.target.value } : x)) })}>
              <option value="">—</option>
              {others.map((o) => <option key={o.id} value={o.id}>{o.id}</option>)}
            </select>
            {!readOnly && <Button size="sm" variant="ghost" onClick={() => onChange({ ...q, branches: q.branches.filter((_, j) => j !== i) })}>✕</Button>}
          </div>
        ))}
        {!readOnly && (
          <Button size="sm" onClick={() => onChange({ ...q, branches: [...q.branches, { when: { question: q.id, op: "eq" }, goto: "" }] })}>
            + Add rule
          </Button>
        )}
        <div className="flex items-center gap-2 text-sm">
          <span className="text-slate-500">Otherwise go to</span>
          <select aria-label="Default next" className={`${inputClass} w-auto`} value={q.default_next ?? ""}
            onChange={(e) => onChange({ ...q, default_next: e.target.value || null })}>
            <option value="">End of questionnaire</option>
            {others.map((o) => <option key={o.id} value={o.id}>{o.id}</option>)}
          </select>
        </div>
      </div>
    </fieldset>
  );
}
