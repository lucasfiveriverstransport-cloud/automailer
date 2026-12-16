import { useEffect, useRef, useState } from "react";
import { cn } from "cn";
import { Pause, Play, Square } from "lucide-react";
import { ask } from "../components/confirm";
import { CountUp, Hint, More, Notice } from "../components/shared";
import { Button } from "../components/ui/button";
import { useApp } from "../context";
import { LANES, duration, fmt, nounFor, otherLane, post, runningLanes } from "../lib/api";
import type { Job, Jobs, Lane } from "../lib/types";

function stateOf(job: Job) {
  if (job.running) return job.paused ? "paused" : job.waiting ? "waiting" : job.resting ? "resting" : "running";
  if (job.interrupted) return "interrupted";
  if (job.error) return "error";
  return job.message && job.message !== "Finished." ? "stopped" : "done";
}

const LOOK = {
  running: ["Sending", "bg-primary/10 text-primary", "bg-primary"],
  waiting: ["Waiting for internet", "bg-warning-soft text-warning", "bg-warning"],
  resting: ["Taking a break", "bg-warning-soft text-warning", "bg-warning"],
  paused: ["Paused", "bg-warning-soft text-warning", "bg-warning"],
  interrupted: ["Not finished", "bg-warning-soft text-warning", "bg-warning"],
  stopped: ["Stopped", "bg-muted text-muted-foreground", "bg-muted-foreground"],
  error: ["Problem", "bg-danger-soft text-destructive", "bg-destructive"],
  done: ["Finished", "bg-success-soft text-success", "bg-success"],
} as const;

// How long the rest takes, from how fast this send has been going while you look at it.
function useTimeLeft(job: Job, done: number, going: boolean) {
  const from = useRef<{ id: string; t: number; done: number } | null>(null);
  if (!going) from.current = null;
  else if (!from.current || from.current.id !== job.id) from.current = { id: job.id, t: Date.now(), done };
  const f = from.current;
  const n = f ? done - f.done : 0;
  if (!f || n < 4 || done >= job.total) return "";
  return `about ${duration(((job.total - done) * (Date.now() - f.t)) / n / 60000)} left at this speed`;
}

// With an hourly limit, a BCC email to 12 people is followed by a wait of minutes. Nothing moves on the screen
// meanwhile, so this says how long the wait is, when the next email goes out and when the send is done.
const SLOW = 20; // seconds between two emails from which the wait needs explaining
function usePace(job: Job, done: number, going: boolean) {
  const { st } = useApp();
  const per = job.bcc_size || 1;
  const cap = job.hourly_cap ?? (Number(job.lane === "carriers" ? st?.settings.hourly_cap_carriers : st?.settings.hourly_cap) || 0);
  const gap = job.gap ?? Math.max(Number(st?.settings.delay_seconds) || 0, cap ? (per * 3600) / cap : 0);
  const slow = going && done < job.total && gap >= SLOW;
  const last = useRef<{ id: string; done: number; at: number } | null>(null); // at: 0 = not seen yet
  if (!last.current || last.current.id !== job.id) last.current = { id: job.id, done, at: 0 };
  else if (last.current.done !== done) last.current = { id: job.id, done, at: Date.now() };
  const [, tick] = useState(0);
  useEffect(() => {
    if (!slow) return undefined;
    const t = setInterval(() => tick((n) => n + 1), 1000);
    return () => clearInterval(t);
  }, [slow]);
  if (!slow) return null;
  const { at } = last.current;
  const wait = at ? Math.round(gap - (Date.now() - at) / 1000) : null; // seconds to the next email, when known
  const rest = Math.max(Math.ceil((job.total - done) / per) - 1, 0) * gap + Math.max(wait ?? gap / 2, 0);
  return { per, cap, gap, wait, minutes: rest / 60, end: new Date(Date.now() + rest * 1000) };
}

function seconds(s: number) {
  const n = Math.max(Math.round(s), 1);
  return n < 60 ? `${n} seconds` : n % 60 ? `${Math.floor(n / 60)} min ${n % 60} s` : `${n / 60} min`;
}

// A second click straight after the first would undo it (Pause and Continue sit in the same place),
// so the button rests for a moment whenever the send changes between the two.
function useRest(value: unknown, ms = 1500) {
  const [resting, setResting] = useState(false);
  const first = useRef(true);
  useEffect(() => {
    if (first.current) { first.current = false; return undefined; }
    setResting(true);
    const t = setTimeout(() => setResting(false), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return resting;
}

// One send's progress, with Pause / Continue / Stop while it runs.
export default function JobCard({ lane, job, onHide }: { lane: Lane; job: Job; onHide: () => void }) {
  const { jobs, setJobs, toast, guard } = useApp();
  const [logOpen, setLogOpen] = useState(false);
  const log = useRef<HTMLPreElement>(null);
  const lines = job.lines.length;
  useEffect(() => { if (log.current) log.current.scrollTop = log.current.scrollHeight; }, [lines, logOpen]);
  const [busy, setBusy] = useState(false);
  const resting = useRest(job.paused) || busy;

  const done = job.sent + job.failed;
  const pct = job.total ? (100 * done) / job.total : 0;
  const state = stateOf(job);
  const [badge, badgeLook, barLook] = LOOK[state];
  const pace = usePace(job, done, state === "running");
  const measured = useTimeLeft(job, done, state === "running");
  const timeLeft = pace ? `about ${duration(pace.minutes)} left` : measured;
  const other = otherLane(lane);
  const left = job.left || 0;
  const people = nounFor(job.audience || "carriers", left);

  const press = (fn: () => Promise<void>) => guard(async () => {
    setBusy(true);
    try { await fn(); } finally { setBusy(false); }
  });
  // "pause" always pauses and "go on" always goes on, whatever else happened a moment ago
  const pause = press(async () => {
    setJobs((await post<{ jobs: Jobs }>("/api/pause", { lane })).jobs);
    toast(`Pausing the send to ${lane} after the current email.`);
  });
  const goOn = press(async () => {
    setJobs((await post<{ jobs: Jobs }>("/api/continue", { lane })).jobs);
    toast(`Sending to ${lane} again.`);
  });
  // carry on with a send that was cut off (Carrier Mailer closed, or a problem stopped it)
  const resume = press(async () => {
    setJobs((await post<{ jobs: Jobs }>("/api/resume", { lane })).jobs);
    toast(`Carrying on with the send to ${lane}. Anyone it already reached is skipped.`);
  });
  const forget = press(async () => {
    if (!(await ask({ title: `Leave the rest of this send to ${lane} unsent?`, yes: "Leave it unsent", danger: true,
      text: "The people it reached stay in History. You can still preview and send the same campaign again later " +
        "(anyone already emailed is skipped)." }))) return;
    setJobs((await post<{ jobs: Jobs }>("/api/resume/forget", { lane })).jobs);
    toast("OK, the rest of that send will not go out.");
  });
  const stop = press(async () => {
    if (!(await ask({ title: `Stop the send to ${lane}?`, yes: "Stop for good", no: "Keep it", danger: true,
      text: "It ends for good. To carry on later, preview and send again (anyone already emailed is skipped).\n\n" +
        "To take a break instead, use Pause." }))) return;
    await post("/api/stop", { lane });
    toast(`Stopping the send to ${lane} after the current email.`);
  });

  return (
    <section id={"jobCard-" + lane} data-state={state} aria-label={`Send to ${lane}`}
      className="mb-6 overflow-hidden rounded-xl border bg-card shadow-[0_1px_2px_rgb(15_23_42/0.04)]">
      <div className="px-5 pt-4.5 pb-5">
        <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
          <div className="min-w-0">
            <div className="flex items-center gap-2.5 text-[13px] text-muted-foreground">
              <span className={cn("inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-xs font-semibold", badgeLook)}>
                <span className={cn("size-1.5 rounded-full bg-current", state === "running" && "animate-pulse")} />{badge}</span>
              {LANES[lane]}
            </div>
            <h2 className="mt-2 text-xl leading-7 font-semibold tracking-[-0.015em]">
              {state === "error" ? "Sending stopped because of a problem" : job.port || job.campaign}</h2>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {job.running ? (
              <>
                {job.paused
                  ? <Button type="button" disabled={resting} onClick={goOn}><Play />Continue sending</Button>
                  : <Button type="button" variant="outline" disabled={resting} onClick={pause}><Pause />Pause</Button>}
                <Button type="button" variant="ghost" disabled={busy} onClick={stop}><Square />Stop</Button>
              </>
            ) : job.resumable ? (
              <>
                <Button type="button" disabled={busy} onClick={resume}><Play />Continue sending</Button>
                <Button type="button" variant="ghost" disabled={busy} onClick={forget}>{"Don't continue"}</Button>
              </>
            ) : !job.closed && (
              <Button type="button" variant="ghost" size="sm" title="History keeps every send" onClick={onHide}>Hide</Button>
            )}
          </div>
        </div>

        <div className="mt-5 mb-2 flex flex-wrap items-baseline gap-x-5 gap-y-1">
          <div className="text-muted-foreground">
            <b className="mr-0.5 font-display text-3xl font-semibold tracking-[-0.025em] text-foreground tabular-nums"><CountUp n={job.sent} /></b>{" "}
            {`of ${fmt(job.total)} sent`}
          </div>
          {job.failed > 0 && <div className="font-medium text-destructive tabular-nums">{fmt(job.failed)} failed</div>}
          <div className="ml-auto text-right text-muted-foreground tabular-nums">
            {job.running ? <>{fmt(Math.max(job.total - done, 0))} to go{timeLeft && `, ${timeLeft}`}</>
              : left > 0 && <>{fmt(left)} not emailed yet</>}
          </div>
        </div>
        <div role="progressbar" aria-valuenow={Math.round(pct)} aria-valuemin={0} aria-valuemax={100} aria-label="Progress"
          className="relative h-2 overflow-hidden rounded-full bg-muted">
          <div className={cn("relative h-full overflow-hidden rounded-full transition-[width] duration-700 ease-out", barLook)}
            style={{ width: `${done ? Math.max(pct, 0.6) : 0}%` }}>
            {state === "running" && <span className="absolute inset-y-0 w-1/3 animate-sheen bg-linear-to-r from-transparent via-white/45 to-transparent" />}
          </div>
        </div>

        <div className="mt-4 space-y-3">
          <Status job={job} state={state} left={left} people={people} />
          {pace && (
            <Notice kind="info">
              {`Sending slowly on purpose, not stuck. One email ${pace.per > 1 ? `to ${pace.per} ${nounFor(job.audience || "carriers", pace.per)} ` : ""}` +
                `goes out about every ${seconds(pace.gap)}` +
                (pace.cap ? `, because your limit is ${fmt(pace.cap)} people an hour (Settings). ` : ". ") +
                (pace.wait === null ? "" : pace.wait > 0 ? `Next one in ${seconds(pace.wait)}. ` : "Next one any moment now. ") +
                `Finished at about ${pace.end.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}.`}
            </Notice>
          )}
          {state === "running" && (
            <Hint>
              You can use the other pages meanwhile. Keep Carrier Mailer open: if it gets closed, open it again and press Continue sending.
              {!runningLanes(jobs).includes(other) && ` You can send to ${other} at the same time, below.`}
            </Hint>
          )}
          <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1 text-[13px] text-muted-foreground">
            <span className="min-w-0">
              {`Campaign "${job.campaign}"${job.from ? `, from ${job.from}` : ""}. Started ${job.started}` +
                (job.finished ? `, ended ${job.finished}` : "") + (job.bcc_size ? `. BCC groups of ${job.bcc_size}` : "") +
                (job.importance === "high" ? ". High importance" : job.importance === "low" ? ". Low importance" : "") + "."}
            </span>
          </div>
          {lines > 0 && (
            <More title={`Show each email (${fmt(lines)})`} open={logOpen} onToggle={setLogOpen}>
              <pre ref={log} className="max-h-60 overflow-auto rounded-md border bg-muted/50 px-3 py-2.5 font-mono text-xs leading-relaxed whitespace-pre-wrap">
                {job.lines.join("\n")}</pre>
            </More>
          )}
        </div>
      </div>
    </section>
  );
}

// the sentence that says where this send stands and what to do
function Status({ job, state, left, people }: { job: Job; state: ReturnType<typeof stateOf>; left: number; people: string }) {
  if (state === "paused") return (
    <Notice kind="warn">{`Paused at ${job.paused_at}. Nothing more goes out until you press Continue sending. If you close Carrier ` +
      "Mailer, this send waits for you."}</Notice>
  );
  if (state === "waiting") return (
    <Notice kind="warn">
      {`No internet connection since ${job.waiting}. Sending waits and carries on by itself when it is back: nothing is lost and no ` +
        "email goes out twice. Check the Wi-Fi (a laptop that has just woken up needs a moment to reconnect)."}</Notice>
  );
  if (state === "resting") return <Notice kind="info">{job.resting} Going slowly keeps your mailbox from being blocked.</Notice>;
  if (state === "running") return null;
  return (
    <>
      {job.error && <Notice kind="err">{job.error}</Notice>}
      {!job.error && job.message && !["Finished.", "Stopped by you."].includes(job.message) && !job.closed && <Notice kind="warn">{job.message}</Notice>}
      {job.closed ? (
        <Notice kind="warn">{`Carrier Mailer was closed while this send was going. ${fmt(left)} ${people} still to go: start Carrier ` +
          "Mailer again and press Continue sending. Anyone already emailed is skipped."}</Notice>
      ) : job.resumable ? (
        <Notice kind="info">{`${fmt(left)} ${people} in this send ${left === 1 ? "has" : "have"} not been emailed yet. Continue sending carries on ` +
          "with them, with the same email, files and settings. Anyone already emailed is skipped."}</Notice>
      ) : left > 0 ? (
        <Notice kind="info">{`${fmt(left)} ${people} in this campaign ${left === 1 ? "has" : "have"} not been emailed yet. Preview and send again ` +
          "(on another day if today's limit is used up). Anyone already emailed is skipped automatically."}</Notice>
      ) : !job.error && <Notice kind="ok">Everyone in this campaign has been emailed.</Notice>}
    </>
  );
}
