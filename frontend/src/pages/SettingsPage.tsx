import { useEffect, useState, type ChangeEvent } from "react";
import { cn } from "cn";
import { Check, LogIn, LogOut } from "lucide-react";
import AssistantSettings from "../components/AssistantSettings";
import { BusyButton, Hint, More, Notice, PageHeader, Panel, Prose, SwitchRow, TextField } from "../components/shared";
import { Button } from "../components/ui/button";
import { useApp } from "../context";
import { fmt, post } from "../lib/api";
import type { Settings } from "../lib/types";

const PROVIDERS = [
  ["microsoft", "Microsoft 365 / Outlook", "Copies go to Outlook \"Sent Items\"."],
  ["google", "Google Workspace / Gmail", "Copies go to Gmail \"Sent\"."],
];

export default function SettingsPage() {
  const { st, refresh, toast, guard, bump, startLogin } = useApp();
  const [form, setForm] = useState<Settings | null>(null);
  const [dirty, setDirty] = useState(false);
  // the boxes follow the saved settings until you type in one
  useEffect(() => { if (st && !dirty) setForm(st.settings); }, [st, dirty]);
  const head = <PageHeader title="Settings" sub="Your mailbox, sign-in, sending limits and the assistant." />;
  if (!st || !form) return head;

  const g = st.provider === "google", name = st.provider_name;
  const set = (key: keyof Settings) => (e: ChangeEvent<HTMLInputElement>) => { setForm({ ...form, [key]: e.target.value }); setDirty(true); };
  const box = (key: Exclude<keyof Settings, "opt_out_line">) => ({ value: form[key], onChange: set(key) });
  const save = async () => {
    const { provider: _, ...body } = form;  // the mailbox is switched with its own buttons
    await post("/api/settings", body);
    setDirty(false);
    await refresh();
    bump("preview");
    toast("Settings saved.");
  };
  const switchTo = guard(async (p: string) => {
    if (st.provider === p) return;
    // switch using the saved values, so a half-typed box elsewhere cannot block the switch
    await post("/api/settings", { ...st.settings, provider: p });
    setDirty(false);
    await refresh();
    bump("preview");
    toast(`Emails will now be sent from ${p === "google" ? "Google Workspace / Gmail" : "Microsoft 365 / Outlook"}.`);
  });
  const high = Number(form.daily_cap) > (g ? 2000 : 1000);
  const perHour = [Number(form.hourly_cap_carriers), Number(form.hourly_cap)];
  const most = Math.max(...perHour);

  return (
    <>
      {head}
      <div className="space-y-6">
        <Panel title="Mailbox" sub="Where your emails are sent from.">
          <div className="grid gap-3 sm:grid-cols-2" id="providerChoice" role="radiogroup" aria-label="Mailbox">
            {PROVIDERS.map(([p, title, hint]) => {
              const on = p === st.provider;
              return (
                <button key={p} type="button" role="radio" aria-checked={on} onClick={() => switchTo(p)}
                  className={cn("flex items-start gap-3 rounded-lg border px-4 py-3 text-left transition-colors outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50",
                    on ? "border-primary bg-info-soft" : "border-input hover:border-ring/60")}>
                  <span className={cn("mt-0.5 grid size-4 shrink-0 place-items-center rounded-full border", on ? "border-primary bg-primary text-primary-foreground" : "border-input")}>
                    {on && <Check className="size-3" strokeWidth={3} />}</span>
                  <span><span className="block font-medium">{title}</span><span className="block text-[13px] text-muted-foreground">{hint}</span></span>
                </button>
              );
            })}
          </div>
          <div className="mt-5 flex flex-wrap items-center justify-between gap-4 border-t pt-4">
            <div className="min-w-0">
              {st.user ? (
                <>
                  <div className="font-medium">{`Signed in as ${st.user.name || st.user.email}`}</div>
                  <Hint>{st.user.name ? `${st.user.email}. ` : ""}Emails are sent from this mailbox.</Hint>
                </>
              ) : (
                <>
                  <div className="font-medium">{st.login.running ? "Signing in…" : st.user_offline ? `${name} cannot be reached right now` : "Not signed in"}</div>
                  <Hint>{st.login.running ? `A ${name} sign-in page has opened in your browser. Finish signing in there, then come back here.`
                    : !st.ids_ok ? `First do the one-time ${name} app setup below and save.`
                      : st.user_offline ? "The sign-in could not be checked. It is tried again by itself." : "Sign in to send emails."}</Hint>
                </>
              )}
            </div>
            <div className="flex flex-wrap gap-2">
              <Button type="button" variant={st.user ? "outline" : "default"} disabled={!st.ids_ok || st.login.running} onClick={guard(() => startLogin(false))}>
                <LogIn />{st.user ? "Use a different account" : `Sign in to ${name}`}</Button>
              {st.user && (
                <BusyButton variant="ghost" busyText="Signing out…" onClick={async () => {
                  await post("/api/logout");
                  await refresh();
                  toast("Signed out.");
                }}><LogOut />Sign out</BusyButton>
              )}
            </div>
          </div>
          {!st.user && st.login.error && !st.login.running && <Notice kind="err" className="mt-4">{st.login.error}</Notice>}
        </Panel>

        <Panel title="Sending limits" sub="Going slowly keeps your mailbox from being blocked.">
          <div className="grid gap-5 sm:grid-cols-2">
            <TextField title="Most emails per day" type="number" min="1" max="10000" {...box("daily_cap")}
              hint={g ? "Google allows 2,000 a day for Workspace and 500 for a free Gmail account. Start around 200 and raise slowly."
                : "Start around 300 and raise it slowly. Microsoft advises at most 1,000 outside people a day."} />
            <TextField title="Seconds between emails" type="number" min="2" max="120" step="0.5" {...box("delay_seconds")}
              hint="At least 2. Slower looks more natural to spam filters." />
            <TextField title="Carriers per hour" type="number" min="0" max="10000" {...box("hourly_cap_carriers")}
              hint="Everyone in a BCC email counts, and so do emails to customers. Microsoft advises 400 to 500. 0 = no hourly limit." />
            <TextField title="Customers per hour" type="number" min="0" max="10000" {...box("hourly_cap")}
              hint="Counts only emails to customers. Microsoft advises 400 to 500. 0 = no hourly limit." />
          </div>
          {(perHour.includes(0) || most > 500) && !high && (
            <Notice kind="warn" className="mt-4">{!perHour.includes(0) ? `${fmt(most)} people an hour is more than is advised for one mailbox.`
              : "Without an hourly limit, a big send can go out in a burst, and that gets mailboxes blocked."}</Notice>
          )}
          {high && <Notice kind="warn" className="mt-4">{`${fmt(form.daily_cap)} a day is a lot for one mailbox: ${name} may block it from sending.`}</Notice>}
          <BusyButton className="mt-5" busyText="Saving…" onClick={save}>Save limits</BusyButton>
        </Panel>

        <AssistantSettings />

        <Panel title="Small print under every email" sub="Helps your emails reach the Inbox, and US law asks for both.">
          <SwitchRow id="optOutLine" title="Opt-out line" checked={form.opt_out_line} onChange={(on) => { setForm({ ...form, opt_out_line: on }); setDirty(true); }}
            hint={"\"If you would rather not hear from us, reply STOP and we will not email you again.\" It is added only when the email has no such line yet."} />
          <TextField title="Your company's postal address" optional placeholder="Company name, street, city, state and ZIP" maxLength={200} className="mt-2"
            {...box("postal_address")} hint="Shown below the opt-out line. Left out while this is empty." />
          <BusyButton className="mt-5" busyText="Saving…" onClick={save}>Save small print</BusyButton>
        </Panel>

        {!g ? (
          <Panel title="Microsoft app" sub="One-time setup, needed before you can sign in.">
            <div className="grid gap-5 sm:grid-cols-2">
              <TextField title="Application (client) ID" placeholder="1a2b3c4d-1234-5678-9abc-1234567890ab" {...box("client_id")} />
              <TextField title="Directory (tenant) ID" placeholder="1a2b3c4d-1234-5678-9abc-1234567890ab" {...box("tenant_id")} />
            </div>
            <BusyButton className="mt-5 mb-4" variant="outline" busyText="Saving…" onClick={save}>Save IDs</BusyButton>
            <More title="How do I get the two IDs? (about 5 minutes)">
              <Prose>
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
              </Prose>
            </More>
          </Panel>
        ) : (
          <Panel title="Google app" sub="One-time setup, needed before you can sign in.">
            <div className="grid gap-5 sm:grid-cols-2">
              <TextField title="Client ID" placeholder="1234567890-abc123.apps.googleusercontent.com" {...box("google_client_id")} />
              <TextField title="Client secret" type="password" placeholder="GOCSPX-…" {...box("google_client_secret")} />
            </div>
            <BusyButton className="mt-5 mb-4" variant="outline" busyText="Saving…" onClick={save}>Save</BusyButton>
            <More title="How do I get these two? (about 10 minutes)">
              <Prose>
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
                <p>With <b>External</b> + testing, Google signs you out every 7 days; just sign in again. Company (Workspace) accounts using <b>Internal</b> stay signed in. If your company blocks this, ask IT to allow the app.</p>
              </Prose>
            </More>
          </Panel>
        )}
      </div>
    </>
  );
}
