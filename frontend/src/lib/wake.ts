// Hearing Chomu's name. Speech recognition writes an unusual name in many ways ("Chomu", "Cho Mu", "Chomo",
// "Show Moo", "Shamu"…), so those all count, plus any way of writing it that you taught it in Settings.
// No imports, so it can be checked on its own.

// ch/sh/j + o/u/a (+w) + optional space or dash + m + oo/ou/ew/u/o. Not "show me", "show more" or "chum".
const NAME_RE = /(?:^|[^a-z])((?:ch|sh|j)[aou]{1,2}w?[ -]?m(?:oo|ou|ew|ue|u|o)h?)(?![a-z])/i;
const LEARNED_KEY = "cm.assistant.wakeWords";

const norm = (s: string) => s.toLowerCase().replace(/[^a-z' ]+/g, " ").replace(/\s+/g, " ").trim();

export function learnedNames(): string[] {
  try {
    const v = JSON.parse(localStorage.getItem(LEARNED_KEY) || "[]");
    return Array.isArray(v) ? v.filter((x) => typeof x === "string").slice(0, 10) : [];
  } catch { return []; }
}
export function learnName(heard: string) {
  const n = norm(heard);
  if (!n || n.length > 30 || n.split(" ").length > 3) return false;
  localStorage.setItem(LEARNED_KEY, JSON.stringify([...new Set([n, ...learnedNames()])].slice(0, 10)));
  return true;
}
export const forgetNames = () => localStorage.removeItem(LEARNED_KEY);

/** If the name was said, what came after it ("" if nothing); otherwise null. */
export function findWake(text: string, learned: string[] = []): { rest: string } | null {
  let end = -1;
  const m = NAME_RE.exec(text);
  if (m) end = m.index + m[0].length;
  const low = text.toLowerCase();
  for (const w of learned) {
    if (!w) continue;
    const re = new RegExp(`(?:^|[^a-z])${w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/ /g, "[^a-z]+")}(?![a-z])`);
    const hit = re.exec(low);
    if (hit && (end < 0 || hit.index + hit[0].length < end)) end = hit.index + hit[0].length;
  }
  if (end < 0) return null;
  return { rest: text.slice(end).replace(/^[\s,.!?:;-]+/, "").trim() };
}
