// Talking and listening for Chomu, the assistant.
// Speaking: Edge's own "Natural" voices (free, no account), a child's voice (Ana) unless you chose another; Hindi and
// Punjabi with Edge's Hindi voice (Swara unless you chose Madhur). Edge has no Hindi child's voice, so the Hindi voice
// is made higher and a little quicker to sound like a child (Settings: child, young or its own). Edge has no Punjabi
// voice: Punjabi is read out in Hindi letters, which a Hindi voice says well.
// Listening: Edge's speech recognition, which sends what you say to Microsoft's speech service, in Chomu's language.
// Chomu only ever speaks to answer you: nothing here talks on its own.
import { getLang, gurmukhiToDevanagari, hasIndic, LISTEN_AS } from "./lang";
import { findWake, learnedNames } from "./wake";

const VOICE_KEY = "cm.assistant.voice"; // "" = Chomu's own voice, or one Edge voice's name
export const getVoiceChoice = () => localStorage.getItem(VOICE_KEY) || "";
export const setVoiceChoice = (v: string) => localStorage.setItem(VOICE_KEY, v);

const canSpeak = () => "speechSynthesis" in window;

const CHILD_RE = /\b(?:ana|maisie)\b/i; // Edge's two natural children's voices (American, British)

/** English voices of this browser: the children's voices first, then the natural-sounding ones */
export function browserVoices(): SpeechSynthesisVoice[] {
  if (!canSpeak()) return [];
  const score = (v: SpeechSynthesisVoice) => (CHILD_RE.test(v.name) && /natural/i.test(v.name) ? 20 : 0) +
    (/natural/i.test(v.name) ? 10 : 0) + (/^en-us$/i.test(v.lang) ? 3 : 0) + (/online/i.test(v.name) ? 1 : 0);
  return speechSynthesis.getVoices().filter((v) => /^en(-|$)/i.test(v.lang))
    .sort((a, b) => score(b) - score(a) || a.name.localeCompare(b.name));
}

/** Edge's Hindi voices, the natural ones first, Swara (a young woman's voice) before Madhur */
export function hindiVoices(): SpeechSynthesisVoice[] {
  if (!canSpeak()) return [];
  const score = (v: SpeechSynthesisVoice) => (/natural/i.test(v.name) ? 10 : 0) + (/स्वरा|swara/i.test(v.name) ? 5 : 0) +
    (/online/i.test(v.name) ? 1 : 0);
  return speechSynthesis.getVoices().filter((v) => /^hi(-|$)/i.test(v.lang)).sort((a, b) => score(b) - score(a) || a.name.localeCompare(b.name));
}
const HINDI_VOICE_KEY = "cm.assistant.voiceHi"; // "" = Swara, or one Edge Hindi voice's name
export const getHindiVoiceChoice = () => localStorage.getItem(HINDI_VOICE_KEY) || "";
export const setHindiVoiceChoice = (v: string) => localStorage.setItem(HINDI_VOICE_KEY, v);
// How the Hindi voice sounds: Edge has no Hindi child's voice, so "child" makes it higher and a little quicker
export type HindiSound = "child" | "young" | "normal";
const HINDI_SOUND_KEY = "cm.assistant.soundHi";
export const HINDI_SOUNDS: Record<HindiSound, { pitch: number; rate: number; name: string }> = {
  child: { pitch: 1.6, rate: 1.08, name: "Like a child (Chomu)" },
  young: { pitch: 1.3, rate: 1.04, name: "Younger" },
  normal: { pitch: 1, rate: 1, name: "The voice as it is" },
};
export const getHindiSound = (): HindiSound => {
  const v = localStorage.getItem(HINDI_SOUND_KEY);
  return v === "young" || v === "normal" ? v : "child";
};
export const setHindiSound = (v: HindiSound) => localStorage.setItem(HINDI_SOUND_KEY, v);
/** "Microsoft स्वरा Online (Natural) - Hindi (India)" -> "Swara" */
export const voiceLabel = (name: string) => {
  const short = name.replace(/^Microsoft /, "").replace(/ Online.*$| - .*$/, "");
  return ({ "स्वरा": "Swara", "मधुर": "Madhur" } as Record<string, string>)[short] || short;
};

/** Chomu's own voice: Ana, a child's voice, when Edge has it */
export function chomuVoice() {
  const v = browserVoices()[0];
  return v && CHILD_RE.test(v.name) ? v : undefined;
}

/** the browser lists its voices a moment after the page opens */
export function onVoicesChanged(fn: () => void) {
  if (!canSpeak()) return () => {};
  speechSynthesis.addEventListener("voiceschanged", fn);
  return () => speechSynthesis.removeEventListener("voiceschanged", fn);
}

let turn = 0; // a newer speak() or stopSpeaking() makes an older one give up

export function stopSpeaking() {
  turn++;
  if (canSpeak()) speechSynthesis.cancel();
}

/** Say text out loud with Edge's voice; resolves when it has been said or was stopped */
export async function speak(text: string) {
  stopSpeaking();
  const mine = turn;
  text = text.trim();
  if (!text) return;
  pauseWake(); // so Chomu does not hear himself say his own name
  try {
    await speakWithBrowser(text, mine);
  } finally {
    resumeWake();
  }
}

/** Edge lists its natural voices a moment after the page opens: wait for them (at most 2 seconds) */
function voicesReady() {
  if (!canSpeak() || speechSynthesis.getVoices().length) return Promise.resolve();
  return new Promise<void>((resolve) => {
    const done = () => { clearTimeout(t); speechSynthesis.removeEventListener("voiceschanged", done); resolve(); };
    const t = setTimeout(done, 2000);
    speechSynthesis.addEventListener("voiceschanged", done);
  });
}

async function speakWithBrowser(text: string, mine: number) {
  if (!canSpeak()) return;
  await voicesReady();
  if (mine !== turn) return;
  // Hindi or Punjabi letters: a Hindi voice (Punjabi in Hindi letters); English: Chomu's English voice
  const indic = hasIndic(text);
  if (indic) text = gurmukhiToDevanagari(text);
  const hindi = hindiVoices();
  const english = browserVoices();
  const voice = indic ? hindi.find((v) => v.name === getHindiVoiceChoice()) || hindi[0]
    : english.find((v) => v.name === getVoiceChoice()) || english[0];
  const child = !!voice && CHILD_RE.test(voice.name);
  const own = !getVoiceChoice(); // Chomu's own English voice, not one you picked
  // Edge stops a long sentence after about 15 seconds, so it is said in short pieces
  const parts: string[] = [];
  for (const s of text.match(/[^.!?;:।]+[.!?;:।]*\s*/g) || [text]) {
    if (parts.length && (parts[parts.length - 1] + s).length < 220) parts[parts.length - 1] += s;
    else parts.push(s);
  }
  return new Promise<void>((resolve) => {
    // if the browser never says it has finished (no sound device, window hidden), give up after a generous time
    const t = setTimeout(() => { if (mine === turn) speechSynthesis.cancel(); resolve(); }, 8000 + text.length * 120);
    const finish = () => { clearTimeout(t); resolve(); };
    parts.forEach((p, i) => {
      const u = new SpeechSynthesisUtterance(p.trim());
      if (voice) { u.voice = voice; u.lang = voice.lang; } else u.lang = indic ? "hi-IN" : "en-US";
      if (indic) { const how = HINDI_SOUNDS[getHindiSound()]; u.pitch = how.pitch; u.rate = how.rate; } else {
        if (own && !child) u.pitch = 1.35; // no child's voice here: a younger-sounding grown-up one
        u.rate = 1.02;
      }
      if (i === parts.length - 1) u.onend = finish;
      u.onerror = finish; // stopped, or the voice is not available
      speechSynthesis.speak(u);
    });
  });
}

// ------------------------------------------------------------------ listening
interface RecognitionResult { isFinal: boolean; length: number; [alt: number]: { transcript: string } }
interface Recognition {
  lang: string; interimResults: boolean; continuous: boolean; maxAlternatives: number;
  start(): void; stop(): void; abort(): void;
  onresult: ((e: { resultIndex: number; results: ArrayLike<RecognitionResult> }) => void) | null;
  onerror: ((e: { error: string }) => void) | null;
  onend: (() => void) | null;
}
type RecognitionClass = new () => Recognition;
const Recognizer = (): RecognitionClass | undefined => {
  const w = window as unknown as { SpeechRecognition?: RecognitionClass; webkitSpeechRecognition?: RecognitionClass };
  return w.SpeechRecognition || w.webkitSpeechRecognition;
};
export const canListen = () => !!Recognizer();

/** Listen for one question. onText shows the words while you speak; onEnd gets what you said ("" for nothing)
 *  and, if it went wrong, why ("not-allowed", "no-speech", "network", "audio-capture"…). Returns a function
 *  that stops listening (what was heard so far still counts). */
export function listen(onText: (words: string) => void, onEnd: (said: string, problem?: string) => void) {
  const R = Recognizer();
  if (!R) { onEnd("", "unsupported"); return () => {}; }
  pauseWake(); // one microphone listener at a time
  const rec = new R();
  rec.lang = LISTEN_AS[getLang()];
  rec.interimResults = true;
  rec.continuous = false;
  rec.maxAlternatives = 1;
  let said = "", problem: string | undefined;
  rec.onresult = (e) => {
    let final = "", interim = "";
    for (let i = 0; i < e.results.length; i++) {
      const r = e.results[i];
      if (r.isFinal) final += r[0].transcript; else interim += r[0].transcript;
    }
    said = final.trim();
    onText((final + interim).trim());
  };
  rec.onerror = (e) => { problem = e.error; };
  rec.onend = () => { resumeWake(); onEnd(said, problem === "aborted" ? undefined : problem); };
  try { rec.start(); } catch { resumeWake(); onEnd("", "busy"); return () => {}; }
  return () => { try { rec.stop(); } catch { /* already stopped */ } };
}

// ------------------------------------------------------------------ waiting for "Chomu"
// Only while you switched on "Answer when I say Chomu": the microphone stays on and Edge's speech service writes
// down what it hears; everything without his name is thrown away at once, here in the page. Paused while Chomu
// talks or listens to a question.
interface WakeHandler { onWake: (rest: string) => void; onProblem: (problem: string) => void; onIgnored?: () => void }
// Voice ID (voiceprint.ts): when set, asked whether it was your voice before he answers to his name
let voiceGate: (() => Promise<boolean>) | null = null;
export const setVoiceGate = (gate: (() => Promise<boolean>) | null) => { voiceGate = gate; };
let wake: WakeHandler | null = null;
let wakeRec: Recognition | null = null;
let paused = 0;
let restartTimer = 0;
let quickEnds = 0;
const FATAL = new Set(["not-allowed", "service-not-allowed", "audio-capture", "language-not-supported"]);

export function startWake(h: WakeHandler) {
  wake = h;
  quickEnds = 0;
  if (!Recognizer()) { wake = null; h.onProblem("unsupported"); return; }
  scheduleWake(0);
}
export function stopWake() {
  wake = null;
  clearTimeout(restartTimer);
  dropWakeRec();
}

function dropWakeRec() {
  const r = wakeRec;
  wakeRec = null;
  if (!r) return;
  r.onresult = r.onerror = r.onend = null;
  try { r.abort(); } catch { /* already stopped */ }
}
/** Stop listening for his name for a while (learning your voice): each hold needs a release */
export const holdWake = () => pauseWake();
export const releaseWake = () => resumeWake();
function pauseWake() { paused++; clearTimeout(restartTimer); dropWakeRec(); }
function resumeWake() { paused = Math.max(0, paused - 1); if (!paused) scheduleWake(700); }
function scheduleWake(ms: number) {
  clearTimeout(restartTimer);
  if (wake && !paused) restartTimer = window.setTimeout(runWake, ms);
}

function runWake() {
  const R = Recognizer();
  if (!wake || paused || wakeRec || !R) return;
  const rec = new R();
  wakeRec = rec;
  rec.lang = LISTEN_AS[getLang()];
  rec.continuous = true;
  rec.interimResults = false;
  rec.maxAlternatives = 3;
  const began = Date.now();
  let problem = "";
  rec.onresult = (e) => {
    for (let i = e.resultIndex; i < e.results.length; i++) {
      const r = e.results[i];
      if (!r.isFinal) continue;
      for (let a = 0; a < r.length; a++) {
        const hit = findWake(r[a].transcript, learnedNames());
        if (!hit || !wake) continue;
        const h = wake;
        dropWakeRec();
        scheduleWake(1500); // if nothing follows (no reply to speak, no question to hear), keep waiting for his name
        if (!voiceGate) { h.onWake(hit.rest); return; }
        // Voice ID: only your voice wakes him; the TV and other people are ignored without a word
        voiceGate().then((yours) => { if (wake !== h) return; if (yours) h.onWake(hit.rest); else h.onIgnored?.(); });
        return;
      }
    }
  };
  rec.onerror = (e) => { problem = e.error; };
  rec.onend = () => {
    if (wakeRec !== rec) return;
    wakeRec = null;
    if (FATAL.has(problem)) { const h = wake; stopWake(); h?.onProblem(problem); return; }
    // Edge ends a long listen now and then: start again. If it keeps ending at once (no internet), wait longer.
    quickEnds = Date.now() - began < 3000 ? quickEnds + 1 : 0;
    scheduleWake(quickEnds ? Math.min(60000, 1000 * 2 ** quickEnds) : 250);
  };
  try { rec.start(); } catch { wakeRec = null; scheduleWake(2000); }
}
