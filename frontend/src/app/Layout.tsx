import { useQuery } from "@tanstack/react-query";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { ErrorBoundary } from "../components/ErrorBoundary";
import { Badge, cx } from "../components/ui";
import { api } from "../services/api";
import type { DemoState } from "../types/api";
import { fmtDateTime } from "../utils/format";
import { useAuth } from "./auth";

const NAV = [
  { to: "/", label: "Dashboard", end: true },
  { to: "/students", label: "Students" },
  { to: "/attention", label: "Needs attention" },
  { to: "/notifications", label: "Notifications" },
  { to: "/jobs", label: "Scheduled jobs" },
  { to: "/settings", label: "Automation settings", admin: true },
  { to: "/templates", label: "Message templates", admin: true },
  { to: "/questionnaire", label: "Questionnaire", admin: true },
  { to: "/demo", label: "Demo controls", admin: true, demo: true },
];

export function useDemoState(enabled: boolean) {
  return useQuery({
    queryKey: ["demo-state"],
    queryFn: () => api.get<DemoState>("/api/demo/state"),
    enabled,
    refetchInterval: 2000,
  });
}

function ClockBar() {
  const { user } = useAuth();
  const enabled = Boolean(user?.demo_mode && user.role === "admin");
  const { data } = useDemoState(enabled);
  if (!enabled || !data) return null;
  const workerAge = data.worker.last_seen ? (Date.now() - new Date(data.worker.last_seen).getTime()) / 1000 : Infinity;
  return (
    <div className="flex flex-wrap items-center gap-3 text-xs text-slate-600">
      <span title="Business clock (simulated in demo mode)">
        🕒 <strong>{fmtDateTime(data.now_utc)}</strong>
      </span>
      <Badge tone={data.send_window_open ? "green" : "violet"}>
        {data.send_window_open ? "sending window open" : "quiet hours"}
      </Badge>
      <Badge tone={workerAge < 20 ? "green" : "red"} title={data.worker.worker_id}>
        worker {workerAge < 20 ? "online" : "offline"}
      </Badge>
    </div>
  );
}

export function Layout() {
  const { user, logout } = useAuth();
  const { pathname } = useLocation();
  return (
    <div className="flex min-h-screen">
      <aside className="hidden w-56 shrink-0 border-r border-slate-200 bg-white md:block">
        <div className="px-5 py-4">
          <div className="text-lg font-bold text-indigo-700">Alcovia</div>
          <div className="text-xs text-slate-500">Onboarding engine</div>
        </div>
        <nav className="space-y-0.5 px-2" aria-label="Main">
          {NAV.filter((n) => (!n.admin || user?.role === "admin") && (!n.demo || user?.demo_mode)).map((n) => (
            <NavLink
              key={n.to}
              to={n.to}
              end={n.end}
              className={({ isActive }) =>
                cx("block rounded-md px-3 py-2 text-sm", isActive ? "bg-indigo-50 font-medium text-indigo-700" : "text-slate-600 hover:bg-slate-50")
              }
            >
              {n.label}
            </NavLink>
          ))}
        </nav>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-white px-6 py-3">
          <ClockBar />
          <nav className="flex gap-2 md:hidden" aria-label="Mobile">
            <NavLink to="/" className="text-sm text-indigo-600">Dashboard</NavLink>
            <NavLink to="/students" className="text-sm text-indigo-600">Students</NavLink>
            <NavLink to="/attention" className="text-sm text-indigo-600">Attention</NavLink>
          </nav>
          <div className="flex items-center gap-3 text-sm">
            <span className="text-slate-600">
              {user?.name} <Badge>{user?.role}</Badge>
            </span>
            <button onClick={logout} className="text-indigo-600 hover:underline">
              Sign out
            </button>
          </div>
        </header>
        <main className="flex-1 p-6">
          <ErrorBoundary resetKey={pathname}>
            <Outlet />
          </ErrorBoundary>
        </main>
      </div>
    </div>
  );
}
