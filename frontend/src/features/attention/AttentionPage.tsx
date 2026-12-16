import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { SeverityBadge } from "../../components/badges";
import { Badge, Button, Card, Empty, ErrorBox, Field, inputClass, Loading, Modal } from "../../components/ui";
import { api } from "../../services/api";
import type { AttentionItem } from "../../types/api";
import { fmtDateTime, humanize } from "../../utils/format";

const KIND_FILTERS = ["all", "escalation", "invalid_contact", "bounced_email", "retries_exhausted", "notification_failed", "stuck_student", "engagement_inactivity", "unmatched_payment", "job_failed"];

export function AttentionPage() {
  const qc = useQueryClient();
  const [status, setStatus] = useState<"open" | "resolved">("open");
  const [kind, setKind] = useState("all");
  const [resolving, setResolving] = useState<AttentionItem | null>(null);
  const [note, setNote] = useState("");
  const { data, error, isLoading, refetch } = useQuery({
    queryKey: ["attention", status],
    queryFn: () => api.get<AttentionItem[]>(`/api/admin/attention?status=${status}`),
    refetchInterval: 4000,
  });
  const resolve = useMutation({
    mutationFn: () => api.post(`/api/admin/attention/${resolving!.id}/resolve`, { note }),
    onSuccess: () => {
      setResolving(null);
      setNote("");
      qc.invalidateQueries();
    },
  });
  const items = (data ?? []).filter((i) => kind === "all" || i.kind === kind);

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold">Needs attention</h1>
        <p className="text-sm text-slate-500">Failed sends, bad contact details, escalations and stuck students. Nothing fails silently: it lands here.</p>
      </div>
      <div className="flex flex-wrap gap-2">
        <div className="inline-flex overflow-hidden rounded-md border border-slate-300">
          {(["open", "resolved"] as const).map((s) => (
            <button key={s} onClick={() => setStatus(s)} className={`px-3 py-1.5 text-sm ${status === s ? "bg-indigo-600 text-white" : "bg-white"}`}>
              {humanize(s)}
            </button>
          ))}
        </div>
        <select aria-label="Kind" className={`${inputClass} max-w-[14rem]`} value={kind} onChange={(e) => setKind(e.target.value)}>
          {KIND_FILTERS.map((k) => (
            <option key={k} value={k}>
              {k === "all" ? "All kinds" : humanize(k)}
            </option>
          ))}
        </select>
      </div>
      <Card>
        {isLoading ? (
          <Loading />
        ) : error ? (
          <ErrorBox error={error} onRetry={refetch} />
        ) : !items.length ? (
          <Empty>{status === "open" ? "All clear. Nothing needs attention." : "No resolved items yet."}</Empty>
        ) : (
          <ul className="divide-y divide-slate-100">
            {items.map((i, idx) => (
              <li key={i.id ?? `computed-${idx}`} className="space-y-1 py-3 text-sm">
                <div className="flex flex-wrap items-center gap-2">
                  <SeverityBadge severity={i.severity} />
                  <Badge tone="gray">{humanize(i.kind)}</Badge>
                  <span className="font-medium">{i.title}</span>
                  {i.enrollment_id && (
                    <Link className="text-indigo-600 hover:underline" to={`/students/${i.enrollment_id}`}>
                      {i.student_name} ({i.enrollment_ref})
                    </Link>
                  )}
                  <span className="text-xs text-slate-400">since {fmtDateTime(i.created_at)}</span>
                </div>
                <div className="text-slate-600">{i.detail}</div>
                {i.suggested_action && <div className="text-xs text-indigo-800">→ {i.suggested_action}</div>}
                {i.status === "resolved" && (
                  <div className="text-xs text-emerald-700">
                    Resolved by {i.resolved_by} {fmtDateTime(i.resolved_at)}: {i.resolution_note}
                  </div>
                )}
                {i.status === "open" &&
                  (i.computed ? (
                    <div className="text-xs text-slate-400">Clears automatically when the student moves to the next stage.</div>
                  ) : (
                    <Button size="sm" onClick={() => setResolving(i)}>
                      Mark resolved
                    </Button>
                  ))}
              </li>
            ))}
          </ul>
        )}
      </Card>
      <Modal
        open={resolving !== null}
        title="Resolve item"
        onClose={() => setResolving(null)}
        footer={
          <>
            <Button onClick={() => setResolving(null)}>Cancel</Button>
            <Button variant="primary" disabled={note.trim().length < 3} loading={resolve.isPending} onClick={() => resolve.mutate()}>
              Resolve
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          <p className="text-sm text-slate-600">{resolving?.title}</p>
          <Field label="What did you do?" htmlFor="note" hint="Saved in the audit log.">
            <textarea id="note" className={inputClass} rows={3} value={note} onChange={(e) => setNote(e.target.value)} />
          </Field>
          {resolve.error ? <ErrorBox error={resolve.error} /> : null}
        </div>
      </Modal>
    </div>
  );
}
