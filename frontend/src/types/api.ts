export type Stage =
  | "pending"
  | "awaiting_parent_registration"
  | "awaiting_app_install"
  | "awaiting_first_login"
  | "questionnaire_in_progress"
  | "onboarded";

export type Channel = "sms" | "whatsapp" | "email";
export type NotificationStatus = "pending" | "sending" | "held" | "sent" | "failed" | "cancelled";

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface User {
  id: number;
  email: string;
  name: string;
  role: "admin" | "cro";
  demo_mode?: boolean;
}

export interface PipelineRow {
  id: number;
  ref: string;
  student_name: string;
  parent_name: string | null;
  cro_name: string | null;
  program: string;
  stage: Stage;
  stage_label: string;
  stage_entered_at: string;
  hours_in_stage: number;
  is_stuck: boolean;
  access_kind: "trial" | "paid" | null;
  automation_paused: boolean;
  escalated: boolean;
  next_action_at: string | null;
  open_attention: number;
}

export interface DeliveryAttempt {
  attempt_no: number;
  channel: Channel;
  worker_id: string;
  outcome: string;
  error: string | null;
  provider_message_id: string | null;
  started_at: string;
  finished_at: string | null;
}

export interface Notification {
  id: number;
  enrollment_id: number | null;
  enrollment_ref?: string | null;
  recipient_role: "parent" | "student" | "cro";
  recipient_name: string;
  recipient_address: string;
  channel: Channel;
  purpose: string;
  subject: string | null;
  body: string;
  status: NotificationStatus;
  desired_at: string;
  next_attempt_at: string;
  attempt_count: number;
  max_attempts: number;
  fallback_of_id: number | null;
  valid_for_stage: string | null;
  reminder_round: number | null;
  is_manual: boolean;
  requested_by: string | null;
  provider_message_id: string | null;
  last_error: string | null;
  error_kind: string | null;
  cancelled_reason: string | null;
  sent_at: string | null;
  failed_at: string | null;
  created_at: string;
  idempotency_key: string;
  deferred_by_quiet_hours: boolean;
  attempts?: DeliveryAttempt[];
}

export interface Job {
  id: number;
  kind: string;
  enrollment_id?: number | null;
  enrollment_ref?: string | null;
  payload: Record<string, unknown>;
  run_at: string;
  status: "pending" | "done" | "failed" | "cancelled";
  attempts: number;
  last_error: string | null;
  result: string | null;
  created_at?: string;
  finished_at?: string | null;
}

export interface AttentionItem {
  id: number | null;
  kind: string;
  severity: "high" | "medium" | "low";
  title: string;
  detail: string;
  suggested_action: string | null;
  context: Record<string, unknown>;
  status: "open" | "resolved";
  enrollment_id: number | null;
  enrollment_ref: string | null;
  student_name: string | null;
  notification_id: number | null;
  created_at: string;
  resolved_at?: string | null;
  resolved_by?: string | null;
  resolution_note?: string | null;
  computed: boolean;
}

export interface Dashboard {
  now: string;
  totals: {
    students: number;
    not_started: number;
    active_onboarding: number;
    onboarded: number;
    stuck: number;
    failed_notifications: number;
    open_attention_items: number;
    students_needing_attention: number;
    paused: number;
  };
  by_stage: { stage: Stage; label: string; count: number }[];
  funnel: { step: string; count: number }[];
  metrics: {
    payment_to_registration_pct: number | null;
    registration_to_first_login_pct: number | null;
    avg_hours_to_onboard: number | null;
    delivery_success_pct: number | null;
    notifications: Record<NotificationStatus, number>;
    fallback_recoveries: number;
    retry_recoveries: number;
    escalation_rate_pct: number | null;
    manual_intervention_pct: number | null;
    queue_lag_seconds: number;
    engagement_logged_yesterday_pct: number | null;
  };
}

export interface TimelineEntry {
  at: string;
  type: "stage" | "app_event" | "admin" | "payment";
  title: string;
  detail: string;
  actor: string;
}

export interface EnrollmentDetail {
  enrollment: {
    id: number;
    ref: string;
    program: string;
    stage: Stage;
    stage_label: string;
    stage_entered_at: string;
    hours_in_stage: number;
    access_kind: "trial" | "paid" | null;
    automation_paused: boolean;
    paused_at: string | null;
    escalated_at: string | null;
    reminder_rounds_in_stage: number;
    max_reminders: number;
    engagement_missed_streak: number;
    triggered_at: string | null;
    trial_granted_at: string | null;
    paid_at: string | null;
    registered_at: string | null;
    apk_requested_at: string | null;
    installed_at: string | null;
    first_login_at: string | null;
    onboarded_at: string | null;
    created_at: string;
  };
  student: { name: string; phone: string | null; email: string | null; grade: string | null };
  parent: { name: string; phone: string | null; email: string | null; relationship: string | null; registered_at: string | null } | null;
  cro: { id: number; name: string; email: string } | null;
  payments: { provider_payment_id: string; amount: number; currency: string; status: string; failure_reason: string | null; updated_at: string }[];
  registration: { links_issued: number; links_active: number; latest_link_expires_at: string | null; submitted_at: string | null };
  timeline: TimelineEntry[];
  notifications: Notification[];
  jobs: Job[];
  attention: { id: number; kind: string; severity: string; title: string; detail: string; status: string; created_at: string; resolved_at: string | null; resolution_note: string | null }[];
  questionnaire: {
    status: string;
    version: number;
    started_at: string;
    completed_at: string | null;
    current_question: string | null;
    answers: { question_id: string; question: string; value: unknown; answered_at: string }[];
  } | null;
  study_logs: { log_date: string; minutes: number; submitted_at: string }[];
  audit: { at: string; actor: string; action: string; details: Record<string, unknown> }[];
}

export interface Policy {
  timezone: string;
  send_window_start: string;
  send_window_end: string;
  reminder_interval_minutes: number;
  max_reminders: number;
  link_ttl_hours: number;
  stuck_after_hours: number;
  routes: Record<"parent" | "student" | "cro", Channel[][]>;
  retry: { max_attempts_per_channel: number; backoff_base_seconds: number; backoff_max_seconds: number };
  engagement: {
    study_log_enabled: boolean;
    study_log_deadline: string;
    parent_followup_after_minutes: number;
    escalate_after_consecutive_misses: number;
  };
}

export interface Template {
  key: string;
  description: string;
  subject: string;
  body: string;
  updated_at: string;
  updated_by: string | null;
}

export interface Condition {
  question?: string;
  op?: "eq" | "neq" | "in" | "not_in" | "contains" | "gte" | "lte" | "answered";
  value?: unknown;
  all?: Condition[];
  any?: Condition[];
}

export interface Question {
  id: string;
  text: string;
  help?: string | null;
  type: "single_choice" | "multi_choice" | "text" | "number";
  options: { value: string; label: string }[];
  required?: boolean;
  min?: number | null;
  max?: number | null;
  show_if?: Condition | null;
  branches: { when: Condition; goto: string }[];
  default_next: string | null;
}

export interface QuestionnaireDefinition {
  start: string;
  completion_message?: string;
  questions: Question[];
}

export interface QuestionnaireVersion {
  id: number;
  version: number;
  title: string;
  status: "draft" | "published" | "archived";
  definition: QuestionnaireDefinition;
  created_by: string | null;
  created_at: string;
  updated_at: string;
  published_at: string | null;
  errors?: string[];
}

export interface DemoState {
  now_utc: string;
  now_local: string;
  timezone: string;
  send_window_open: boolean;
  offset_seconds: number;
  faults: Record<string, { mode: string; remaining: number | null }>;
  worker: { worker_id?: string; last_seen?: string; jobs?: number; notifications?: number };
  due_jobs: number;
  pending_jobs: number;
  due_notifications: number;
  pending_notifications: number;
  next_job_at: string | null;
  next_notification_at: string | null;
}
