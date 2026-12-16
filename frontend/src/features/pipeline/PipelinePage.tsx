import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useAuth } from "../../app/auth";
import { StageBadge } from "../../components/badges";
import { Badge, Button, Card, Empty, ErrorBox, inputClass, Loading, Pagination, Table } from "../../components/ui";
import { api, qs } from "../../services/api";
import type { Page, PipelineRow } from "../../types/api";
import { fmtDateTime, fmtHours, STAGE_ORDER, STAGE_SHORT } from "../../utils/format";
import { NewEnrollmentDialog } from "./NewEnrollmentDialog";

export function PipelinePage() {
  const { user } = useAuth();
  const [params, setParams] = useSearchParams();
  const [search, setSearch] = useState(params.get("search") ?? "");
  const [creating, setCreating] = useState(false);
  const stage = params.get("stage") ?? "";
  const flag = params.get("flag") ?? "";
  const page = Number(params.get("page") ?? 1);

  const update = (patch: Record<string, string>) => {
    const next = new URLSearchParams(params);
    Object.entries(patch).forEach(([k, v]) => (v ? next.set(k, v) : next.delete(k)));
    if (!("page" in patch)) next.delete("page");
    setParams(next);
  };

  const { data, error, isLoading, refetch } = useQuery({
    queryKey: ["pipeline", stage, flag, page, params.get("search")],
    queryFn: () =>
      api.get<Page<PipelineRow>>(`/api/admin/enrollments${qs({ stage, flag, page, page_size: 25, search: params.get("search") })}`),
    placeholderData: keepPreviousData,
    refetchInterval: 4000,
  });

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-xl font-semibold">Students</h1>
        {user?.role === "admin" && (
          <Button variant="primary" onClick={() => setCreating(true)}>
            + New enrollment / trial
          </Button>
        )}
      </div>
      <Card>
        <form
          className="mb-4 flex flex-wrap gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            update({ search });
          }}
        >
          <input
            aria-label="Search"
            className={`${inputClass} max-w-xs`}
            placeholder="Name, enrollment ID, parent phone…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <select aria-label="Stage" className={`${inputClass} max-w-[14rem]`} value={stage} onChange={(e) => update({ stage: e.target.value })}>
            <option value="">All stages</option>
            {STAGE_ORDER.map((s) => (
              <option key={s} value={s}>
                {STAGE_SHORT[s]}
              </option>
            ))}
          </select>
          <select aria-label="Filter" className={`${inputClass} max-w-[14rem]`} value={flag} onChange={(e) => update({ flag: e.target.value })}>
            <option value="">Any status</option>
            <option value="stuck">Stuck</option>
            <option value="attention">Needs attention</option>
            <option value="escalated">Escalated</option>
            <option value="paused">Automation paused</option>
          </select>
          <Button type="submit">Search</Button>
        </form>
        {isLoading ? (
          <Loading />
        ) : error ? (
          <ErrorBox error={error} onRetry={refetch} />
        ) : !data?.items.length ? (
          <Empty>No students match these filters.</Empty>
        ) : (
          <>
            <Table head={["Student", "Stage", "Time in stage", "Next scheduled action", "Automation", "Flags", "CRO"]}>
              {data.items.map((r) => (
                <tr key={r.id} className="hover:bg-slate-50">
                  <td className="px-3 py-2">
                    <Link to={`/students/${r.id}`} className="font-medium text-indigo-700 hover:underline">
                      {r.student_name}
                    </Link>
                    <div className="text-xs text-slate-500">
                      {r.ref} · parent {r.parent_name ?? "—"}
                    </div>
                  </td>
                  <td className="px-3 py-2">
                    <StageBadge stage={r.stage} />
                    {r.access_kind && <div className="mt-1 text-xs text-slate-500">{r.access_kind}</div>}
                  </td>
                  <td className="px-3 py-2">
                    <span className={r.is_stuck ? "font-semibold text-amber-700" : ""}>{fmtHours(r.hours_in_stage)}</span>
                    {r.is_stuck && <div className="text-xs text-amber-700">stuck</div>}
                  </td>
                  <td className="px-3 py-2 text-xs">{r.next_action_at ? fmtDateTime(r.next_action_at) : "—"}</td>
                  <td className="px-3 py-2">{r.automation_paused ? <Badge tone="amber">paused</Badge> : <Badge tone="green">running</Badge>}</td>
                  <td className="space-x-1 px-3 py-2">
                    {r.escalated && <Badge tone="red">escalated</Badge>}
                    {r.open_attention > 0 && <Badge tone="red">{r.open_attention} issue(s)</Badge>}
                  </td>
                  <td className="px-3 py-2 text-xs">{r.cro_name ?? "—"}</td>
                </tr>
              ))}
            </Table>
            <Pagination page={data.page} pageSize={data.page_size} total={data.total} onPage={(p) => update({ page: String(p) })} />
          </>
        )}
      </Card>
      <NewEnrollmentDialog open={creating} onClose={() => setCreating(false)} />
    </div>
  );
}
