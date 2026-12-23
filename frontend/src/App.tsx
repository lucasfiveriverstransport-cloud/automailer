import { useCallback, useEffect, useMemo, useRef, useState, type ComponentType } from "react";
import { toast as popup } from "sonner";
import { AppContext, type AppShared, type Signal } from "./context";
import { APP_VERSION, LANE_NAMES, api, errorText, fmt, onConnection, post, runningLanes, type Connection } from "./lib/api";
import type { AppState, BadEmails, Job, Jobs, TabName } from "./lib/types";
import Assistant from "./components/Assistant";
import { ConfirmHost } from "./components/confirm";
import { Notice } from "./components/shared";
import SetupChecklist from "./components/SetupChecklist";
import Sidebar from "./components/Sidebar";
import { Button } from "./components/ui/button";
import { Toaster } from "./components/ui/sonner";
import { startTilt } from "./lib/tilt";
import { TooltipProvider } from "./components/ui/tooltip";
import SendPage from "./pages/SendPage";
import CarrierListPage from "./pages/CarrierListPage";
import CustomerListPage from "./pages/CustomerListPage";
import TemplatesPage from "./pages/TemplatesPage";
import HistoryPage from "./pages/HistoryPage";
import BouncedPage from "./pages/BouncedPage";
import SettingsPage from "./pages/SettingsPage";

const PAGES: [TabName, ComponentType<{ active: boolean }>][] = [
  ["send", SendPage], ["list", CarrierListPage], ["customers", CustomerListPage], ["templates", TemplatesPage],
  ["history", HistoryPage], ["unsub", BouncedPage], ["settings", SettingsPage],
];

export default function App() {
  const [st, setSt] = useState<AppState | null>(null);  // /api/state: lists, sign-in, settings, today's count…
  const [jobs, setJobs] = useState<Jobs>({});   // the two sends (carriers, customers), kept fresh while one runs
  const [tab, setTab] = useState<TabName>("send");
  const [bad, setBad] = useState<BadEmails | null>(null);  // failed and bounced emails
  // counters one screen raises to tell another that something changed
  const [signals, setSignals] = useState<Record<Signal, number>>({ preview: 0, list: 0, customers: 0, templates: 0, campaigns: 0 });
  const [sendRequest, setSendRequest] = useState<AppShared["sendRequest"]>(null);     // e.g. "follow up on this campaign" from History
  const [editorRequest, setEditorRequest] = useState<AppShared["editorRequest"]>(null); // "open this template" from the Send page
  const [conn, setConn] = useState<Connection>("");  // "closed" or "restarted" when the program does not answer this page
  const [loadErr, setLoadErr] = useState("");   // why the first load did not work (it is tried again by itself)
  const todayBase = useRef<Partial<Record<string, { id: string; sent: number }>>>({});
  const loginTimer = useRef<ReturnType<typeof setInterval>>(undefined);
  const misses = useRef(0);
  const load = useRef({ at: 0, ok: false, busy: false, offline: false });  // how the last /api/state went

  // red messages stay longer
  const toast = useCallback((text: string, err = false) => {
    if (err) popup.error(text, { duration: 9000 }); else popup.success(text, { duration: 5000 });
  }, []);
  const guard = useCallback<AppShared["guard"]>((fn) => async (...args) => {
    try { return await fn(...args); } catch (e) { toast(errorText(e), true); return undefined; }
  }, [toast]);
  const bump = useCallback((name: Signal) => setSignals((s) => ({ ...s, [name]: s[name] + 1 })), []);

  const refresh = useCallback(async () => {
    load.current = { ...load.current, at: Date.now(), busy: true };
    let s: AppState;
    try {
      s = await api<AppState>("/api/state");
      load.current = { at: Date.now(), ok: true, busy: false, offline: !!s.user_offline };
      setLoadErr("");
    } catch (e) {
      load.current = { ...load.current, at: Date.now(), ok: false, busy: false };
      setLoadErr(errorText(e));
      throw e;
    }
    s.provider = s.provider || "microsoft";
    s.provider_name = s.provider_name || "Microsoft";
    s.services_all = s.services_all || [];
    // "Sent today" counts up live: today's count from here, plus what running sends send after this
    todayBase.current = Object.fromEntries(LANE_NAMES.flatMap((lane) => { const j = s.jobs?.[lane]; return j ? [[lane, { id: j.id, sent: j.sent }]] : []; }));
    setSt(s);
    setJobs(s.jobs || {});
    return s;
  }, []);

  const showTab = useCallback((name: TabName) => { setTab(name); window.scrollTo(0, 0); }, []);
  // scroll to a part of the page once React has drawn it (asking straight away could be too early)
  const [scrollReq, setScrollReq] = useState<{ id: string; n: number } | null>(null);
  const scrollToId = useCallback((id: string) => setScrollReq({ id, n: Date.now() + Math.random() }), []);
  useEffect(() => {
    if (scrollReq) document.getElementById(scrollReq.id)?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [scrollReq]);
  const followUp = useCallback((campaign: string) => { showTab("send"); setSendRequest({ campaign, n: Date.now() }); }, [showTab]);
  const openTemplate = useCallback((name: string) => { showTab("templates"); setEditorRequest({ name, n: Date.now() }); }, [showTab]);

  const loadBad = useCallback(async (quiet = false) => {
    try { setBad(await api("/api/bad-emails")); } catch (e) { if (!quiet) toast(errorText(e), true); }
  }, [toast]);

  const startLogin = useCallback(async (readMail = false) => {
    await post("/api/login", { read_mail: readMail });
    const s0 = await refresh();
    toast(readMail ? "A Microsoft page is opening in your browser. Sign in and click Accept."
      : `A ${s0.provider_name} sign-in page is opening in your browser. Finish signing in there.`);
    if (loginTimer.current) return;
    loginTimer.current = setInterval(async () => {
      const s = await refresh().catch(() => null);
      if (!s || s.login.running) return;
      clearInterval(loginTimer.current);
      loginTimer.current = undefined;
      if (s.login.error) toast(s.login.error, true);
      else if (readMail && s.can_read_mail) {
        toast("Done. Looking for bounced emails now; after this it happens automatically.");
        try { setBad(await post("/api/bad-emails/check")); } catch (e) { toast(errorText(e), true); }
        bump("preview");
      } else if (s.user) toast(`Signed in as ${s.user.email}.`);
    }, 2000);
  }, [refresh, toast, bump]);

  // one missed answer can be a hiccup; two in a row mean the program is closed
  useEffect(() => {
    onConnection((state) => {
      misses.current = state === "closed" ? misses.current + 1 : 0;
      if (state !== "closed" || misses.current >= 2) setConn(state);
    });
    return () => onConnection(() => {});
  }, []);

  // first load
  useEffect(() => { refresh().catch(() => {}); }, [refresh]);
  useEffect(() => startTilt(), []);
  // keep the page up to date by itself: every few seconds while something is wrong, else once a minute (so "sent
  // today" starts again after midnight), and straight away when you come back to a page that was left open
  useEffect(() => {
    const look = () => {
      const l = load.current;
      if (document.hidden || l.busy) return;
      if (Date.now() - l.at >= (!l.ok ? 3000 : l.offline ? 6000 : 60000)) refresh().catch(() => {});
    };
    const t = setInterval(look, 1500);
    document.addEventListener("visibilitychange", look);
    window.addEventListener("focus", look);
    return () => { clearInterval(t); document.removeEventListener("visibilitychange", look); window.removeEventListener("focus", look); };
  }, [refresh]);
  useEffect(() => () => loginTimer.current && clearInterval(loginTimer.current), []);

  // while a send runs, ask for its progress every 1.5 seconds
  const runningKey = runningLanes(jobs).join();
  useEffect(() => {
    if (!runningKey) return undefined;
    const t = setInterval(async () => {
      try {
        const { jobs: now } = await api<{ jobs: Jobs }>("/api/job");
        setJobs(now);
        if (runningLanes(now).join() !== runningKey) {  // a send finished (or one was started from another window)
          for (const lane of LANE_NAMES.filter((l) => runningKey.split(",").includes(l))) {
            const j = now[lane];
            if (j && !j.running) {
              toast(j.error ? `The send to ${lane} stopped: ${j.error}`
                : `Send to ${lane}: ${j.message === "Finished." ? "finished" : j.message.replace(/\.$/, "").toLowerCase()}, ` +
                  `${fmt(j.sent)} sent${j.failed ? `, ${fmt(j.failed)} failed` : ""}.`, !!j.error);
            }
          }
          bump("campaigns");  // the send just made is now one to follow up
          await refresh();
        }
      } catch { /* server busy or closed; keep trying */ }
    }, 1500);
    return () => clearInterval(t);
  }, [runningKey, refresh, bump, toast]);

  // when the program is closed, its sends are not running any more, whatever the last answer said
  const shownJobs = useMemo<Jobs>(() => {
    if (!conn) return jobs;
    const cut = (j: Job): Job => (j.running ? { ...j, running: false, resumable: false, interrupted: true, closed: true,
      left: Math.max(j.total - j.sent - j.failed, 0) } : j);
    return Object.fromEntries(Object.values(jobs).map((j) => [j.lane, cut(j)]));
  }, [jobs, conn]);

  // the browser tab shows how sending is going, so it can be seen from another tab
  useEffect(() => {
    const run = Object.values(shownJobs).filter((j) => j.running);
    if (!run.length) { document.title = "Carrier Mailer"; return; }
    const total = run.reduce((n, j) => n + j.total, 0), done = run.reduce((n, j) => n + j.sent + j.failed, 0);
    const word = run.every((j) => j.paused) ? "Paused" : "Sending";
    document.title = `${word} ${total ? Math.round((100 * done) / total) : 0}% · Carrier Mailer`;
  }, [shownJobs]);

  // a file dropped outside a drop area would make the browser open it and leave this page
  useEffect(() => {
    const stop = (e: DragEvent) => e.preventDefault();
    window.addEventListener("dragover", stop);
    window.addEventListener("drop", stop);
    return () => { window.removeEventListener("dragover", stop); window.removeEventListener("drop", stop); };
  }, []);

  const todaySent = useMemo(() => {
    if (!st) return 0;
    let n = st.today.sent;
    for (const j of Object.values(jobs)) {
      const base = todayBase.current[j.lane];
      n += Math.max(j.sent - (base && base.id === j.id ? base.sent : 0), 0);
    }
    return n;
  }, [st, jobs]);

  const ctx: AppShared = {
    st, refresh, jobs: shownJobs, setJobs, todaySent, tab, showTab, scrollToId, toast, guard, signals, bump,
    sendRequest, editorRequest, followUp, openTemplate, bad, setBad, loadBad, startLogin,
  };

  return (
    <AppContext.Provider value={ctx}>
      <TooltipProvider delayDuration={250}>
        <div className="scene" aria-hidden="true"><i /><i /><i /></div>
        <div className="flex min-h-screen max-md:flex-col">
          <Sidebar />
          <main className="min-w-0 flex-1 px-8 pt-7 pb-16 max-md:px-4">
            <div className="mx-auto max-w-[1180px]">
              <Warnings st={st} conn={conn} loadErr={loadErr} />
              <SetupChecklist />
              {PAGES.map(([name, Page]) => (
                <div key={name} data-panel={name} className={tab === name ? "animate-page-in" : "hidden"}>
                  <Page active={tab === name} />
                </div>
              ))}
            </div>
          </main>
        </div>
        <ConfirmHost />
        {st && <Assistant />}
        <Toaster position="top-center" closeButton visibleToasts={4} />
      </TooltipProvider>
    </AppContext.Provider>
  );
}

// what is wrong with the program or the connection, at the top of every page
function Warnings({ st, conn, loadErr }: { st: AppState | null; conn: Connection; loadErr: string }) {
  if (conn === "closed") return (
    <Notice kind="err" id="closedNotice" className="sticky top-4 z-30 mb-6 text-sm shadow-lg">
      <b className="font-semibold">Carrier Mailer is not running.</b> It was closed. Open it again from the Carrier Mailer icon on
      your desktop. A send that was running is not lost: press Continue sending after that.
    </Notice>
  );
  if (conn === "restarted") return (
    <Notice kind="warn" id="reloadNotice" className="sticky top-4 z-30 mb-6 text-sm shadow-lg">
      <b className="font-semibold">Carrier Mailer was started again, so this page is out of date.</b> Anything you typed here and did
      not save has to be typed again.
      <div className="mt-2"><Button type="button" size="sm" onClick={() => window.location.reload()}>Reload this page</Button></div>
    </Notice>
  );
  return (
    <>
      {!st && loadErr && (
        <Notice kind="err" id="loadNotice" className="mb-6 text-sm">
          <b className="font-semibold">The page could not be loaded yet (it keeps trying).</b> {loadErr}
        </Notice>
      )}
      {st?.user_offline && (
        <Notice kind="warn" id="offlineNotice" className="mb-6 text-sm">
          <b className="font-semibold">{`Can't reach ${st.provider_name} right now.`}</b> The Wi-Fi may be off, or the laptop has just
          woken up. It tries again by itself every few seconds; you do not need to sign in again.
        </Notice>
      )}
      {st && st.version !== APP_VERSION && (
        <Notice kind="err" id="restartNotice" className="mb-6 text-sm">
          <b className="font-semibold">Carrier Mailer was updated, but the old version is still running.</b> Close Carrier Mailer (and
          its black window, if there is one), then open it again. Some buttons will not work until you do.
        </Notice>
      )}
    </>
  );
}
