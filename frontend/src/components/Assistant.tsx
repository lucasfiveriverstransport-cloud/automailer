// Chomu, the assistant: a glass pill in the middle at the bottom of every page; opened, he fills the middle of the screen (Siri style). He is always on: say "Chomu" and what you
// need from any page (or type, or press the microphone in his window). He answers out loud and in a small bubble above
// his button, so his chat window does not have to be open. He searches the web for company
// information, opens Google in your browser, opens pages and reads out numbers. He only ever speaks to answer you.
// He also takes commands ("send the rate request to carriers in Houston", "pause the send"): the pages carry them out
// with their own buttons (lib/chomu.ts), so a send, continuing or stopping one, a test email and the do-not-email list
// each wait for your click in a box on the screen. Only pausing happens straight away.
import { useEffect, useRef, useState, type FormEvent } from "react";
import { cn } from "cn";
import ChomuOrb from "./ChomuOrb";
import { isOwnEcho, rememberSpoken } from "../lib/echo";
import { ArrowUp, ExternalLink, Mic, Search, Sparkles, Square, Volume2, VolumeX, X } from "lucide-react";
import { useApp } from "../context";
import { api, errorText, fmt, nounFor, post } from "../lib/api";
import { getPending, runChomu, type ChomuAction } from "../lib/chomu";
import { getLang, HELLO_IN, LANGS, letterCount, onLangChange, pressIt, SAID_NO, SAID_YES, setLang, tr, YES, type Lang } from "../lib/lang";
import type { AskReply, BadEmails, Jobs, Lane, SearchResult } from "../lib/types";
import { ask as confirm, openBox, sayNo } from "./confirm";
import { canListen, listen, setVoiceGate, speak, startWake, stopSpeaking, stopWake } from "../lib/voice";
import { isOwner, onVoiceIdChange, startTap, stopTap, voiceIdStatus } from "../lib/voiceprint";
import { Button } from "./ui/button";
import { Input } from "./ui/input";
import { Switch } from "./ui/switch";

interface Message { id: number; who: "you" | "me"; text: string; results?: SearchResult[]; needKey?: boolean; question?: string }

const HELLO = "Hi! I'm Chomu. Ask me about any company, like \"Who owns ABC Trucking?\", or say \"google ABC Trucking\". " +
  "I can also do things for you, like \"send the rate request to carriers in Houston\" or \"pause the send\": " +
  "before any email goes out, you press the button on the screen. Say \"help\" for more.";
const hello = (l: Lang) => (l === "en" ? HELLO : HELLO_IN[l]);
const LANG_SET: Record<Lang, string> = { en: "Okay, I'll speak English now. Say \"Chomu\" and what you need.",
  hi: "ठीक है, अब मैं हिंदी में बात करूँगा। \"चोमू\" बोलिए और अपना काम बताइए।",
  pa: "ਠੀਕ ਹੈ, ਹੁਣ ਮੈਂ ਪੰਜਾਬੀ ਵਿੱਚ ਗੱਲ ਕਰਾਂਗਾ। \"ਚੋਮੂ\" ਬੋਲੋ ਤੇ ਆਪਣਾ ਕੰਮ ਦੱਸੋ।" };
const stored = (k: string) => localStorage.getItem(k) === "1";
const store = (k: string, on: boolean) => localStorage.setItem(k, on ? "1" : "0");

// Always on (the user asked for it): the first time this version runs, listening for his name is switched on, whatever
// it was before. Switching it off after that is remembered.
function wakeAtStart() {
  try {
    if (localStorage.getItem("cm.assistant.always") !== "1") {
      localStorage.setItem("cm.assistant.always", "1");
      store("cm.assistant.wake", true);
      return { on: true, first: true };
    }
    return { on: stored("cm.assistant.wake"), first: false };
  } catch { return { on: false, first: false }; }
}

/** what the bubble above his button shows while his window is closed */
interface Bubble { mode: "listening" | "thinking" | "reply"; text: string; question?: string; n: number }

const MIC_PROBLEMS: Record<string, string> = {
  "not-allowed": "Carrier Mailer may not use the microphone. Click the microphone icon at the right of the address bar (or the lock), choose Allow, then try again.",
  "service-not-allowed": "Edge's speech service is switched off on this computer, so the assistant cannot listen. You can still type.",
  "audio-capture": "No microphone was found. Plug one in, or type your question.",
  network: "Listening needs the internet, and it cannot be reached right now. You can still type.",
  unsupported: "This window cannot listen. Open Carrier Mailer from its desktop icon (it uses Microsoft Edge), or type your question.",
  busy: "The microphone is busy. Try again in a moment.",
  "language-not-supported": "Edge's speech service cannot listen in this language here. Choose another language in Chomu's window.",
};

export default function Assistant() {
  const { showTab, scrollToId, toast, jobs, setJobs, st, openTemplate, setBad, bump, refresh } = useApp();
  const [open, setOpen] = useState(false);
  const [lang, setLangNow] = useState<Lang>(getLang);
  const langRef = useRef(lang);
  langRef.current = lang;
  const changeLang = (l: Lang) => { langRef.current = l; setLangNow(l); setLang(l); };
  useEffect(() => onLangChange(() => { langRef.current = getLang(); setLangNow(getLang()); }), []); // chosen in Settings
  const [msgs, setMsgs] = useState<Message[]>(() => [{ id: 0, who: "me", text: hello(getLang()) }]);
  const [beats, setBeats] = useState({ wakeAt: -Infinity, doneAt: -Infinity, errorAt: -Infinity }); // the orb's flashes
  const beat = (k: "wakeAt" | "doneAt" | "errorAt") => setBeats((b) => ({ ...b, [k]: performance.now() }));
  const said = useRef(msgs); // the conversation, for his free AI brain
  said.current = msgs;
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [listening, setListening] = useState(false);
  const [talking, setTalking] = useState(false);
  const [handsFree, setHandsFree] = useState(() => stored("cm.assistant.handsfree"));
  const [mute, setMute] = useState(() => stored("cm.assistant.mute"));
  const [wakeStart] = useState(wakeAtStart);
  const [wakeOn, setWakeOn] = useState(wakeStart.on);
  const [bubble, setBubbleNow] = useState<Bubble | null>(null);
  const bubbleN = useRef(0);
  const setBubble = (b: Omit<Bubble, "n"> | null) => setBubbleNow(b && { ...b, n: ++bubbleN.current });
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
  useEffect(() => {
    if (wakeStart.first) toast("Chomu is always on now: say \"Chomu\" and what you need, on any page. To switch it off, " +
      "click his round button and turn off \"Answer when I say Chomu\".");
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  // his answer stays in the bubble a little while after he has finished saying it
  useEffect(() => {
    if (!bubble || bubble.mode !== "reply" || talking) return undefined;
    const t = setTimeout(() => setBubbleNow((b) => (b && b.n === bubble.n ? null : b)), 8000 + Math.min(bubble.text.length, 400) * 30);
    return () => clearTimeout(t);
  }, [bubble, talking]);

  const add = (m: Omit<Message, "id">) => setMsgs((list) => [...list.slice(-40), { ...m, id: nextId.current++ }]);

  // one sentence after the other (a command can say something while it waits for your click, and again at the end)
  const say = (words: string) => {
    if (mute || !words) return Promise.resolve();
    const turn = speech.current.turn;
    const next = speech.current.chain.then(async () => {
      if (turn !== speech.current.turn) return;
      setTalking(true);
      rememberSpoken(words);
      try { await speak(words); } finally { setTalking(false); }
    });
    speech.current.chain = next.catch(() => {});
    return next;
  };
  const hush = () => { speech.current.turn++; stopSpeaking(); setTalking(false); };

  const tell = (english: string) => {
    const words = tr(english, langRef.current); // the page's own sentences, in Chomu's language
    add({ who: "me", text: words }); setBubble({ mode: "reply", text: words }); say(words);
  };

  // the sends a command is about: the one named, else those it can apply to
  const lanesFor = (lane: Lane | null, fits: (j: NonNullable<Jobs[Lane]>) => boolean) =>
    (["carriers", "customers"] as Lane[]).filter((l) => (!lane || l === lane) && jobsRef.current[l] && fits(jobsRef.current[l]!));

  const doAction = async (a: ChomuAction): Promise<string | void> => {
    try {
      if (a.do === "pause") {
        const lanes = lanesFor(a.lane, (j) => j.running && !j.paused);
        if (!lanes.length) {
          const still = lanesFor(a.lane, (j) => (j.running && j.paused) || (!j.running && !!j.resumable));
          if (still.length) return `The send to ${still.join(" and ")} is already on hold. Nothing goes out until you say "continue sending" and press the button.`;
          return a.lane ? `The send to ${a.lane} is not sending right now.` : "Nothing is sending right now.";
        }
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
        const lanes = lanesFor(a.lane, (j) => j.running || !!j.resumable);
        if (!lanes.length) return a.lane ? `The send to ${a.lane} is not running.` : "Nothing is sending right now.";
        if (lanes.length > 1) return "Which send should I stop: carriers or customers? Or say \"pause\" to pause both.";
        const lane = lanes[0], cut = !jobsRef.current[lane]!.running;
        if (cut) { // cut off (Carrier Mailer was closed): nothing is going out; "stop" leaves the rest unsent
          const left = jobsRef.current[lane]!.left || 0;
          showTab("send");
          tell(`Press "Leave it unsent" on the screen, or "Keep it".`);
          if (!(await confirm({ title: `Stop the send to ${lane} for good?`, yes: "Leave it unsent", no: "Keep it", danger: true,
            text: `${fmt(left)} ${nounFor(jobsRef.current[lane]!.audience || lane, left)} were not emailed yet, and they will not be. ` +
              "The people it reached stay in History." }))) return "Okay, it stays on hold. Say \"continue sending\" when you want it to carry on.";
          setJobs((await post<{ jobs: Jobs }>("/api/resume/forget", { lane })).jobs);
          return `The send to ${lane} is stopped for good.`;
        }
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
      if (a.do === "add_carrier" || a.do === "add_customer") {
        const carrier = a.do === "add_carrier";
        const where = carrier ? a.port : a.group;
        tell(`Press "Add it" on the screen to add ${a.email} to ${where}.`);
        if (!(await confirm({ title: `Add ${a.email} to the ${carrier ? "carrier" : "customer"} list?`, yes: "Add it", no: "Not now",
          text: carrier ? `As a carrier at ${where}. They will get your next send to that port.`
            : `In the customer group ${where}. They will get your next send to that group.` }))) return "Okay, I didn't add it.";
        const res = carrier ? await post<{ message: string }>("/api/list/add-one", { email: a.email, port: a.port })
          : await post<{ message: string }>("/api/customers/add-one", { email: a.email, group: a.group });
        bump(carrier ? "list" : "customers");
        await refresh();
        return res.message || `Added ${a.email} to ${where}.`;
      }
      if (a.do === "check_bounces") {
        const res = await post<BadEmails>("/api/bad-emails/check");
        setBad(res);
        if (res.check.error) return res.check.error;
        return `Done. ${fmt(res.rows.length)} bounced ${res.rows.length === 1 ? "address is" : "addresses are"} on the list.`;
      }
      if (a.do === "template") { openTemplate(a.name); return; }
      if (a.do === "language") { changeLang(a.lang); return; }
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
    // a confirmation box is on the screen: "no" closes it, "yes" gets a reminder to press its button
    const box = openBox();
    if (box && (SAID_YES.test(question) || SAID_NO.test(question))) {
      add({ who: "you", text: question });
      if (SAID_NO.test(question)) { setBubble(null); sayNo(); return; }
      tell(pressIt(box.yes, box.no, langRef.current));
      return;
    }
    add({ who: "you", text: question });
    setBubble({ mode: "thinking", text: question });
    setBusy(true);
    const started = Date.now();
    const p = getPending();
    let r: AskReply;
    try {
      r = await post<AskReply>("/api/assistant/ask", { text: question, last: lastQuestion.current, spoken, lang: langRef.current,
        pending: p && { fields: p.fields, missing: p.missing, field: p.field, send: p.next === "send" },
        history: said.current.slice(1).slice(-12).map((m) => ({ who: m.who, text: m.text })) });
    } catch (e) {
      r = { say: errorText(e), kind: "problem" };
    } finally { setBusy(false); }
    beat(r.kind === "problem" ? "errorAt" : "doneAt");
    if (r.kind === "quiet") { setBubble(null); return; }
    if (r.topic) lastQuestion.current = r.topic;
    if (r.go) showTab(r.go);
    if (r.say) {
      add({ who: "me", text: r.say, results: r.results, needKey: r.need_key === "tavily",
        question: r.kind === "search" ? question : undefined });
      setBubble({ mode: "reply", text: r.say, question: r.kind === "search" ? question : undefined });
    } else setBubble(null);
    const talk = say(spokenPart(r));
    if (r.action) {
      const after = await doAction(r.action);
      if (after) tell(after);
    }
    await talk;
    await speech.current.chain;
    // he just asked for a shipment detail: listen for the answer without his name
    const asked = getPending();
    if (spoken && r.kind !== "problem" && (handsFree || (asked && asked.at >= started))) startListening(true);
  };

  /** auto: started by "Keep talking" after an answer, so silence just ends it */
  const startListening = (auto = false) => {
    hush();
    if (!canListen()) { toast(MIC_PROBLEMS.unsupported, true); return; }
    setListening(true);
    setText("");
    setBubble({ mode: "listening", text: "" });
    userStopped.current = false;
    stopMic.current = listen((words) => { setText(words); setBubble({ mode: "listening", text: words }); }, (said, problem) => {
      setListening(false);
      stopMic.current = null;
      if (said && isOwnEcho(said)) { setBubble(null); return; } // his own voice from the speakers: not you
      if (said) { ask(said, true); return; }
      setBubble(null);
      if (problem && MIC_PROBLEMS[problem]) toast(MIC_PROBLEMS[problem], true);
      else if (!auto && !userStopped.current) toast("I didn't catch that. Press the microphone and speak a little closer to it, or type your question.");
    });
  };

  // "Chomu, …": answer the rest; just "Chomu": say yes and listen for the question. His window stays as it is:
  // the bubble above his button shows what he heard and his answer.
  wakeHandler.current = (rest: string) => {
    if (busy || listening || isOwnEcho(rest)) return;
    beat("wakeAt");
    if (letterCount(rest) >= 2) { ask(rest, true); return; }
    const yeses = YES[langRef.current];
    const yes = yeses[Math.floor(Math.random() * yeses.length)];
    add({ who: "me", text: yes });
    setBubble({ mode: "reply", text: yes });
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
  }, [wakeOn, lang, toast]); // a new language: listen again, in that language
  // Voice ID: while he listens for his name and has learned your voice, the microphone's last seconds are kept so he
  // can check it was you (Settings > Chomu > Voice ID)
  const [voiceOnly, setVoiceOnly] = useState(false);
  useEffect(() => {
    const check = () => voiceIdStatus().then((v) => setVoiceOnly(v.on && v.model && !v.missing), () => setVoiceOnly(false));
    check();
    return onVoiceIdChange(check);
  }, []);
  useEffect(() => {
    if (!wakeOn || !voiceOnly) return;
    let live = true;
    startTap().then((ok) => { if (live && ok) setVoiceGate(() => isOwner()); });
    return () => { live = false; setVoiceGate(null); stopTap(); };
  }, [wakeOn, voiceOnly]);
  const switchWake = (on: boolean) => {
    setWakeOn(on);
    store("cm.assistant.wake", on);
    if (on) toast("Chomu is listening for his name. Say \"Chomu\", then what you need.");
    else toast("Chomu no longer listens for his name. Press the microphone in his window to talk to him.");
  };

  const submit = (e: FormEvent) => { e.preventDefault(); ask(text, false); };
  const phase = listening ? "listening" : busy ? "thinking" : talking ? "speaking" : "idle";
  // reminders ("remind me to call the carrier at 3"): the program keeps them; every half minute the page asks which
  // are due, and Chomu says them out loud and shows them
  const remind = useRef<(what: string) => void>(() => {});
  remind.current = (what: string) => {
    const text = `Reminder: ${what}.`;
    add({ who: "me", text });
    setBubble({ mode: "reply", text });
    beat("doneAt");
    toast(text);
    say(text);
  };
  useEffect(() => {
    const check = () => api<{ due: { what: string }[] }>("/api/assistant/reminders")
      .then((r) => r.due.forEach((d) => remind.current(d.what))).catch(() => undefined);
    check();
    const t = setInterval(check, 30_000);
    return () => clearInterval(t);
  }, []);

  const toggleMic = () => { if (listening) { userStopped.current = true; stopMic.current?.(); } else startListening(false); };

  const glowing = phase === "listening" || phase === "thinking";
  const stopAll = () => { if (listening) { userStopped.current = true; stopMic.current?.(); } hush(); };
  const latest = msgs.length - 1;

  return (
    <>
      {/* Siri style: a coloured glow runs around the edges of the window while he listens or thinks */}
      {(glowing || (open && talking)) && <div aria-hidden className={cn("siri-glow", !glowing && "soft")} />}

      {/* closed: a glass pill in the middle at the bottom of every page */}
      {!open && (
        <button type="button" id="assistantButton" aria-expanded={open} aria-controls="assistantPanel"
          aria-label={`Open Chomu, the assistant: ask about a company, by typing or talking${wakeOn ? ". He is listening for his name" : ""}`}
          title={wakeOn ? "Chomu is listening for his name" : "Chomu, the assistant"}
          onClick={() => setOpen(true)} data-phase={phase}
          className="glass animate-siri-in fixed bottom-5 left-1/2 z-40 flex h-14 -translate-x-1/2 items-center gap-3 rounded-full py-1.5 pr-5 pl-1.5 shadow-[0_8px_32px_rgb(0_0_0/0.18),0_0_0_0.5px_rgb(0_0_0/0.08)] transition-transform outline-none hover:scale-[1.03] focus-visible:ring-[3px] focus-visible:ring-ring/50 max-md:left-auto max-md:right-4 max-md:translate-x-0">
          <span className="relative grid size-11 shrink-0 place-items-center overflow-hidden rounded-full bg-slate-950 text-white">
            <ChomuOrb phase={phase} beats={beats} size={72} grains={14000} className="pointer-events-none absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2">
              {listening ? <Mic className="size-5 animate-pulse" /> : <Sparkles className="size-5" />}
            </ChomuOrb>
          </span>
          <span className="text-left leading-tight">
            <span className="block text-[14px] font-semibold">{listening ? "Listening…" : busy ? "Thinking…" : "Ask Chomu"}</span>
            <span className="block text-[11.5px] text-muted-foreground">{wakeOn ? "or just say \u201cChomu\u201d" : "type or talk"}</span>
          </span>
          {wakeOn && <span id="assistantWakeDot" aria-hidden className="absolute top-1 left-10 size-3 animate-pulse rounded-full border-2 border-card bg-emerald-500" />}
        </button>
      )}

      {/* closed, but he heard his name: what he hears and says shows in the middle, above his pill */}
      {!open && bubble && (
        <div id="chomuBubble" role="status" aria-live="polite" data-mode={bubble.mode}
          className="glass animate-siri-in fixed bottom-22 left-1/2 z-40 w-[min(560px,calc(100vw-2rem))] -translate-x-1/2 rounded-3xl p-5 text-center shadow-[0_12px_48px_rgb(0_0_0/0.2),0_0_0_0.5px_rgb(0_0_0/0.08)]">
          <p className={cn("line-clamp-5 text-[19px] leading-snug font-semibold tracking-[-0.01em] whitespace-pre-wrap",
            bubble.mode !== "reply" && "text-muted-foreground")}>
            {bubble.text || (bubble.mode === "listening" ? "Go ahead, I'm listening…" : bubble.mode === "thinking" ? "One moment…" : "")}</p>
          <div className="mt-3 flex items-center justify-center gap-1.5">
            {bubble.mode === "reply" && bubble.question && (
              <Button type="button" size="xs" variant="outline" onClick={() => google(bubble.question!)}><Search />Search on Google</Button>
            )}
            {(listening || talking) && <Button type="button" size="xs" variant="ghost" onClick={stopAll}><Square />Stop</Button>}
            <Button type="button" size="xs" variant="ghost" onClick={() => setOpen(true)}>Open Chomu</Button>
            <Button type="button" size="icon-xs" variant="ghost" aria-label="Hide" onClick={() => setBubble(null)}><X /></Button>
          </div>
        </div>
      )}

      {/* open: the page dims and blurs, and Chomu fills the middle of the screen */}
      {open && (
        <section id="assistantPanel" role="dialog" aria-modal="true" aria-label="Chomu, the assistant"
          onKeyDown={(e) => { if (e.key === "Escape") setOpen(false); }}
          onMouseDown={(e) => { if (e.target === e.currentTarget) setOpen(false); }}
          className="fixed inset-0 z-40 flex flex-col items-center bg-white/45 backdrop-blur-2xl backdrop-saturate-150 [animation:page-in_0.3s_ease-out] dark:bg-black/45">
          <div className="flex w-full max-w-[760px] items-center justify-end gap-1 px-5 pt-4">
            <Button type="button" variant="ghost" size="icon" aria-pressed={mute} id="assistantMute" className="rounded-full"
              aria-label={mute ? "Answers are not read out. Click to hear them." : "Answers are read out. Click to stop that."}
              title={mute ? "Read answers out loud" : "Don't read answers out loud"}
              onClick={() => { const m = !mute; setMute(m); store("cm.assistant.mute", m); if (m) hush(); }}>
              {mute ? <VolumeX /> : <Volume2 />}
            </Button>
            <Button type="button" variant="ghost" size="icon" className="rounded-full" aria-label="Close Chomu" onClick={() => setOpen(false)}><X /></Button>
          </div>

          {/* the conversation: your words small and grey, his answers large, the newest at the bottom */}
          <div className="w-full min-h-0 flex-1 overflow-y-auto px-5 [mask-image:linear-gradient(to_bottom,transparent,#000_56px)]"
            aria-live="polite" id="assistantMessages" onMouseDown={(e) => { if (e.target === e.currentTarget) setOpen(false); }}>
            <div className="mx-auto flex min-h-full max-w-[640px] flex-col justify-end gap-4 pt-14 pb-4">
              {msgs.map((m, i) => (
                <div key={m.id} className={cn("animate-siri-in", m.who === "you" ? "text-center" : "text-center",
                  i < latest - 1 && "opacity-55 transition-opacity hover:opacity-100")}>
                  {m.who === "you" ? (
                    <p className="text-[15px] text-muted-foreground italic">&ldquo;{m.text}&rdquo;</p>
                  ) : (
                    <div className={cn("glass mx-auto inline-block max-w-full rounded-3xl px-6 py-4 text-left shadow-card",
                      i === latest ? "text-[21px] leading-snug font-semibold tracking-[-0.015em]" : "text-[15px] leading-relaxed")}>
                      <p className="whitespace-pre-wrap break-words">{m.text}</p>
                      {(m.question || m.needKey) && (
                        <div className="mt-3 flex flex-wrap gap-2 text-sm font-normal tracking-normal">
                          {m.question && <Button type="button" size="sm" variant="outline" onClick={() => google(m.question!)}><Search />Search on Google</Button>}
                          {m.needKey && <Button type="button" size="sm" variant="outline"
                            onClick={() => { showTab("settings"); scrollToId("assistantSettings"); setOpen(false); }}>Open Settings</Button>}
                        </div>
                      )}
                      {!!m.results?.length && (
                        <ul className="mt-3 grid gap-2 border-t border-border pt-3 text-[13px] font-normal tracking-normal sm:grid-cols-2" aria-label="Sources">
                          {m.results.slice(0, 4).map((r) => (
                            <li key={r.url} className="rounded-xl bg-card/70 p-2.5">
                              <a href={r.url} target="_blank" rel="noopener noreferrer"
                                className="inline-flex items-start gap-1 font-medium text-primary hover:underline">
                                <span className="line-clamp-1">{r.title}</span><ExternalLink className="mt-1 size-3 shrink-0" /></a>
                              <div className="text-[11.5px] text-muted-foreground">{r.site}</div>
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  )}
                </div>
              ))}
              <div ref={bottom} />
            </div>
          </div>

          {/* the orb in the middle: press it to talk */}
          <button type="button" id="assistantMic" onClick={toggleMic} aria-pressed={listening}
            aria-label={listening ? "Stop listening" : "Talk: ask your question out loud"} title={listening ? "Stop listening" : "Talk"}
            className="relative my-2 grid size-36 shrink-0 place-items-center rounded-full outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50">
            <ChomuOrb phase={phase} beats={beats} size={230} className="pointer-events-none absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2">
              <span className="grid size-20 place-items-center rounded-full bg-slate-950 text-white"><Mic className="size-7" /></span>
            </ChomuOrb>
          </button>
          <p className="mb-3 h-5 text-[13px] font-medium text-muted-foreground">
            {listening ? "Listening… speak now" : busy ? "Thinking…" : talking ? "Speaking" : "Tap the orb to talk, or type below"}
            {talking && <button type="button" onClick={hush} className="ml-2 text-primary hover:underline">Stop</button>}
          </p>

          {/* a Spotlight-style box to type in */}
          <form onSubmit={submit} className="glass flex w-[min(640px,calc(100vw-2rem))] items-center gap-2 rounded-2xl py-2 pr-2 pl-4 shadow-[0_8px_32px_rgb(0_0_0/0.12),0_0_0_0.5px_rgb(0_0_0/0.08)]">
            <Sparkles className="size-5 shrink-0 text-primary" />
            <Input ref={box} id="assistantInput" value={text} maxLength={300} disabled={listening}
              placeholder={listening ? "Listening… speak now" : "Ask Chomu, or tell him what to do"}
              aria-label="Your question" onChange={(e) => setText(e.target.value)}
              className="h-10 border-0 bg-transparent text-[16px] shadow-none focus-visible:ring-0 dark:bg-transparent" />
            <Button type="submit" size="icon" className="rounded-full" aria-label="Ask" disabled={busy || !text.trim() || listening}><ArrowUp /></Button>
          </form>

          <div className="flex w-[min(640px,calc(100vw-2rem))] flex-wrap items-center justify-center gap-x-5 gap-y-2 py-3 text-[12px] text-muted-foreground">
            <label className="flex items-center gap-2 font-medium text-foreground/80">
              <Switch checked={wakeOn} id="assistantWake" onCheckedChange={switchWake} />
              Answer when I say "Chomu"
            </label>
            <label className="flex items-center gap-2">
              <Switch checked={handsFree} id="assistantHandsFree"
                onCheckedChange={(on) => { setHandsFree(on); store("cm.assistant.handsfree", on); }} />
              Keep talking
            </label>
            <label className="flex items-center gap-1.5">
              Language
              <select id="assistantLang" value={lang} aria-label="Chomu's language: what he listens for and speaks"
                title={LANGS.find((l) => l.id === lang)?.hint}
                onChange={(e) => { const l = e.target.value as Lang; changeLang(l); hush(); tell(LANG_SET[l]); }}
                className="h-7 rounded-lg border-0 bg-secondary px-2 text-[12px] text-foreground">
                {LANGS.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
              </select>
            </label>
          </div>
          <p className="mb-4 max-w-[640px] px-5 text-center text-[11px] leading-snug text-muted-foreground/80">
            Chomu never sends an email without your click in a box on the screen. Questions go to free web search engines,
            and his AI runs on this laptop. When you talk, your voice goes to Microsoft's speech service
            {wakeOn ? "; while he listens for his name, only sentences with \u201cChomu\u201d are used." : "."}
          </p>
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
