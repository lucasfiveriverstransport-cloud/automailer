// Chomu, the assistant: a round button at the bottom right of every page. Type or talk to him (press the
// microphone, or say "Chomu" when "Answer when I say Chomu" is on); he answers out loud, searches the web for company
// information, opens Google in your browser, opens pages and reads out numbers. He only ever speaks to answer you.
// He also takes commands ("send the rate request to carriers in Houston", "pause the send"): the pages carry them out
// with their own buttons (lib/chomu.ts), so a send, continuing or stopping one, a test email and the do-not-email list
// each wait for your click in a box on the screen. Only pausing happens straight away.
import { useEffect, useRef, useState, type FormEvent } from "react";
import { cn } from "cn";
import { ArrowUp, ExternalLink, LoaderCircle, Mic, Search, Sparkles, Square, Volume2, VolumeX, X } from "lucide-react";
import { useApp } from "../context";
import { errorText, fmt, nounFor, post } from "../lib/api";
import { runChomu, type ChomuAction } from "../lib/chomu";
import type { AskReply, BadEmails, Jobs, Lane, SearchResult } from "../lib/types";
import { ask as confirm } from "./confirm";
import { canListen, listen, speak, startWake, stopSpeaking, stopWake } from "../lib/voice";
import { Button } from "./ui/button";
import { Input } from "./ui/input";
import { Switch } from "./ui/switch";

interface Message { id: number; who: "you" | "me"; text: string; results?: SearchResult[]; needKey?: boolean; question?: string }

const HELLO = "Hi! I'm Chomu. Ask me about any company, like \"Who owns ABC Trucking?\", or say \"google ABC Trucking\". " +
  "I can also do things for you, like \"send the rate request to carriers in Houston\" or \"pause the send\": " +
  "before any email goes out, you press the button on the screen. Say \"help\" for more.";
const YES = ["Yes?", "I'm here!", "Yes, what can I do?", "Hi! What do you need?"];
const stored = (k: string) => localStorage.getItem(k) === "1";
const store = (k: string, on: boolean) => localStorage.setItem(k, on ? "1" : "0");

const MIC_PROBLEMS: Record<string, string> = {
  "not-allowed": "Carrier Mailer may not use the microphone. Click the microphone icon at the right of the address bar (or the lock), choose Allow, then try again.",
  "service-not-allowed": "Edge's speech service is switched off on this computer, so the assistant cannot listen. You can still type.",
  "audio-capture": "No microphone was found. Plug one in, or type your question.",
  network: "Listening needs the internet, and it cannot be reached right now. You can still type.",
  unsupported: "This window cannot listen. Open Carrier Mailer from its desktop icon (it uses Microsoft Edge), or type your question.",
  busy: "The microphone is busy. Try again in a moment.",
};

export default function Assistant() {
  const { showTab, scrollToId, toast, jobs, setJobs, st, openTemplate, setBad } = useApp();
  const [open, setOpen] = useState(false);
  const [msgs, setMsgs] = useState<Message[]>([{ id: 0, who: "me", text: HELLO }]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [listening, setListening] = useState(false);
  const [talking, setTalking] = useState(false);
  const [handsFree, setHandsFree] = useState(() => stored("cm.assistant.handsfree"));
  const [mute, setMute] = useState(() => stored("cm.assistant.mute"));
  const [wakeOn, setWakeOn] = useState(() => stored("cm.assistant.wake"));
  const wakeHandler = useRef<(rest: string) => void>(() => {});
  const stopMic = useRef<(() => void) | null>(null);
  const userStopped = useRef(false);
  const openRef = useRef(open);
  const nextId = useRef(1);
  const bottom = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLInputElement>(null);
  const lastQuestion = useRef("");                 // for "google it"
  const jobsRef = useRef<Jobs>(jobs);
  const speech = useRef<{ chain: Promise<void>; turn: number }>({ chain: Promise.resolve(), turn: 0 });
  openRef.current = open;
  jobsRef.current = jobs;

  useEffect(() => { bottom.current?.scrollIntoView({ block: "end" }); }, [msgs, busy]);
  useEffect(() => { if (open) box.current?.focus(); else { hush(); stopMic.current?.(); } }, [open]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => { speech.current.turn++; stopSpeaking(); stopMic.current?.(); }, []);

  const add = (m: Omit<Message, "id">) => setMsgs((list) => [...list.slice(-40), { ...m, id: nextId.current++ }]);

  // one sentence after the other (a command can say something while it waits for your click, and again at the end)
  const say = (words: string) => {
    if (mute || !words) return Promise.resolve();
    const turn = speech.current.turn;
    const next = speech.current.chain.then(async () => {
      if (turn !== speech.current.turn) return;
      setTalking(true);
      try { await speak(words); } finally { setTalking(false); }
    });
    speech.current.chain = next.catch(() => {});
    return next;
  };
  const hush = () => { speech.current.turn++; stopSpeaking(); setTalking(false); };

  const tell = (words: string) => { add({ who: "me", text: words }); say(words); };

  // the sends a command is about: the one named, else those it can apply to
  const lanesFor = (lane: Lane | null, fits: (j: NonNullable<Jobs[Lane]>) => boolean) =>
    (["carriers", "customers"] as Lane[]).filter((l) => (!lane || l === lane) && jobsRef.current[l] && fits(jobsRef.current[l]!));

  const doAction = async (a: ChomuAction): Promise<string | void> => {
    try {
      if (a.do === "pause") {
        const lanes = lanesFor(a.lane, (j) => j.running && !j.paused);
        if (!lanes.length) return a.lane ? `The send to ${a.lane} is not sending right now.` : "Nothing is sending right now.";
        for (const lane of lanes) setJobs((await post<{ jobs: Jobs }>("/api/pause", { lane })).jobs);
        return `Paused the send to ${lanes.join(" and ")}. Nothing more goes out until you say "continue sending" or press Continue sending.`;
      }
      if (a.do === "continue") {
        const lanes = lanesFor(a.lane, (j) => (j.running && j.paused) || (!j.running && j.resumable));
        if (!lanes.length) return a.lane ? `There is nothing to continue for ${a.lane}.` : "There is no paused or unfinished send to continue.";
        if (lanes.length > 1) return "Which send should I continue: carriers or customers?";
        const lane = lanes[0], job = jobsRef.current[lane]!;
        const left = job.running ? Math.max(0, job.total - job.sent - job.failed) : job.left || 0;
        showTab("send");
        tell(`Press "Continue sending" on the screen to carry on.`);
        if (!(await confirm({ title: `Continue sending to ${lane}?`, yes: "Continue sending", no: "Not now",
          text: `${fmt(left)} ${nounFor(job.audience || lane, left)} still to email, from ${job.from || st?.user?.email || "your mailbox"}. ` +
            "Anyone already emailed is skipped. You can pause or stop it any time." }))) return "Okay, it stays paused.";
        setJobs((await post<{ jobs: Jobs }>(job.running ? "/api/continue" : "/api/resume", { lane })).jobs);
        return `Sending to ${lane} again.`;
      }
      if (a.do === "stop") {
        const lanes = lanesFor(a.lane, (j) => j.running);
        if (!lanes.length) return a.lane ? `The send to ${a.lane} is not running.` : "Nothing is sending right now.";
        if (lanes.length > 1) return "Which send should I stop: carriers or customers? Or say \"pause\" to pause both.";
        const lane = lanes[0];
        showTab("send");
        tell(`Press "Stop for good" on the screen to stop it, or "Keep it".`);
        if (!(await confirm({ title: `Stop the send to ${lane}?`, yes: "Stop for good", no: "Keep it", danger: true,
          text: "It ends for good. To carry on later, preview and send again (anyone already emailed is skipped).\n\n" +
            "To take a break instead, use Pause." }))) return "Okay, it keeps going.";
        await post("/api/stop", { lane });
        return `Stopping the send to ${lane} after the current email.`;
      }
      if (a.do === "unsub") {
        tell(`Press "Add it" on the screen to add ${a.email}.`);
        if (!(await confirm({ title: `Add ${a.email} to the do-not-email list?`, yes: "Add it", no: "Not now",
          text: "Carrier Mailer will never email this address again, in any send. You can take it off later on the " +
            "Bounced & do-not-email page." }))) return "Okay, I didn't add it.";
        const res = await post<{ added: string[] }>("/api/unsubscribes", { text: a.email });
        return res.added.length ? `Added ${a.email} to the do-not-email list.` : `${a.email} was already on the do-not-email list.`;
      }
      if (a.do === "check_bounces") {
        const res = await post<BadEmails>("/api/bad-emails/check");
        setBad(res);
        if (res.check.error) return res.check.error;
        return `Done. ${fmt(res.rows.length)} bounced ${res.rows.length === 1 ? "address is" : "addresses are"} on the list.`;
      }
      if (a.do === "template") { openTemplate(a.name); return; }
      return await runChomu(a, tell);
    } catch (e) { return errorText(e); }
  };

  const google = async (question: string) => {
    try { await post("/api/assistant/google", { text: question }); toast("Google opened in your browser."); } catch (e) { toast(errorText(e), true); }
  };

  const ask = async (question: string, spoken: boolean) => {
    question = question.trim();
    if (!question || busy) return;
    hush();
    setText("");
    add({ who: "you", text: question });
    setBusy(true);
    let r: AskReply;
    try {
      r = await post<AskReply>("/api/assistant/ask", { text: question, last: lastQuestion.current, spoken });
    } catch (e) {
      r = { say: errorText(e), kind: "problem" };
    } finally { setBusy(false); }
    if (r.kind === "quiet") return;
    if (r.topic) lastQuestion.current = r.topic;
    if (r.go) showTab(r.go);
    add({ who: "me", text: r.say, results: r.results, needKey: r.need_key === "tavily",
      question: r.kind === "search" ? question : undefined });
    const talk = say(spokenPart(r));
    if (r.action) {
      const after = await doAction(r.action);
      if (after) tell(after);
    }
    await talk;
    await speech.current.chain;
    if (spoken && handsFree && openRef.current && r.kind !== "problem") startListening(true);
  };

  /** auto: started by "Keep talking" after an answer, so silence just ends it */
  const startListening = (auto = false) => {
    hush();
    if (!canListen()) { toast(MIC_PROBLEMS.unsupported, true); return; }
    setListening(true);
    setText("");
    userStopped.current = false;
    stopMic.current = listen((words) => setText(words), (said, problem) => {
      setListening(false);
      stopMic.current = null;
      if (said) { ask(said, true); return; }
      if (problem && MIC_PROBLEMS[problem]) toast(MIC_PROBLEMS[problem], true);
      else if (!auto && !userStopped.current) toast("I didn't catch that. Press the microphone and speak a little closer to it, or type your question.");
    });
  };

  // "Chomu, …": open, and answer the rest; just "Chomu": say yes and listen for the question
  wakeHandler.current = (rest: string) => {
    if (busy || listening) return;
    setOpen(true);
    if (rest.replace(/[^a-z0-9]/gi, "").length >= 2) { ask(rest, true); return; }
    const yes = YES[Math.floor(Math.random() * YES.length)];
    add({ who: "me", text: yes });
    say(yes).then(() => startListening(false));
  };
  useEffect(() => {
    if (!wakeOn) return;
    startWake({
      onWake: (rest) => wakeHandler.current(rest),
      onProblem: (problem) => {
        setWakeOn(false);
        store("cm.assistant.wake", false);
        toast(`Chomu stopped listening for his name. ${MIC_PROBLEMS[problem] || "The microphone could not be used."}`, true);
      },
    });
    return () => stopWake();
  }, [wakeOn, toast]);
  const switchWake = (on: boolean) => {
    setWakeOn(on);
    store("cm.assistant.wake", on);
    if (on) toast("Chomu is listening for his name. Say \"Chomu\", then your question.");
  };

  const submit = (e: FormEvent) => { e.preventDefault(); ask(text, false); };
  const toggleMic = () => { if (listening) { userStopped.current = true; stopMic.current?.(); } else startListening(false); };

  return (
    <>
      <button type="button" id="assistantButton" aria-expanded={open} aria-controls="assistantPanel"
        aria-label={open ? "Close Chomu" : `Open Chomu, the assistant: ask about a company, by typing or talking${wakeOn ? ". He is listening for his name" : ""}`}
        title={wakeOn ? "Chomu is listening for his name" : "Chomu, the assistant"}
        onClick={() => setOpen((o) => !o)}
        className="fixed right-5 bottom-5 z-40 grid size-14 place-items-center rounded-full bg-primary text-primary-foreground shadow-lg transition-transform outline-none hover:scale-105 focus-visible:ring-[3px] focus-visible:ring-ring/50">
        {open ? <X className="size-6" /> : <Sparkles className="size-6" />}
        {wakeOn && <span id="assistantWakeDot" aria-hidden className="absolute -top-0.5 -right-0.5 size-3.5 animate-pulse rounded-full border-2 border-card bg-emerald-500" />}
      </button>

      {open && (
        <section id="assistantPanel" role="dialog" aria-label="Chomu, the assistant"
          onKeyDown={(e) => { if (e.key === "Escape") setOpen(false); }}
          className="animate-page-in fixed right-5 bottom-23 z-40 flex max-h-[min(640px,calc(100vh-7.5rem))] w-[400px] max-w-[calc(100vw-2.5rem)] flex-col rounded-xl border bg-card shadow-2xl">
          <header className="flex items-start justify-between gap-3 border-b px-4 py-3">
            <div className="min-w-0">
              <h2 className="text-[15px] font-semibold">Chomu</h2>
              <p className="text-[12px] text-muted-foreground">Your Carrier Mailer helper. Ask about a company, or tell me what to do.</p>
            </div>
            <div className="flex shrink-0 gap-1">
              <Button type="button" variant="ghost" size="icon" aria-pressed={mute} id="assistantMute"
                aria-label={mute ? "Answers are not read out. Click to hear them." : "Answers are read out. Click to stop that."}
                title={mute ? "Read answers out loud" : "Don't read answers out loud"}
                onClick={() => { const m = !mute; setMute(m); store("cm.assistant.mute", m); if (m) hush(); }}>
                {mute ? <VolumeX /> : <Volume2 />}
              </Button>
              <Button type="button" variant="ghost" size="icon" aria-label="Close Chomu" onClick={() => setOpen(false)}><X /></Button>
            </div>
          </header>

          <div className="min-h-0 flex-1 space-y-3 overflow-y-auto px-4 py-3" aria-live="polite" id="assistantMessages">
            {msgs.map((m) => (
              <div key={m.id} className={cn("flex", m.who === "you" ? "justify-end" : "justify-start")}>
                <div className={cn("max-w-[88%] rounded-lg px-3 py-2 text-[13.5px] leading-relaxed break-words",
                  m.who === "you" ? "bg-primary text-primary-foreground" : "bg-muted text-foreground")}>
                  <p className="whitespace-pre-wrap">{m.text}</p>
                  {m.question && (
                    <Button type="button" size="sm" variant="outline" className="mt-2 mr-2" onClick={() => google(m.question!)}>
                      <Search />Search on Google</Button>
                  )}
                  {m.needKey && (
                    <Button type="button" size="sm" variant="outline" className="mt-2"
                      onClick={() => { showTab("settings"); scrollToId("assistantSettings"); }}>Open Settings</Button>
                  )}
                  {!!m.results?.length && (
                    <ul className="mt-2 space-y-2 border-t border-border/60 pt-2" aria-label="Sources">
                      {m.results.map((r) => (
                        <li key={r.url}>
                          <a href={r.url} target="_blank" rel="noopener noreferrer"
                            className="inline-flex items-start gap-1 font-medium text-primary hover:underline">
                            <span>{r.title}</span><ExternalLink className="mt-1 size-3 shrink-0" /></a>
                          <div className="text-[11.5px] text-muted-foreground">{r.site}</div>
                          {r.text && <p className="line-clamp-3 text-[12.5px] text-muted-foreground">{r.text}</p>}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>
            ))}
            {busy && (
              <div className="flex items-center gap-2 text-[13px] text-muted-foreground"><LoaderCircle className="size-4 animate-spin" />Looking that up…</div>
            )}
            <div ref={bottom} />
          </div>

          <footer className="space-y-2 border-t px-4 py-3">
            <form onSubmit={submit} className="flex items-center gap-2">
              <Input ref={box} id="assistantInput" value={text} maxLength={300} disabled={listening}
                placeholder={listening ? "Listening… speak now" : "Ask, or tell me what to do (say \"help\")"}
                aria-label="Your question" onChange={(e) => setText(e.target.value)} />
              <Button type="button" size="icon" id="assistantMic" variant={listening ? "destructive" : "outline"}
                aria-pressed={listening} aria-label={listening ? "Stop listening" : "Talk: ask your question out loud"}
                title={listening ? "Stop listening" : "Talk"} onClick={toggleMic}
                className={cn(listening && "animate-pulse")}><Mic /></Button>
              <Button type="submit" size="icon" aria-label="Ask" disabled={busy || !text.trim() || listening}><ArrowUp /></Button>
            </form>
            <label className="flex items-center gap-2 text-[12px] font-medium">
              <Switch checked={wakeOn} id="assistantWake" onCheckedChange={switchWake} />
              Answer when I say "Chomu"
            </label>
            <div className="flex items-center justify-between gap-3">
              <label className="flex items-center gap-2 text-[12px] text-muted-foreground">
                <Switch checked={handsFree} id="assistantHandsFree"
                  onCheckedChange={(on) => { setHandsFree(on); store("cm.assistant.handsfree", on); }} />
                Keep talking (listen again after each answer)
              </label>
              {talking && (
                <Button type="button" size="sm" variant="ghost" onClick={hush}>
                  <Square />Stop talking</Button>
              )}
            </div>
            <p className="text-[11px] leading-snug text-muted-foreground">
              Chomu never sends an email without your click in a box on the screen. Web searches go to Tavily; Google opens in
              your browser; when you talk, your voice goes to Microsoft's speech service.
              {wakeOn && " While \"Answer when I say Chomu\" is on, the microphone stays on while Carrier Mailer is open, so Microsoft's speech service hears what is said near it; only sentences with his name are used."}
            </p>
          </footer>
        </section>
      )}
    </>
  );
}

/** the answer to read out: the short answer only, not the list of sources */
function spokenPart(r: AskReply) {
  const t = (r.speak || r.say).replace(/https?:\/\/\S+/g, "").trim();
  return t.length > 600 ? t.slice(0, 600).replace(/[^.!?]*$/, "") || t.slice(0, 600) : t;
}
