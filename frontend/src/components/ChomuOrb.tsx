// Chomu's face: OpenUltron's living orb (lib/neuralOrb.ts), in Carrier Mailer's blue. It kneads quietly while idle,
// ripples while you talk, folds and swirls while he thinks, pulses with his voice, flashes when he hears his name
// and glows when an answer is done. Where the browser can't draw it (no WebGL2), the children show instead.
import { useEffect, useRef, useState, type ReactNode } from "react";
import { NeuralOrb } from "../lib/neuralOrb";
import { OrbParams, resolveOrbState, type HudPhase, type OrbState } from "../lib/orbStates";
import { cn } from "cn";

export interface OrbBeats { wakeAt: number; doneAt: number; errorAt: number }

const ACCENT = "#3b82f6"; // the app's blue
const quiet = () => typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;

/** A made-up voice level while he speaks or you talk (Edge doesn't tell how loud), like OpenUltron's demo voice. */
function voiceLevel(t: number, rate: number) {
  return 0.35 + 0.65 * Math.abs(Math.sin(2 * Math.PI * rate * t)) * (0.6 + 0.4 * Math.sin(2 * Math.PI * 1.3 * t + 1));
}

export default function ChomuOrb({ phase, beats, size, grains = 24000, className, children }:
  { phase: HudPhase; beats: OrbBeats; size: number; grains?: number; className?: string; children?: ReactNode }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const now = useRef({ phase, beats });
  now.current = { phase, beats };
  const [ok, setOk] = useState(true);

  useEffect(() => {
    const c = canvas.current;
    if (!c) return;
    const orb = NeuralOrb.create(c, grains);
    if (!orb) { setOk(false); return; }
    const params = new OrbParams();
    let raf = 0, last = 0, since = 0, state: OrbState = "idle", level = 0;
    const still = quiet();
    const frame = (t: number) => {
      raf = requestAnimationFrame(frame);
      if (document.hidden) return;
      if (orb.contextLost) { setOk(false); return; }
      if (still && last && t - last < 250) return; // "reduce motion": a slow, calm orb
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const px = Math.round(size * dpr);
      if (c.width !== px) c.width = c.height = px;
      const { phase: p, beats: b } = now.current;
      const s = resolveOrbState({ phase: p, effort: "normal", tools: 0, wakeAt: b.wakeAt, doneAt: b.doneAt, errorAt: b.errorAt, now: t });
      if (s !== state) { state = s; since = t; }
      const target = p === "speaking" ? voiceLevel(t / 1000, 3.3) : p === "listening" ? 0.5 * voiceLevel(t / 1000, 2.6) : 0;
      level += (target - level) * 0.25;
      const dt = last ? (t - last) / 1000 : 0;
      last = t;
      orb.render({
        t: t / 1000, dt, params: params.step(state, dt), stateAge: (t - since) / 1000,
        amp: p === "speaking" ? level : 0, listen: p === "listening" ? level : 0,
        sinceWake: (t - b.wakeAt) / 1000, sinceDone: (t - b.doneAt) / 1000, accent: ACCENT,
      });
    };
    raf = requestAnimationFrame(frame);
    return () => { cancelAnimationFrame(raf); orb.dispose(); };
  }, [size, grains]);

  return (
    <span className={cn("relative inline-flex items-center justify-center", className)} style={{ width: size, height: size }}>
      {ok ? <canvas ref={canvas} aria-hidden className="size-full" data-chomu-orb={phase} /> : children}
    </span>
  );
}
