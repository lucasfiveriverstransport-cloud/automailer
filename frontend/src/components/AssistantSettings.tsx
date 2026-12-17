// Settings > Assistant: the web search key (Tavily), the optional ElevenLabs voice key, and which voice to use.
// Keys are saved by the program outside its folder; the page only ever learns whether one is saved and its last
// 4 letters.
import { useEffect, useState } from "react";
import { Play } from "lucide-react";
import { useApp } from "../context";
import { post } from "../lib/api";
import { browserVoices, canListen, ELEVEN, getVoiceChoice, onVoicesChanged, setVoiceChoice, speak } from "../lib/voice";
import { BusyButton, Field, Hint, More, Notice, Panel, Prose } from "./shared";
import { Button } from "./ui/button";
import { Input } from "./ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "./ui/select";

type KeyName = "tavily" | "elevenlabs";
const AUTO = "auto"; // the best Edge voice

export default function AssistantSettings() {
  const { st } = useApp();
  const [voices, setVoices] = useState(browserVoices);
  const [voice, setVoice] = useState(() => getVoiceChoice() || AUTO);
  useEffect(() => onVoicesChanged(() => setVoices(browserVoices())), []);
  if (!st) return null;
  const keys = st.assistant;
  const eleven = keys?.elevenlabs.saved;
  const choose = (v: string) => { setVoice(v); setVoiceChoice(v === AUTO ? "" : v); };
  const natural = voices.filter((v) => /natural/i.test(v.name));

  return (
    <Panel id="assistantSettings" title="Assistant: web search and voice"
      sub="The round button at the bottom right of every page. Ask about any company by typing or talking.">
      <div className="grid gap-5 sm:grid-cols-2">
        <KeyBox name="tavily" title="Tavily key (web search)" placeholder="tvly-…"
          hint="Needed to search the web. Free for 1,000 searches a month." />
        <KeyBox name="elevenlabs" title="ElevenLabs key (voice)" optional placeholder="sk_…"
          hint="Leave empty to use Edge's free natural voices." />
      </div>

      <div className="mt-5 grid gap-5 border-t pt-4 sm:grid-cols-2">
        <Field title="Voice" hint={voice === ELEVEN ? "Uses your ElevenLabs free letters (about 10,000 a month)."
          : natural.length ? "Free. The \"Natural\" voices sound the most like a person." : "Free voices built into Edge."}>
          {(id) => (
            <div className="flex gap-2">
              <Select value={voice} onValueChange={choose}>
                <SelectTrigger id={id} className="min-w-0 flex-1"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value={AUTO}>Best natural Edge voice (free)</SelectItem>
                  {eleven && <SelectItem value={ELEVEN}>ElevenLabs (your key)</SelectItem>}
                  {voices.map((v) => <SelectItem key={v.name} value={v.name}>{v.name.replace(/^Microsoft /, "")}</SelectItem>)}
                </SelectContent>
              </Select>
              <Button type="button" variant="outline" onClick={() => speak("Hi! I'm your Carrier Mailer assistant. Ask me about any company, and I'll look it up for you.", { eleven: true })}>
                <Play />Try</Button>
            </div>
          )}
        </Field>
        <div className="text-[13px]">
          <div className="font-medium">Talking to it</div>
          <Hint>{canListen() ? "Press the microphone in the assistant and ask. The first time, Edge asks whether Carrier Mailer may use the microphone: choose Allow."
            : "This window cannot listen. Open Carrier Mailer from its desktop icon, which uses Microsoft Edge."}</Hint>
        </div>
      </div>
      {voice === ELEVEN && !eleven && <Notice kind="warn" className="mt-4">Save an ElevenLabs key first, or choose an Edge voice.</Notice>}

      <div className="mt-5 space-y-3 border-t pt-4">
        <More title="How do I get the free Tavily key? (about 2 minutes)">
          <Prose>
            <ol>
              <li>Go to <code>app.tavily.com</code> and sign up (with Google, or an email and password). No credit card is needed.</li>
              <li>Your dashboard shows your <b>API key</b>, which starts with <code>tvly-</code>. Click the copy button next to it.</li>
              <li>Paste it into <b>Tavily key</b> above and click <b>Save</b>.</li>
            </ol>
            <p>The free plan gives 1,000 searches a month. Each question you ask uses one. If they run out, the assistant tells you, and searching works again next month.</p>
          </Prose>
        </More>
        <More title="ElevenLabs voice (optional)">
          <Prose>
            <p>Edge's "Natural" voices are free and already sound like a person, so you don't need this. ElevenLabs voices are a little more lifelike.</p>
            <ol>
              <li>Sign up at <code>elevenlabs.io</code>. The free plan gives about 10,000 letters of speech a month.</li>
              <li>Open <b>Developers</b>, then <b>API Keys</b> (or find <b>API Keys</b> in your profile menu) and click <b>Create API key</b>. If it asks what the key may do, allow <b>Text to Speech</b> and reading <b>Voices</b>.</li>
              <li>Copy the key (it starts with <code>sk_</code>), paste it into <b>ElevenLabs key</b> above, click <b>Save</b>, then choose <b>ElevenLabs</b> as the voice.</li>
            </ol>
            <p>ElevenLabs' free plan is for non-commercial use only and asks you to credit them; for business use their cheapest paid plan includes a commercial licence. If ElevenLabs does not work, the assistant uses Edge's voice instead.</p>
          </Prose>
        </More>
        <More title="What is kept private">
          <Prose>
            <ul>
              <li>Your keys are kept on this computer, outside the Carrier Mailer folder, so they are never copied with it or uploaded to GitHub. This page never shows them again: only their last 4 letters.</li>
              <li>The assistant cannot send, pause or stop emails. Sending stays on the Send page, behind its confirmation.</li>
              <li>What you ask goes to Tavily to be searched. When you talk, your voice goes to Microsoft's speech service to be turned into words. With ElevenLabs, the answers' text goes to ElevenLabs.</li>
              <li>Your carrier and customer lists never leave this computer, unless you say an address or name in a question yourself.</li>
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
