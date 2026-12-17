// Hearing Chomu's name. Speech recognition writes an unusual name in many ways ("Chomu", "Cho Mu", "Chomo",
// "Show Moo", "Shamu"…; in Hindi "चोमू", "चौमू", "चमू"; in Punjabi "ਚੋਮੂ"…), so those all count, plus any way of writing
// it that you taught it in Settings.
// No imports, so it can be checked on its own.

// ch/sh/j + o/u/a (+w) + optional space or dash + m + oo/ou/ew/u/o. Not "show me", "show more" or "chum".
const NAME_RE = /(?:^|[^a-z\u0900-\u097f\u0a00-\u0a7f])((?:ch|sh|j)[aou]{1,2}w?[ -]?m(?:oo|ou|ew|ue|u|o)h?)(?![a-z])/i;
// The same in Hindi letters: च/छ/श/ज with o/au/u/oo (च and छ also without), then म (once or twice) with oo/u/o
const HINDI_NAME_RE = /(?:^|[^\u0900-\u097f])((?:[चछशज][ोौॉुू]|[चछ])\s?(?:म्)?म[ूुो]ं?)(?![\u0900-\u097f])/;
// ...and in Punjabi letters
const PUNJABI_NAME_RE = /(?:^|[^\u0a00-\u0a7f])((?:[ਚਛਜ][ੋੌੁੂ]|(?:ਸ਼|ਸ\u0a3c)[ੋੌੁੂ]|[ਚਛ])\s?ੱ?ਮ[ੂੁੋ]ੰ?)(?![\u0a00-\u0a7f])/;
const LEARNED_KEY = "cm.assistant.wakeWords";
const LETTER = "a-z\u0900-\u097f\u0a00-\u0a7f";

const norm = (s: string) => s.toLowerCase().replace(/[^a-z' \u0900-\u097f\u0a00-\u0a7f]+/g, " ").replace(/\s+/g, " ").trim();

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
  for (const re of [NAME_RE, HINDI_NAME_RE, PUNJABI_NAME_RE]) {
    const m = re.exec(text);
    if (m && (end < 0 || m.index + m[0].length < end)) end = m.index + m[0].length;
  }
  const low = text.toLowerCase();
  for (const w of learned) {
    if (!w) continue;
    const re = new RegExp(`(?:^|[^${LETTER}])${w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/ /g, `[^${LETTER}]+`)}(?![${LETTER}])`);
    const hit = re.exec(low);
    if (hit && (end < 0 || hit.index + hit[0].length < end)) end = hit.index + hit[0].length;
  }
  if (end < 0) return null;
  return { rest: text.slice(end).replace(/^[\s,.!?:;।-]+/, "").replace(/^(?:जी|ਜੀ)(?=\s|$)[\s,।]*/, "").trim() };
}
