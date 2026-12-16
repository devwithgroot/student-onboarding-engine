/** Display helpers. All business times are shown in IST, the timezone the program runs in,
 * regardless of the admin's browser timezone. */

export const BUSINESS_TZ = "Asia/Kolkata";

const dateTime = new Intl.DateTimeFormat("en-IN", {
  timeZone: BUSINESS_TZ,
  day: "2-digit",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
  hour12: true,
});

export function fmtDateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  return `${dateTime.format(new Date(iso))} IST`;
}

export function fmtHours(hours: number): string {
  if (hours < 1) return `${Math.max(0, Math.round(hours * 60))}m`;
  if (hours < 48) return `${Math.round(hours * 10) / 10}h`;
  return `${Math.floor(hours / 24)}d ${Math.round(hours % 24)}h`;
}

export function fmtRelative(iso: string | null | undefined, nowIso: string | undefined): string {
  if (!iso || !nowIso) return "";
  const diffH = (new Date(iso).getTime() - new Date(nowIso).getTime()) / 3_600_000;
  if (Math.abs(diffH) < 1 / 60) return "now";
  return diffH > 0 ? `in ${fmtHours(diffH)}` : `${fmtHours(-diffH)} ago`;
}

export function humanize(key: string): string {
  return key.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
}

export const STAGE_ORDER = [
  "pending",
  "awaiting_parent_registration",
  "awaiting_app_install",
  "awaiting_first_login",
  "questionnaire_in_progress",
  "onboarded",
] as const;

export const STAGE_SHORT: Record<string, string> = {
  pending: "Not started",
  awaiting_parent_registration: "Parent registration",
  awaiting_app_install: "App install",
  awaiting_first_login: "First login",
  questionnaire_in_progress: "Questionnaire",
  onboarded: "Onboarded",
};

/** Turns URLs in message bodies into links (used for the onboarding link in the outbox). */
export function splitLinks(text: string): { text: string; href?: string }[] {
  const parts: { text: string; href?: string }[] = [];
  const re = /(https?:\/\/[^\s)]+)/g;
  let last = 0;
  for (const m of text.matchAll(re)) {
    if (m.index! > last) parts.push({ text: text.slice(last, m.index) });
    parts.push({ text: m[0], href: m[0] });
    last = m.index! + m[0].length;
  }
  if (last < text.length) parts.push({ text: text.slice(last) });
  return parts;
}

/** A reminder job whose run time was pushed out of quiet hours carries its original due time. */
export function quietHoursShift(payload: Record<string, unknown>, runAt: string): string | null {
  const due = payload.due_at as string | undefined;
  if (!due) return null;
  return new Date(runAt).getTime() - new Date(due).getTime() > 60_000 ? due : null;
}
