// Talking and listening for the assistant.
// Speaking: Edge's own "Natural" voices (free, no account), or ElevenLabs when you chose it in Settings and saved
// its key. Listening: Edge's speech recognition, which sends what you say to Microsoft's speech service.
import { errorText, post } from "./api";

const VOICE_KEY = "cm.assistant.voice"; // "" = the best Edge voice, "elevenlabs", or one Edge voice's name
export const ELEVEN = "elevenlabs";
export const getVoiceChoice = () => localStorage.getItem(VOICE_KEY) || "";
export const setVoiceChoice = (v: string) => localStorage.setItem(VOICE_KEY, v);

const canSpeak = () => "speechSynthesis" in window;

/** English voices of this browser, the natural-sounding ones first */
export function browserVoices(): SpeechSynthesisVoice[] {
  if (!canSpeak()) return [];
  const score = (v: SpeechSynthesisVoice) =>
    (/natural/i.test(v.name) ? 10 : 0) + (/^en-us$/i.test(v.lang) ? 3 : 0) + (/online/i.test(v.name) ? 1 : 0);
  return speechSynthesis.getVoices().filter((v) => /^en(-|$)/i.test(v.lang))
    .sort((a, b) => score(b) - score(a) || a.name.localeCompare(b.name));
}

/** the browser lists its voices a moment after the page opens */
export function onVoicesChanged(fn: () => void) {
  if (!canSpeak()) return () => {};
  speechSynthesis.addEventListener("voiceschanged", fn);
  return () => speechSynthesis.removeEventListener("voiceschanged", fn);
}

let audio: HTMLAudioElement | null = null;
let audioUrl = "";
let turn = 0; // a newer speak() or stopSpeaking() makes an older one give up

export function stopSpeaking() {
  turn++;
  if (canSpeak()) speechSynthesis.cancel();
  if (audio) { audio.onended = audio.onerror = null; audio.pause(); audio = null; }
  if (audioUrl) { URL.revokeObjectURL(audioUrl); audioUrl = ""; }
}

/** Say text out loud; resolves when it has been said or was stopped. If ElevenLabs does not work, Edge's voice
 *  says it instead and onFallback is told why. */
export async function speak(text: string, opts: { eleven: boolean; onFallback?: (why: string) => void } = { eleven: false }) {
  stopSpeaking();
  const mine = turn;
  text = text.trim();
  if (!text) return;
  if (opts.eleven && getVoiceChoice() === ELEVEN) {
    try {
      const r = await post<{ audio: string; type: string }>("/api/assistant/speak", { text });
      if (mine !== turn) return;
      const bytes = Uint8Array.from(atob(r.audio), (c) => c.charCodeAt(0));
      audioUrl = URL.createObjectURL(new Blob([bytes], { type: r.type }));
      const a = new Audio(audioUrl);
      audio = a;
      await new Promise<void>((resolve, reject) => {
        a.onended = () => resolve();
        a.onerror = () => reject(new Error("the sound could not be played"));
        a.play().catch(reject);
      });
      return;
    } catch (e) {
      if (mine !== turn) return;
      opts.onFallback?.(errorText(e));
    }
  }
  await speakWithBrowser(text, mine);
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
  const voices = browserVoices();
  const voice = voices.find((v) => v.name === getVoiceChoice()) || voices[0];
  // Edge stops a long sentence after about 15 seconds, so it is said in short pieces
  const parts: string[] = [];
  for (const s of text.match(/[^.!?;:]+[.!?;:]*\s*/g) || [text]) {
    if (parts.length && (parts[parts.length - 1] + s).length < 220) parts[parts.length - 1] += s;
    else parts.push(s);
  }
  return new Promise<void>((resolve) => {
    // if the browser never says it has finished (no sound device, window hidden), give up after a generous time
    const t = setTimeout(() => { if (mine === turn) speechSynthesis.cancel(); resolve(); }, 8000 + text.length * 120);
    const finish = () => { clearTimeout(t); resolve(); };
    parts.forEach((p, i) => {
      const u = new SpeechSynthesisUtterance(p.trim());
      if (voice) { u.voice = voice; u.lang = voice.lang; } else u.lang = "en-US";
      if (i === parts.length - 1) u.onend = finish;
      u.onerror = finish; // stopped, or the voice is not available
      speechSynthesis.speak(u);
    });
  });
}

// ------------------------------------------------------------------ listening
interface RecognitionResult { isFinal: boolean; 0: { transcript: string } }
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
  const rec = new R();
  rec.lang = "en-US";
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
  rec.onend = () => onEnd(said, problem === "aborted" ? undefined : problem);
  try { rec.start(); } catch { onEnd("", "busy"); return () => {}; }
  return () => { try { rec.stop(); } catch { /* already stopped */ } };
}
