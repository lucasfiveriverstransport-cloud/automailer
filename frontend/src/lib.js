// Small helpers shared by every screen.

export const APP_VERSION = "13"; // must match APP_VERSION in web_app.py
export const SIG = "__signature__"; // the editor's name for "My signature"
export const BUILTIN = ["port", "service", "name", "email", "company", "first_name", "city", "group", "signature"];
// Two sends can run at the same time: one to carriers and one to customers.
export const LANES = { carriers: "Task 1 · Carriers", customers: "Task 2 · Customers" };

const TOKEN = document.querySelector('meta[name="api-token"]')?.content || "";

export const otherLane = (lane) => (lane === "carriers" ? "customers" : "carriers");
export const runningLanes = (jobs) => Object.entries(jobs || {}).filter(([, j]) => j.running).map(([lane]) => lane);
export const nounFor = (aud, n) =>
  aud === "carriers" ? (n === 1 ? "carrier" : "carriers")
    : aud === "customers" ? (n === 1 ? "customer" : "customers")
      : n === 1 ? "person" : "people";
export const fmt = (n) => Number(n).toLocaleString();
export const label = (f) => {
  const s = f.replace(/_/g, " ").trim();
  return s.charAt(0).toUpperCase() + s.slice(1).toLowerCase();
};
export const plural = (n, one, many) => (n === 1 ? one : many);

// App.jsx listens here: "closed" (the program does not answer), "restarted" (it was started again, so this page's
// key is no longer valid) or "" (fine)
let onLine = () => {};
export const onConnection = (fn) => { onLine = fn; };

export async function api(path, { method = "GET", body, raw, headers = {} } = {}) {
  const opts = { method, headers: { "X-Api-Token": TOKEN, ...headers } };
  if (raw !== undefined) opts.body = raw;
  else if (body !== undefined) {
    opts.body = JSON.stringify(body);
    opts.headers["Content-Type"] = "application/json";
  }
  let res;
  try {
    res = await fetch(path, opts);
  } catch {
    onLine("closed");
    throw new Error("Cannot reach Carrier Mailer. It may have been closed: open it again.");
  }
  onLine(res.status === 403 ? "restarted" : "");
  let data = {};
  try { data = await res.json(); } catch { /* not JSON */ }
  if (!res.ok) {
    const err = new Error(data.error || `Something went wrong (${res.status}).`);
    err.status = res.status;
    err.data = data;  // e.g. { exists: true } when a template with that name is already there
    throw err;
  }
  return data;
}

export function uploadHeaders(file) {
  return { "X-Filename": encodeURIComponent(file.name), "Content-Type": "application/octet-stream" };
}

function download(url, filename) {
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}

// a CSV that opens in Excel (with the byte-order mark Excel needs for accents)
export function saveText(filename, text) {
  download(URL.createObjectURL(new Blob(["﻿" + text], { type: "text/csv;charset=utf-8" })), filename);
}

export function saveRows(filename, cols, rows) {
  // a leading = + - @ would make Excel run the cell as a formula
  const cell = (v) => {
    let s = String(v ?? "");
    if (/^[=+\-@\t\r]/.test(s)) s = "'" + s;
    return `"${s.replace(/"/g, '""')}"`;
  };
  saveText(filename, [cols.join(","), ...rows.map((r) => cols.map((c) => cell(r[c])).join(","))].join("\r\n"));
}

export function rememberValues(values) {
  if (values && Object.values(values).some((v) => v)) localStorage.setItem("cm_last_values", JSON.stringify(values));
}
export function lastValues() {
  try { return JSON.parse(localStorage.getItem("cm_last_values") || "{}"); } catch { return {}; }
}
