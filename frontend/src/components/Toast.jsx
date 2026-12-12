import { useEffect, useState } from "react";

// The message at the bottom of the screen. Red ones stay longer. Click it to close it.
export default function Toast({ msg }) {
  const [shown, setShown] = useState(null);
  const [leaving, setLeaving] = useState(false);
  useEffect(() => {
    if (!msg) return undefined;
    setShown(msg);
    setLeaving(false);
    const t = setTimeout(() => setLeaving(true), msg.err ? 9000 : 5000);
    return () => clearTimeout(t);
  }, [msg]);
  useEffect(() => {
    if (!leaving) return undefined;
    const t = setTimeout(() => setShown(null), 260);
    return () => clearTimeout(t);
  }, [leaving]);
  if (!shown) return null;
  return (
    <div id="toast" key={shown.id} className={(shown.err ? "err" : "") + (leaving ? " leaving" : "")} role="status"
      style={{ "--toast-ms": `${shown.err ? 9000 : 5000}ms` }} onClick={() => setLeaving(true)} title="Click to close">
      <span className="t-ico" aria-hidden="true">{shown.err ? "!" : "✓"}</span>
      <span>{shown.text}</span>
      <span className="t-bar" aria-hidden="true" />
    </div>
  );
}
