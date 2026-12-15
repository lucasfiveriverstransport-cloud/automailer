import { useSyncExternalStore } from "react";
import { remember, remembered } from "./api";

// Light, dark, or whatever Windows is set to. Light to start with; the choice is kept on this computer.
export type Theme = "light" | "dark" | "system";
const windowsDark = window.matchMedia("(prefers-color-scheme: dark)");
const listeners = new Set<() => void>();
let theme = remembered<Theme>("cm_theme", "light");

const isDark = () => theme === "dark" || (theme === "system" && windowsDark.matches);
function apply() {
  document.documentElement.classList.toggle("dark", isDark());
  listeners.forEach((fn) => fn());
}
windowsDark.addEventListener("change", apply);
apply();

export function setTheme(t: Theme) {
  theme = t;
  remember("cm_theme", t);
  apply();
}
const subscribe = (fn: () => void) => { listeners.add(fn); return () => { listeners.delete(fn); }; };
export const useTheme = () => useSyncExternalStore(subscribe, () => theme);
export const useDark = () => useSyncExternalStore(subscribe, isDark);
