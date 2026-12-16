import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { Card, ErrorBox, inputClass, Loading, Pagination } from "../../components/ui";
import { api, qs } from "../../services/api";
import type { Notification, Page } from "../../types/api";
import { NotificationList } from "./NotificationList";

export function NotificationsPage() {
  const [params, setParams] = useSearchParams();
  const status = params.get("status") ?? "";
  const channel = params.get("channel") ?? "";
  const page = Number(params.get("page") ?? 1);
  const update = (k: string, v: string) => {
    const next = new URLSearchParams(params);
    if (v) next.set(k, v);
    else next.delete(k);
    if (k !== "page") next.delete("page");
    setParams(next);
  };
  const { data, error, isLoading, refetch } = useQuery({
    queryKey: ["notifications", status, channel, page],
    queryFn: () => api.get<Page<Notification>>(`/api/admin/notifications${qs({ status, channel, page, page_size: 30 })}`),
    placeholderData: keepPreviousData,
    refetchInterval: 3000,
  });

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold">Notifications (outbox)</h1>
        <p className="text-sm text-slate-500">
          Every message the engine decided to send, with its delivery attempts. Payments, SMS, WhatsApp and email are mocked: the
          “Demo controls” page shows what the mock providers actually received.
        </p>
      </div>
      <Card>
        <div className="mb-3 flex flex-wrap gap-2">
          <select aria-label="Status" className={`${inputClass} max-w-[12rem]`} value={status} onChange={(e) => update("status", e.target.value)}>
            <option value="">All statuses</option>
            {["pending", "sending", "held", "sent", "failed", "cancelled"].map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
          <select aria-label="Channel" className={`${inputClass} max-w-[12rem]`} value={channel} onChange={(e) => update("channel", e.target.value)}>
            <option value="">All channels</option>
            <option value="whatsapp">WhatsApp</option>
            <option value="sms">SMS</option>
            <option value="email">Email</option>
          </select>
        </div>
        {isLoading ? (
          <Loading />
        ) : error || !data ? (
          <ErrorBox error={error} onRetry={refetch} />
        ) : (
          <>
            <NotificationList items={data.items} showStudent />
            <Pagination page={data.page} pageSize={data.page_size} total={data.total} onPage={(p) => update("page", String(p))} />
          </>
        )}
      </Card>
    </div>
  );
}
