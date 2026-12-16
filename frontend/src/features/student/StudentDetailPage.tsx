import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useAuth } from "../../app/auth";
import { SeverityBadge, StageBadge } from "../../components/badges";
import { Badge, Button, Card, ConfirmDialog, Empty, ErrorBox, Loading, cx } from "../../components/ui";
import { api, newIdempotencyKey } from "../../services/api";
import type { EnrollmentDetail } from "../../types/api";
import { fmtDateTime, fmtHours, humanize, quietHoursShift, STAGE_ORDER, STAGE_SHORT } from "../../utils/format";
import { NotificationList } from "../notifications/NotificationList";
import { EditContactsDialog } from "./EditContactsDialog";

type Action = "trial" | "pause" | "resume" | "resend";

const ACTION_COPY: Record<Action, { title: string; message: string; label: string }> = {
  trial: { title: "Grant trial?", message: "Starts onboarding now: the parent gets the registration link and the CRO is notified. Clicking twice is safe.", label: "Grant trial" },
  pause: { title: "Pause automation?", message: "Stops all automatic reminders and holds queued messages for this student until resumed. Manual resends still go out.", label: "Pause" },
  resume: { title: "Resume automation?", message: "Releases held messages (respecting quiet hours) and schedules the next reminder one interval from now.", label: "Resume" },
  resend: { title: "Resend current step?", message: "Manual override: sends the current step again (a fresh registration link, or the APK link with a new login code). Marked as a manual resend in the history.", label: "Resend now" },
};

function Stepper({ stage }: { stage: string }) {
  const idx = STAGE_ORDER.indexOf(stage as (typeof STAGE_ORDER)[number]);
  return (
    <ol className="flex flex-wrap gap-1 text-xs">
      {STAGE_ORDER.slice(1).map((s, i) => (
        <li
          key={s}
          className={cx(
            "rounded-full px-2.5 py-1",
            i + 1 < idx ? "bg-emerald-100 text-emerald-800" : i + 1 === idx ? "bg-indigo-600 text-white" : "bg-slate-100 text-slate-500",
          )}
        >
          {i + 1}. {STAGE_SHORT[s]}
        </li>
      ))}
    </ol>
  );
}

function KV({ rows }: { rows: [string, React.ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[auto,1fr] gap-x-4 gap-y-1.5 text-sm">
      {rows.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-slate-500">{k}</dt>
          <dd className="break-words">{v ?? "—"}</dd>
        </div>
      ))}
    </dl>
  );
}

export function StudentDetailPage() {
  const { id } = useParams();
  const { user } = useAuth();
  const qc = useQueryClient();
  const [action, setAction] = useState<Action | null>(null);
  const [editing, setEditing] = useState(false);
  const resendKey = useMemo(() => (action === "resend" ? newIdempotencyKey() : ""), [action]);

  const { data, error, isLoading, refetch } = useQuery({
    queryKey: ["enrollment", id],
    queryFn: () => api.get<EnrollmentDetail>(`/api/admin/enrollments/${id}`),
    refetchInterval: 3000,
  });

  const run = useMutation({
    mutationFn: (a: Action) =>
      a === "resend"
        ? api.post(`/api/admin/enrollments/${id}/resend`, {}, { "Idempotency-Key": resendKey })
        : api.post(`/api/admin/enrollments/${id}/${a}`),
    onSuccess: () => {
      setAction(null);
      qc.invalidateQueries();
    },
  });

  if (isLoading) return <Loading />;
  if (error || !data) return <ErrorBox error={error} onRetry={refetch} />;
  const e = data.enrollment;
  const canResend = ["awaiting_parent_registration", "awaiting_app_install", "awaiting_first_login"].includes(e.stage);
  const upcoming = data.jobs.filter((j) => j.status === "pending");
  const pastJobs = data.jobs.filter((j) => j.status !== "pending").slice(0, 10);

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="space-y-2">
          <Link to="/students" className="text-sm text-indigo-600 hover:underline">
            ← Students
          </Link>
          <h1 className="flex flex-wrap items-center gap-2 text-xl font-semibold">
            {data.student.name} <StageBadge stage={e.stage} />
            {e.automation_paused && <Badge tone="amber">automation paused</Badge>}
            {e.escalated_at && <Badge tone="red">escalated to CRO</Badge>}
            {e.access_kind && <Badge>{e.access_kind}</Badge>}
          </h1>
          <div className="text-sm text-slate-500">
            {e.ref} · {e.program} · {e.stage_label} for <strong>{fmtHours(e.hours_in_stage)}</strong>
            {["awaiting_parent_registration", "awaiting_app_install", "awaiting_first_login"].includes(e.stage) && (
              <> · reminders this stage: {e.reminder_rounds_in_stage}/{e.max_reminders}</>
            )}
          </div>
          {e.stage !== "pending" && <Stepper stage={e.stage} />}
        </div>
        <div className="flex flex-wrap gap-2">
          {e.stage === "pending" && user?.role === "admin" && (
            <Button variant="primary" onClick={() => setAction("trial")}>
              Grant trial
            </Button>
          )}
          {e.stage !== "pending" &&
            (e.automation_paused ? (
              <Button variant="primary" onClick={() => setAction("resume")}>
                Resume automation
              </Button>
            ) : (
              <Button onClick={() => setAction("pause")}>Pause automation</Button>
            ))}
          {canResend && <Button onClick={() => setAction("resend")}>Resend current step</Button>}
          <Button onClick={() => setEditing(true)}>Edit contacts</Button>
        </div>
      </div>

      <div className="grid gap-5 lg:grid-cols-3">
        <Card title="Student & parent">
          <KV
            rows={[
              ["Student", data.student.name],
              ["Student mobile", data.student.phone],
              ["Grade", data.student.grade],
              ["Parent", data.parent?.name],
              ["Parent mobile", data.parent?.phone],
              ["Parent email", data.parent?.email],
              ["Relationship", data.parent?.relationship],
              ["CRO", data.cro?.name],
            ]}
          />
        </Card>
        <Card title="Enrollment & payment">
          <KV
            rows={[
              ["Triggered", fmtDateTime(e.triggered_at)],
              ["Trial granted", fmtDateTime(e.trial_granted_at)],
              ["Paid", fmtDateTime(e.paid_at)],
              ...data.payments.map((p): [string, React.ReactNode] => [
                p.provider_payment_id,
                <span key={p.provider_payment_id}>
                  ₹{p.amount.toLocaleString("en-IN")} <Badge tone={p.status === "captured" ? "green" : p.status === "failed" ? "red" : "gray"}>{p.status}</Badge>
                  {p.failure_reason && <span className="text-xs text-rose-600"> {p.failure_reason}</span>}
                </span>,
              ]),
            ]}
          />
        </Card>
        <Card title="Progress">
          <KV
            rows={[
              ["Registration links", `${data.registration.links_issued} issued, ${data.registration.links_active} active`],
              ["Latest link expires", fmtDateTime(data.registration.latest_link_expires_at)],
              ["Parent registered", fmtDateTime(e.registered_at)],
              ["APK link opened", fmtDateTime(e.apk_requested_at)],
              ["App installed", fmtDateTime(e.installed_at)],
              ["First login", fmtDateTime(e.first_login_at)],
              ["Onboarded", fmtDateTime(e.onboarded_at)],
              ["Missed study logs (streak)", e.engagement_missed_streak],
            ]}
          />
        </Card>
      </div>

      {data.attention.length > 0 && (
        <Card title="Issues & escalations">
          <ul className="divide-y divide-slate-100 text-sm">
            {data.attention.map((a) => (
              <li key={a.id} className="flex flex-wrap items-center gap-2 py-2">
                <SeverityBadge severity={a.severity} />
                <Badge tone={a.status === "open" ? "red" : "gray"}>{a.status}</Badge>
                <span className="font-medium">{a.title}</span>
                <span className="text-slate-500">{a.detail}</span>
                <span className="text-xs text-slate-400">{fmtDateTime(a.created_at)}</span>
                {a.resolution_note && <span className="text-xs text-emerald-700">✓ {a.resolution_note}</span>}
              </li>
            ))}
          </ul>
        </Card>
      )}

      <div className="grid gap-5 lg:grid-cols-2">
        <Card title="Upcoming scheduled actions">
          {upcoming.length === 0 ? (
            <Empty>Nothing scheduled.</Empty>
          ) : (
            <ul className="space-y-1.5 text-sm">
              {upcoming.map((j) => (
                <li key={j.id}>
                  <span className="font-medium">{humanize(j.kind)}</span>{" "}
                  <span className="text-slate-500">{JSON.stringify(j.payload.round ? { round: j.payload.round } : j.payload.date ? { date: j.payload.date } : {})}</span>{" "}
                  at {fmtDateTime(j.run_at)}{" "}
                  {quietHoursShift(j.payload, j.run_at) && (
                    <Badge tone="violet">was due {fmtDateTime(quietHoursShift(j.payload, j.run_at))}, moved out of quiet hours</Badge>
                  )}
                </li>
              ))}
            </ul>
          )}
          {pastJobs.length > 0 && (
            <details className="mt-3 text-xs text-slate-600">
              <summary className="cursor-pointer">Recent completed steps</summary>
              <ul className="mt-2 space-y-1">
                {pastJobs.map((j) => (
                  <li key={j.id}>
                    {fmtDateTime(j.run_at)} · {humanize(j.kind)} · <Badge>{j.status}</Badge> {j.result ?? j.last_error}
                    {quietHoursShift(j.payload, j.run_at) && <> (due {fmtDateTime(quietHoursShift(j.payload, j.run_at))}, deferred by quiet hours)</>}
                  </li>
                ))}
              </ul>
            </details>
          )}
        </Card>
        <Card title="Questionnaire">
          {!data.questionnaire ? (
            <Empty>Starts after the student's first login.</Empty>
          ) : (
            <div className="space-y-2 text-sm">
              <div>
                <Badge tone={data.questionnaire.status === "completed" ? "green" : "violet"}>{data.questionnaire.status}</Badge>{" "}
                version {data.questionnaire.version}
                {data.questionnaire.current_question && <span className="text-slate-500"> · now on: “{data.questionnaire.current_question}”</span>}
              </div>
              <ul className="space-y-1">
                {data.questionnaire.answers.map((a) => (
                  <li key={a.question_id}>
                    <span className="text-slate-500">{a.question}</span> → <strong>{Array.isArray(a.value) ? a.value.join(", ") : String(a.value ?? "—")}</strong>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </Card>
      </div>

      <Card title={`Notification history (${data.notifications.length})`}>
        <NotificationList items={data.notifications} />
      </Card>

      <Card title="Timeline">
        <ul className="space-y-2 text-sm">
          {data.timeline.map((t, i) => (
            <li key={i} className="flex flex-wrap gap-2">
              <span className="w-40 shrink-0 text-xs text-slate-500">{fmtDateTime(t.at)}</span>
              <Badge tone={t.type === "stage" ? "violet" : t.type === "payment" ? "green" : t.type === "admin" ? "amber" : "blue"}>{t.type}</Badge>
              <span className="font-medium">{t.title}</span>
              <span className="text-slate-500">{t.detail}</span>
              <span className="text-xs text-slate-400">by {t.actor}</span>
            </li>
          ))}
        </ul>
      </Card>

      {action && (
        <ConfirmDialog
          open
          title={ACTION_COPY[action].title}
          message={ACTION_COPY[action].message}
          confirmLabel={ACTION_COPY[action].label}
          loading={run.isPending}
          error={run.error}
          onConfirm={() => run.mutate(action)}
          onCancel={() => {
            run.reset();
            setAction(null);
          }}
        />
      )}
      <EditContactsDialog open={editing} onClose={() => setEditing(false)} enrollmentId={e.id} detail={data} />
    </div>
  );
}
