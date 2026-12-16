import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";
import { Button, Card, ConfirmDialog, ErrorBox, Field, inputClass, Loading } from "../../components/ui";
import { api } from "../../services/api";
import type { Policy } from "../../types/api";
import { formatRoutes, parseRoutes } from "./routes";

type RouteText = Record<"parent" | "student" | "cro", string>;

export function PolicyPage() {
  const qc = useQueryClient();
  const { data, error, isLoading, refetch } = useQuery({ queryKey: ["policy"], queryFn: () => api.get<Policy>("/api/admin/config/policy") });
  const [p, setP] = useState<Policy | null>(null);
  const [routes, setRoutes] = useState<RouteText>({ parent: "", student: "", cro: "" });
  const [routeErrors, setRouteErrors] = useState<Partial<RouteText>>({});
  const [confirm, setConfirm] = useState(false);
  const [saved, setSaved] = useState<string | null>(null);

  useEffect(() => {
    if (data) {
      setP(data);
      setRoutes({ parent: formatRoutes(data.routes.parent), student: formatRoutes(data.routes.student), cro: formatRoutes(data.routes.cro) });
    }
  }, [data]);

  const save = useMutation({
    mutationFn: (body: Policy) => api.put<{ rescheduled_notifications: number; rescheduled_reminders: number }>("/api/admin/config/policy", body),
    onSuccess: (r) => {
      setConfirm(false);
      setSaved(`Saved. Re-timed ${r.rescheduled_reminders} pending reminder(s) and ${r.rescheduled_notifications} queued message(s).`);
      qc.invalidateQueries();
    },
  });

  if (isLoading || !p) return error ? <ErrorBox error={error} onRetry={refetch} /> : <Loading />;

  const setNum = (k: keyof Policy) => (e: { target: { value: string } }) => setP({ ...p, [k]: Number(e.target.value) });

  function submit(e: FormEvent) {
    e.preventDefault();
    const errs: Partial<RouteText> = {};
    (Object.keys(routes) as (keyof RouteText)[]).forEach((k) => {
      const r = parseRoutes(routes[k]);
      if (r.error) errs[k] = r.error;
    });
    setRouteErrors(errs);
    setSaved(null);
    if (!Object.keys(errs).length) setConfirm(true);
  }

  function body(): Policy {
    return {
      ...p!,
      routes: {
        parent: parseRoutes(routes.parent).routes,
        student: parseRoutes(routes.student).routes,
        cro: parseRoutes(routes.cro).routes,
      },
    };
  }

  return (
    <form onSubmit={submit} className="max-w-4xl space-y-5">
      <div>
        <h1 className="text-xl font-semibold">Automation settings</h1>
        <p className="text-sm text-slate-500">
          Changes apply without a deploy. Pending reminders are re-timed with the new interval and quiet hours; the reminder limit applies the
          next time each reminder runs; sent history and in-progress questionnaires are never changed.
        </p>
      </div>
      <Card title="Follow-ups & quiet hours">
        <div className="grid gap-4 sm:grid-cols-3">
          <Field label="Reminder interval (minutes)" htmlFor="ri" hint="Default 240 = every 4 hours">
            <input id="ri" type="number" min={15} max={2880} className={inputClass} value={p.reminder_interval_minutes} onChange={setNum("reminder_interval_minutes")} />
          </Field>
          <Field label="Reminders before escalating" htmlFor="mr" hint="Per stage. Then the CRO is asked to call.">
            <input id="mr" type="number" min={0} max={10} className={inputClass} value={p.max_reminders} onChange={setNum("max_reminders")} />
          </Field>
          <Field label="Timezone" htmlFor="tz">
            <input id="tz" className={inputClass} value={p.timezone} onChange={(e) => setP({ ...p, timezone: e.target.value })} />
          </Field>
          <Field label="Sending allowed from" htmlFor="ws">
            <input id="ws" type="time" className={inputClass} value={p.send_window_start} onChange={(e) => setP({ ...p, send_window_start: e.target.value })} />
          </Field>
          <Field label="Quiet hours start at" htmlFor="we" hint="Messages due later wait for the next morning">
            <input id="we" type="time" className={inputClass} value={p.send_window_end} onChange={(e) => setP({ ...p, send_window_end: e.target.value })} />
          </Field>
          <Field label="Onboarding link validity (hours)" htmlFor="ttl">
            <input id="ttl" type="number" min={1} className={inputClass} value={p.link_ttl_hours} onChange={setNum("link_ttl_hours")} />
          </Field>
          <Field label="Flag as stuck after (hours)" htmlFor="stuck">
            <input id="stuck" type="number" min={1} className={inputClass} value={p.stuck_after_hours} onChange={setNum("stuck_after_hours")} />
          </Field>
        </div>
      </Card>
      <Card title="Channels & fallback">
        <p className="mb-3 text-xs text-slate-500">
          Comma = send in parallel, “&gt;” = fall back in order. Example: <code>whatsapp &gt; sms, email</code> sends WhatsApp (SMS if it fails)
          and an email.
        </p>
        <div className="grid gap-4 sm:grid-cols-3">
          {(["parent", "student", "cro"] as const).map((role) => (
            <Field key={role} label={role === "cro" ? "CRO" : role[0].toUpperCase() + role.slice(1)} htmlFor={`r-${role}`} error={routeErrors[role]}>
              <input id={`r-${role}`} className={inputClass} value={routes[role]} onChange={(e) => setRoutes({ ...routes, [role]: e.target.value })} />
            </Field>
          ))}
        </div>
      </Card>
      <Card title="Delivery retries (technical, per channel; never counted as reminders)">
        <div className="grid gap-4 sm:grid-cols-3">
          <Field label="Attempts per channel" htmlFor="ma">
            <input id="ma" type="number" min={1} max={10} className={inputClass} value={p.retry.max_attempts_per_channel}
              onChange={(e) => setP({ ...p, retry: { ...p.retry, max_attempts_per_channel: Number(e.target.value) } })} />
          </Field>
          <Field label="First backoff (seconds)" htmlFor="bb">
            <input id="bb" type="number" min={5} className={inputClass} value={p.retry.backoff_base_seconds}
              onChange={(e) => setP({ ...p, retry: { ...p.retry, backoff_base_seconds: Number(e.target.value) } })} />
          </Field>
          <Field label="Max backoff (seconds)" htmlFor="bm">
            <input id="bm" type="number" min={5} className={inputClass} value={p.retry.backoff_max_seconds}
              onChange={(e) => setP({ ...p, retry: { ...p.retry, backoff_max_seconds: Number(e.target.value) } })} />
          </Field>
        </div>
      </Card>
      <Card title="Engagement monitoring: daily study log">
        <div className="grid gap-4 sm:grid-cols-4">
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={p.engagement.study_log_enabled}
              onChange={(e) => setP({ ...p, engagement: { ...p.engagement, study_log_enabled: e.target.checked } })} />
            Enabled
          </label>
          <Field label="Log due by" htmlFor="dl">
            <input id="dl" type="time" className={inputClass} value={p.engagement.study_log_deadline}
              onChange={(e) => setP({ ...p, engagement: { ...p.engagement, study_log_deadline: e.target.value } })} />
          </Field>
          <Field label="Nudge parent after (min)" htmlFor="pf">
            <input id="pf" type="number" min={15} className={inputClass} value={p.engagement.parent_followup_after_minutes}
              onChange={(e) => setP({ ...p, engagement: { ...p.engagement, parent_followup_after_minutes: Number(e.target.value) } })} />
          </Field>
          <Field label="Escalate after missed days" htmlFor="em">
            <input id="em" type="number" min={1} className={inputClass} value={p.engagement.escalate_after_consecutive_misses}
              onChange={(e) => setP({ ...p, engagement: { ...p.engagement, escalate_after_consecutive_misses: Number(e.target.value) } })} />
          </Field>
        </div>
      </Card>
      {saved && <div className="rounded-md bg-emerald-50 p-3 text-sm text-emerald-800">{saved}</div>}
      {save.error && !confirm ? <ErrorBox error={save.error} /> : null}
      <Button variant="primary" type="submit">
        Save settings
      </Button>
      <ConfirmDialog
        open={confirm}
        title="Apply new automation settings?"
        message="Pending reminders and queued messages will be re-timed immediately. The change is recorded in the audit log."
        confirmLabel="Apply"
        loading={save.isPending}
        error={save.error}
        onConfirm={() => save.mutate(body())}
        onCancel={() => setConfirm(false)}
      />
    </form>
  );
}
