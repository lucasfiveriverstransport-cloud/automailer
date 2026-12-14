import { useLayoutEffect, useRef, useState } from "react";
import { useApp } from "../context.js";
import { LANES, fmt } from "../lib.js";
import { BanIcon, ClockIcon, FileIcon, MailIcon, SendIcon, SlidersIcon, TruckIcon, UsersIcon } from "./Icons.jsx";

const TABS = [
  ["send", "Send emails", SendIcon], ["list", "Carrier list", TruckIcon], ["customers", "Customer list", UsersIcon],
  ["templates", "Templates & signature", FileIcon], ["history", "History", ClockIcon],
  ["unsub", "Bounced & do-not-email", BanIcon], ["settings", "Settings", SlidersIcon],
];

export default function Sidebar() {
  const { st, tab, showTab, jobs, todaySent } = useApp();
  const navRef = useRef(null);
  const [pill, setPill] = useState(null);
  useLayoutEffect(() => {
    const nav = navRef.current;
    if (!nav) return undefined;
    const place = () => {
      const b = nav.querySelector("button.active");
      setPill(b ? { x: b.offsetLeft, y: b.offsetTop, w: b.offsetWidth, h: b.offsetHeight } : null);
    };
    place();
    const ro = new ResizeObserver(place);
    ro.observe(nav);
    return () => ro.disconnect();
  }, [tab]);
  return (
    <aside className="side">
      <div className="brand">
        <span className="logo"><MailIcon /></span>
        <div>Carrier Mailer<small>Freight Easy</small></div>
      </div>
      <div className="side-nav">
        <div className="side-label">Menu</div>
        <nav id="tabs" ref={navRef} className={pill ? "has-pill" : ""}>
          {pill && <span className="nav-pill" aria-hidden="true"
            style={{ transform: `translate(${pill.x}px, ${pill.y}px)`, width: pill.w, height: pill.h }} />}
          {TABS.map(([name, text, Icon]) => (
            <button key={name} type="button" className={tab === name ? "active" : ""} onClick={() => showTab(name)}>
              <Icon />{text}
            </button>
          ))}
        </nav>
      </div>
      <SideJobs jobs={jobs} />
      <div className="side-foot">
        <TodayMeter st={st} sent={todaySent} />
        <Account st={st} onClick={() => showTab("settings")} />
      </div>
    </aside>
  );
}

// the small "Sending now" cards, seen from every tab
function SideJobs({ jobs }) {
  const { showTab, scrollToId } = useApp();
  const running = Object.keys(LANES).filter((l) => jobs && jobs[l] && jobs[l].running);
  if (!running.length) return <div id="sideJobs" />;
  return (
    <div id="sideJobs">
      <div className="side-label">Sending now</div>
      {running.map((lane) => {
        const j = jobs[lane], done = j.sent + j.failed;
        return (
          <button key={lane} type="button" className={"side-job" + (j.paused ? " paused" : "")} title="Show this send"
            onClick={() => { showTab("send"); scrollToId("jobCard-" + lane); }}>
            <div className="top"><span className="dot" /><span>{lane === "carriers" ? "Carriers" : "Customers"}</span>
              <b>{`${fmt(done)} / ${fmt(j.total)}`}</b></div>
            <div className="mini-bar"><div style={{ width: (j.total ? Math.round(100 * done / j.total) : 0) + "%" }} /></div>
            <small>{j.paused ? `Paused at ${j.paused_at}` : j.waiting ? "Waiting for the internet…" : "Sending…"}</small>
          </button>
        );
      })}
    </div>
  );
}

function TodayMeter({ st, sent }) {
  const cap = st ? st.today.cap : 0;
  const share = cap ? Math.min(sent / cap, 1) : 0;
  const cls = "meter" + (share >= 1 ? " full" : share >= 0.8 ? " high" : "");
  return (
    <div className="meter-card" title="Emails sent today, out of your daily limit (Settings)">
      <div className="top"><span>Sent today</span><b id="todayPill">{st ? `${fmt(sent)} of ${fmt(cap)}` : "Loading…"}</b></div>
      <div className={cls}><div style={{ width: Math.round(share * 100) + "%" }} /></div>
    </div>
  );
}

function Account({ st, onClick }) {
  let cls = "warn", initial = "…", name = "Loading…", line = "", title = "";
  if (st && st.user) {
    name = st.user.name || st.user.email;
    cls = "ok"; initial = name.trim().charAt(0).toUpperCase() || "?"; line = st.user.email;
    title = `Signed in as ${st.user.email}. Click for Settings.`;
  } else if (st && st.login.running) {
    name = "Signing in…"; line = "Finish in the browser window";
  } else if (st && st.user_offline) {
    name = "No connection"; line = "Trying again by itself…"; title = `${st.provider_name} cannot be reached right now`;
  } else if (st) {
    initial = "!"; name = "Not signed in"; line = `Click to sign in to ${st.provider_name}`; title = "Open Settings to sign in";
  }
  return (
    <button id="userPill" className={"account " + cls} type="button" title={title} onClick={onClick}>
      <span className="avatar">{initial}</span>
      <span className="who"><b>{name}</b><small>{line}</small></span>
    </button>
  );
}
