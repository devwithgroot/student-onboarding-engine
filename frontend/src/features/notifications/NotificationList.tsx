import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { ChannelBadge, StatusBadge } from "../../components/badges";
import { Badge, Button, ConfirmDialog, Empty } from "../../components/ui";
import { api } from "../../services/api";
import type { Notification } from "../../types/api";
import { fmtDateTime, humanize, splitLinks } from "../../utils/format";

function MessageBody({ body }: { body: string }) {
  return (
    <p className="whitespace-pre-wrap break-words text-slate-700">
      {splitLinks(body).map((p, i) =>
        p.href ? (
          <a key={i} href={p.href} target="_blank" rel="noreferrer" className="text-indigo-600 underline">
            {p.text}
          </a>
        ) : (
          <span key={i}>{p.text}</span>
        ),
      )}
    </p>
  );
}

function When({ n }: { n: Notification }) {
  if (n.status === "sent") return <span>Sent {fmtDateTime(n.sent_at)}</span>;
  if (n.status === "failed") return <span>Failed {fmtDateTime(n.failed_at)}</span>;
  if (n.status === "cancelled") return <span>Cancelled: {n.cancelled_reason}</span>;
  if (n.status === "held") return <span>Held while automation is paused</span>;
  return (
    <span>
      Scheduled {fmtDateTime(n.next_attempt_at)}
      {n.deferred_by_quiet_hours && (
        <Badge tone="violet" title={`Wanted at ${fmtDateTime(n.desired_at)}; moved out of quiet hours`}>
          quiet hours: deferred
        </Badge>
      )}
    </span>
  );
}

export function NotificationList({ items, showStudent }: { items: Notification[]; showStudent?: boolean }) {
  const qc = useQueryClient();
  const [expanded, setExpanded] = useState<number | null>(null);
  const [retrying, setRetrying] = useState<Notification | null>(null);
  const retry = useMutation({
    mutationFn: (id: number) => api.post<{ result: string }>(`/api/admin/notifications/${id}/retry`),
    onSuccess: () => {
      setRetrying(null);
      qc.invalidateQueries();
    },
  });

  if (!items.length) return <Empty>No notifications yet.</Empty>;
  return (
    <>
      <ul className="divide-y divide-slate-100">
        {items.map((n) => (
          <li key={n.id} className="py-3 text-sm">
            <div className="flex flex-wrap items-center gap-2">
              <StatusBadge status={n.status} />
              <ChannelBadge channel={n.channel} />
              <span className="font-medium">{humanize(n.purpose)}</span>
              {n.reminder_round && <Badge tone="amber">reminder {n.reminder_round}</Badge>}
              {n.fallback_of_id && <Badge tone="violet">fallback for #{n.fallback_of_id}</Badge>}
              {n.is_manual && <Badge tone="blue" title={`Requested by ${n.requested_by}`}>manual resend</Badge>}
              <span className="text-slate-500">
                → {n.recipient_role}: {n.recipient_name} ({n.recipient_address})
              </span>
              {showStudent && n.enrollment_id && (
                <Link className="text-indigo-600 hover:underline" to={`/students/${n.enrollment_id}`}>
                  {n.enrollment_ref}
                </Link>
              )}
            </div>
            <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-500">
              <When n={n} />
              <span>
                · attempts {n.attempt_count}/{n.max_attempts}
              </span>
              {n.last_error && <span className="text-rose-600">· {n.last_error}</span>}
              <button className="text-indigo-600 hover:underline" onClick={() => setExpanded(expanded === n.id ? null : n.id)}>
                {expanded === n.id ? "hide" : "details"}
              </button>
              {n.status === "failed" && (
                <Button size="sm" variant="primary" onClick={() => setRetrying(n)}>
                  Retry
                </Button>
              )}
            </div>
            {expanded === n.id && (
              <div className="mt-2 space-y-2 rounded-md bg-slate-50 p-3 text-xs">
                {n.subject && <div className="font-medium">Subject: {n.subject}</div>}
                <MessageBody body={n.body} />
                <div className="text-slate-500">
                  #{n.id} · idempotency key <code>{n.idempotency_key}</code>
                  {n.provider_message_id && (
                    <>
                      {" "}
                      · provider ref <code>{n.provider_message_id}</code>
                    </>
                  )}
                </div>
                {n.attempts && n.attempts.length > 0 && (
                  <table className="w-full text-left">
                    <thead className="text-slate-500">
                      <tr>
                        <th>#</th>
                        <th>Outcome</th>
                        <th>Started</th>
                        <th>Worker</th>
                        <th>Error</th>
                      </tr>
                    </thead>
                    <tbody>
                      {n.attempts.map((a) => (
                        <tr key={a.attempt_no}>
                          <td>{a.attempt_no}</td>
                          <td>{a.outcome}</td>
                          <td>{fmtDateTime(a.started_at)}</td>
                          <td>{a.worker_id}</td>
                          <td className="text-rose-600">{a.error}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
            )}
          </li>
        ))}
      </ul>
      <ConfirmDialog
        open={retrying !== null}
        title="Retry failed notification?"
        message={
          retrying && (
            <>
              Re-queue the {retrying.channel} message to {retrying.recipient_name}. If the contact details were corrected,
              the new address is used. The original failure stays in the history.
            </>
          )
        }
        confirmLabel="Retry now"
        loading={retry.isPending}
        error={retry.error}
        onConfirm={() => retrying && retry.mutate(retrying.id)}
        onCancel={() => setRetrying(null)}
      />
    </>
  );
}
