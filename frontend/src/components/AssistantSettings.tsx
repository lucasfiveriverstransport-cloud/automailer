// Settings > Chomu: the web search key (Tavily), which of Edge's free voices he uses (English, and Hindi for Hindi and
// Punjabi) and how young the Hindi one sounds, his language, teaching him how Edge writes his name when you say it, and
// his AI brain (Claude, off until you set it up). Keys are saved by the program outside its folder; the page only ever
// learns whether one is saved and its last 4 letters.
import { useEffect, useState } from "react";
import { Play } from "lucide-react";
import { useApp } from "../context";
import { post } from "../lib/api";
import { getLang, LANGS, onLangChange, setLang, type Lang } from "../lib/lang";
import { browserVoices, canListen, chomuVoice, getHindiSound, getHindiVoiceChoice, getVoiceChoice, HINDI_SOUNDS, hindiVoices,
  listen, onVoicesChanged, setHindiSound, setHindiVoiceChoice, setVoiceChoice, speak, voiceLabel, type HindiSound } from "../lib/voice";
import { findWake, forgetNames, learnedNames, learnName } from "../lib/wake";
import { BusyButton, Field, Hint, More, Panel, Prose } from "./shared";
import { Button } from "./ui/button";
import { Input } from "./ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "./ui/select";
import { Switch } from "./ui/switch";

type KeyName = "tavily" | "anthropic";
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

      <AiBrain />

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
        <More title="What is kept private">
          <Prose>
            <ul>
              <li>Your Tavily key is kept on this computer, outside the Carrier Mailer folder, so it is never copied with it or uploaded to GitHub. This page never shows it again: only its last 4 letters.</li>
              <li>Chomu can set up a send and pause one, but no email goes out on his word alone: sending, continuing, stopping, a test email and the do-not-email list each show a box on the screen, and only your click does it.</li>
              <li>Chomu is always on: while Carrier Mailer is open, the microphone stays on and Microsoft's speech service hears what is said near it, so he can hear his name (only sentences with his name are used). Turn off "Answer when I say Chomu" in his window to stop that.</li>
              <li>What you ask goes to Tavily to be searched; "google …" opens Google in your browser. When you talk, your voice goes to Microsoft's speech service to be turned into words. Chomu's own voice is made by Edge.</li>
              <li>Your carrier and customer lists never leave this computer, unless you say an address or name in a question yourself.
                With the AI brain on, the names of your ports, customer groups and templates (and how many addresses each has) go to
                Anthropic too, but never an email address from your lists.</li>
            </ul>
          </Prose>
        </More>
      </div>
    </Panel>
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

/** Chomu's AI brain (Claude, by Anthropic): normal conversation, and commands said any way you like. Off until the
 *  program is installed, you are signed in to an Anthropic account, and you switch it on here. */
function AiBrain() {
  const { st, toast } = useApp();
  const [on, setOn] = useState(() => localStorage.getItem("cm.assistant.ai") === "1");
  const ai = st?.assistant?.ai;
  if (!ai) return null;
  const switchOn = (v: boolean) => {
    setOn(v);
    localStorage.setItem("cm.assistant.ai", v ? "1" : "0");
    toast(v ? "Chomu now talks with his AI brain. Each answer costs about 1 to 3 US cents on your Anthropic account."
      : "Chomu's AI brain is off. He uses his own rules again, which cost nothing.");
  };
  const status = !ai.installed ? "Not installed yet." : !ai.signed_in ? "Installed. Not signed in to Anthropic yet."
    : on ? `On: Chomu talks with Claude (${ai.model}).` : "Ready. Switch it on to use it.";
  return (
    <div id="aiBrain" className="mt-5 grid gap-5 border-t pt-4 sm:grid-cols-2">
      <div className="space-y-2 text-[13px]">
        <div className="font-medium">AI brain (normal conversation)</div>
        <Hint>With it, Chomu talks like an AI: he chats, understands commands however you say them, asks for what is missing
          and remembers the last few minutes. It uses Claude, by Anthropic, which costs about 1 to 3 US cents an answer on
          your own Anthropic account. Without it, Chomu uses his own rules, which are free.</Hint>
        <div className="flex items-center gap-3">
          <Switch id="aiBrainOn" checked={on && ai.ready} disabled={!ai.ready} onCheckedChange={switchOn} />
          <label htmlFor="aiBrainOn" className="text-[13px]">{status}</label>
        </div>
      </div>
      {ai.installed && <KeyBox name="anthropic" title="Anthropic key (only if you did not sign in)" placeholder="sk-ant-…" optional
        hint={"Not needed if you signed in with \"ant auth login\"."} />}
      <More title="What the AI brain needs, and what it sends">
        <Prose>
          <ol>
            <li>An Anthropic account at <code>console.anthropic.com</code> (the Claude Console, separate from claude.ai), with
              a payment card or credit added. Answers are billed to it, about 1 to 3 US cents each.</li>
            <li>The Anthropic program installed for Carrier Mailer's Python (<code>pip install anthropic</code>).</li>
            <li>Signing in: in a terminal, <code>ant auth login</code> (it opens the browser), or paste a key from the Console
              above.</li>
            <li>Then switch on the AI brain here, and restart Carrier Mailer if it still says "not installed".</li>
          </ol>
          <p>What goes to Anthropic: what you say to Chomu and his answers, today's numbers, how your sends are going, and the
            names of your ports, customer groups and templates with how many addresses each. Never an email address from your
            lists, your signature or your mailbox.</p>
          <p>The AI brain cannot send anything either: a send, continue, stop, test email or list change still shows the box
            on the screen, and only your click does it.</p>
        </Prose>
      </More>
    </div>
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
