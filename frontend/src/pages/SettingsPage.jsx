import { useEffect, useState } from "react";
import { useApp } from "../context.js";
import { api } from "../lib.js";
import { BusyButton, Notice, PageHead } from "../components/ui.jsx";

const PROVIDERS = [
  ["microsoft", "Microsoft 365 / Outlook", "Work email in Outlook. Copies go to Outlook \"Sent Items\"."],
  ["google", "Google Workspace / Gmail", "Work email in Gmail (or a Gmail account). Copies go to Gmail \"Sent\"."],
];
const fromState = (s) => ({
  client_id: s.client_id, tenant_id: s.tenant_id, google_client_id: s.google_client_id,
  google_client_secret: s.google_client_secret, daily_cap: s.daily_cap, delay_seconds: s.delay_seconds,
});

export default function SettingsPage() {
  const { st, refresh, toast, guard, bump, startLogin } = useApp();
  const [form, setForm] = useState(null);
  const [dirty, setDirty] = useState(false);
  // the boxes follow the saved settings until you type in one
  useEffect(() => { if (st && !dirty) setForm(fromState(st.settings)); }, [st, dirty]);
  if (!st || !form) return <PageHead title="Settings" sub="Your mailbox, sign-in and sending limits." />;

  const g = st.provider === "google", name = st.provider_name;
  const set = (key) => (e) => { setForm({ ...form, [key]: e.target.value }); setDirty(true); };
  const save = async () => {
    await api("/api/settings", { method: "POST", body: form });
    setDirty(false);
    await refresh();
    bump("preview");
    toast("Settings saved.");
  };
  const switchTo = guard(async (p) => {
    if (st.provider === p) return;
    // switch using the saved values, so a half-typed box elsewhere cannot block the switch
    await api("/api/settings", { method: "POST", body: { ...st.settings, provider: p } });
    setDirty(false);
    await refresh();
    bump("preview");
    toast(`Emails will now be sent from ${p === "google" ? "Google Workspace / Gmail" : "Microsoft 365 / Outlook"}.`);
  });

  let status;
  if (st.user) status = <Notice kind="ok">{`Signed in as ${st.user.name ? st.user.name + " · " : ""}${st.user.email}. Emails are sent from this mailbox.`}</Notice>;
  else if (st.login.running) status = <Notice kind="info">{`A ${name} sign-in page has opened in your browser. Finish signing in there, then come back here.`}</Notice>;
  else if (!st.ids_ok) status = <Notice kind="warn">{`First do the one-time ${name} app setup below and save.`}</Notice>;
  else if (st.user_offline) status = <Notice kind="warn">{`${name} cannot be reached right now, so the sign-in could not be checked. It is tried again by itself.`}</Notice>;
  else status = <><Notice kind="warn">Not signed in.</Notice>{st.login.error && <Notice kind="err">{st.login.error}</Notice>}</>;

  return (
    <>
      <PageHead title="Settings" sub="Your mailbox, sign-in and sending limits." />
      <div className="card">
        <h2>Which mailbox sends the emails?</h2>
        <div className="choice" id="providerChoice" style={{ marginTop: 0 }}>
          {PROVIDERS.map(([p, title, hint]) => {
            const on = p === st.provider;
            return (
              <button key={p} type="button" style={on ? { borderColor: "var(--primary)", background: "var(--primary-bg)" } : undefined}
                onClick={() => switchTo(p)}>
                <b>{(on ? "✓ " : "") + title}</b><span className="hint">{hint}</span>
              </button>
            );
          })}
        </div>
        <p className="hint">You can switch at any time. Each one needs its own one-time setup below.</p>
      </div>

      <div className="card">
        <h2>{`${name} account`}</h2>
        <div>{status}</div>
        <div className="actions">
          <button className="btn primary" type="button" disabled={!st.ids_ok || st.login.running} onClick={guard(() => startLogin(false))}>
            {st.user ? "Sign in with a different account" : `Sign in to ${name}`}</button>
          {st.user && (
            <BusyButton busyText="Signing out…" onClick={async () => {
              await api("/api/logout", { method: "POST" });
              await refresh();
              toast("Signed out.");
            }}>Sign out</BusyButton>
          )}
        </div>
      </div>

      {!g && (
        <div className="card">
          <h2>Microsoft app (one-time setup)</h2>
          <div className="row">
            <label className="field grow"><span>Application (client) ID</span>
              <input type="text" placeholder="1a2b3c4d-1234-5678-9abc-1234567890ab" autoComplete="off" value={form.client_id} onChange={set("client_id")} />
            </label>
            <label className="field grow"><span>Directory (tenant) ID</span>
              <input type="text" placeholder="1a2b3c4d-1234-5678-9abc-1234567890ab" autoComplete="off" value={form.tenant_id} onChange={set("tenant_id")} />
            </label>
          </div>
          <BusyButton className="btn primary" busyText="Saving…" onClick={save}>Save</BusyButton>
          <details>
            <summary>How do I get the two IDs? (one time, about 5 minutes)</summary>
            <ol>
              <li>Go to <code>entra.microsoft.com</code> and sign in with your work account.</li>
              <li>Search for <b>App registrations</b> at the top, then click <b>New registration</b>.</li>
              <li>Name: <code>Carrier Mailer</code>. Supported account types: <b>Accounts in this organizational
                directory only</b>.</li>
              <li>Redirect URI: choose <b>Public client/native (mobile &amp; desktop)</b> and type{" "}
                <code>http://localhost</code>. Click <b>Register</b>.</li>
              <li>On the <b>Overview</b> page, copy <b>Application (client) ID</b> and <b>Directory (tenant) ID</b>{" "}
                into the boxes above and click <b>Save</b>.</li>
              <li>Open <b>API permissions</b>, then <b>Add a permission</b>, <b>Microsoft Graph</b>,{" "}
                <b>Delegated permissions</b>. Tick <b>Mail.Send</b> and click <b>Add permissions</b>.</li>
              <li>If signing in later says <i>Need admin approval</i>, ask your IT team to "grant admin consent for
                Carrier Mailer, delegated Mail.Send".</li>
            </ol>
          </details>
        </div>
      )}

      {g && (
        <div className="card">
          <h2>Google app (one-time setup)</h2>
          <div className="row">
            <label className="field grow"><span>Client ID</span>
              <input type="text" placeholder="1234567890-abc123.apps.googleusercontent.com" autoComplete="off"
                value={form.google_client_id} onChange={set("google_client_id")} />
            </label>
            <label className="field grow"><span>Client secret</span>
              <input type="password" placeholder="GOCSPX-…" autoComplete="off" value={form.google_client_secret} onChange={set("google_client_secret")} />
            </label>
          </div>
          <BusyButton className="btn primary" busyText="Saving…" onClick={save}>Save</BusyButton>
          <details>
            <summary>How do I get these two? (one time, about 10 minutes)</summary>
            <ol>
              <li>Go to <code>console.cloud.google.com</code> and sign in with the Google account that will send.
                At the top, create a new project called <code>Carrier Mailer</code>.</li>
              <li>Search for <b>Gmail API</b> at the top, open it and click <b>Enable</b>.</li>
              <li>Open <b>Google Auth Platform</b> (or <b>OAuth consent screen</b>) and click <b>Get started</b>.
                App name <code>Carrier Mailer</code>, your email as support and contact email.
                Audience: <b>Internal</b> if you have Google Workspace (company email);{" "}
                <b>External</b> for a plain Gmail account.</li>
              <li>If you chose <b>External</b>: under <b>Audience</b>, <b>Test users</b>, add your own Gmail address.</li>
              <li>Open <b>Clients</b> (or <b>Credentials</b>), <b>Create client</b>, application type{" "}
                <b>Desktop app</b>, name <code>Carrier Mailer</code>, then <b>Create</b>.</li>
              <li>Copy the <b>Client ID</b> and <b>Client secret</b> into the boxes above and click <b>Save</b>.</li>
              <li>Click <b>Sign in</b> above. Google may say the app is not verified: click <b>Continue</b>{" "}
                (it is your own app), and allow <b>Send email on your behalf</b>.</li>
            </ol>
            <p className="hint">With <b>External</b> + testing, Google signs you out every 7 days; just sign in again.
              Company (Workspace) accounts using <b>Internal</b> stay signed in. If your company blocks this, ask IT to
              allow the app.</p>
          </details>
        </div>
      )}

      <div className="card">
        <h2>Sending limits</h2>
        <div className="row">
          <label className="field grow"><span>Most emails per day</span>
            <input type="number" min="1" max="10000" value={form.daily_cap} onChange={set("daily_cap")} />
            <p className="hint">{g ? "Google allows 2,000 a day for Workspace and 500 for a free Gmail account. Start around 200 and raise slowly."
              : "Start around 300. A mailbox that suddenly emails hundreds of outside addresses can be blocked from sending, so raise this slowly."}</p>
          </label>
          <label className="field grow"><span>Seconds between emails</span>
            <input type="number" min="2" max="120" step="0.5" value={form.delay_seconds} onChange={set("delay_seconds")} />
            <p className="hint">At least 2. Slower looks more natural to spam filters.</p>
          </label>
        </div>
        <BusyButton className="btn primary" busyText="Saving…" onClick={save}>Save settings</BusyButton>
      </div>
    </>
  );
}
