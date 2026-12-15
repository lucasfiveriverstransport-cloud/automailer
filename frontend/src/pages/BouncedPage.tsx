import { useCallback, useDeferredValue, useEffect, useState } from "react";
import { Download, RefreshCw } from "lucide-react";
import { ask } from "../components/confirm";
import { BusyButton, Empty, Field, Hint, More, Notice, PageHeader, Panel, Prose, SearchBox } from "../components/shared";
import { Badge } from "../components/ui/badge";
import { Button } from "../components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "../components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "../components/ui/tabs";
import { Textarea } from "../components/ui/textarea";
import { useApp } from "../context";
import { api, errorText, fmt, plural, post, saveRows, when } from "../lib/api";
import type { AppState, BadEmails, BadRow } from "../lib/types";

const BAD_STATUS: Record<string, [string, string]> = {
  removed: ["Off the list", "text-muted-foreground"], waiting: ["Coming off the list", "text-muted-foreground"],
  "not removed": ["Kept, may be temporary", "border-warning-line bg-warning-soft text-warning"], "put back": ["Put back by you", "border-success-line bg-success-soft text-success"],
};

export default function BouncedPage({ active }: { active: boolean }) {
  const { st, toast, guard, bad, loadBad } = useApp();
  const [emails, setEmails] = useState<string[] | null>(null);
  const [text, setText] = useState("");
  const [find, setFind] = useState("");
  const q = useDeferredValue(find.trim().toLowerCase());

  const loadUnsub = useCallback(async () => {
    try { setEmails((await api<{ emails: string[] }>("/api/unsubscribes")).emails); } catch (e) { toast(errorText(e), true); }
  }, [toast]);
  useEffect(() => { if (active) { loadUnsub(); loadBad(); } }, [active, loadUnsub, loadBad]);
  // the automatic check runs in the background; keep the table current while it is shown
  useEffect(() => {
    if (!active) return undefined;
    const t = setInterval(() => { if (!document.hidden) loadBad(true); }, 60000);
    return () => clearInterval(t);
  }, [active, loadBad]);

  const add = guard(async () => {
    const res = await post<{ added: string[] }>("/api/unsubscribes", { text });
    setText("");
    toast(res.added.length ? `Added ${fmt(res.added.length)} ${plural(res.added.length, "address", "addresses")}.` : "No new addresses found in what you pasted.");
    loadUnsub();
  });
  const shown = (emails || []).filter((e) => !q || e.includes(q));

  return (
    <>
      <PageHeader title="Bounced & do-not-email" sub="Addresses that are never emailed again." />
      <Tabs defaultValue="bounced" className="gap-5">
        <TabsList className="h-10!">
          <TabsTrigger value="bounced" className="h-8 px-3">Failed and bounced{bad && <Count n={bad.rows.length} />}</TabsTrigger>
          <TabsTrigger value="unsub" className="h-8 px-3">Do-not-email list{emails && <Count n={emails.length} />}</TabsTrigger>
        </TabsList>
        <TabsContent value="bounced" id="bounceBox">{st && <BounceBox st={st} d={bad} />}</TabsContent>
        <TabsContent value="unsub">
          <div className="grid items-start gap-6 lg:grid-cols-[340px_minmax(0,1fr)]">
            <Panel title="Add addresses" sub={'For example someone who replies "unsubscribe".'}>
              <Field title="Email addresses" hint="Paste one or many, in any format. Bounced addresses are handled for you.">
                {(id) => <Textarea id={id} rows={6} placeholder={"john@company.com\nmary@other.com"} value={text} onChange={(e) => setText(e.target.value)} />}
              </Field>
              <Button type="button" className="mt-4" disabled={!text.trim()} onClick={add}>Add to the list</Button>
            </Panel>
            <Panel flush title={emails ? `${fmt(emails.length)} on the list` : "On the list"} sub="No campaign ever emails them."
              actions={<SearchBox className="w-56" placeholder="Find an address" aria-label="Find an address" value={find} onChange={(e) => setFind(e.target.value)} />}>
              <ul id="unsubList" className="max-h-[32rem] divide-y overflow-auto border-t">
                {shown.slice(0, 500).map((e) => <li key={e} className="px-5 py-2">{e}</li>)}
              </ul>
              {emails && !shown.length && <Empty>{q ? "No address matches." : "Nobody yet."}</Empty>}
              {shown.length > 500 && <Hint className="border-t px-5 py-3">{`The first 500 of ${fmt(shown.length)}. Type above to find one.`}</Hint>}
            </Panel>
          </div>
        </TabsContent>
      </Tabs>
    </>
  );
}

const Count = ({ n }: { n: number }) => <span className="ml-1 rounded-full bg-foreground/8 px-1.5 py-px text-xs text-muted-foreground tabular-nums">{fmt(n)}</span>;

function BounceBox({ st, d }: { st: AppState; d: BadEmails | null }) {
  const { showTab, startLogin, setBad, refresh, bump, toast, guard } = useApp();
  const [find, setFind] = useState("");
  const q = useDeferredValue(find.trim().toLowerCase());
  // a bounce can take a carrier off the list (or put one back), so the Send page's counts change too
  const changed = async (res: BadEmails) => { setBad(res); bump("preview"); bump("list"); await refresh(); };

  let intro = null;
  if (st.provider !== "microsoft") intro = (
    <Notice kind="info">Finding bounced emails in the inbox works with Microsoft 365 only. Emails that fail to send are still
      taken off the carrier list automatically.</Notice>
  );
  else if (!st.user && st.user_offline) intro = null;  // no internet: said at the top of the page
  else if (!st.user) intro = (
    <Notice kind="warn">Sign in to Microsoft so bounced emails can be found.
      <div className="mt-2"><Button type="button" variant="outline" size="sm" onClick={() => showTab("settings")}>Go to Settings</Button></div></Notice>
  );
  else if (!st.can_read_mail) intro = (
    <Notice kind="warn">
      <b className="font-semibold">Bounced emails are not picked up yet.</b> Carrier Mailer needs your permission, one time, to read the
      "Undeliverable" notices in your Inbox and move them to Deleted Items. A Microsoft page opens and asks to <b className="font-semibold">Read and write
      access to your mail</b>: click <b className="font-semibold">Accept</b>, then come back here. (Emails that fail to send are handled already, without this.)
      <div className="mt-2.5 flex flex-wrap items-center gap-3">
        <Button type="button" size="sm" disabled={st.login.running} onClick={guard(() => startLogin(true))}>Allow reading bounce notices</Button>
        {st.login.running && <span className="text-muted-foreground">Waiting for you to finish on the Microsoft page…</span>}
      </div>
      {st.login.error && <p className="mt-2 font-medium text-destructive">{st.login.error}</p>}
    </Notice>
  );
  if (!d) return <div className="space-y-5">{intro}<Hint>Loading…</Hint></div>;

  const c = d.check;
  const found = d.rows.filter((r) => !q || [r.email, r.ports, r.what, r.reason].some((x) => x.toLowerCase().includes(q)));
  const shown = found.slice(0, 300), seen = new Set<string>();
  return (
    <div className="space-y-5">
      {intro}
      {c.error && <Notice kind="err">{c.error}</Notice>}
      <Panel flush title={d.rows.length ? `${fmt(d.removed)} ${plural(d.removed, "address", "addresses")} taken off so far` : "No failed or bounced addresses so far"}
        sub={c.running ? "Checking now…" : c.time ? `Last check ${c.time}: ${c.message}` : `Checked automatically every ${d.minutes} minutes while Carrier Mailer is open.`}
        actions={(
          <>
            {d.rows.length > 0 && <SearchBox className="w-52" placeholder="Find an address" aria-label="Find an address" value={find} onChange={(e) => setFind(e.target.value)} />}
            <Button type="button" variant="outline" disabled={!d.rows.length}
              onClick={() => saveRows<BadRow>(`failed and bounced emails ${new Date().toISOString().slice(0, 10)}.csv`,
                ["date", "email", "what", "reason", "ports", "campaign", "status", "status_date"], d.rows)}><Download />Excel</Button>
            <BusyButton variant={st.user && !st.can_read_mail ? "outline" : "default"} busyText="Checking…" disabled={c.running}
              onClick={async () => {
                const res = await post<BadEmails>("/api/bad-emails/check");
                await changed(res);
                toast(res.check.message || "Checked.");
              }}><RefreshCw />Check now</BusyButton>
          </>
        )}>
        {d.rows.length > 0 && (
          <div className="max-h-[38rem] border-t">
            <Table>
              <TableHeader><TableRow>{["When", "Address", "What happened", "Status", ""].map((t, i) => <TableHead key={i}>{t}</TableHead>)}</TableRow></TableHeader>
              <TableBody>
                {shown.map((r, i) => {
                  const first = !seen.has(r.email);  // one button per address, on its latest row
                  seen.add(r.email);
                  const [text, look] = BAD_STATUS[r.status] || [r.status, ""];
                  return (
                    <TableRow key={i}>
                      <TableCell className="whitespace-nowrap text-muted-foreground tabular-nums">{when(r.date, r.date.length > 10)}</TableCell>
                      <TableCell><span className="block max-w-72 truncate font-medium" title={r.email}>{r.email}</span>
                        {r.ports && <span className="block text-[13px] text-muted-foreground">{r.ports}</span>}</TableCell>
                      <TableCell className="w-[36%]">{r.what}{r.reason && <span className="line-clamp-2 text-[13px] text-muted-foreground" title={r.reason}>{r.reason}</span>}</TableCell>
                      <TableCell><Badge variant="outline" className={look}>{text}</Badge></TableCell>
                      <TableCell className="text-right">{first && <BadAction r={r} changed={changed} />}</TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
            {!shown.length && <Empty>No address matches.</Empty>}
          </div>
        )}
        {found.length > shown.length && <Hint className="border-t px-5 py-3">{`The latest ${shown.length} of ${fmt(found.length)}. Press Excel to get them all.`}</Hint>}
        <div className="border-t px-5 py-3.5">
          <More title="How this works">
            <Prose>
              <p>Every address that failed to send, or came back as "Undeliverable", is recorded here and never emailed again. Carriers
                are also taken off the carrier list. Carrier Mailer checks after each send and every {d.minutes} minutes while it is open.</p>
              <p>It opens only the "Undeliverable" notices in your Inbox. Once a bounce is recorded here, that email is moved to
                Deleted Items (you can still restore it there in Outlook). For your other emails it looks only at the sender and first
                line, to note who replied (so follow-ups skip them) and who replied "STOP" (they go on the do-not-email list).</p>
            </Prose>
          </More>
        </div>
      </Panel>
    </div>
  );
}

function BadAction({ r, changed }: { r: BadRow; changed: (res: BadEmails) => Promise<void> }) {
  const { toast } = useApp();
  if (r.status === "not removed") return (
    <BusyButton variant="outline" size="sm" busyText="Removing…" onClick={async () => {
      await changed(await post<BadEmails>("/api/bad-emails/remove", { email: r.email }));
      toast(`${r.email} was taken off the carrier list.`);
    }}>Take off</BusyButton>
  );
  if (r.status === "removed" || r.status === "waiting") return (
    <BusyButton variant="ghost" size="sm" busyText="Putting back…" onClick={async () => {
      if (!(await ask({ title: "Put this address back?", yes: "Put back", text: `${r.email} will be emailed again by future sends.` }))) return;
      const res = await post<BadEmails & { ports: string[] }>("/api/bad-emails/put-back", { email: r.email });
      await changed(res);
      toast(res.ports.length ? `${r.email} is back on the carrier list (${res.ports.join(", ")}).` : `${r.email} will not be skipped any more.`);
    }}>Put back</BusyButton>
  );
  return null;
}
