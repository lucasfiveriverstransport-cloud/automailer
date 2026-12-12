import { useEffect, useRef, useState } from "react";
import { useApp } from "../context.js";
import { fmt } from "../lib.js";

// A button that shows `busyText` and cannot be pressed again while its job runs. Errors become a red toast.
export function BusyButton({ onClick, busyText = "Working…", children, disabled, className = "btn", ...rest }) {
  const { toast } = useApp();
  const [busy, setBusy] = useState(false);
  return (
    <button type="button" className={className} disabled={disabled || busy} {...rest}
      onClick={async (e) => {
        setBusy(true);
        try { await onClick(e); } catch (err) { toast(err.message, true); } finally { setBusy(false); }
      }}>
      {busy ? busyText : children}
    </button>
  );
}

export const Notice = ({ kind = "info", children, ...rest }) => <div className={`notice ${kind}`} {...rest}>{children}</div>;

// true when Windows is set to show fewer animations (Settings > Accessibility > Visual effects)
export const calmMotion = () => window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

// a number that rolls smoothly to its new value instead of jumping
export function useCountUp(value, ms = 650) {
  const isNum = typeof value === "number" && Number.isFinite(value);
  const [shown, setShown] = useState(isNum && !calmMotion() ? 0 : value);
  const at = useRef(isNum && !calmMotion() ? 0 : value);
  useEffect(() => {
    if (!isNum || calmMotion() || typeof at.current !== "number") { at.current = value; setShown(value); return undefined; }
    const from = at.current, start = performance.now();
    if (from === value) return undefined;
    let raf = 0;
    const step = (t) => {
      const k = Math.min((t - start) / ms, 1);
      at.current = Math.round(from + (value - from) * (1 - (1 - k) ** 3));
      setShown(at.current);
      if (k < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [value, isNum, ms]);
  return shown;
}

export const CountUp = ({ n }) => fmt(useCountUp(n));

export const Stat = ({ n, text, main }) => (
  <div className={main ? "stat main" : "stat"}><b><CountUp n={n} /></b><span>{text}</span></div>
);

export function PageHead({ title, sub }) {
  return <div className="page-head"><h1>{title}</h1><p>{sub}</p></div>;
}

// a dashed area to drop a file on, or click to choose one
export function DropZone({ onFile, title, hint, accept }) {
  const { guard } = useApp();
  const [over, setOver] = useState(false);
  const input = useRef(null);
  const pick = () => input.current && input.current.click();
  return (
    <>
      <div className={over ? "drop over" : "drop"} role="button" tabIndex={0} onClick={pick}
        onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } }}
        onDragEnter={(e) => { e.preventDefault(); setOver(true); }}
        onDragOver={(e) => { e.preventDefault(); setOver(true); }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); guard(onFile)(e.dataTransfer.files[0]); }}>
        <div className="icon">📄</div>
        <div className="big">{title}</div>
        <div className="hint">{hint}</div>
      </div>
      <input type="file" className="hidden" accept={accept} ref={input}
        onChange={(e) => { const f = e.target.files[0]; e.target.value = ""; guard(onFile)(f); }} />
    </>
  );
}

export function Steps({ items, on }) {
  return (
    <ol className="steps">
      {items.map((t, i) => <li key={t} className={i === on - 1 ? "on" : ""}>{`${i + 1}. ${t}`}</li>)}
    </ol>
  );
}

export function FileChip({ name, size, onRemove }) {
  const { guard } = useApp();
  return (
    <span className="file-chip">
      {`${name} (${Math.ceil(size / 1024)} KB)`}
      <button type="button" title="Remove" onClick={guard(onRemove)}>×</button>
    </span>
  );
}
