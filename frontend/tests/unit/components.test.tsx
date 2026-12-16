import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { StageBadge } from "../../src/components/badges";
import { ConfirmDialog } from "../../src/components/ui";
import { NotificationList } from "../../src/features/notifications/NotificationList";
import type { Notification } from "../../src/types/api";

function wrap(ui: React.ReactNode) {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

const base: Notification = {
  id: 1, enrollment_id: 7, recipient_role: "parent", recipient_name: "Neha", recipient_address: "+919800000000",
  channel: "whatsapp", purpose: "registration_reminder", subject: null, body: "Hi http://x.test/onboard/t", status: "pending",
  desired_at: "2026-03-10T16:30:00Z", next_attempt_at: "2026-03-11T02:30:00Z", attempt_count: 0, max_attempts: 3,
  fallback_of_id: null, valid_for_stage: "awaiting_parent_registration", reminder_round: 2, is_manual: false, requested_by: null,
  provider_message_id: null, last_error: null, error_kind: null, cancelled_reason: null, sent_at: null, failed_at: null,
  created_at: "2026-03-10T16:30:00Z", idempotency_key: "k", deferred_by_quiet_hours: true, attempts: [],
};

describe("NotificationList", () => {
  it("shows that a reminder was deferred by quiet hours", () => {
    wrap(<NotificationList items={[base]} />);
    expect(screen.getByText("quiet hours: deferred")).toBeInTheDocument();
    expect(screen.getByText("reminder 2")).toBeInTheDocument();
    expect(screen.getByText(/11 Mar.*08:00.*IST/i)).toBeInTheDocument();
  });

  it("offers retry only for failed messages, behind a confirmation", async () => {
    wrap(<NotificationList items={[{ ...base, status: "failed", last_error: "invalid_number", deferred_by_quiet_hours: false }]} />);
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(screen.getByRole("dialog", { name: "Retry failed notification?" })).toBeInTheDocument();
  });

  it("marks manual resends and fallbacks distinctly", () => {
    wrap(<NotificationList items={[{ ...base, is_manual: true, requested_by: "admin:x", fallback_of_id: 3 }]} />);
    expect(screen.getByText("manual resend")).toBeInTheDocument();
    expect(screen.getByText("fallback for #3")).toBeInTheDocument();
  });

  it("renders an empty state", () => {
    wrap(<NotificationList items={[]} />);
    expect(screen.getByText("No notifications yet.")).toBeInTheDocument();
  });
});

describe("ConfirmDialog", () => {
  it("calls confirm and cancel", async () => {
    const onConfirm = vi.fn();
    const onCancel = vi.fn();
    render(<ConfirmDialog open title="Pause?" message="Stops reminders" confirmLabel="Pause" onConfirm={onConfirm} onCancel={onCancel} />);
    await userEvent.click(screen.getByRole("button", { name: "Pause" }));
    await userEvent.keyboard("{Escape}");
    expect(onConfirm).toHaveBeenCalledOnce();
    expect(onCancel).toHaveBeenCalledOnce();
  });
});

describe("StageBadge", () => {
  it("uses operator-friendly labels", () => {
    render(<StageBadge stage="awaiting_parent_registration" />);
    expect(screen.getByText("Parent registration")).toBeInTheDocument();
  });
});
