import { useDeferredValue, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { cn } from "cn";
import { ArrowLeft, CircleAlert, FlaskConical, Paperclip, Send, ShieldAlert, ShieldCheck } from "lucide-react";
import { ask } from "../components/confirm";
import { Address, BusyButton, CountUp, Empty, Hint, Notice, Panel, SearchBox } from "../components/shared";
import { Badge } from "../components/ui/badge";
import { Button } from "../components/ui/button";
import { Input } from "../components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "../components/ui/table";
import { useApp } from "../context";
import { LANES, duration, errorText, fmt, label, nounFor, plural, post, rememberValues, runningLanes } from "../lib/api";
import { onChomu, type ChomuHandler } from "../lib/chomu";
import type { AppState, Jobs, Lane, PreviewData, SendRequest } from "../lib/types";

// The sample email, kept apart from the page's own styles (a "shadow" box) so it looks as it will in Outlook.
function MailPreview({ html, text }: { html: boolean; text: string }) {
  const ref = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (!html || !ref.current) return;
    if (!ref.current.shadowRoot) ref.current.attachShadow({ mode: "open" });
    ref.current.shadowRoot!.innerHTML = text;
  }, [html, text]);
  if (!html) return <div className="raw text-sm whitespace-pre-wrap">{text}</div>;
  return <div className="raw" ref={ref} />;
}

// Why the Send button is greyed out, if it is.
function sendBlocker(p: PreviewData, st: AppState, jobs: Jobs) {
  if (runningLanes(jobs).includes(p.lane))
    return jobs[p.lane]?.paused
      ? `A send to ${p.lane} is paused. Go back, and press Continue sending or Stop there first.`
      : `A send to ${p.lane} is already running. Wait for it to finish, or stop it first.`;
  if (!st.user && st.user_offline) return `${st.provider_name} cannot be reached right now. Check the Wi-Fi; this page tries again by itself.`;
  if (!st.user) return `Sign in to ${st.provider_name} first (Settings).`;
  if (p.problems.length) return "Fix the problems listed above first.";
  if (!p.to_send && p.already && !p.resend && !p.later_cap)
    return "Everyone here was already emailed in this campaign. To email them again, go back, open More options and switch on " +
      `"Send again to ${nounFor(p.audience, 2)} already emailed".`;
  if (!p.to_send && p.rested) return "Everyone left was emailed in the last few days. Press \"Include them again\" to email them anyway.";
  if (!p.to_send && p.recent) return "Everyone left was emailed too recently. Lower \"Wait at least\" or come back later.";
  if (!p.to_send) return "There is nobody left to send to right now.";
  return "";
}

// Step 2: the numbers, a sample email, a test to yourself, and the Send button.
export default function PreviewCard({ preview, skipReplied, onSent, onBack, onChange }: {
  preview: { data: PreviewData; req: SendRequest }; skipReplied: boolean; onSent: (lane: Lane) => void; onBack: () => void;
  onChange: (req: SendRequest) => Promise<unknown>;
}) {
  const { st, jobs, setJobs, toast, openTemplate } = useApp();
  const { data: p, req } = preview;
  const [testTo, setTestTo] = useState(st?.user ? st.user.email : "");
  // Chomu's "send it" and "send me a test" use this preview's own buttons, confirmation box included
  const chomu = useRef<ChomuHandler | null>(null);
  useEffect(() => onChomu(["send", "test"], (a, tell) => chomu.current ? chomu.current(a, tell) : Promise.resolve()), []);
  if (!st) return null;
  const who = (n: number) => nounFor(p.audience, n);
  const services = p.audience === "follow_up" ? "Follow-up" : p.audience === "customers" ? "Customers"
    : p.services.length ? p.services.join(", ") : "All services";
  const others = runningLanes(jobs).filter((l) => l !== p.lane);
  const busyLane = runningLanes(jobs).includes(p.lane);
  const blocker = sendBlocker(p, st, jobs);
  const bcc = p.bcc_size > 0;
  const inBcc = `${fmt(p.bcc_groups)} BCC ${plural(p.bcc_groups, "email", "emails")}`;

  const sendTest = async () => {
    const res = await post("/api/test", { ...req, to: testTo.trim() });
    rememberValues(req.values);
    toast(res.message);
  };
  const send = async () => {
    const from = st.user ? st.user.email : "your mailbox";
    const how = bcc ? `They go out as ${fmt(p.bcc_groups)} emails to you, each with up to ${p.bcc_size} carriers in BCC.`
      : "Each one gets their own email.";
    const imp = p.importance === "high" ? " Marked High importance." : p.importance === "low" ? " Marked Low importance." : "";
    if (!(await ask({ title: `Send to ${fmt(p.to_send)} ${who(p.to_send)}?`, yes: `Send ${fmt(p.to_send)} now`, no: "Not yet",
      text: `${p.port}, from ${from}. ${how}${imp}\n\nEmails cannot be taken back, but you can press Pause or Stop at any time.` }))) return false;
    const res = await post<{ jobs: Jobs; lane: Lane }>("/api/send", { ...req, confirm_count: p.to_send });
    rememberValues(req.values);
    setJobs(res.jobs);
    onSent(res.lane);
    return true;
  };
  chomu.current = async (a, tell) => {
    if (a.do === "test") {
      const to = testTo.trim();
      if (!st.user) return `Sign in to ${st.provider_name} first, in Settings. Then I can send you a test.`;
      if (p.problems.some((x) => x.startsWith("Fill in"))) return "Fill in the shipment details first, then ask for the test again.";
      if (!to) return "Type the address for the test under \"Send a test first\", then ask again.";
      tell(`A test goes to ${to}. Press "Send the test" on the screen.`);
      if (!(await ask({ title: `Send a test email to ${to}?`, yes: "Send the test", no: "Not now",
        text: "One email with exactly this text goes to that address only. Nobody on your lists gets it." }))) return "Okay, no test was sent.";
      try { await sendTest(); } catch (e) { return errorText(e); }
      return `I sent the test to ${to}. Check your inbox.`;
    }
    if (blocker) return `I can't send this yet. ${blocker}`;
    const n = `${fmt(p.to_send)} ${who(p.to_send)}`;
    tell(`It goes to ${n}${bcc ? `, in ${inBcc}` : ""}. To start, press "Send ${fmt(p.to_send)} now" on the screen. Or press "Not yet".`);
    try {
      if (!(await send())) return "Okay, nothing was sent.";
    } catch (e) { return errorText(e); }
    return `Sending to ${n} now. Say "Chomu, pause the send" any time.`;
  };

  const rest: [string, number][] = [
    ["Left for a later send", p.later_cap + p.later_limit],
    [p.resend ? "Emailed before, sending again" : "Already emailed in this campaign", p.already],
    ["On the do-not-email or bounced list", p.unsub + p.bad],
    ...(p.rest_days ? [[`Emailed in the last ${p.rest_days} days, left out`, p.rested]] as [string, number][] : []),
    ...(p.audience === "follow_up" ? [["Replied already", p.replied], ["Emailed too recently", p.recent]] as [string, number][] : []),
  ];

  return (
    <div id="previewCard" className="animate-page-in">
      <Button type="button" variant="ghost" size="sm" className="-ml-2.5 text-muted-foreground" onClick={onBack}><ArrowLeft />Back to the email</Button>
      <header className="mt-2 mb-6">
        <h1 className="text-[26px] leading-tight font-semibold tracking-[-0.02em]">Check and send</h1>
        <p className="mt-1 text-muted-foreground">{`${p.port} · ${services} · ${label(p.template)}`}</p>
      </header>

      <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_340px]">
        <div className="min-w-0 space-y-6">
          {p.problems.length > 0 && (
            <Notice kind="err" className="text-sm">
              <b className="font-semibold">Before sending:</b>
              <ul className="mt-1 list-disc space-y-1 pl-5">{p.problems.map((x) => <li key={x}>{x}</li>)}</ul>
              {p.problems.some((x) => x.startsWith("Replace")) && (
                <Button type="button" variant="outline" size="sm" className="mt-2.5" onClick={() => openTemplate(p.template)}>Open the template</Button>
              )}
            </Notice>
          )}
          <SpamCheck p={p} onRest={(days) => onChange({ ...req, rest_days: days })} />
          <Email p={p} from={st.user?.email || "you"} bcc={bcc} who={who(2)} />
          <Addresses p={p} />
        </div>

        <aside className="space-y-4 lg:sticky lg:top-7" aria-label="Who gets it">
          <Panel>
            <div className="text-[13px] font-medium text-muted-foreground">Will be emailed now</div>
            <div id="toSend" className="font-display text-5xl leading-[1.15] font-semibold tracking-[-0.03em] tabular-nums"><CountUp n={p.to_send} /></div>
            {p.to_send > 0 && (
              <Hint className="mt-1">{(bcc ? `In ${inBcc} of up to ${p.bcc_size}. ` : "") +
                `Takes about ${duration(p.minutes)}, one email every ${p.delay < 100 ? `${+p.delay.toFixed(1)} seconds` : duration(p.delay / 60)}` +
                (p.hourly_cap ? `, at most ${fmt(p.hourly_cap)} people an hour.` : ".")}</Hint>
            )}
            <dl className="mt-4 divide-y border-y text-[13px]">
              {rest.map(([name, n]) => (
                <div key={name} className={cn("flex items-baseline justify-between gap-4 py-2", !n && "text-muted-foreground")}>
                  <dt>{name}</dt><dd className="font-medium tabular-nums">{fmt(n)}</dd></div>
              ))}
            </dl>

            <div className="mt-4 space-y-3 empty:hidden">
              {p.audience === "follow_up" && !p.can_check_replies && skipReplied && (
                <Notice kind="warn">Replies could not be checked, so people who already replied may get this email. Look through the
                  addresses before sending.</Notice>
              )}
              {p.to_send > 0 && bcc && p.bcc_note && <Notice kind="warn">{p.bcc_note}</Notice>}
              {others.length > 0 && !busyLane && (
                <Notice kind="info">{`${LANES[others[0]]} is sending right now. This one runs at the same time.` +
                  (p.reserved ? ` Today's limit is shared: the other send still has ${fmt(p.reserved)} ${plural(p.reserved, "email", "emails")} to go.` : "")}</Notice>
              )}
              {p.later_cap > 0 && (
                <Notice kind="warn">{`${fmt(p.later_cap)} ${who(p.later_cap)} are over today's limit of ${fmt(p.cap)} emails ` +
                  `(${fmt(p.sent_today)} already sent today${p.reserved ? `, ${fmt(p.reserved)} more on the way from the other send` : ""}). ` +
                  "Send this again on another day to reach them."}</Notice>
              )}
            </div>

            <BusyButton id="sendNow" size="lg" className="mt-5 h-11 w-full text-[15px]" busyText="Starting…" disabled={!!blocker} onClick={send}>
              <Send />{bcc ? `Send to ${fmt(p.to_send)} in ${inBcc}` : `Send to ${fmt(p.to_send)} ${who(p.to_send)}`}
            </BusyButton>
            <Hint className={cn("mt-2", blocker && "font-medium text-foreground")} id="blocker">{blocker || "You are asked once more before anything goes out."}</Hint>
          </Panel>

          <Panel title={<span className="flex items-center gap-2"><FlaskConical className="size-4 text-muted-foreground" />Send a test first</span>}>
            <div className="space-y-2.5">
              <Input type="email" aria-label="Test address" placeholder="you@yourcompany.com" value={testTo} onChange={(e) => setTestTo(e.target.value)} />
              <BusyButton variant="outline" className="w-full" busyText="Sending test…" onClick={sendTest}
                disabled={!st.user || p.problems.some((x) => x.startsWith("Fill in"))}>Send a test to this address</BusyButton>
              <Hint>{`Only this address gets it, with [TEST] in the subject${bcc ? " and nobody in BCC" : ""}.`}</Hint>
            </div>
          </Panel>
        </aside>
      </div>
    </div>
  );
}

// What could push this email into spam folders, and what to do about it. It never blocks a send.
function SpamCheck({ p, onRest }: { p: PreviewData; onRest: (days: number) => Promise<unknown> }) {
  if (!p.to_send && !p.rested) return null;
  const n = p.spam_check.length;
  return (
    <section id="spamCheck" aria-label="Spam check" className="overflow-hidden rounded-xl border bg-card shadow-[0_1px_2px_rgb(15_23_42/0.04)]">
      <div className="flex items-start gap-3 px-6 py-4">
        {n ? <ShieldAlert className="mt-0.5 size-5 shrink-0 text-warning" /> : <ShieldCheck className="mt-0.5 size-5 shrink-0 text-success" />}
        <div className="min-w-0 flex-1">
          <h2 className="font-semibold">{n ? `${n} ${plural(n, "thing", "things")} could push this into spam` : "Nothing here stands out as spam"}</h2>
          <Hint>{n ? "You can still send it. Fixing these gives it a better chance of reaching the Inbox."
            : "Where an email lands is still up to each person's mail service."}</Hint>
        </div>
        {p.rest_days > 0 && <BusyButton variant="outline" size="sm" busyText="Checking…" onClick={() => onRest(0)}>Include them again</BusyButton>}
      </div>
      {n > 0 && (
        <ul className="divide-y border-t">
          {p.spam_check.map((x) => (
            <li key={x.id} data-spam={x.id} className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 px-6 py-3">
              <div className="min-w-0 flex-1 basis-72">
                <div className="font-medium">{x.title}</div>
                <Hint>{x.text}</Hint>
              </div>
              {x.id === "recent" && <BusyButton variant="outline" size="sm" busyText="Checking…" onClick={() => onRest(p.recent_days)}>Leave them out</BusyButton>}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

const Line = ({ name, children }: { name: string; children: ReactNode }) => (
  <div className="flex gap-3"><span className="w-14 shrink-0 text-muted-foreground">{name}</span><span className="min-w-0 break-words">{children}</span></div>
);

// one email as a reader sees it
function Email({ p, from, bcc, who }: { p: PreviewData; from: string; bcc: boolean; who: string }) {
  return (
    <section className="overflow-hidden rounded-xl border bg-card shadow-[0_1px_2px_rgb(15_23_42/0.04)]" aria-label="Sample email">
      <div className="border-b px-6 pt-5 pb-4">
        <h2 className="flex items-start gap-2 text-lg leading-snug font-semibold tracking-[-0.01em]">
          {p.importance === "high" && <CircleAlert className="mt-0.5 size-5 shrink-0 text-destructive" aria-label="High importance" />}
          <span id="sampleSubject">{p.sample.subject}</span></h2>
        <div className="mt-3 space-y-1 text-[13px]">
          <Line name="From">{from}</Line>
          {bcc ? (
            <>
              <Line name="To">{from} <span className="text-muted-foreground">(you get a copy of each)</span></Line>
              <Line name="Bcc">{p.sample_bcc.slice(0, 3).join(", ")}<span className="text-muted-foreground">
                {p.sample_bcc.length > 3 ? ` and ${p.sample_bcc.length - 3} more, the first group as an example` : " (the first group)"}</span></Line>
            </>
          ) : <Line name="To">{p.sample.to} <span className="text-muted-foreground">{`(one of the ${who}, as an example)`}</span></Line>}
        </div>
        <div className="mt-3 flex flex-wrap gap-2 empty:hidden">
          {p.importance === "high" && <Badge variant="outline" className="border-danger-line bg-danger-soft text-destructive">High importance</Badge>}
          {p.importance === "low" && <Badge variant="outline">Low importance</Badge>}
          {!p.signature && <Badge variant="outline">Without signature</Badge>}
          {p.attachments.map((a) => <Badge key={a} variant="outline"><Paperclip />{a}</Badge>)}
        </div>
      </div>
      <div className="paper max-h-[36rem] overflow-auto px-6 py-5"><MailPreview key={p.html ? "html" : "text"} html={p.html} text={p.sample.preview} /></div>
    </section>
  );
}

const STATUS = { will: "border-success-line bg-success-soft text-success", late: "border-warning-line bg-warning-soft text-warning", skip: "text-muted-foreground" };

function Addresses({ p }: { p: PreviewData }) {
  const [find, setFind] = useState("");
  const q = useDeferredValue(find.trim().toLowerCase());
  const rows = useMemo(() => (!q ? p.recipients
    : p.recipients.filter((r) => [r.email, r.name, r.company, r.services, r.status].some((x) => (x || "").toLowerCase().includes(q)))), [p, q]);
  return (
    <Panel flush title="Addresses" actions={<SearchBox className="w-56" placeholder="Find an address" aria-label="Find an address" value={find} onChange={(e) => setFind(e.target.value)} />}
      sub={<span title={p.preview_file}>{(p.total > p.recipients.length ? `The first ${fmt(p.recipients.length)} of ${fmt(p.total)}.` : `${fmt(p.total)} in all.`) +
        (p.preview_file ? " The full list is in the previews folder (opens in Excel)." : "")}</span>}>
      <div className="max-h-96 border-t">
        <Table>
          <TableHeader><TableRow>{["Address", "Listed under", "Status"].map((t) => <TableHead key={t}>{t}</TableHead>)}</TableRow></TableHeader>
          <TableBody>
            {rows.map((r, i) => {
              const [first, ...more] = r.status.split(": ");
              const kind = r.status.startsWith("will") ? "will" : r.status.startsWith("later") ? "late" : "skip";
              return (
                <TableRow key={r.email + i}>
                  <TableCell className="w-[60%]"><Address email={r.email} />
                    {(r.name || r.company) && <span className="block text-[13px] wrap-anywhere text-muted-foreground">{[r.name, r.company].filter(Boolean).join(", ")}</span>}</TableCell>
                  <TableCell className="text-muted-foreground">{r.services}</TableCell>
                  <TableCell><Badge variant="outline" className={STATUS[kind]}>{more.length ? label(more.join(": ")) : label(first)}</Badge></TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
        {!rows.length && <Empty>{q ? "No address matches." : "Nobody."}</Empty>}
      </div>
    </Panel>
  );
}
