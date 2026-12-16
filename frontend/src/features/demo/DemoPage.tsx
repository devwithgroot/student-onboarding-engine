import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { useDemoState } from "../../app/Layout";
import { Badge, Button, Card, ConfirmDialog, ErrorBox, Field, inputClass } from "../../components/ui";
import { api } from "../../services/api";
import type { Page, PipelineRow } from "../../types/api";
import { fmtDateTime, STAGE_SHORT } from "../../utils/format";
import { STUDENT_TOKEN_KEY } from "../studentApp/StudentAppPage";

function Result({ value }: { value: unknown }) {
  if (!value) return null;
  return <pre className="mt-2 overflow-x-auto rounded bg-slate-900 p-2 text-xs text-emerald-200">{JSON.stringify(value, null, 2)}</pre>;
}

export function DemoPage() {
  const qc = useQueryClient();
  const state = useDemoState(true);
  const enrollments = useQuery({
    queryKey: ["pipeline-all"],
    queryFn: () => api.get<Page<PipelineRow>>("/api/admin/enrollments?page_size=100"),
    refetchInterval: 4000,
  });
  const messages = useQuery({
    queryKey: ["provider-messages"],
    queryFn: () => api.get<{ channel: string; to: string; subject: string | null; body: string; accepted_at: string; provider_message_id: string }[]>("/api/demo/provider-messages?limit=30"),
    refetchInterval: 3000,
  });
  const [ref, setRef] = useState("");
  const [enrollmentId, setEnrollmentId] = useState("");
  const [minutes, setMinutes] = useState(240);
  const [toTime, setToTime] = useState("22:00");
  const [fault, setFault] = useState({ channel: "whatsapp", mode: "temporary", remaining: "2" });
  const [lastResult, setLastResult] = useState<unknown>(null);
  const [confirmReset, setConfirmReset] = useState(false);

  const call = useMutation({
    mutationFn: ({ path, body }: { path: string; body?: unknown }) => api.post(path, body),
    onSuccess: (r) => {
      setLastResult(r);
      qc.invalidateQueries();
    },
  });
  const go = (path: string, body?: unknown) => call.mutate({ path, body });

  const rows = enrollments.data?.items ?? [];
  const s = state.data;

  return (
    <div className="max-w-6xl space-y-5">
      <div>
        <h1 className="text-xl font-semibold">Demo controls</h1>
        <p className="text-sm text-slate-500">
          Demo-only (DEMO_MODE). Every button drives the real code path: payments are signed webhooks, time travel only moves the shared clock and
          the background worker does the actual work.
        </p>
      </div>
      {call.error ? <ErrorBox error={call.error} /> : null}

      <div className="grid gap-5 lg:grid-cols-2">
        <Card title="1. Clock (fast-forward)">
          {s && (
            <div className="mb-3 space-y-1 text-sm">
              <div>
                Now: <strong>{fmtDateTime(s.now_utc)}</strong>{" "}
                <Badge tone={s.send_window_open ? "green" : "violet"}>{s.send_window_open ? "sending window" : "quiet hours"}</Badge>
              </div>
              <div className="text-xs text-slate-500">
                Due now: {s.due_jobs} jobs, {s.due_notifications} messages · next job {fmtDateTime(s.next_job_at)} · next message{" "}
                {fmtDateTime(s.next_notification_at)}
              </div>
            </div>
          )}
          <div className="flex flex-wrap items-end gap-2">
            <Field label="Advance by (minutes)" htmlFor="adv">
              <input id="adv" type="number" min={1} className={`${inputClass} w-28`} value={minutes} onChange={(e) => setMinutes(Number(e.target.value))} />
            </Field>
            <Button onClick={() => go("/api/demo/clock/advance", { minutes })}>Advance</Button>
            {[60, 240, 1440].map((m) => (
              <Button key={m} size="sm" onClick={() => go("/api/demo/clock/advance", { minutes: m })}>
                +{m >= 1440 ? `${m / 1440}d` : `${m / 60}h`}
              </Button>
            ))}
          </div>
          <div className="mt-3 flex flex-wrap items-end gap-2">
            <Field label="Jump to next IST time" htmlFor="tt">
              <input id="tt" type="time" className={`${inputClass} w-32`} value={toTime} onChange={(e) => setToTime(e.target.value)} />
            </Field>
            <Button onClick={() => go("/api/demo/clock/advance", { to_local_time: toTime })}>Jump</Button>
            <Button variant="primary" onClick={() => go("/api/demo/clock/advance", { to_next_event: true })}>
              Jump to next scheduled event
            </Button>
          </div>
        </Card>

        <Card title="2. Payment / trial trigger">
          <div className="flex flex-wrap items-end gap-2">
            <Field label="Enrollment" htmlFor="enr">
              <select id="enr" className={`${inputClass} w-64`} value={ref} onChange={(e) => setRef(e.target.value)}>
                <option value="">— choose —</option>
                {rows.map((r) => (
                  <option key={r.id} value={r.ref}>
                    {r.ref} · {r.student_name} ({STAGE_SHORT[r.stage]})
                  </option>
                ))}
              </select>
            </Field>
            <Button variant="primary" disabled={!ref} onClick={() => go("/api/demo/payments", { enrollment_ref: ref, outcome: "captured" })}>
              Simulate successful payment
            </Button>
            <Button disabled={!ref} onClick={() => go("/api/demo/payments", { enrollment_ref: ref, outcome: "failed" })}>
              Simulate failed payment
            </Button>
          </div>
          <div className="mt-3 flex flex-wrap gap-2">
            <Button size="sm" onClick={() => go("/api/demo/payments/replay", { mode: "same_event" })}>Replay identical webhook</Button>
            <Button size="sm" onClick={() => go("/api/demo/payments/replay", { mode: "new_event_id" })}>Same payment, new event id</Button>
            <Button size="sm" onClick={() => go("/api/demo/payments/replay", { mode: "conflicting_payload" })}>Conflicting payload</Button>
          </div>
          <p className="mt-2 text-xs text-slate-500">Trials are granted from the student page (or “New enrollment / trial”).</p>
        </Card>

        <Card title="3. Notification provider faults">
          <div className="flex flex-wrap items-end gap-2">
            <Field label="Channel" htmlFor="fc">
              <select id="fc" className={`${inputClass} w-32`} value={fault.channel} onChange={(e) => setFault({ ...fault, channel: e.target.value })}>
                <option value="whatsapp">WhatsApp</option>
                <option value="sms">SMS</option>
                <option value="email">Email</option>
              </select>
            </Field>
            <Field label="Failure" htmlFor="fm">
              <select id="fm" className={`${inputClass} w-44`} value={fault.mode} onChange={(e) => setFault({ ...fault, mode: e.target.value })}>
                <option value="temporary">Temporary (503)</option>
                <option value="permanent">Permanent (rejected)</option>
                <option value="timeout">Timeout after accepting</option>
              </select>
            </Field>
            <Field label="For next N sends" htmlFor="fr" hint="blank = until recovered">
              <input id="fr" className={`${inputClass} w-24`} value={fault.remaining} onChange={(e) => setFault({ ...fault, remaining: e.target.value })} />
            </Field>
            <Button onClick={() => go("/api/demo/faults", { ...fault, remaining: fault.remaining === "" ? null : Number(fault.remaining) })}>Inject</Button>
          </div>
          <div className="mt-3 flex flex-wrap gap-2">
            {(["whatsapp", "sms", "email"] as const).map((c) => (
              <Button key={c} size="sm" onClick={() => go("/api/demo/faults", { channel: c, mode: "none", remaining: null })}>
                Recover {c}
              </Button>
            ))}
          </div>
          <div className="mt-2 text-xs text-slate-500">
            Active: {s && Object.entries(s.faults).filter(([, f]) => f.mode !== "none").map(([c, f]) => `${c}=${f.mode}${f.remaining != null ? ` (${f.remaining} left)` : ""}`).join(", ") || "none"}
            . Seeded: ENR-DEMO04 has an unreachable parent number; ENR-DEMO05's parent email bounces.
          </div>
        </Card>

        <Card title="4. Student app events">
          <div className="flex flex-wrap items-end gap-2">
            <Field label="Student" htmlFor="sapp">
              <select id="sapp" className={`${inputClass} w-64`} value={enrollmentId} onChange={(e) => setEnrollmentId(e.target.value)}>
                <option value="">— choose —</option>
                {rows.filter((r) => r.stage !== "pending").map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.ref} · {r.student_name} ({STAGE_SHORT[r.stage]})
                  </option>
                ))}
              </select>
            </Field>
            <Button disabled={!enrollmentId} onClick={() => go(`/api/demo/enrollments/${enrollmentId}/install`)}>Report app installed</Button>
            <Button
              variant="primary"
              disabled={!enrollmentId}
              onClick={async () => {
                const r = await api.post<{ student_token: string }>(`/api/demo/enrollments/${enrollmentId}/login`).catch((e) => {
                  setLastResult({ error: (e as Error).message });
                  return null;
                });
                if (r) {
                  localStorage.setItem(STUDENT_TOKEN_KEY, r.student_token);
                  setLastResult(r);
                  qc.invalidateQueries();
                  window.open("/app", "_blank");
                }
              }}
            >
              First login → open student app
            </Button>
          </div>
          <p className="mt-2 text-xs text-slate-500">
            The real app logs in at <Link className="text-indigo-600 underline" to="/app" target="_blank">/app</Link> with the enrollment ID and the
            code from the APK message. The student app also submits daily study logs.
          </p>
        </Card>
      </div>

      <Card title="Last result">
        {lastResult ? <Result value={lastResult} /> : <p className="text-sm text-slate-500">Run an action to see the raw API response.</p>}
      </Card>

      <Card title="Mock provider inbox: what SMS / WhatsApp / email actually received">
        <ul className="divide-y divide-slate-100 text-sm">
          {(messages.data ?? []).map((m) => (
            <li key={m.provider_message_id} className="py-2">
              <div className="flex flex-wrap gap-2 text-xs text-slate-500">
                <Badge>{m.channel}</Badge> to {m.to} · {fmtDateTime(m.accepted_at)} · {m.provider_message_id}
              </div>
              <div>{m.body}</div>
            </li>
          ))}
          {!messages.data?.length && <li className="py-2 text-slate-500">Nothing delivered yet.</li>}
        </ul>
      </Card>

      <Card title="Reset">
        <Button variant="danger" onClick={() => setConfirmReset(true)}>Reset all demo data</Button>
        <ConfirmDialog
          open={confirmReset}
          danger
          title="Reset demo data?"
          message="Deletes every student, notification, job and setting, resets the clock and re-seeds the demo data. This cannot be undone."
          confirmLabel="Reset"
          loading={call.isPending}
          onConfirm={() => {
            go("/api/demo/reset");
            setConfirmReset(false);
          }}
          onCancel={() => setConfirmReset(false)}
        />
      </Card>
    </div>
  );
}
