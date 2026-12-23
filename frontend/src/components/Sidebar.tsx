import type React from "react";
import { useLayoutEffect, useRef, useState } from "react";
import { cn } from "cn";
import { Building2, Ban, FileText, History, Monitor, Moon, Palette, Send, Settings, Sun, Truck, type LucideIcon } from "lucide-react";
import { useApp } from "../context";
import { LANE_NAMES, fmt } from "../lib/api";
import { setTheme, useDark, useTheme, type Theme } from "../lib/theme";
import type { AppState, Job, TabName } from "../lib/types";
import { Button } from "./ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuRadioGroup, DropdownMenuRadioItem, DropdownMenuTrigger } from "./ui/dropdown-menu";

// each page's icon sits on a glossy tile in its own colour
const TILE: Record<TabName, string> = { send: "#007aff", history: "#ff9500", templates: "#af52de", list: "#34c759",
  customers: "#5ac8fa", unsub: "#ff3b30", settings: "#8e8e93" };

const MENU: [string, [TabName, string, LucideIcon][]][] = [
  ["Email", [["send", "Send emails", Send], ["history", "History", History], ["templates", "Templates & signature", FileText]]],
  ["People", [["list", "Carrier list", Truck], ["customers", "Customer list", Building2], ["unsub", "Bounced & do-not-email", Ban]]],
  ["", [["settings", "Settings", Settings]]],
];

export default function Sidebar() {
  const { st, tab, showTab, jobs, todaySent } = useApp();
  const nav = useRef<HTMLElement>(null);
  const [pill, setPill] = useState<{ y: number; h: number } | null>(null);
  useLayoutEffect(() => {
    const el = nav.current;
    if (!el) return undefined;
    const place = () => {
      const b = el.querySelector<HTMLElement>('[aria-current="page"]');
      setPill(b && b.offsetHeight ? { y: b.offsetTop, h: b.offsetHeight } : null);
    };
    place();
    const ro = new ResizeObserver(place);
    ro.observe(el);
    return () => ro.disconnect();
  }, [tab]);
  const running = LANE_NAMES.map((l) => jobs[l]).filter((j): j is Job => !!j?.running);

  return (
    <aside className="glass sticky top-0 z-10 flex h-screen w-60 shrink-0 flex-col overflow-y-auto border-r bg-sidebar px-3 py-5 max-md:static max-md:h-auto max-md:w-full max-md:border-r-0 max-md:border-b">
      <div className="mb-5 flex items-center gap-2.5 px-2">
        <svg viewBox="0 0 32 32" className="size-8 shrink-0" aria-hidden="true">
          <defs><linearGradient id="appIcon" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#3b9bff" /><stop offset="1" stopColor="#0062e0" /></linearGradient></defs>
          <rect width="32" height="32" rx="8" fill="url(#appIcon)" />
          <path d="M7 11.5h18v10a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 7 21.5z M7 11.5 10 8h12l3 3.5" fill="none" stroke="#fff" strokeWidth="1.8" strokeLinejoin="round" />
          <path d="m7.5 12 8.5 6 8.5-6" fill="none" stroke="#fff" strokeWidth="1.8" strokeLinejoin="round" strokeLinecap="round" />
        </svg>
        <div className="leading-tight">
          <div className="font-display text-[15px] font-semibold tracking-[-0.01em]">Carrier Mailer</div>
          <div className="text-xs text-muted-foreground">Freight Easy</div>
        </div>
      </div>

      <nav id="tabs" ref={nav} className="relative flex flex-col max-md:flex-row max-md:flex-wrap max-md:gap-1" aria-label="Pages">
        {pill && <span aria-hidden="true" style={{ transform: `translateY(${pill.y}px)`, height: pill.h }}
          className="absolute inset-x-0 top-0 rounded-lg bg-sidebar-active max-md:hidden transition-transform duration-300 ease-[cubic-bezier(0.2,0.9,0.25,1)]" />}
        {MENU.map(([group, items]) => (
          <div key={group} className="mb-3 max-md:contents">
            {group && <div className="mb-1 px-2.5 text-[11px] font-semibold text-muted-foreground/80 max-md:hidden">{group}</div>}
            {items.map(([name, text, Icon]) => (
              <button key={name} type="button" data-tab={name} aria-current={tab === name ? "page" : undefined} onClick={() => showTab(name)}
                className={cn("group relative flex h-9 w-full items-center max-md:w-auto gap-2.5 rounded-lg px-2 text-left text-[13.5px] font-medium outline-none",
                  "transition-colors focus-visible:ring-[3px] focus-visible:ring-ring/50",
                  tab === name ? "text-foreground max-md:bg-sidebar-active max-md:shadow-sm" : "text-foreground/70 hover:text-foreground")}>
                <span className="tile shrink-0" style={{ "--tile": TILE[name] } as React.CSSProperties}><Icon /></span>
                {text}
              </button>
            ))}
          </div>
        ))}
      </nav>

      <div className="mt-auto space-y-3 pt-3">
        <div id="sideJobs" className="space-y-2">{running.map((j) => <SideJob key={j.lane} job={j} />)}</div>
        <Today st={st} sent={todaySent} />
        <div className="flex items-center gap-1 border-t pt-3">
          <Account st={st} onClick={() => showTab("settings")} />
          <ThemeMenu />
        </div>
      </div>
    </aside>
  );
}

const Bar = ({ share, className }: { share: number; className?: string }) => (
  <div className="h-1 overflow-hidden rounded-full bg-foreground/10">
    <div className={cn("h-full rounded-full bg-primary transition-[width] duration-700 ease-out", className)} style={{ width: `${Math.min(share, 1) * 100}%` }} />
  </div>
);

// a send that is going on, seen from every page
function SideJob({ job: j }: { job: Job }) {
  const { showTab, scrollToId } = useApp();
  const done = j.sent + j.failed;
  const held = j.paused || !!j.waiting || !!j.resting;
  return (
    <button type="button" data-tilt title="Show this send" onClick={() => { showTab("send"); scrollToId("jobCard-" + j.lane); }}
      className="relative w-full rounded-xl bg-card px-3 py-2.5 text-left shadow-card transition-colors outline-none hover:bg-card/80 focus-visible:ring-[3px] focus-visible:ring-ring/50">
      <span className="mb-2 flex items-center gap-2 text-[13px]">
        <span className="relative flex size-2">
          {!held && <span className="absolute inset-0 animate-ping rounded-full bg-primary/60" />}
          <span className={cn("relative size-2 rounded-full", held ? "bg-warning" : "bg-primary")} />
        </span>
        <span className="font-medium">{j.paused ? "Paused" : j.waiting ? "Waiting for internet" : j.resting ? "Taking a break" : `Sending to ${j.lane}`}</span>
        <span className="ml-auto text-muted-foreground tabular-nums">{j.total ? Math.floor((100 * done) / j.total) : 0}%</span>
      </span>
      <Bar share={j.total ? done / j.total : 0} className={held ? "bg-warning" : ""} />
      <span className="mt-1.5 block text-xs text-muted-foreground tabular-nums">{`${fmt(done)} of ${fmt(j.total)}`}</span>
    </button>
  );
}

function Today({ st, sent }: { st: AppState | null; sent: number }) {
  const cap = st ? st.today.cap : 0;
  const share = cap ? sent / cap : 0;
  return (
    <div className="px-2.5" title="Emails sent today, out of your daily limit (Settings)">
      <div className="mb-1.5 flex items-baseline justify-between text-xs">
        <span className="text-muted-foreground">Sent today</span>
        <span id="todayPill" className="font-medium tabular-nums">{st ? `${fmt(sent)} of ${fmt(cap)}` : "Loading…"}</span>
      </div>
      <Bar share={share} className={share >= 1 ? "bg-destructive" : share >= 0.8 ? "bg-warning" : ""} />
    </div>
  );
}

function Account({ st, onClick }: { st: AppState | null; onClick: () => void }) {
  let ok = false, initial = "…", name = "Loading…", line = "", title = "";
  if (st?.user) {
    ok = true;
    name = st.user.name || st.user.email;
    initial = name.trim().charAt(0).toUpperCase() || "?";
    line = st.user.email;
    title = `Signed in as ${st.user.email}. Click for Settings.`;
  } else if (st?.login.running) {
    name = "Signing in…"; line = "Finish in the browser window";
  } else if (st?.user_offline) {
    name = "No connection"; line = "Trying again by itself…"; title = `${st.provider_name} cannot be reached right now`;
  } else if (st) {
    initial = "!"; name = "Not signed in"; line = `Sign in to ${st.provider_name}`; title = "Open Settings to sign in";
  }
  return (
    <button id="userPill" type="button" title={title} onClick={onClick}
      className="flex min-w-0 flex-1 items-center gap-2.5 rounded-md px-2 py-1.5 text-left outline-none hover:bg-foreground/5 focus-visible:ring-[3px] focus-visible:ring-ring/50">
      <span className={cn("grid size-7 shrink-0 place-items-center rounded-full text-xs font-semibold",
        ok ? "bg-primary/12 text-primary" : "bg-warning-soft text-warning ring-1 ring-warning-line")}>{initial}</span>
      <span className="min-w-0 leading-tight">
        <span className="block truncate text-[13px] font-medium">{name}</span>
        <span className="block truncate text-xs text-muted-foreground">{line}</span>
      </span>
    </button>
  );
}

const THEMES: [Theme, string, LucideIcon][] = [["light", "Light", Sun], ["dark", "Dark", Moon], ["system", "Same as Windows", Monitor]];
function ThemeMenu() {
  const theme = useTheme(), dark = useDark();
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button id="themeBtn" type="button" variant="ghost" size="icon-sm" aria-label="Light or dark" title="Light or dark">
          {theme === "system" ? <Palette /> : dark ? <Moon /> : <Sun />}
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" side="top">
        <DropdownMenuRadioGroup value={theme} onValueChange={(v) => setTheme(v as Theme)}>
          {THEMES.map(([value, text, Icon]) => <DropdownMenuRadioItem key={value} value={value}><Icon />{text}</DropdownMenuRadioItem>)}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
