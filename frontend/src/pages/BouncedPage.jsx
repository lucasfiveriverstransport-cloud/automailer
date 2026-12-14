import { useCallback, useEffect, useState } from "react";
import { useApp } from "../context.js";
import { api, fmt, saveRows } from "../lib.js";
import { BusyButton, Notice, PageHead } from "../components/ui.jsx";

const BAD_STATUS = { removed: "Taken off the carrier list", waiting: "Being taken off the list",
  "not removed": "Kept for now: may be temporary", "put back": "Put back by you" };

export default function BouncedPage({ active }) {
  const { st, toast, guard, bad, loadBad } = useApp();
  const [emails, setEmails] = useState(null);
  const [text, setText] = useState("");

  const loadUnsub = useCallback(async () => {
    try { setEmails((await api("/api/unsubscribes")).emails); } catch (e) { toast(e.message, true); }
  }, [toast]);
  useEffect(() => { if (active) { loadUnsub(); loadBad(); } }, [active, loadUnsub, loadBad]);
  // the automatic check runs in the background; keep the table current while it is shown
  useEffect(() => {
    if (!active) return undefined;
    const t = setInterval(() => { if (!document.hidden) loadBad(true); }, 60000);
    return () => clearInterval(t);
  }, [active, loadBad]);

  const add = guard(async () => {
    const res = await api("/api/unsubscribes", { method: "POST", body: { text } });
    setText("");
    toast(res.added.length ? `Added ${res.added.length} address${res.added.length === 1 ? "" : "es"}.` : "No new addresses found in what you pasted.");
    loadUnsub();
  });

  return (
    <>
      <PageHead title="Bounced & do-not-email" sub="Addresses that are never emailed again." />
      <div className="card">
        <h2>Failed &amp; bounced emails</h2>
        <p className="hint" style={{ marginTop: 0 }}>Every address that failed to send, or came back as
          "Undeliverable", is recorded here and never emailed again (carriers are also taken off the carrier list).
          Carrier Mailer checks after each send and every 20 minutes while it is open. It opens only the
          "Undeliverable" notices in your Inbox; once a bounce is recorded here, that email is moved from your Inbox
          to Deleted Items (you can still restore it from there in Outlook). For your other emails it looks only at
          the sender and first line, to note who replied (so follow-ups skip them) and who replied "STOP" (they go
          on the do-not-email list).</p>
        <div id="bounceBox">{st && <BounceBox st={st} d={bad} />}</div>
      </div>
      <div className="card">
        <h2>Do-not-email list</h2>
        <p className="hint" style={{ marginTop: 0 }}>Anyone on this list is never emailed, by any campaign. Add carriers who reply
          "unsubscribe". (Bounced addresses are handled for you above.)</p>
        <label className="field" style={{ marginTop: 12 }}><span>Add addresses</span>
          <textarea placeholder="Paste one or more email addresses" value={text} onChange={(e) => setText(e.target.value)} />
        </label>
        <button className="btn primary" type="button" onClick={add}>Add to list</button>
        <h2 style={{ marginTop: 20 }}>{emails ? `On the list (${fmt(emails.length)})` : "On the list"}</h2>
        <div className="listbox" style={{ whiteSpace: "pre-line" }}>
          {emails && (emails.length ? emails.join("\n") : <span className="empty">Nobody yet.</span>)}
        </div>
      </div>
    </>
  );
}

function BounceBox({ st, d }) {
  const { showTab, startLogin, setBad, refresh, bump, toast, guard } = useApp();
  // a bounce can take a carrier off the list (or put one back), so the Send page's counts change too
  const changed = async (res) => { setBad(res); bump("preview"); bump("list"); await refresh(); };

  let intro = null;
  if (st.provider !== "microsoft") intro = (
    <Notice kind="info">Finding bounced emails in the inbox works with Microsoft 365 only. Emails that fail to send are still
      taken off the carrier list automatically.</Notice>
  );
  else if (!st.user && st.user_offline) intro = null;  // no internet: said at the top of the page
  else if (!st.user) intro = (
    <Notice kind="warn">{"Sign in to Microsoft so bounced emails can be found. "}
      <button className="btn link" type="button" onClick={() => showTab("settings")}>Go to Settings</button></Notice>
  );
  else if (!st.can_read_mail) intro = (
    <>
      <Notice kind="info"><b>One time only: </b>to find bounced emails, Carrier Mailer needs your permission to read the
        "Undeliverable" notices in your Inbox and, once they are on the list, move them to Deleted Items. A Microsoft page
        opens and asks to <b>Read and write access to your mail</b>. Click <b>Accept</b>, then come back here. (Emails that
        fail to send are handled already, without this.)</Notice>
      {st.login.error && <Notice kind="err">{st.login.error}</Notice>}
      <div className="actions">
        <button className="btn primary" type="button" disabled={st.login.running} onClick={guard(() => startLogin(true))}>
          Allow reading bounce notices</button>
        {st.login.running && <span className="hint" style={{ margin: 0 }}>Waiting for you to finish on the Microsoft page…</span>}
      </div>
    </>
  );
  if (!d) return <>{intro}<p className="hint">Loading…</p></>;

  const c = d.check;
  const shown = d.rows.slice(0, 300), seen = new Set();
  return (
    <>
      {intro}
      <div className="actions">
        <BusyButton className={st.user && !st.can_read_mail ? "btn" : "btn primary"} busyText="Checking…" disabled={c.running}
          onClick={async () => {
            const res = await api("/api/bad-emails/check", { method: "POST" });
            await changed(res);
            toast(res.check.message || "Checked.");
          }}>Check now</BusyButton>
        <button className="btn small" type="button" disabled={!d.rows.length}
          onClick={() => saveRows(`failed and bounced emails ${new Date().toISOString().slice(0, 10)}.csv`,
            ["date", "email", "what", "reason", "ports", "campaign", "status", "status_date"], d.rows)}>
          Download the list (Excel)</button>
      </div>
      <p className="hint">{c.running ? "Checking now…" : c.time ? `Last check ${c.time}: ${c.message}`
        : `Checked automatically every ${d.minutes} minutes while Carrier Mailer is open.`}</p>
      {c.error && <Notice kind="err">{c.error}</Notice>}
      {!d.rows.length ? <Notice kind="ok">No failed or bounced addresses so far.</Notice> : (
        <>
          <p>{`${fmt(d.removed)} address${d.removed === 1 ? "" : "es"} taken off the carrier list so far.`}</p>
          <div className="tablewrap">
            <table>
              <thead><tr>{["When", "Email", "Port", "What happened", "Status", ""].map((t, i) => <th key={i}>{t}</th>)}</tr></thead>
              <tbody>
                {shown.map((r, i) => {
                  const first = !seen.has(r.email);  // one button per address, on its latest row
                  seen.add(r.email);
                  return (
                    <tr key={i}>
                      <td>{r.date}</td><td>{r.email}</td><td>{r.ports}</td>
                      <td>{r.what}<div className="hint">{r.reason}</div></td>
                      <td>{BAD_STATUS[r.status] || r.status}</td>
                      <td>{first && <BadAction r={r} changed={changed} />}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {d.rows.length > shown.length && (
            <p className="hint">{`Showing the latest ${shown.length}. Download the list to see all ${fmt(d.rows.length)}.`}</p>
          )}
        </>
      )}
    </>
  );
}

function BadAction({ r, changed }) {
  const { toast } = useApp();
  if (r.status === "not removed") return (
    <BusyButton className="btn small danger" busyText="Removing…" onClick={async () => {
      await changed(await api("/api/bad-emails/remove", { method: "POST", body: { email: r.email } }));
      toast(`${r.email} was taken off the carrier list.`);
    }}>Take off the list</BusyButton>
  );
  if (r.status === "removed" || r.status === "waiting") return (
    <BusyButton className="btn small" busyText="Putting back…" onClick={async () => {
      if (!window.confirm(`Put ${r.email} back on the carrier list? It will be emailed again by future sends.`)) return;
      const res = await api("/api/bad-emails/put-back", { method: "POST", body: { email: r.email } });
      await changed(res);
      toast(res.ports.length ? `${r.email} is back on the carrier list (${res.ports.join(", ")}).` : `${r.email} will not be skipped any more.`);
    }}>Put back</BusyButton>
  );
  return null;
}
