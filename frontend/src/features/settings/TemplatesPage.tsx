import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Badge, Button, Card, ErrorBox, Field, inputClass, Loading } from "../../components/ui";
import { api } from "../../services/api";
import type { Template } from "../../types/api";
import { fmtDateTime, humanize } from "../../utils/format";

function TemplateEditor({ t, placeholders }: { t: Template; placeholders: string[] }) {
  const qc = useQueryClient();
  const [subject, setSubject] = useState(t.subject);
  const [body, setBody] = useState(t.body);
  const dirty = subject !== t.subject || body !== t.body;
  const save = useMutation({
    mutationFn: () => api.put(`/api/admin/config/templates/${t.key}`, { subject, body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["templates"] }),
  });
  return (
    <Card
      title={humanize(t.key)}
      actions={
        <>
          {dirty && <Badge tone="amber">unsaved</Badge>}
          <Button size="sm" variant="primary" disabled={!dirty} loading={save.isPending} onClick={() => save.mutate()}>
            Save
          </Button>
        </>
      }
    >
      <p className="mb-3 text-xs text-slate-500">
        {t.description} Last changed {fmtDateTime(t.updated_at)}
        {t.updated_by ? ` by ${t.updated_by}` : ""}.
      </p>
      <div className="space-y-3">
        <Field label="Subject (email)" htmlFor={`s-${t.key}`}>
          <input id={`s-${t.key}`} className={inputClass} value={subject} onChange={(e) => setSubject(e.target.value)} />
        </Field>
        <Field label="Message" htmlFor={`b-${t.key}`} hint={`Placeholders: ${placeholders.map((p) => `{${p}}`).join(" ")}`}>
          <textarea id={`b-${t.key}`} rows={3} className={inputClass} value={body} onChange={(e) => setBody(e.target.value)} />
        </Field>
        {save.error ? <ErrorBox error={save.error} /> : null}
      </div>
    </Card>
  );
}

export function TemplatesPage() {
  const { data, error, isLoading, refetch } = useQuery({
    queryKey: ["templates"],
    queryFn: () => api.get<{ placeholders: string[]; items: Template[] }>("/api/admin/config/templates"),
  });
  if (isLoading) return <Loading />;
  if (error || !data) return <ErrorBox error={error} onRetry={refetch} />;
  return (
    <div className="max-w-4xl space-y-4">
      <div>
        <h1 className="text-xl font-semibold">Message templates</h1>
        <p className="text-sm text-slate-500">Edits apply to messages created after saving. Unknown placeholders are rejected so a typo can't break a send.</p>
      </div>
      {data.items.map((t) => (
        <TemplateEditor key={`${t.key}-${t.updated_at}`} t={t} placeholders={data.placeholders} />
      ))}
    </div>
  );
}
