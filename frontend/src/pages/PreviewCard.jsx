import { useLayoutEffect, useRef, useState } from "react";
import { useApp } from "../context.js";
import { LANES, api, fmt, nounFor, rememberValues, runningLanes } from "../lib.js";
import { BusyButton, Notice, Stat } from "../components/ui.jsx";

// The sample email, kept apart from the page's own styles (a "shadow" box) so it looks as it will in Outlook.
function MailPreview({ html, text }) {
  const ref = useRef(null);
  useLayoutEffect(() => {
    if (!html || !ref.current) return;
    if (!ref.current.shadowRoot) ref.current.attachShadow({ mode: "open" });
    ref.current.shadowRoot.innerHTML = text;
  }, [html, text]);
  if (!html) return <div className="preview-mail" style={{ whiteSpace: "pre-wrap" }}>{text}</div>;
  return <div className="preview-mail" ref={ref} />;
}

// Why the Send button is greyed out, if it is.
function sendBlocker(p, st, jobs) {
  if (runningLanes(jobs).includes(p.lane))
    return jobs[p.lane].paused
      ? `A send to ${p.lane} is paused (${LANES[p.lane]}). Press Continue sending or Stop there first.`
      : `A send to ${p.lane} is already running (${LANES[p.lane]}). Wait for it to finish or press Stop there.`;
  if (!st.user && st.user_offline) return `${st.provider_name} cannot be reached right now. Check the Wi-Fi; this page tries again by itself.`;
  if (!st.user) return `Sign in to ${st.provider_name} first (Settings tab).`;
  if (p.problems.length) return "Fix the problems listed above first.";
  if (!p.to_send && p.already && !p.resend && !p.later_cap)
    return "Everyone here was already emailed in this campaign. To email them again, open More options " +
      `and tick "Send again to ${nounFor(p.audience, 2)} already emailed", then Preview.`;
  if (!p.to_send && p.recent) return "Everyone left was emailed too recently. Lower \"Wait at least\" or come back later.";
  if (!p.to_send) return "There is nobody left to send to right now.";
  return "";
}

// Step 4: the numbers, a sample email, a test to yourself, and the Send button.
export default function PreviewCard({ preview, skipReplied, onSent }) {
  const { st, jobs, setJobs, toast, openTemplate } = useApp();
  const p = preview.data, req = preview.req;
  const [testTo, setTestTo] = useState(st.user ? st.user.email : "");
  const who = (n) => nounFor(p.audience, n);
  const services = p.audience !== "carriers" ? (p.audience === "customers" ? "customers" : "follow-up")
    : p.services.length ? p.services.join(", ") : "all services";
  const others = runningLanes(jobs).filter((l) => l !== p.lane);
  const blocker = sendBlocker(p, st, jobs);

  const sendTest = async () => {
    const res = await api("/api/test", { method: "POST", body: { ...req, to: testTo.trim() } });
    rememberValues(req.values);
    toast(res.message);
  };
  const bcc = p.bcc_size > 0;
  const send = async () => {
    const from = st.user ? st.user.email : "your mailbox";
    const how = bcc ? `They go out as ${fmt(p.bcc_groups)} emails to you, each with up to ${p.bcc_size} carriers in BCC.`
      : "Each one gets their own email.";
    const imp = p.importance === "high" ? " Marked High importance." : p.importance === "low" ? " Marked Low importance." : "";
    if (!window.confirm(`Send to ${fmt(p.to_send)} ${who(p.to_send)} (${p.port}) from ${from}?\n\n${how}${imp} ` +
      `This runs as ${LANES[p.lane]}. It cannot be undone, but you can press Pause or Stop at any time.`)) return;
    const res = await api("/api/send", { method: "POST", body: { ...req, confirm_count: p.to_send } });
    rememberValues(req.values);
    setJobs(res.jobs);
    onSent(res.lane);
  };

  return (
    <div className="card" id="previewCard">
      <h2 className="card-title"><span className="step">4</span>Check and send</h2>
      <p style={{ marginTop: 0 }}><b>{p.port}</b>{` · ${services} · template "${p.template}"`}</p>
      <div className="stats">
        <Stat main n={p.to_send} text="will be emailed now" />
        <Stat n={p.later_cap + p.later_limit} text="left for a later send" />
        <Stat n={p.already} text={p.resend ? "emailed before, sending again" : "already emailed in this campaign"} />
        <Stat n={p.unsub + p.bad} text="skipped: do-not-email list or bounced before" />
        {p.audience === "follow_up" && <Stat n={p.replied} text="skipped: replied" />}
        {p.audience === "follow_up" && <Stat n={p.recent} text="emailed too recently" />}
      </div>
      {p.audience === "follow_up" && !p.can_check_replies && skipReplied && (
        <Notice kind="warn">Replies could not be checked (see the note under Follow-up), so people who already replied may get this
          email. Look through the addresses below before sending.</Notice>
      )}
      {p.to_send > 0 && (
        <p className="hint">{(bcc ? `${fmt(p.to_send)} carriers in ${fmt(p.bcc_groups)} BCC email${p.bcc_groups === 1 ? "" : "s"} ` +
          `of up to ${p.bcc_size}. ` : "") +
          `Sending takes about ${p.minutes} minute${p.minutes === 1 ? "" : "s"} (one email every ${p.delay} seconds).`}</p>
      )}
      {p.to_send > 0 && bcc && p.bcc_note && <Notice kind="warn">{p.bcc_note}</Notice>}
      {others.length > 0 && !runningLanes(jobs).includes(p.lane) && (
        <Notice kind="info">
          {`${LANES[others[0]]} is sending right now. This send runs at the same time, as ${LANES[p.lane]}.` +
            (p.reserved ? ` Today's limit is shared: the other send still has ${fmt(p.reserved)} email${p.reserved === 1 ? "" : "s"} to go.` : "")}
        </Notice>
      )}
      {p.later_cap > 0 && (
        <Notice kind="warn">
          {`${fmt(p.later_cap)} ${who(p.later_cap)} are over today's limit of ${fmt(p.cap)} emails (${fmt(p.sent_today)} already sent today` +
            `${p.reserved ? `, ${fmt(p.reserved)} more on the way from the other send` : ""}). ` +
            `Send this again on another day to reach them; ${who(2)} already emailed are skipped automatically.`}
        </Notice>
      )}
      {p.problems.length > 0 && (
        <Notice kind="err">
          <b>Before sending:</b>
          <ul>{p.problems.map((x) => <li key={x}>{x}</li>)}</ul>
          {p.problems.some((x) => x.startsWith("Replace")) && (
            <button className="btn small" type="button" style={{ marginTop: 6 }} onClick={() => openTemplate(p.template)}>Open the template</button>
          )}
        </Notice>
      )}

      <div className="email">
        <div className="head">
          {bcc ? (
            <>
              <div>To: <b>{st.user ? st.user.email : "you"}</b> (you get a copy of each)</div>
              <div>{"Bcc: "}<b>{p.sample_bcc.slice(0, 3).join(", ")}</b>
                {p.sample_bcc.length > 3 ? ` and ${p.sample_bcc.length - 3} more (the first group, as an example)` : " (the first group)"}</div>
            </>
          ) : <div>To: <b>{p.sample.to}</b>{` (one of the ${who(2)}, as an example)`}</div>}
          <div>Subject: <b>{p.sample.subject}</b></div>
          {p.importance === "high" && <div className="imp high">! High importance</div>}
          {p.importance === "low" && <div className="imp low">↓ Low importance</div>}
          {p.attachments.length > 0 && <div>{"Attachments: " + p.attachments.join(", ")}</div>}
          {!p.signature && <div className="hint">Without signature.</div>}
        </div>
        <MailPreview key={p.html ? "html" : "text"} html={p.html} text={p.sample.preview} />
      </div>

      <div className="send-zone">
        <h3 style={{ marginBottom: 8 }}>Send a test to yourself first</h3>
        <div className="row">
          <div className="grow">
            <input type="email" placeholder="you@yourcompany.com" value={testTo} onChange={(e) => setTestTo(e.target.value)} />
          </div>
          <div>
            <BusyButton busyText="Sending test…" disabled={!st.user || p.problems.some((x) => x.startsWith("Fill in"))} onClick={sendTest}>
              Send a test to this address
            </BusyButton>
          </div>
        </div>
        <p className="hint">{`Only this one address gets it, with [TEST] in the subject${bcc ? " and nobody in BCC" : ""}. ` +
          `The ${who(2)} get nothing.`}</p>
        <hr className="divider" style={{ margin: "16px 0" }} />
        <div className="actions" style={{ margin: 0 }}>
          <BusyButton className="btn danger big" busyText="Starting…" disabled={!!blocker} onClick={send}>
            {bcc ? `Send to ${fmt(p.to_send)} ${who(p.to_send)} in ${fmt(p.bcc_groups)} BCC email${p.bcc_groups === 1 ? "" : "s"} now`
              : `Send to ${fmt(p.to_send)} ${who(p.to_send)} now`}
          </BusyButton>
          {blocker && <span className="hint" style={{ margin: 0 }}>{blocker}</span>}
        </div>
      </div>

      <details>
        <summary>{`See the addresses (${p.total > p.recipients.length ? `first ${fmt(p.recipients.length)} of ` : ""}${fmt(p.total)})`}</summary>
        <div className="tablewrap">
          <table>
            <thead><tr>{["Email", "Name", "Company", "Listed under", "Status"].map((t) => <th key={t}>{t}</th>)}</tr></thead>
            <tbody>
              {p.recipients.map((r, i) => {
                const kind = r.status.startsWith("will") ? "send" : r.status.startsWith("later") ? "later" : "skip";
                return (
                  <tr key={r.email + i}>
                    <td>{r.email}</td><td>{r.name}</td><td>{r.company || ""}</td><td>{r.services}</td>
                    <td><span className={"st " + kind}>{r.status}</span></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {p.preview_file && <p className="hint">The full list is saved in <code>{p.preview_file}</code> (opens in Excel).</p>}
      </details>
    </div>
  );
}
