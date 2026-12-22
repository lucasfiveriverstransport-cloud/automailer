// Settings > Chomu: the web search key (Tavily), which of Edge's free voices he uses (English, and Hindi for Hindi and
// Punjabi) and how young the Hindi one sounds, his language, and teaching him how Edge writes his name when you say it.
// Everything here is free. Keys are saved by the program outside its folder; the page only ever
// learns whether one is saved and its last 4 letters.
import { useEffect, useState } from "react";
import { Play } from "lucide-react";
import { useApp } from "../context";
import { api, post } from "../lib/api";
import type { BrainStatus } from "../lib/types";
import { getLang, LANGS, onLangChange, setLang, type Lang } from "../lib/lang";
import { browserVoices, canListen, chomuVoice, getHindiSound, getHindiVoiceChoice, getVoiceChoice, HINDI_SOUNDS, hindiVoices,
  listen, onVoicesChanged, setHindiSound, setHindiVoiceChoice, setVoiceChoice, speak, voiceLabel, type HindiSound } from "../lib/voice";
import { findWake, forgetNames, learnedNames, learnName } from "../lib/wake";
import { BusyButton, Field, Hint, More, Panel, Prose } from "./shared";
import VoiceIdSettings from "./VoiceIdSettings";
import { Button } from "./ui/button";
import { Input } from "./ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "./ui/select";

type KeyName = "tavily" | "nvidia" | "openrouter" | "google";
const AUTO = "auto"; // Chomu's own voice: a child's voice when Edge has one
const TRY = "Hi! I'm Chomu, your Carrier Mailer helper. Ask me about any company, and I'll look it up for you!";
const TRY_HI = "नमस्ते! मैं चोमू हूँ, आपका Carrier Mailer सहायक। किसी भी कंपनी के बारे में पूछिए!";
const TRY_PA = "ਸਤ ਸ੍ਰੀ ਅਕਾਲ! ਮੈਂ ਚੋਮੂ ਹਾਂ, ਤੁਹਾਡਾ Carrier Mailer ਸਹਾਇਕ। ਕਿਸੇ ਵੀ ਕੰਪਨੀ ਬਾਰੇ ਪੁੱਛੋ!";

export default function AssistantSettings() {
  const { st } = useApp();
  const [voices, setVoices] = useState(browserVoices);
  const [voice, setVoice] = useState(() => getVoiceChoice() || AUTO);
  const [hindi, setHindi] = useState(hindiVoices);
  const [hindiVoice, setHindiVoice] = useState(() => getHindiVoiceChoice() || AUTO);
  const [sound, setSound] = useState<HindiSound>(getHindiSound);
  const [lang, setLangNow] = useState<Lang>(getLang);
  useEffect(() => onVoicesChanged(() => { setVoices(browserVoices()); setHindi(hindiVoices()); }), []);
  useEffect(() => onLangChange(() => setLangNow(getLang())), []); // changed in Chomu's window, or by voice
  if (!st) return null;
  const choose = (v: string) => { setVoice(v); setVoiceChoice(v === AUTO ? "" : v); };
  const chooseHindi = (v: string) => { setHindiVoice(v); setHindiVoiceChoice(v === AUTO ? "" : v); };
  const kid = chomuVoice();

  return (
    <Panel id="assistantSettings" title="Chomu, the assistant: web search and voice"
      sub="The round button at the bottom right of every page. Ask about any company by typing or talking.">
      <div className="grid gap-5 sm:grid-cols-2">
        <KeyBox name="tavily" title="Tavily key (web search)" placeholder="tvly-…"
          hint="Needed to search the web. Free for 1,000 searches a month." />
      </div>

      <BrainSettings />

      <div className="mt-5 grid gap-5 border-t pt-4 sm:grid-cols-2">
        <Field title="Chomu's voice" hint={voice === AUTO ? (kid ? `Free: ${kid.name.replace(/^Microsoft | Online.*$/g, "")}, a natural child's voice built into Edge.`
            : "Free. Edge's child's voice is not available here, so a natural voice is made to sound younger.")
          : "Free voices built into Edge. The \"Natural\" ones sound the most like a person."}>
          {(id) => (
            <div className="flex gap-2">
              <Select value={voice} onValueChange={choose}>
                <SelectTrigger id={id} className="min-w-0 flex-1"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value={AUTO}>Chomu's own voice (a child's, free)</SelectItem>
                  {voices.map((v) => <SelectItem key={v.name} value={v.name}>{v.name.replace(/^Microsoft /, "")}</SelectItem>)}
                </SelectContent>
              </Select>
              <Button type="button" variant="outline" onClick={() => speak(TRY)}>
                <Play />Try</Button>
            </div>
          )}
        </Field>
        <Field title="Chomu's language" hint={"What he listens for and speaks. Hindi and Punjabi also catch English words mixed in. " +
          "Chomu's window has the same choice, and you can say \"speak Hindi\", \"पंजाबी में बात करो\" or \"English में बात करो\"."}>
          {(id) => (
            <Select value={lang} onValueChange={(v) => setLang(v as Lang)}>
              <SelectTrigger id={id}><SelectValue /></SelectTrigger>
              <SelectContent>{LANGS.map((l) => <SelectItem key={l.id} value={l.id}>{l.name}</SelectItem>)}</SelectContent>
            </Select>
          )}
        </Field>
        <Field title="Hindi and Punjabi voice" hint={hindi.length ? "Free voices built into Edge. Edge has no Punjabi voice, so Punjabi is read by the Hindi voice."
          : "Edge's Hindi voices are not available here (they need the internet)."}>
          {(id) => (
            <div className="flex gap-2">
              <Select value={hindiVoice} onValueChange={chooseHindi}>
                <SelectTrigger id={id} className="min-w-0 flex-1"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value={AUTO}>Chomu's own Hindi voice ({hindi[0] ? voiceLabel(hindi[0].name) : "Swara"}, free)</SelectItem>
                  {hindi.map((v) => <SelectItem key={v.name} value={v.name}>{voiceLabel(v.name)} ({v.lang})</SelectItem>)}
                </SelectContent>
              </Select>
              <Button type="button" variant="outline" onClick={() => speak(lang === "pa" ? TRY_PA : TRY_HI)}>
                <Play />Try</Button>
            </div>
          )}
        </Field>
        <Field title="How he sounds in Hindi and Punjabi" hint={"Edge has no Hindi child's voice, so Chomu makes the Hindi voice " +
          "higher and a little quicker. Press Try to hear it, and pick what sounds best."}>
          {(id) => (
            <div className="flex gap-2">
              <Select value={sound} onValueChange={(v) => { setSound(v as HindiSound); setHindiSound(v as HindiSound); }}>
                <SelectTrigger id={id} className="min-w-0 flex-1"><SelectValue /></SelectTrigger>
                <SelectContent>
                  {(Object.keys(HINDI_SOUNDS) as HindiSound[]).map((k) => <SelectItem key={k} value={k}>{HINDI_SOUNDS[k].name}</SelectItem>)}
                </SelectContent>
              </Select>
              <Button type="button" variant="outline" onClick={() => speak(lang === "pa" ? TRY_PA : TRY_HI)}>
                <Play />Try</Button>
            </div>
          )}
        </Field>
        <div className="text-[13px]">
          <div className="font-medium">Talking to Chomu</div>
          <Hint>{canListen() ? "Press the microphone in Chomu's window and ask, or switch on \"Answer when I say Chomu\" there and call his name. The first time, Edge asks whether Carrier Mailer may use the microphone: choose Allow."
            : "This window cannot listen. Open Carrier Mailer from its desktop icon, which uses Microsoft Edge."}</Hint>
          {canListen() && <TeachName />}
        </div>
      </div>
      {canListen() && <VoiceIdSettings />}

      <div className="mt-5 space-y-3 border-t pt-4">
        <More title="How do I get the free Tavily key? (about 2 minutes)">
          <Prose>
            <ol>
              <li>Go to <code>app.tavily.com</code> and sign up (with Google, or an email and password). No credit card is needed.</li>
              <li>Your dashboard shows your <b>API key</b>, which starts with <code>tvly-</code>. Click the copy button next to it.</li>
              <li>Paste it into <b>Tavily key</b> above and click <b>Save</b>.</li>
            </ol>
            <p>The free plan gives 1,000 searches a month. Each question you ask uses one. If they run out, Chomu tells you, and searching works again next month.</p>
          </Prose>
        </More>
        <ChomuLog />
        <More title="What is kept private">
          <Prose>
            <ul>
              <li>Your Tavily key is kept on this computer, outside the Carrier Mailer folder, so it is never copied with it or uploaded to GitHub. This page never shows it again: only its last 4 letters.</li>
              <li>Chomu can set up a send and pause one, but no email goes out on his word alone: sending, continuing, stopping, a test email and the do-not-email list each show a box on the screen, and only your click does it.</li>
              <li>Chomu is always on: while Carrier Mailer is open, the microphone stays on and Microsoft's speech service hears what is said near it, so he can hear his name (only sentences with his name are used). Turn off "Answer when I say Chomu" in his window to stop that.</li>
              <li>Small talk ("how are you?") is answered by Chomu himself, on this computer. A company question goes to Tavily (if its free key is saved); Google opens only when you ask him to search ("search ABC Trucking"), always in English. When you talk, your voice goes to Microsoft's speech service to be turned into words. Chomu's own voice is made by Edge.</li>
              <li>Voice ID keeps a voiceprint of you (256 numbers, not a recording) on this computer, outside the Carrier Mailer folder. To check it was you, the last few seconds of sound are compared with it here, on this computer: nothing is uploaded. While it is on, the microphone's last 10 seconds are held in memory only. "Forget my voice" deletes the voiceprint.</li>
              <li>Your carrier and customer lists never leave this computer, unless you say an address or name in a question yourself.</li>
            </ul>
          </Prose>
        </More>
      </div>
    </Panel>
  );
}

interface LogLine { at: string; heard: string; kind: string; by: string; did: string; said: string }
interface Reminder { id: string; at: string; what: string }

/** OpenUltron's action log: what Chomu was asked and what he did (card numbers, codes and passwords hidden),
 * and the reminders still to come. Kept on this computer. */
function ChomuLog() {
  const [open, setOpen] = useState(false);
  const [log, setLog] = useState<LogLine[] | null>(null);
  const [next, setNext] = useState<Reminder[]>([]);
  useEffect(() => {
    if (!open) return;
    api<{ log: LogLine[] }>("/api/assistant/log").then((r) => setLog(r.log)).catch(() => setLog([]));
    api<{ next: Reminder[] }>("/api/assistant/reminders").then((r) => setNext(r.next)).catch(() => undefined);
  }, [open]);
  const when = (at: string) => new Date(at).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
  return (
    <details id="chomuLog" className="rounded-md border px-3 py-2 text-[13px]" onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
      <summary className="cursor-pointer font-medium">What Chomu did (his log) and your reminders</summary>
      <div className="mt-2 space-y-3">
        <div>
          <div className="font-medium">Reminders still to come</div>
          {next.length ? <ul className="list-disc pl-5">{next.map((r) => <li key={r.id}>{when(r.at)}: {r.what}</li>)}</ul>
            : <Hint>None. Say "Chomu, remind me to call the carrier at 3".</Hint>}
        </div>
        <div>
          <div className="font-medium">His last 100 answers, newest first</div>
          <Hint>Kept on this computer. Card numbers, codes and passwords are hidden before anything is written down.</Hint>
          {log === null ? <Hint>Loading…</Hint> : !log.length ? <Hint>Nothing yet.</Hint> : (
            <ul className="mt-1 max-h-72 space-y-1.5 overflow-auto">
              {log.map((l, i) => (
                <li key={i} className="border-b pb-1.5 last:border-0">
                  <span className="text-muted-foreground">{when(l.at)} · {l.by}</span>
                  <div>You: {l.heard}</div>
                  <div>Chomu: {l.said || "(said nothing)"}{l.did && <span className="text-muted-foreground"> · set up: {l.did}</span>}</div>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </details>
  );
}

/** His free AI brain (as in OpenUltron): carries on the conversation when his own rules don't understand. */
function BrainSettings() {
  const { st } = useApp();
  const [brain, setBrain] = useState<BrainStatus | null>(null);
  const keys = st?.assistant;
  const savedKeys = [keys?.nvidia?.saved, keys?.openrouter?.saved, keys?.google?.saved].join();
  useEffect(() => {
    let live = true;
    api<{ brain: BrainStatus }>("/api/assistant/brain").then((r) => { if (live) setBrain(r.brain); }).catch(() => undefined);
    return () => { live = false; };
  }, [savedKeys]);
  return (
    <div id="chomuBrain" className="mt-5 border-t pt-4">
      <div className="text-[13px] font-medium">Chomu's brain: a free AI for chatting and questions</div>
      <Hint>
        {brain === null ? "Checking…"
          : brain.on ? `On: ${brain.using} answers when his own rules don't understand you. He keeps the conversation going and turns what you ask into his commands. Every send still waits for your click.`
          : "Off: he answers with his own rules only. For smarter chat, install the free AI on this computer (Ollama), or paste one free key below."}
      </Hint>
      <div className="mt-3 grid gap-5 sm:grid-cols-3">
        <KeyBox name="openrouter" title="OpenRouter key (free AI)" placeholder="sk-or-…" optional
          hint="Free models only, no card needed." />
        <KeyBox name="google" title="Google AI Studio key (free AI)" placeholder="AIza…" optional
          hint="Gemini's free tier." />
        <KeyBox name="nvidia" title="NVIDIA key (free AI)" placeholder="nvapi-…" optional
          hint="NVIDIA's free models." />
      </div>
      <More title="How do I set up his free brain?">
        <Prose>
          <p><b>On this computer (private, nothing leaves the laptop):</b> install Ollama from <code>ollama.com</code>, then in a terminal run <code>ollama pull qwen3.5:2b</code> (about 2.7 GB). Chomu finds it by himself. On this laptop an answer takes a few seconds.</p>
          <p><b>Online (faster):</b> sign up for free at <code>openrouter.ai</code>, <code>aistudio.google.com</code> or <code>build.nvidia.com</code>, create an API key and paste it above. What you say to Chomu, the last few lines of the chat, and your group and port names and send counts go to that service. Email addresses never do.</p>
        </Prose>
      </More>
    </div>
  );
}

function KeyBox({ name, title, hint, placeholder, optional }:
  { name: KeyName; title: string; hint: string; placeholder: string; optional?: boolean }) {
  const { st, refresh, toast } = useApp();
  const [value, setValue] = useState("");
  const saved = st?.assistant?.[name];
  const save = async (v: string) => {
    await post("/api/assistant/keys", { [name]: v });
    setValue("");
    await refresh();
    toast(v ? "Key saved." : "Key removed.");
  };
  return (
    <Field title={title} optional={optional} hint={saved?.saved ? `Saved (ends in ${saved.end}). ${hint}` : hint}>
      {(id) => (
        <div className="flex gap-2">
          <Input id={id} type="password" autoComplete="off" spellCheck={false} value={value} maxLength={200}
            placeholder={saved?.saved ? "•••• saved: paste a new key to replace it" : placeholder}
            onChange={(e) => setValue(e.target.value)} />
          <BusyButton variant="outline" busyText="Saving…" disabled={!value.trim()} onClick={() => save(value.trim())}>Save</BusyButton>
          {saved?.saved && <BusyButton variant="ghost" busyText="Removing…" onClick={() => save("")}>Remove</BusyButton>}
        </div>
      )}
    </Field>
  );
}

/** Say "Chomu" once: shows what Edge heard, and if that would not wake him, lets you add it */
function TeachName() {
  const { toast } = useApp();
  const [state, setState] = useState<"idle" | "listening">("idle");
  const [heard, setHeard] = useState<{ text: string; ok: boolean } | null>(null);
  const [count, setCount] = useState(() => learnedNames().length);
  const start = () => {
    setHeard(null);
    setState("listening");
    listen(() => {}, (said, problem) => {
      setState("idle");
      if (!said) { toast(problem === "not-allowed" ? "Allow the microphone first (the icon at the right of the address bar)." : "Nothing was heard. Try again, a little closer to the microphone.", !!problem); return; }
      setHeard({ text: said, ok: !!findWake(said, learnedNames()) });
    });
  };
  return (
    <div className="mt-2 space-y-1.5">
      <div className="flex flex-wrap items-center gap-2">
        <Button type="button" size="sm" variant="outline" id="teachName" disabled={state === "listening"} onClick={start}>
          {state === "listening" ? "Listening… say \"Chomu\"" : "Check he hears his name"}</Button>
        {count > 0 && <Button type="button" size="sm" variant="ghost" onClick={() => { forgetNames(); setCount(0); toast("Forgot the extra ways of hearing his name."); }}>Forget {count} learned</Button>}
      </div>
      {heard && (heard.ok
        ? <p className="text-[12.5px] text-success">Edge heard "{heard.text}": Chomu would answer to that.</p>
        : <p className="text-[12.5px]">Edge heard "{heard.text}", which Chomu would not answer to.{" "}
            <Button type="button" size="sm" variant="link" className="h-auto p-0"
              onClick={() => { if (learnName(heard.text)) { setCount(learnedNames().length); setHeard({ ...heard, ok: true }); } else toast("That is too long to use as his name. Try again.", true); }}>
              Answer to this too</Button></p>)}
    </div>
  );
}
