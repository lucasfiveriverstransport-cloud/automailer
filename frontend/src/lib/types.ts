import type { ChomuAction } from "./chomu";
// What web_app.py sends to the screens. When something changes there, change it here too.

export type Lane = "carriers" | "customers";
export type Audience = Lane | "follow_up";
export type Importance = "high" | "normal" | "low";
export type TabName = "send" | "list" | "customers" | "templates" | "history" | "unsub" | "settings";

export interface Count { name: string; count: number }
export interface FileInfo { name: string; size: number }
export interface Attachment extends FileInfo { id: string }

export interface Job {
  id: string; campaign: string; port: string; audience: Audience; lane: Lane;
  total: number; sent: number; failed: number; left: number; lines: string[];
  running: boolean; paused: boolean; paused_at: string; waiting: string; resting?: string;
  resumable: boolean; interrupted?: boolean;
  message: string; error: string; from: string; started: string; finished: string;
  bcc_size?: number; importance?: Importance;
  gap?: number; hourly_cap?: number; // seconds between two emails of this send, and its limit of people an hour
  closed?: boolean; // set here when the program itself does not answer
}
export type Jobs = Partial<Record<Lane, Job>>;

export interface Settings {
  provider: string; client_id: string; tenant_id: string; google_client_id: string; google_client_secret: string;
  daily_cap: number | string; delay_seconds: number | string; hourly_cap: number | string; hourly_cap_carriers: number | string;
  opt_out_line: boolean; postal_address: string;
}

export interface CustomerLink {
  path: string; name: string; folder: string; groups: string[]; sheets: string[]; add_dnd: boolean;
  read_at: string; file_saved: string; customers: number; error: string; held: string; unused: string[]; gone: string[];
}

export interface AppState {
  settings: Settings; version: string; provider: string; provider_name: string; ids_ok: boolean;
  user: { email: string; name: string } | null; user_offline: boolean; login: { running: boolean; error: string };
  templates: string[]; templates_ready: string[]; has_signature: boolean; can_read_mail: boolean;
  today: { sent: number; cap: number }; jobs: Jobs;
  ports: Count[]; list: { rows: number; unique_emails: number; ports: number; updated: string } | null; list_error: string;
  can_undo_list: boolean; services_all: string[];
  customers: { unique_emails: number; groups: number; updated: string } | null; customer_groups: Count[];
  customers_error: string; can_undo_customers: boolean; customer_link: CustomerLink | null; replies_checked: string;
  assistant: AssistantKeys;
}

export interface TemplateInfo {
  name: string; subject: string; body: string; was_text: boolean; files: FileInfo[];
  fields: { name: string; label: string; optional: boolean }[];
}

export interface Campaign { campaign: string; sent: number; failed: number; first: string; last: string; to_customers?: boolean }

export interface SendRequest {
  audience: Audience; port?: string; services?: string[]; groups?: string[];
  follow_up?: { campaign: string; days: number; skip_replied: boolean };
  template: string; values: Record<string, string>; signature: boolean; campaign: string; resend: boolean;
  limit: number | null; attachments: string[]; importance: Importance; bcc: number; rest_days?: number;
}

export interface SpamPoint { id: string; title: string; text: string }

export interface PreviewData {
  campaign: string; port: string; services: string[]; audience: Audience; lane: Lane; template: string;
  replied: number; recent: number; reserved: number; importance: Importance;
  bcc_size: number; bcc_groups: number; bcc_note: string; sample_bcc: string[]; can_check_replies: boolean;
  html: boolean; total: number; already: number; unsub: number; bad: number; resend: boolean; to_send: number;
  later_cap: number; later_limit: number; sent_today: number; cap: number; delay: number; minutes: number;
  sample: { to: string; subject: string; preview: string }; attachments: string[]; signature: boolean; problems: string[];
  recipients: { email: string; name: string; company: string; services: string; status: string }[]; preview_file: string;
  spam_check: SpamPoint[]; rest_days: number; rested: number; recent_days: number; hourly_cap: number;
}

export interface BadRow { date: string; email: string; what: string; reason: string; ports: string; campaign: string; status: string; status_date: string }
export interface BadEmails {
  rows: BadRow[]; check: { running: boolean; time: string; message: string; error: string }; minutes: number;
  removed: number; can_read_mail: boolean;
}

export interface ListCheckData {
  id: string; filename: string; port: string; needs_port: boolean; no_port: number; rows: number; unique_emails: number;
  ports: number; port_list: Count[]; new_rows: number; new_ports: string[]; current_rows: number;
  bad_count: number; bad_examples: string[]; blocked: number; skipped_sheets: string[];
  sample: { port: string; service: string; email: string; name: string }[];
}

export interface CustomerSheet {
  sheet: string; group: string; on: boolean; emails: number; new: number; with_company: number; with_name: number;
  warnings: string[]; dnd: string[]; skipped_later: number; sample: { email: string; name: string; company: string; city: string }[];
}
export interface CustomerCheckData {
  id: string; filename: string; current: number; sheets: CustomerSheet[]; skipped: string[];
  link_choices?: { sheet: string; group?: string; on?: boolean }[]; link_add_dnd?: boolean;
}

/** whether the web search key is saved, and its last 4 letters (the key itself never comes to the page) */
export interface AssistantKeys {
  tavily: { saved: boolean; end: string };
  /** free AI services for his brain (OpenUltron's free ones) */
  nvidia: { saved: boolean; end: string };
  openrouter: { saved: boolean; end: string };
  google: { saved: boolean; end: string };
}
/** Chomu's free AI brain: the AI on this computer (Ollama), and which free online ones have a key */
export interface BrainStatus { ollama: string | null; clouds: string[]; on: boolean; using: string }
export interface SearchResult { title: string; url: string; site: string; text: string }
export interface AskReply {
  say: string; kind: "chat" | "help" | "go" | "stats" | "search" | "google" | "do" | "refused" | "problem" | "quiet";
  /** shorter words to say out loud than the text shown */
  speak?: string;
  go?: TabName; answer?: string; results?: SearchResult[]; need_key?: "tavily";
  /** the Google results page that was opened, or could be */
  google?: string;
  /** what was looked up, for "google it" next */
  topic?: string;
  /** a command for the page to carry out with its own buttons (see lib/chomu.ts) */
  action?: ChomuAction;
  /** the language of the reply: English, Hindi or Punjabi */
  lang?: "en" | "hi" | "pa";
}
