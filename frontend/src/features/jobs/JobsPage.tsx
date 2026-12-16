import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../../app/auth";
import { Badge, Button, Card, Empty, ErrorBox, inputClass, Loading, Pagination, Table } from "../../components/ui";
import { api, qs } from "../../services/api";
import type { Job, Page } from "../../types/api";
import { fmtDateTime, humanize, quietHoursShift } from "../../utils/format";

export function JobsPage() {
  const { user } = useAuth();
  const qc = useQueryClient();
  const [status, setStatus] = useState("pending");
  const [page, setPage] = useState(1);
  const { data, error, isLoading, refetch } = useQuery({
    queryKey: ["jobs", status, page],
    queryFn: () => api.get<Page<Job>>(`/api/admin/jobs${qs({ status, page, page_size: 30 })}`),
    placeholderData: keepPreviousData,
    refetchInterval: 3000,
  });
  const retry = useMutation({
    mutationFn: (id: number) => api.post(`/api/admin/jobs/${id}/retry`),
    onSuccess: () => qc.invalidateQueries(),
  });

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold">Scheduled jobs</h1>
        <p className="text-sm text-slate-500">Durable automation steps stored in PostgreSQL (reminder rounds, study-log checks). They survive restarts.</p>
      </div>
      <Card>
        <select aria-label="Status" className={`${inputClass} mb-3 max-w-[12rem]`} value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}>
          <option value="">All</option>
          {["pending", "done", "failed", "cancelled"].map((s) => (
            <option key={s}>{s}</option>
          ))}
        </select>
        {isLoading ? (
          <Loading />
        ) : error || !data ? (
          <ErrorBox error={error} onRetry={refetch} />
        ) : !data.items.length ? (
          <Empty>No jobs.</Empty>
        ) : (
          <>
            <Table head={["Job", "Student", "Runs at", "Status", "Result", ""]}>
              {data.items.map((j) => (
                <tr key={j.id}>
                  <td className="px-3 py-2">
                    <div className="font-medium">{humanize(j.kind)}</div>
                    <div className="text-xs text-slate-500">{JSON.stringify(j.payload)}</div>
                  </td>
                  <td className="px-3 py-2">
                    {j.enrollment_id ? (
                      <Link className="text-indigo-600 hover:underline" to={`/students/${j.enrollment_id}`}>
                        {j.enrollment_ref}
                      </Link>
                    ) : "—"}
                  </td>
                  <td className="px-3 py-2 text-xs">
                    {fmtDateTime(j.run_at)}
                    {quietHoursShift(j.payload, j.run_at) && (
                      <div><Badge tone="violet">quiet hours: due {fmtDateTime(quietHoursShift(j.payload, j.run_at))}</Badge></div>
                    )}
                  </td>
                  <td className="px-3 py-2">
                    <Badge tone={j.status === "failed" ? "red" : j.status === "done" ? "green" : j.status === "pending" ? "blue" : "gray"}>{j.status}</Badge>
                    {j.attempts > 1 && <div className="text-xs text-slate-500">{j.attempts} attempts</div>}
                  </td>
                  <td className="px-3 py-2 text-xs">{j.result ?? <span className="text-rose-600">{j.last_error}</span>}</td>
                  <td className="px-3 py-2">
                    {j.status === "failed" && user?.role === "admin" && (
                      <Button size="sm" loading={retry.isPending && retry.variables === j.id} onClick={() => retry.mutate(j.id)}>
                        Retry
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </Table>
            <Pagination page={data.page} pageSize={data.page_size} total={data.total} onPage={setPage} />
          </>
        )}
      </Card>
    </div>
  );
}
