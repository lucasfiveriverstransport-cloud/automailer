import { useEffect, useRef, useState } from "react";
import { useApp } from "../context.js";
import { LANES, api, fmt, nounFor, otherLane, runningLanes } from "../lib.js";
import { CountUp, Notice } from "../components/ui.jsx";

function jobState(job) {
  if (job.running) return job.paused ? "paused" : "running";
  if (job.interrupted) return "interrupted";
  if (job.error) return "error";
  return job.message && job.message !== "Finished." ? "stopped" : "done";
}

// One send's progress, with Pause / Continue / Stop while it runs.
export default function JobCard({ lane, job, onHide }) {
  const { jobs, setJobs, toast, guard } = useApp();
  const [logOpen, setLogOpen] = useState(false);
  const logRef = useRef(null);
  const lines = job ? job.lines.length : 0;
  useEffect(() => { if (logRef.current) logRef.current.scrollTop = logRef.current.scrollHeight; }, [lines, logOpen]);
  if (!job) return <div className="card hidden" id={"jobCard-" + lane} />;

  const done = job.sent + job.failed;
  const pct = job.total ? Math.round(100 * done / job.total) : 0;
  const state = jobState(job);
  const title = {
    paused: `Paused: ${fmt(done)} of ${fmt(job.total)} done`,
    interrupted: `Not finished: ${fmt(done)} of ${fmt(job.total)} done`,
    running: `Sending… ${fmt(done)} of ${fmt(job.total)}`,
    error: "Sending stopped because of a problem",
    stopped: `Stopped: ${fmt(job.sent)} sent${job.failed ? `, ${fmt(job.failed)} failed` : ""}`,
    done: `Finished: ${fmt(job.sent)} sent${job.failed ? `, ${fmt(job.failed)} failed` : ""}`,
  }[state];
  const badge = { paused: "Paused", running: "Sending", error: "Problem", stopped: "Stopped", done: "Finished",
    interrupted: "Not finished" }[state];
  const other = otherLane(lane);

  const pauseOrGo = guard(async () => {
    const res = await api(job.paused ? "/api/continue" : "/api/pause", { method: "POST", body: { lane } });
    setJobs(res.jobs);
    toast(job.paused ? `Sending to ${lane} again…` : `Pausing the send to ${lane} after the current email…`);
  });
  // carry on with a send that was cut off (Carrier Mailer closed, or a problem stopped it)
  const resume = guard(async () => {
    const res = await api("/api/resume", { method: "POST", body: { lane } });
    setJobs(res.jobs);
    toast(`Carrying on with the send to ${lane}. Anyone it already reached is skipped.`);
  });
  const forget = guard(async () => {
    if (!window.confirm(`Leave the rest of this send to ${lane} unsent? The people it reached stay in History. ` +
      "You can still preview and send the same campaign again later (anyone already emailed is skipped).")) return;
    const res = await api("/api/resume/forget", { method: "POST", body: { lane } });
    setJobs(res.jobs);
    toast("OK, the rest of that send will not go out.");
  });
  const stop = guard(async () => {
    if (!window.confirm(`Stop the send to ${lane}? It ends for good. To carry on later, preview and send again ` +
      "(anyone already emailed is skipped).\n\nTo take a break instead, press Pause.")) return;
    await api("/api/stop", { method: "POST", body: { lane } });
    toast(`Stopping the send to ${lane} after the current email…`);
  });

  return (
    <div className={"card job " + state} id={"jobCard-" + lane}>
      <div className="job-head">
        <div>
          <div className="kicker"><span className="badge"><span className="dot" />{badge}</span>{LANES[lane]}</div>
          <h2>{title}</h2>
        </div>
        <div className="actions">
          {job.running ? (
            <>
              {job.paused
                ? <button className="btn primary" type="button" onClick={pauseOrGo}>Continue sending</button>
                : <button className="btn" type="button" onClick={pauseOrGo}>Pause</button>}
              <button className="btn" type="button" onClick={stop}>{`Stop sending to ${lane}`}</button>
            </>
          ) : job.resumable ? (
            <>
              <button className="btn primary" type="button" onClick={resume}>Continue sending</button>
              <button className="btn" type="button" onClick={forget}>{"Don't continue"}</button>
            </>
          ) : (
            <button className="btn small" type="button" title="Hide this card (History keeps every send)" onClick={onHide}>Hide</button>
          )}
        </div>
      </div>
      <div className="progress"><div style={{ width: pct + "%" }} /></div>
      <div className="job-stats">
        <div><b><CountUp n={job.sent} /></b><span>sent</span></div>
        <div className={job.failed ? "bad" : ""}><b><CountUp n={job.failed} /></b><span>failed</span></div>
        {job.running
          ? <div><b>{fmt(Math.max(job.total - done, 0))}</b><span>still to send</span></div>
          : <div><b>{fmt(job.left || 0)}</b><span>not emailed yet in this campaign</span></div>}
      </div>
      <p className="hint">
        {`${job.port} · campaign "${job.campaign}"${job.from ? ` · from ${job.from}` : ""} · started ${job.started}` +
          `${job.finished ? ", ended " + job.finished : ""}` + (job.bcc_size ? ` · BCC groups of ${job.bcc_size}` : "") +
          (job.importance === "high" ? " · High importance" : job.importance === "low" ? " · Low importance" : "")}
      </p>
      {job.running && job.paused && (
        <Notice kind="warn">
          {`Paused at ${job.paused_at}. Nothing more goes out until you press Continue. If you close the black Carrier Mailer ` +
            "window, this send waits for you: start Carrier Mailer again and press Continue sending."}
        </Notice>
      )}
      {job.running && !job.paused && job.waiting && (
        <Notice kind="warn">
          {`📶 No internet connection since ${job.waiting}. Sending waits and carries on by itself when it is back: ` +
            "nothing is lost and no email goes out twice. Check the Wi-Fi (a laptop that has just woken up needs a " +
            "moment to reconnect)."}
        </Notice>
      )}
      {job.running && !job.paused && !job.waiting && (
        <Notice kind="info">
          {"You can switch tabs or close this page: sending carries on as long as the black Carrier Mailer window stays open " +
            "(if it closes, start it again and press Continue sending)." +
            (runningLanes(jobs).includes(other) ? "" :
              ` You can send to ${other} at the same time: choose ${other === "carriers" ? "Carriers" : "Customers"} ` +
              `under "Who should get the email?" below, then Preview.`)}
        </Notice>
      )}
      {!job.running && job.error && <Notice kind="err">{job.error}</Notice>}
      {!job.running && !job.error && job.message && job.message !== "Finished." && <Notice kind="warn">{job.message}</Notice>}
      {job.resumable && (
        <Notice kind="info">
          {`${fmt(job.left || 0)} ${nounFor(job.audience || "carriers", job.left || 0)} in this send have not been emailed yet. ` +
            "Continue sending carries on with them, with the same email, files and settings. Anyone already emailed is skipped."}
        </Notice>
      )}
      {job.closed && (
        <Notice kind="warn">
          {`Carrier Mailer was closed while this send was going. ${fmt(job.left)} ${nounFor(job.audience || "carriers", job.left)} ` +
            "still to go: start Carrier Mailer again and press Continue sending. Anyone already emailed is skipped."}
        </Notice>
      )}
      {!job.running && !job.closed && !job.resumable && job.left > 0 && (
        <Notice kind="info">
          {`${fmt(job.left)} ${nounFor(job.audience || "carriers", job.left)} in this campaign have not been emailed yet. ` +
            "Preview and send again (on another day if today's limit is used up). Anyone already emailed is skipped automatically."}
        </Notice>
      )}
      {!job.running && !job.closed && !job.resumable && !job.error && !(job.left > 0) && <Notice kind="ok">Everyone in this campaign has been emailed.</Notice>}
      {lines > 0 && (
        <details open={logOpen} onToggle={(e) => setLogOpen(e.currentTarget.open)}>
          <summary>{`Show each email (${fmt(lines)})`}</summary>
          <div className="log" ref={logRef}>{job.lines.join("\n")}</div>
        </details>
      )}
    </div>
  );
}
