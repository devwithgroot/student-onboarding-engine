import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Badge, Button, Card, ConfirmDialog, ErrorBox, Field, inputClass, Loading } from "../../components/ui";
import { api } from "../../services/api";
import type { QuestionnaireDefinition, QuestionnaireVersion } from "../../types/api";
import { fmtDateTime } from "../../utils/format";
import { normalizeDefinition, shapeError } from "./definition";
import { QuestionCard } from "./QuestionCard";

export function QuestionnairePage() {
  const qc = useQueryClient();
  const versions = useQuery({ queryKey: ["questionnaires"], queryFn: () => api.get<QuestionnaireVersion[]>("/api/admin/questionnaires") });
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [title, setTitle] = useState("");
  const [def, setDef] = useState<QuestionnaireDefinition | null>(null);
  const [tab, setTab] = useState<"visual" | "json">("visual");
  const [jsonText, setJsonText] = useState("");
  const [jsonError, setJsonError] = useState<string | null>(null);
  const [errors, setErrors] = useState<string[]>([]);
  const [confirmPublish, setConfirmPublish] = useState(false);
  const [newId, setNewId] = useState("");

  const list = versions.data ?? [];
  const selected = list.find((v) => v.id === selectedId) ?? list.find((v) => v.status === "draft") ?? list.find((v) => v.status === "published");
  const isDraft = selected?.status === "draft";

  useEffect(() => {
    if (selected) {
      setTitle(selected.title);
      const definition = normalizeDefinition(selected.definition);
      setDef(definition);
      setJsonText(JSON.stringify(definition, null, 2));
      setJsonError(null);
      setErrors([]);
    }
  }, [selected?.id, selected?.updated_at]); // eslint-disable-line react-hooks/exhaustive-deps

  // Live server-side validation (the same validator used when publishing).
  useEffect(() => {
    if (!def || !isDraft) return;
    const t = setTimeout(() => {
      api.post<{ errors: string[] }>("/api/admin/questionnaires/validate", { title: title || "draft", definition: def })
        .then((r) => setErrors(r.errors))
        .catch(() => undefined);
    }, 400);
    return () => clearTimeout(t);
  }, [def, title, isDraft]);

  const createDraft = useMutation({
    mutationFn: () => api.post<QuestionnaireVersion>("/api/admin/questionnaires/drafts"),
    onSuccess: (v) => {
      setSelectedId(v.id);
      qc.invalidateQueries({ queryKey: ["questionnaires"] });
    },
  });
  const saveDraft = useMutation({
    mutationFn: () => api.put<QuestionnaireVersion>(`/api/admin/questionnaires/${selected!.id}`, { title, definition: def }),
    onSuccess: (v) => {
      setErrors(v.errors ?? []);
      qc.invalidateQueries({ queryKey: ["questionnaires"] });
    },
  });
  const publish = useMutation({
    mutationFn: async () => {
      await api.put(`/api/admin/questionnaires/${selected!.id}`, { title, definition: def });
      return api.post<QuestionnaireVersion>(`/api/admin/questionnaires/${selected!.id}/publish`);
    },
    onSuccess: () => {
      setConfirmPublish(false);
      qc.invalidateQueries({ queryKey: ["questionnaires"] });
    },
  });

  if (versions.isLoading) return <Loading />;
  if (versions.error) return <ErrorBox error={versions.error} onRetry={versions.refetch} />;
  if (!selected || !def) return <Loading />;

  const updateQ = (i: number, q: QuestionnaireDefinition["questions"][number]) =>
    setDef({ ...def, questions: def.questions.map((x, j) => (j === i ? q : x)) });
  const move = (i: number, d: number) => {
    const qs = [...def.questions];
    const j = i + d;
    if (j < 0 || j >= qs.length) return;
    [qs[i], qs[j]] = [qs[j], qs[i]];
    setDef({ ...def, questions: qs });
  };

  return (
    <div className="max-w-5xl space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">Onboarding questionnaire</h1>
          <p className="text-sm text-slate-500">
            Rule-based: the next question is chosen by these rules only, the same way every time. Students already answering keep the version they
            started with.
          </p>
        </div>
        {!list.some((v) => v.status === "draft") && (
          <Button variant="primary" loading={createDraft.isPending} onClick={() => createDraft.mutate()}>
            Edit (create draft)
          </Button>
        )}
      </div>

      <div className="flex flex-wrap gap-2">
        {list.map((v) => (
          <button key={v.id} onClick={() => setSelectedId(v.id)}
            className={`rounded-md border px-3 py-1.5 text-sm ${v.id === selected.id ? "border-indigo-500 bg-indigo-50" : "border-slate-200 bg-white"}`}>
            v{v.version} <Badge tone={v.status === "published" ? "green" : v.status === "draft" ? "amber" : "gray"}>{v.status}</Badge>
          </button>
        ))}
      </div>

      <Card
        title={isDraft ? `Draft v${selected.version}` : `v${selected.version} (${selected.status}, read-only)`}
        actions={
          isDraft && (
            <>
              <Button size="sm" disabled={jsonError !== null} loading={saveDraft.isPending} onClick={() => saveDraft.mutate()}>Save draft</Button>
              <Button size="sm" variant="primary" disabled={errors.length > 0 || jsonError !== null} onClick={() => setConfirmPublish(true)}>Publish</Button>
            </>
          )
        }
      >
        <div className="mb-4 grid gap-3 sm:grid-cols-3">
          <Field label="Title" htmlFor="q-title">
            <input id="q-title" disabled={!isDraft} className={inputClass} value={title} onChange={(e) => setTitle(e.target.value)} />
          </Field>
          <Field label="First question" htmlFor="q-start">
            <select id="q-start" disabled={!isDraft} className={inputClass} value={def.start} onChange={(e) => setDef({ ...def, start: e.target.value })}>
              {def.questions.map((q) => <option key={q.id}>{q.id}</option>)}
            </select>
          </Field>
          <Field label="Completion message" htmlFor="q-done">
            <input id="q-done" disabled={!isDraft} className={inputClass} value={def.completion_message ?? ""} onChange={(e) => setDef({ ...def, completion_message: e.target.value })} />
          </Field>
        </div>
        {selected.published_at && <p className="mb-3 text-xs text-slate-500">Published {fmtDateTime(selected.published_at)}</p>}

        {isDraft && (
          <div className={`mb-4 rounded-md p-3 text-sm ${errors.length ? "bg-rose-50 text-rose-800" : "bg-emerald-50 text-emerald-800"}`} role="status">
            {errors.length ? (
              <>
                <strong>Cannot publish yet:</strong>
                <ul className="ml-5 list-disc">{errors.map((e) => <li key={e}>{e}</li>)}</ul>
              </>
            ) : (
              "Valid: no broken references, loops, unreachable questions or contradictory rules."
            )}
          </div>
        )}

        <div className="mb-3 inline-flex overflow-hidden rounded-md border border-slate-300 text-sm">
          {(["visual", "json"] as const).map((t) => (
            <button key={t} className={`px-3 py-1 ${tab === t ? "bg-indigo-600 text-white" : "bg-white"}`}
              onClick={() => {
                if (t === "json") setJsonText(JSON.stringify(def, null, 2));
                setJsonError(null);
                setTab(t);
              }}>
              {t === "visual" ? "Editor" : "JSON"}
            </button>
          ))}
        </div>

        {tab === "visual" ? (
          <div className="space-y-3">
            {def.questions.map((q, i) => (
              <QuestionCard key={q.id + i} q={q} index={i} all={def.questions} readOnly={!isDraft}
                onChange={(nq) => updateQ(i, nq)} onMove={(d) => move(i, d)}
                onRemove={() => setDef({ ...def, questions: def.questions.filter((_, j) => j !== i) })} />
            ))}
            {isDraft && (
              <div className="flex gap-2">
                <input aria-label="New question id" className={`${inputClass} max-w-xs`} placeholder="new_question_id" value={newId}
                  onChange={(e) => setNewId(e.target.value.toLowerCase().replace(/[^a-z0-9_]/g, "_"))} />
                <Button disabled={!/^[a-z][a-z0-9_]*$/.test(newId) || def.questions.some((q) => q.id === newId)}
                  onClick={() => {
                    setDef({ ...def, questions: [...def.questions, { id: newId, text: "New question?", type: "single_choice",
                      options: [{ value: "yes", label: "Yes" }, { value: "no", label: "No" }], branches: [], default_next: null }] });
                    setNewId("");
                  }}>
                  + Add question
                </Button>
              </div>
            )}
          </div>
        ) : (
          <div className="space-y-2">
            <textarea aria-label="Questionnaire JSON" readOnly={!isDraft} rows={24} className={`${inputClass} font-mono text-xs`} value={jsonText}
              onChange={(e) => {
                setJsonText(e.target.value);
                try {
                  const parsed: unknown = JSON.parse(e.target.value);
                  const problem = shapeError(parsed);
                  setJsonError(problem);
                  if (!problem) setDef(normalizeDefinition(parsed));
                } catch (err) {
                  setJsonError(`JSON syntax: ${(err as Error).message}`);
                }
              }} />
            {jsonError && <p className="text-xs text-rose-600">{jsonError}</p>}
          </div>
        )}
        {saveDraft.error ? <ErrorBox error={saveDraft.error} /> : null}
      </Card>
      <ConfirmDialog
        open={confirmPublish}
        title={`Publish v${selected.version}?`}
        message="New students will get this version on first login. Students mid-questionnaire keep their current version. The previous version is archived."
        confirmLabel="Publish"
        loading={publish.isPending}
        error={publish.error}
        onConfirm={() => publish.mutate()}
        onCancel={() => setConfirmPublish(false)}
      />
    </div>
  );
}
