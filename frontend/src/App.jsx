import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AppContext } from "./context.js";
import { APP_VERSION, api, fmt, onConnection, runningLanes } from "./lib.js";
import Sidebar from "./components/Sidebar.jsx";
import Toast from "./components/Toast.jsx";
import SetupChecklist from "./components/SetupChecklist.jsx";
import SendPage from "./pages/SendPage.jsx";
import CarrierListPage from "./pages/CarrierListPage.jsx";
import CustomerListPage from "./pages/CustomerListPage.jsx";
import TemplatesPage from "./pages/TemplatesPage.jsx";
import HistoryPage from "./pages/HistoryPage.jsx";
import BouncedPage from "./pages/BouncedPage.jsx";
import SettingsPage from "./pages/SettingsPage.jsx";

const PAGES = [
  ["send", SendPage], ["list", CarrierListPage], ["customers", CustomerListPage], ["templates", TemplatesPage],
  ["history", HistoryPage], ["unsub", BouncedPage], ["settings", SettingsPage],
];

export default function App() {
  const [st, setSt] = useState(null);           // /api/state: lists, sign-in, settings, today's count…
  const [jobs, setJobs] = useState({});         // the two sends (carriers, customers), kept fresh while one runs
  const [tab, setTab] = useState("send");
  const [toastMsg, setToastMsg] = useState(null);
  const [bad, setBad] = useState(null);         // failed and bounced emails
  // counters one screen raises to tell another that something changed
  const [signals, setSignals] = useState({ preview: 0, list: 0, customers: 0, templates: 0, campaigns: 0 });
  const [sendRequest, setSendRequest] = useState(null);     // e.g. "follow up on this campaign" from History
  const [editorRequest, setEditorRequest] = useState(null); // "open this template" from the Send page
  const [conn, setConn] = useState("");         // "closed" or "restarted" when the program does not answer this page
  const [loadErr, setLoadErr] = useState("");   // why the first load did not work (it is tried again by itself)
  const todayBase = useRef({});
  const loginTimer = useRef(null);
  const misses = useRef(0);
  const load = useRef({ at: 0, ok: false, busy: false, offline: false });  // how the last /api/state went

  const toast = useCallback((text, err = false) => setToastMsg({ text, err, id: Date.now() + Math.random() }), []);
  const guard = useCallback((fn) => async (...args) => {
    try { return await fn(...args); } catch (e) { toast(e.message, true); }
  }, [toast]);
  const bump = useCallback((name) => setSignals((s) => ({ ...s, [name]: s[name] + 1 })), []);

  const refresh = useCallback(async () => {
    load.current = { ...load.current, at: Date.now(), busy: true };
    let s;
    try {
      s = await api("/api/state");
      load.current = { at: Date.now(), ok: true, busy: false, offline: !!s.user_offline };
      setLoadErr("");
    } catch (e) {
      load.current = { ...load.current, at: Date.now(), ok: false, busy: false };
      setLoadErr(e.message);
      throw e;
    }
    s.provider = s.provider || "microsoft";
    s.provider_name = s.provider_name || "Microsoft";
    s.services_all = s.services_all || [];
    // "Sent today" counts up live: today's count from here, plus what running sends send after this
    todayBase.current = Object.fromEntries(Object.entries(s.jobs || {}).map(([lane, j]) => [lane, { id: j.id, sent: j.sent }]));
    setSt(s);
    setJobs(s.jobs || {});
    return s;
  }, []);

  const showTab = useCallback((name) => { setTab(name); window.scrollTo(0, 0); }, []);
  // scroll to a part of the page once React has drawn it (asking straight away could be too early)
  const [scrollReq, setScrollReq] = useState(null);
  const scrollToId = useCallback((id) => setScrollReq({ id, n: Date.now() + Math.random() }), []);
  useEffect(() => {
    if (scrollReq) document.getElementById(scrollReq.id)?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [scrollReq]);
  const followUp = useCallback((campaign) => { showTab("send"); setSendRequest({ campaign, n: Date.now() }); }, [showTab]);
  const openTemplate = useCallback((name) => { showTab("templates"); setEditorRequest({ name, n: Date.now() }); }, [showTab]);

  const loadBad = useCallback(async (quiet = false) => {
    try { setBad(await api("/api/bad-emails")); } catch (e) { if (!quiet) toast(e.message, true); }
  }, [toast]);

  const startLogin = useCallback(async (readMail = false) => {
    await api("/api/login", { method: "POST", body: { read_mail: readMail } });
    const s0 = await refresh();
    toast(readMail ? "A Microsoft page is opening in your browser. Sign in and click Accept."
      : `A ${s0.provider_name} sign-in page is opening in your browser. Finish signing in there.`);
    if (loginTimer.current) return;
    loginTimer.current = setInterval(async () => {
      const s = await refresh().catch(() => null);
      if (!s || s.login.running) return;
      clearInterval(loginTimer.current);
      loginTimer.current = null;
      if (s.login.error) toast(s.login.error, true);
      else if (readMail && s.can_read_mail) {
        toast("Done. Looking for bounced emails now; after this it happens automatically.");
        try { setBad(await api("/api/bad-emails/check", { method: "POST" })); } catch (e) { toast(e.message, true); }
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
        const { jobs: now } = await api("/api/job");
        setJobs(now);
        if (runningLanes(now).join() !== runningKey) {  // a send finished (or one was started from another window)
          for (const lane of runningKey.split(",")) {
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
  const shownJobs = useMemo(() => (!conn ? jobs : Object.fromEntries(Object.entries(jobs || {}).map(([lane, j]) => [lane,
    j.running ? { ...j, running: false, resumable: false, interrupted: true, closed: true,
      left: Math.max(j.total - j.sent - j.failed, 0) } : j]))), [jobs, conn]);

  // the browser tab shows how sending is going, so it can be seen from another tab
  useEffect(() => {
    const run = Object.values(shownJobs || {}).filter((j) => j.running);
    if (!run.length) { document.title = "Carrier Mailer"; return; }
    const total = run.reduce((n, j) => n + j.total, 0), done = run.reduce((n, j) => n + j.sent + j.failed, 0);
    const word = run.every((j) => j.paused) ? "Paused" : "Sending";
    document.title = `${word} ${total ? Math.round((100 * done) / total) : 0}% · Carrier Mailer`;
  }, [shownJobs]);

  // a file dropped outside a drop area would make the browser open it and leave this page
  useEffect(() => {
    const stop = (e) => e.preventDefault();
    window.addEventListener("dragover", stop);
    window.addEventListener("drop", stop);
    return () => { window.removeEventListener("dragover", stop); window.removeEventListener("drop", stop); };
  }, []);

  const todaySent = useMemo(() => {
    if (!st) return 0;
    let n = st.today.sent;
    for (const [lane, j] of Object.entries(jobs || {})) {
      const base = todayBase.current[lane];
      n += Math.max(j.sent - (base && base.id === j.id ? base.sent : 0), 0);
    }
    return n;
  }, [st, jobs]);

  const ctx = {
    st, refresh, jobs: shownJobs, setJobs, todaySent, tab, showTab, scrollToId, toast, guard, signals, bump,
    sendRequest, editorRequest, followUp, openTemplate, bad, setBad, loadBad, startLogin,
  };

  return (
    <AppContext.Provider value={ctx}>
      <Sidebar />
      <main>
        {conn === "closed" && (
          <div id="closedNotice" className="notice err" style={{ fontSize: 16 }}>
            <b>Carrier Mailer is not running. </b>
            Its black window was closed. Double-click "Start Carrier Mailer.bat" to start it again. A send that was running is not
            lost: press Continue sending after that.
          </div>
        )}
        {conn === "restarted" && (
          <div id="reloadNotice" className="notice warn" style={{ fontSize: 16 }}>
            <b>Carrier Mailer was started again, so this page is out of date. </b>
            Anything you typed here and did not save has to be typed again.{" "}
            <button className="btn small primary" type="button" onClick={() => window.location.reload()}>Reload this page</button>
          </div>
        )}
        {!st && !conn && loadErr && (
          <div id="loadNotice" className="notice err"><b>The page could not be loaded yet (it keeps trying). </b>{loadErr}</div>
        )}
        {st && !conn && st.user_offline && (
          <div id="offlineNotice" className="notice warn">
            <b>{`📶 Can't reach ${st.provider_name} right now. `}</b>
            The Wi-Fi may be off, or the laptop has just woken up. It tries again by itself every few seconds; you do not need to
            sign in again.
          </div>
        )}
        {st && st.version !== APP_VERSION && (
          <div id="restartNotice" className="notice err" style={{ fontSize: 16 }}>
            <b>Carrier Mailer was updated, but the old version is still running. </b>
            Close the black Carrier Mailer window, then double-click "Start Carrier Mailer.bat" again. Some buttons will not work until you do.
          </div>
        )}
        <SetupChecklist />
        {PAGES.map(([name, Page]) => (
          <section key={name} data-panel={name} className={tab === name ? "" : "hidden"}>
            <Page active={tab === name} />
          </section>
        ))}
      </main>
      <Toast msg={toastMsg} />
    </AppContext.Provider>
  );
}
