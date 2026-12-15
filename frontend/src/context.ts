import { createContext, useContext, type Dispatch, type SetStateAction } from "react";
import type { AppState, BadEmails, Jobs, TabName } from "./lib/types";

export type Signal = "preview" | "list" | "customers" | "templates" | "campaigns";

// Everything the screens share: the program's state, messages, tabs, and the little "signals"
// one screen uses to tell another that something changed (see App.tsx).
export interface AppShared {
  st: AppState | null;
  refresh: () => Promise<AppState>;
  jobs: Jobs;
  setJobs: Dispatch<SetStateAction<Jobs>>;
  todaySent: number;
  tab: TabName;
  showTab: (name: TabName) => void;
  scrollToId: (id: string) => void;
  toast: (text: string, err?: boolean) => void;
  /** wrap a function so its errors become a red message instead of being lost */
  guard: <A extends unknown[], R>(fn: (...args: A) => Promise<R> | R) => (...args: A) => Promise<R | undefined>;
  signals: Record<Signal, number>;
  bump: (name: Signal) => void;
  sendRequest: { campaign: string; n: number } | null;
  editorRequest: { name: string; n: number } | null;
  followUp: (campaign: string) => void;
  openTemplate: (name: string) => void;
  bad: BadEmails | null;
  setBad: (b: BadEmails) => void;
  loadBad: (quiet?: boolean) => Promise<void>;
  startLogin: (readMail?: boolean) => Promise<void>;
}

export const AppContext = createContext<AppShared | null>(null);
export function useApp() {
  const ctx = useContext(AppContext);
  if (!ctx) throw new Error("useApp is only for screens inside App");
  return ctx;
}
