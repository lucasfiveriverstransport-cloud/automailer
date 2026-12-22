// Voice ID: the sound side. While "Answer when I say Chomu" and Voice ID are both on, the last 10 seconds of what the
// microphone hears are kept here in memory (never saved, never sent anywhere but this computer's Carrier Mailer).
// When Edge hears his name, the last few seconds go to Carrier Mailer (voice_id.py), which compares them with your
// voiceprint. Learning your voice records three short readings the same way.
// No extra script files (the page allows none), so the sound is read with a ScriptProcessor.
import { api, post } from "./api";

const RATE = 16000;
const KEEP = RATE * 10;

export interface VoiceIdStatus {
  learned: boolean; on: boolean; model: boolean; missing: string; model_mb: number; lines: string[];
  last: { at?: string; score?: number | null; owner?: boolean }; agree?: number;
}

let ctx: AudioContext | null = null;
let stream: MediaStream | null = null;
let node: ScriptProcessorNode | null = null;
let ring = new Float32Array(KEEP);
let pos = 0, filled = 0;
let users = 0;
let listeners: ((chunk: Float32Array) => void)[] = [];

function push(chunk: Float32Array) {
  for (let i = 0; i < chunk.length; i++) { ring[pos] = chunk[i]; pos = (pos + 1) % KEEP; }
  filled = Math.min(KEEP, filled + chunk.length);
  listeners.forEach((l) => l(chunk));
}

/** the microphone's sound at any rate, as 16 kHz */
function to16k(input: Float32Array, rate: number) {
  if (rate === RATE) return new Float32Array(input);
  const n = Math.floor(input.length * RATE / rate);
  const out = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    const x = i * rate / RATE, j = Math.floor(x), f = x - j;
    out[i] = input[j] * (1 - f) + (input[j + 1] ?? input[j]) * f;
  }
  return out;
}

/** Start hearing the microphone (shared: each start needs a stop). False if the microphone is not allowed. */
export async function startTap(): Promise<boolean> {
  users++;
  if (ctx) return true;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 } });
    if (!users) { stream.getTracks().forEach((t) => t.stop()); stream = null; return false; } // stopped meanwhile
    try { ctx = new AudioContext({ sampleRate: RATE }); } catch { ctx = new AudioContext(); }
    const source = ctx.createMediaStreamSource(stream);
    node = ctx.createScriptProcessor(4096, 1, 1);
    const rate = ctx.sampleRate;
    node.onaudioprocess = (e) => push(to16k(e.inputBuffer.getChannelData(0), rate));
    const mute = ctx.createGain();
    mute.gain.value = 0; // a ScriptProcessor only runs when connected: connect it to nothing you can hear
    source.connect(node); node.connect(mute); mute.connect(ctx.destination);
    return true;
  } catch {
    users = Math.max(0, users - 1);
    closeTap();
    return false;
  }
}

export function stopTap() {
  users = Math.max(0, users - 1);
  if (!users) closeTap();
}

function closeTap() {
  try { node?.disconnect(); } catch { /* gone */ }
  stream?.getTracks().forEach((t) => t.stop());
  ctx?.close().catch(() => {});
  ctx = null; stream = null; node = null;
  ring = new Float32Array(KEEP); pos = 0; filled = 0;
}

function toBase64(audio: Float32Array) {
  const pcm = new Int16Array(audio.length);
  for (let i = 0; i < audio.length; i++) pcm[i] = Math.max(-32768, Math.min(32767, Math.round(audio[i] * 32767)));
  const bytes = new Uint8Array(pcm.buffer);
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

/** the last `seconds` of sound, ready to send */
export function lastClip(seconds: number) {
  const n = Math.min(filled, Math.round(seconds * RATE));
  const out = new Float32Array(n);
  for (let i = 0; i < n; i++) out[i] = ring[(pos - n + i + KEEP) % KEEP];
  return toBase64(out);
}

/** Record until stop() is called (or `most` seconds), showing how loud it is (0..1). */
export function record(onLevel: (level: number) => void, most = 10) {
  const parts: Float32Array[] = [];
  let got = 0;
  let finish: (clip: string) => void = () => {};
  const done = new Promise<string>((r) => { finish = r; });
  const stop = () => {
    listeners = listeners.filter((l) => l !== hear);
    clearTimeout(t);
    const all = new Float32Array(got);
    let at = 0;
    for (const p of parts) { all.set(p, at); at += p.length; }
    finish(toBase64(all));
  };
  const hear = (chunk: Float32Array) => {
    parts.push(chunk); got += chunk.length;
    let peak = 0;
    for (let i = 0; i < chunk.length; i++) peak = Math.max(peak, Math.abs(chunk[i]));
    onLevel(Math.min(1, peak * 2.5));
  };
  listeners.push(hear);
  const t = window.setTimeout(stop, most * 1000);
  return { stop, done };
}

export const voiceIdStatus = () => api<{ voice_id: VoiceIdStatus }>("/api/voiceid").then((r) => r.voice_id);

/** Is the voice in the last few seconds yours? Yes whenever it can't be told, so Chomu never goes deaf. */
export async function isOwner(seconds = 6): Promise<boolean> {
  try {
    const r = await post<{ owner: boolean }>("/api/voiceid/check", { clip: lastClip(seconds) });
    return r.owner !== false;
  } catch { return true; }
}

// The rest of the page hears when Voice ID is switched on or off in Settings
const CHANGED = "cm-voiceid-changed";
export const voiceIdChanged = () => window.dispatchEvent(new Event(CHANGED));
export function onVoiceIdChange(fn: () => void) {
  window.addEventListener(CHANGED, fn);
  return () => window.removeEventListener(CHANGED, fn);
}
