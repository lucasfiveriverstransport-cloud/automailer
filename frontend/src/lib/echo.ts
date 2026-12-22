// Chomu's echo guard, from OpenUltron (frontend/src/lib/echo.ts, Apache 2.0): heard words that are Chomu's own
// recent words coming back through the speakers into the microphone are ignored, so he never answers himself.
// An echo repeats his words in order, so a heard word counts only inside a run of 3+ words he also said in a row
// (the first 4 letters are enough: the recognizer mishears a little). Echo = 4+ words, 70% of them in such runs.
// You using a few of his words in your own sentence is not an echo. Works for Hindi and Punjabi words too.

const words = (s: string) => s.toLowerCase().match(/[\p{L}\p{N}']+/gu) ?? [];

export function isPastEcho(heard: string, said: string[]): boolean {
  const h = words(heard);
  const p = words(said.join(" "));
  if (h.length < 4) return false;
  const same = (a: string, b: string) => a === b || (a.length >= 4 && b.startsWith(a.slice(0, 4)));
  const cut = new Array(h.length).fill(false);
  for (let i = 0; i < h.length; i++) {
    for (let j = 0; j < p.length; j++) {
      let k = 0;
      while (i + k < h.length && j + k < p.length && same(h[i + k], p[j + k])) k++;
      if (k >= 3) for (let n = i; n < i + k; n++) cut[n] = true;
    }
  }
  return cut.filter(Boolean).length >= 0.7 * h.length;
}

/** What Chomu said out loud in the last minute (an echo arrives within seconds). */
const spoken: { at: number; text: string }[] = [];
export function rememberSpoken(text: string) {
  const now = Date.now();
  spoken.push({ at: now, text });
  while (spoken.length && (now - spoken[0].at > 60_000 || spoken.length > 12)) spoken.shift();
}
export const isOwnEcho = (heard: string) =>
  isPastEcho(heard, spoken.filter((s) => Date.now() - s.at <= 60_000).map((s) => s.text));
