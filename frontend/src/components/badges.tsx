import type { NotificationStatus, Stage } from "../types/api";
import { STAGE_SHORT } from "../utils/format";
import { Badge, type Tone } from "./ui";

const STAGE_TONE: Record<Stage, Tone> = {
  pending: "gray",
  awaiting_parent_registration: "amber",
  awaiting_app_install: "blue",
  awaiting_first_login: "blue",
  questionnaire_in_progress: "violet",
  onboarded: "green",
};

export function StageBadge({ stage }: { stage: Stage }) {
  return <Badge tone={STAGE_TONE[stage] ?? "gray"}>{STAGE_SHORT[stage] ?? stage}</Badge>;
}

const STATUS_TONE: Record<NotificationStatus, Tone> = {
  pending: "blue",
  sending: "violet",
  held: "amber",
  sent: "green",
  failed: "red",
  cancelled: "gray",
};

export function StatusBadge({ status }: { status: NotificationStatus }) {
  return <Badge tone={STATUS_TONE[status] ?? "gray"}>{status}</Badge>;
}

const CHANNEL_LABEL = { sms: "SMS", whatsapp: "WhatsApp", email: "Email" } as const;

export function ChannelBadge({ channel }: { channel: keyof typeof CHANNEL_LABEL }) {
  return <Badge tone="gray">{CHANNEL_LABEL[channel] ?? channel}</Badge>;
}

export function SeverityBadge({ severity }: { severity: string }) {
  const tone: Tone = severity === "high" ? "red" : severity === "medium" ? "amber" : "gray";
  return <Badge tone={tone}>{severity}</Badge>;
}
