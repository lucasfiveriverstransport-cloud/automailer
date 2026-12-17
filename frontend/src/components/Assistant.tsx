// Chomu, the assistant: a round button at the bottom right of every page. Type or talk to him (press the
// microphone, or say "Chomu" when "Answer when I say Chomu" is on); he answers out loud, searches the web for company
// information, opens pages and reads out numbers. He only ever speaks to answer you. He never sends, pauses or stops
// emails (the program has no way for him to), so nothing can go out by accident.
import { useEffect, useRef, useState, type FormEvent } from "react";
import { cn } from "cn";
import { ArrowUp, ExternalLink, LoaderCircle, Mic, Sparkles, Square, Volume2, VolumeX, X } from "lucide-react";
import { useApp } from "../context";
import { errorText, post } from "../lib/api";
import type { AskReply, SearchResult } from "../lib/types";
import { canListen, listen, speak, startWake, stopSpeaking, stopWake } from "../lib/voice";
import { Button } from "./ui/button";
import { Input } from "./ui/input";
import { Switch } from "./ui/switch";

interface Message { id: number; who: "you" | "me"; text: string; results?: SearchResult[]; needKey?: boolean }

const HELLO = "Hi! I'm Chomu. Ask me about any company, like \"Who owns ABC Trucking?\". Press the microphone to talk " +
  "to me, or switch on \"Answer when I say Chomu\" below and just call my name.";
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
  const { st, showTab, scrollToId, toast } = useApp();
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
  openRef.current = open;

  useEffect(() => { bottom.current?.scrollIntoView({ block: "end" }); }, [msgs, busy]);
  useEffect(() => { if (open) box.current?.focus(); else { stopSpeaking(); stopMic.current?.(); } }, [open]);
  useEffect(() => () => { stopSpeaking(); stopMic.current?.(); }, []);

  const add = (m: Omit<Message, "id">) => setMsgs((list) => [...list.slice(-40), { ...m, id: nextId.current++ }]);

  const say = async (words: string) => {
    if (mute || !words) return;
    setTalking(true);
    try {
      await speak(words, { eleven: !!st?.assistant?.elevenlabs.saved,
        onFallback: (why) => toast(`The ElevenLabs voice did not work (${why}), so Edge's voice was used.`, true) });
    } finally { setTalking(false); }
  };

  const ask = async (question: string, spoken: boolean) => {
    question = question.trim();
    if (!question || busy) return;
    stopSpeaking();
    setText("");
    add({ who: "you", text: question });
    setBusy(true);
    let r: AskReply;
    try {
      r = await post<AskReply>("/api/assistant/ask", { text: question });
    } catch (e) {
      r = { say: errorText(e), kind: "problem" };
    } finally { setBusy(false); }
    if (r.kind === "quiet") return;
    if (r.go) showTab(r.go);
    add({ who: "me", text: r.say, results: r.results, needKey: r.need_key === "tavily" });
    await say(spokenPart(r));
    if (spoken && handsFree && openRef.current && r.kind !== "problem") startListening(true);
  };

  /** auto: started by "Keep talking" after an answer, so silence just ends it */
  const startListening = (auto = false) => {
    stopSpeaking();
    setTalking(false);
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
              <p className="text-[12px] text-muted-foreground">Your Carrier Mailer helper. Ask about any company. Type or talk.</p>
            </div>
            <div className="flex shrink-0 gap-1">
              <Button type="button" variant="ghost" size="icon" aria-pressed={mute} id="assistantMute"
                aria-label={mute ? "Answers are not read out. Click to hear them." : "Answers are read out. Click to stop that."}
                title={mute ? "Read answers out loud" : "Don't read answers out loud"}
                onClick={() => { const m = !mute; setMute(m); store("cm.assistant.mute", m); if (m) { stopSpeaking(); setTalking(false); } }}>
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
                placeholder={listening ? "Listening… speak now" : "Ask about a company, or say \"help\""}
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
                <Button type="button" size="sm" variant="ghost" onClick={() => { stopSpeaking(); setTalking(false); }}>
                  <Square />Stop talking</Button>
              )}
            </div>
            <p className="text-[11px] leading-snug text-muted-foreground">
              Chomu never sends emails. Web searches go to Tavily; when you talk, your voice goes to Microsoft's speech service.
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
  const t = r.say.replace(/https?:\/\/\S+/g, "").trim();
  return t.length > 600 ? t.slice(0, 600).replace(/[^.!?]*$/, "") || t.slice(0, 600) : t;
}
