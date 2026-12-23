// Small cards (marked data-tilt) lean towards the mouse, like a card held in the hand. One listener for the whole page,
// at most one update per screen frame, and only transforms change, so it costs the laptop's graphics almost nothing.
// Off when Windows is set to reduce animations, and on touch screens.
const MAX = 7; // degrees

export function startTilt() {
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches || !window.matchMedia("(hover: hover)").matches) return () => {};
  let el: HTMLElement | null = null, frame = 0, x = 0, y = 0;
  const reset = (e: HTMLElement) => { for (const v of ["--rx", "--ry", "--lift", "--shine"]) e.style.removeProperty(v); };
  const draw = () => {
    frame = 0;
    if (!el) return;
    const r = el.getBoundingClientRect();
    const px = (x - r.left) / r.width, py = (y - r.top) / r.height;
    el.style.setProperty("--ry", `${((px - 0.5) * 2 * MAX).toFixed(2)}deg`);
    el.style.setProperty("--rx", `${((0.5 - py) * 2 * MAX).toFixed(2)}deg`);
    el.style.setProperty("--gx", `${(px * 100).toFixed(1)}%`);
    el.style.setProperty("--gy", `${(py * 100).toFixed(1)}%`);
    el.style.setProperty("--lift", "-3px");
    el.style.setProperty("--shine", "1");
  };
  const move = (e: PointerEvent) => {
    const t = (e.target as Element | null)?.closest?.<HTMLElement>("[data-tilt]") ?? null;
    if (t !== el) { if (el) reset(el); el = t; }
    x = e.clientX; y = e.clientY;
    if (el && !frame) frame = requestAnimationFrame(draw);
  };
  const leave = () => { if (el) reset(el); el = null; };
  document.addEventListener("pointermove", move, { passive: true });
  document.addEventListener("pointerleave", leave);
  return () => { document.removeEventListener("pointermove", move); document.removeEventListener("pointerleave", leave); cancelAnimationFrame(frame); };
}
