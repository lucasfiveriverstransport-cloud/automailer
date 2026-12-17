// Small helpers shared by every screen.
import type { Audience, Jobs, Lane } from "./types";

export const APP_VERSION = "20"; // must match APP_VERSION in web_app.py
export const SIG = "__signature__"; // the editor's name for "My signature"
export const BUILTIN = ["port", "service", "name", "email", "company", "first_name", "city", "group", "signature"];
// Two sends can run at the same time: one to carriers and one to customers.
export const LANES: Record<Lane, string> = { carriers: "Task 1 · Carriers", customers: "Task 2 · Customers" };
export const LANE_NAMES = Object.keys(LANES) as Lane[];

const TOKEN = document.querySelector<HTMLMetaElement>('meta[name="api-token"]')?.content || "";

export const otherLane = (lane: Lane): Lane => (lane === "carriers" ? "customers" : "carriers");
export const runningLanes = (jobs: Jobs | null): Lane[] => LANE_NAMES.filter((l) => jobs?.[l]?.running);
export const plural = (n: number, one: string, many: string) => (n === 1 ? one : many);
export const nounFor = (aud: Audience, n: number) =>
  aud === "carriers" ? plural(n, "carrier", "carriers") : aud === "customers" ? plural(n, "customer", "customers") : plural(n, "person", "people");
export const fmt = (n: number | string) => Number(n).toLocaleString();
/** "rate_request" reads better as "Rate request" */
export const label = (f: string) => {
  const s = f.replace(/_/g, " ").trim();
  return s.charAt(0).toUpperCase() + s.slice(1).toLowerCase();
};
export const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** "2026-12-15T14:36:49" or "2026-12-15 14:36" as "Dec 15, 2:36 PM" (with the year when it is not this year) */
export function when(ts: string, withTime = true) {
  const d = new Date(ts.trim().replace(" ", "T"));
  if (!ts || Number.isNaN(d.getTime())) return ts;
  const year = d.getFullYear() === new Date().getFullYear() ? undefined : "numeric";
  return d.toLocaleString("en-US", { month: "short", day: "numeric", year, ...(withTime ? { hour: "numeric", minute: "2-digit" } : {}) });
}

/** 470 minutes as "7 h 50 min" */
export function duration(minutes: number) {
  const m = Math.max(1, Math.round(minutes));
  if (m < 60) return `${m} ${plural(m, "minute", "minutes")}`;
  return m % 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${m / 60} ${plural(m / 60, "hour", "hours")}`;
}

export class ApiError extends Error {
  status = 0;
  data: { error?: string; exists?: boolean } = {}; // e.g. { exists: true } when a template with that name is already there
}

// App.tsx listens here: "closed" (the program does not answer), "restarted" (it was started again, so this page's
// key is no longer valid) or "" (fine)
export type Connection = "" | "closed" | "restarted";
let onLine: (state: Connection) => void = () => {};
export const onConnection = (fn: (state: Connection) => void) => { onLine = fn; };

interface Options { method?: "GET" | "POST"; body?: unknown; raw?: BodyInit; headers?: Record<string, string> }

// eslint-disable-next-line @typescript-eslint/no-explicit-any
export async function api<T = any>(path: string, { method = "GET", body, raw, headers = {} }: Options = {}): Promise<T> {
  const opts: RequestInit & { headers: Record<string, string> } = { method, headers: { "X-Api-Token": TOKEN, ...headers } };
  if (raw !== undefined) opts.body = raw;
  else if (body !== undefined) {
    opts.body = JSON.stringify(body);
    opts.headers["Content-Type"] = "application/json";
  }
  let res: Response;
  try {
    res = await fetch(path, opts);
  } catch {
    onLine("closed");
    throw new ApiError("Cannot reach Carrier Mailer. It may have been closed: open it again.");
  }
  onLine(res.status === 403 ? "restarted" : "");
  let data: ApiError["data"] = {};
  try { data = await res.json(); } catch { /* not JSON */ }
  if (!res.ok) {
    const err = new ApiError(data.error || `Something went wrong (${res.status}).`);
    err.status = res.status;
    err.data = data;
    throw err;
  }
  return data as T;
}

export const post = <T = any,>(path: string, body?: unknown) => api<T>(path, { method: "POST", body });

export function uploadFile<T>(path: string, file: File) {
  return api<T>(path, { method: "POST", raw: file,
    headers: { "X-Filename": encodeURIComponent(file.name), "Content-Type": "application/octet-stream" } });
}

function download(url: string, filename: string) {
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}

/** a CSV that opens in Excel (with the byte-order mark Excel needs for accents) */
export function saveText(filename: string, text: string) {
  download(URL.createObjectURL(new Blob(["\uFEFF" + text], { type: "text/csv;charset=utf-8" })), filename);
}

export function saveRows<T extends object>(filename: string, cols: (keyof T & string)[], rows: T[]) {
  // a leading = + - @ would make Excel run the cell as a formula
  const cell = (v: unknown) => {
    let s = String(v ?? "");
    if (/^[=+\-@\t\r]/.test(s)) s = "'" + s;
    return `"${s.replace(/"/g, '""')}"`;
  };
  saveText(filename, [cols.join(","), ...rows.map((r) => cols.map((c) => cell(r[c])).join(","))].join("\r\n"));
}

/** something kept on this computer between visits; a private window simply does not remember it */
export function remembered<T>(key: string, fallback: T): T {
  try {
    const v = JSON.parse(localStorage.getItem(key) || "null");
    return v && typeof v === typeof fallback ? v : fallback;
  } catch { return fallback; }
}
export function remember(key: string, value: unknown) {
  try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* not remembered */ }
}
export const lastValues = () => remembered<Record<string, string>>("cm_last_values", {});
export function rememberValues(values?: Record<string, string>) {
  if (values && Object.values(values).some((v) => v)) remember("cm_last_values", values);
}
