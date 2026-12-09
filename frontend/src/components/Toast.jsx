import { useEffect, useState } from "react";

// The message at the bottom of the screen. Red ones stay longer.
export default function Toast({ msg }) {
  const [shown, setShown] = useState(null);
  useEffect(() => {
    if (!msg) return undefined;
    setShown(msg);
    const t = setTimeout(() => setShown(null), msg.err ? 9000 : 5000);
    return () => clearTimeout(t);
  }, [msg]);
  if (!shown) return null;
  return <div id="toast" className={shown.err ? "err" : ""} role="status">{shown.text}</div>;
}
