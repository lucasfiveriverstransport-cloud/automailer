// Chomu's commands reach the pages through here, so each one is carried out by the page's own code: the same
// checks, and the same "Are you sure?" boxes as when you click. Chomu himself has no way to send an email.
import type { Lang } from "./lang";
import type { Audience, Lane } from "./types";

export type ChomuAction =
  | { do: "setup"; audience: Audience; port?: string; groups?: string[]; template?: string | null; send: boolean; last?: boolean;
      values?: Record<string, string> }
  | { do: "preview" } | { do: "send" } | { do: "test" }
  | { do: "pause" | "stop" | "continue"; lane: Lane | null }
  | { do: "unsub"; email: string }
  | { do: "add_carrier"; email: string; port: string }
  | { do: "add_customer"; email: string; group: string }
  | { do: "check_bounces" }
  | { do: "template"; name: string }
  | { do: "language"; lang: Lang }
  | { do: "fill"; values?: Record<string, string>; last?: boolean; send?: boolean }
  | { do: "fill_cancel" };

/** tell: says something while the command is still going (e.g. before a confirmation box). Returns what to say at the end. */
export type ChomuHandler = (a: ChomuAction, tell: (text: string) => void) => Promise<string | void>;

// several pages may offer the same command (the preview's Send, and the Send page that first makes a preview):
// the one added last is used, and taking it away gives the command back to the one before
const handlers: { kind: ChomuAction["do"]; fn: ChomuHandler }[] = [];

export function onChomu(kinds: ChomuAction["do"][], fn: ChomuHandler) {
  const mine = kinds.map((kind) => ({ kind, fn }));
  handlers.push(...mine);
  return () => { for (const h of mine) { const i = handlers.indexOf(h); if (i >= 0) handlers.splice(i, 1); } };
}

export function chomuHandler(kind: ChomuAction["do"]) {
  for (let i = handlers.length - 1; i >= 0; i--) if (handlers[i].kind === kind) return handlers[i].fn;
  return null;
}

export async function runChomu(a: ChomuAction, tell: (text: string) => void) {
  const fn = chomuHandler(a.do);
  if (!fn) return "I couldn't do that from here. Use the buttons on the page.";
  return fn(a, tell);
}

/** waits until test() is true (a page has caught up), checking every 50 ms; false after ms */
export async function until(test: () => boolean, ms = 6000) {
  const end = Date.now() + ms;
  while (!test()) {
    if (Date.now() > end) return false;
    await new Promise((r) => setTimeout(r, 50));
  }
  return true;
}

// A question of the Send page waiting for your answer ("Where does it deliver?"): Chomu listens for it without his
// name, and the server puts what you say in that box. Forgotten after a few minutes, or when you do something else.
export interface Pending {
  fields: { name: string; label: string }[]; missing: string[]; field: string;
  /** what to do once every box is filled in: open the send box, send a test, or show the preview */
  next: "send" | "test" | "preview" | ""; at: number;
}
let pending: Pending | null = null;
const PENDING_MS = 4 * 60 * 1000;
export const setPending = (p: Omit<Pending, "at"> | null) => { pending = p && { ...p, at: Date.now() }; };
export const getPending = () => (pending && Date.now() - pending.at < PENDING_MS ? pending : null);
