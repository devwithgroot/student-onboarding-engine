import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Card, ErrorBox, Loading, Stat } from "../../components/ui";
import { api } from "../../services/api";
import type { Dashboard } from "../../types/api";

const pct = (v: number | null) => (v === null ? "—" : `${v}%`);

export function DashboardPage() {
  const { data, error, isLoading, refetch } = useQuery({
    queryKey: ["dashboard"],
    queryFn: () => api.get<Dashboard>("/api/admin/dashboard"),
    refetchInterval: 3000,
  });
  if (isLoading) return <Loading />;
  if (error || !data) return <ErrorBox error={error} onRetry={refetch} />;
  const t = data.totals;
  const m = data.metrics;
  const maxFunnel = Math.max(1, ...data.funnel.map((f) => f.count));

  return (
    <div className="space-y-6">
      <h1 className="text-xl font-semibold">Dashboard</h1>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        <Stat label="Total students" value={t.students} />
        <Stat label="Active onboarding" value={t.active_onboarding} />
        <Stat label="Onboarded" value={t.onboarded} tone="green" />
        <Link to="/students?flag=stuck">
          <Stat label="Stuck" value={t.stuck} tone={t.stuck ? "amber" : undefined} hint="In the same stage longer than the configured threshold" />
        </Link>
        <Link to="/notifications?status=failed">
          <Stat label="Failed notifications" value={t.failed_notifications} tone={t.failed_notifications ? "red" : undefined} />
        </Link>
        <Link to="/attention">
          <Stat label="Need attention" value={t.students_needing_attention} tone={t.open_attention_items ? "red" : undefined} hint={`${t.open_attention_items} open items`} />
        </Link>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Onboarding funnel (all time)">
          <ul className="space-y-2">
            {data.funnel.map((f) => (
              <li key={f.step} className="text-sm">
                <div className="flex justify-between">
                  <span>{f.step}</span>
                  <span className="font-medium">{f.count}</span>
                </div>
                <div className="mt-1 h-2 rounded bg-slate-100">
                  <div className="h-2 rounded bg-indigo-500" style={{ width: `${(100 * f.count) / maxFunnel}%` }} />
                </div>
              </li>
            ))}
          </ul>
        </Card>
        <Card title="Students by stage">
          <ul className="divide-y divide-slate-100 text-sm">
            {data.by_stage.map((s) => (
              <li key={s.stage} className="flex justify-between py-1.5">
                <Link className="text-indigo-700 hover:underline" to={`/students?stage=${s.stage}`}>
                  {s.label}
                </Link>
                <span className="font-medium">{s.count}</span>
              </li>
            ))}
          </ul>
        </Card>
      </div>

      <Card title="Is it working? (computed live from the database; demo data, not production results)">
        <dl className="grid grid-cols-2 gap-x-6 gap-y-3 text-sm md:grid-cols-4">
          {[
            ["Payment → registration", pct(m.payment_to_registration_pct)],
            ["Registration → first login", pct(m.registration_to_first_login_pct)],
            ["Avg. time to onboard", m.avg_hours_to_onboard === null ? "—" : `${m.avg_hours_to_onboard}h`],
            ["Delivery success", pct(m.delivery_success_pct)],
            ["Recovered by retry", m.retry_recoveries],
            ["Recovered by fallback", m.fallback_recoveries],
            ["Escalation rate", pct(m.escalation_rate_pct)],
            ["Manual intervention rate", pct(m.manual_intervention_pct)],
            ["Queue lag", `${m.queue_lag_seconds}s`],
            ["Logged study yesterday", pct(m.engagement_logged_yesterday_pct)],
            ["Paused students", t.paused],
            ["Messages pending", m.notifications.pending],
          ].map(([k, v]) => (
            <div key={k as string}>
              <dt className="text-xs text-slate-500">{k}</dt>
              <dd className="font-semibold">{v}</dd>
            </div>
          ))}
        </dl>
      </Card>
    </div>
  );
}
