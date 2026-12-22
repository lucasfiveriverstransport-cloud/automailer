// Settings > Chomu > Voice ID: learn your voice (three short sentences read out loud), switch it on or off, forget it,
// and see how the last time his name was heard compared with your voice. All of it stays on this computer.
import { useEffect, useState } from "react";
import { Mic, Square } from "lucide-react";
import { useApp } from "../context";
import { post } from "../lib/api";
import { holdWake, releaseWake } from "../lib/voice";
import { record, startTap, stopTap, voiceIdChanged, voiceIdStatus, type VoiceIdStatus } from "../lib/voiceprint";
import { ask as confirm } from "./confirm";
import { BusyButton, Hint } from "./shared";
import { Button } from "./ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "./ui/dialog";
import { Switch } from "./ui/switch";

export default function VoiceIdSettings() {
  const { toast } = useApp();
  const [v, setV] = useState<VoiceIdStatus | null>(null);
  const [learning, setLearning] = useState(false);
  const load = () => voiceIdStatus().then(setV, () => setV(null));
  useEffect(() => { load(); }, []);
  const changed = (next: VoiceIdStatus) => { setV(next); voiceIdChanged(); };
  if (!v) return null;

  const switchOn = async (on: boolean) => changed((await post<{ voice_id: VoiceIdStatus }>("/api/voiceid/on", { on })).voice_id);
  const forget = async () => {
    if (!(await confirm({ title: "Forget your voice?", text: "Chomu will answer anyone who says his name again, until he learns your voice again.",
      yes: "Forget my voice", no: "Keep it" }))) return;
    changed((await post<{ voice_id: VoiceIdStatus }>("/api/voiceid/forget")).voice_id);
    toast("Chomu forgot your voice. He answers everyone again.");
  };
  const last = v.last?.at ? (v.last.score == null
    ? `Last time his name was heard (${v.last.at}) it was too short to tell, so he answered.`
    : v.last.owner ? `Last time his name was heard (${v.last.at}) it sounded like you (${Math.round(v.last.score * 100)}% alike), so he answered.`
      : `Last time his name was heard (${v.last.at}) it did not sound like you (${Math.round(v.last.score * 100)}% alike), so he stayed quiet.`) : "";

  return (
    <div className="mt-5 border-t pt-4 text-[13px]" id="voiceId">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <div className="font-medium">Voice ID: answer only my voice</div>
          <Hint>{v.missing ? `Needs ${v.missing} on this computer (free): run  pip install ${v.missing}  and restart Carrier Mailer.`
            : !v.learned ? "Chomu learns your voice from three short sentences, then ignores the TV and other people when they say his name. Free, and it all stays on this computer."
              : v.on ? "On: when someone says \"Chomu\", he answers only if it sounds like you. Very short words (\"yes\", \"pause\") can't be told apart, so they still count. No email goes out without your click anyway."
                : "Off: Chomu answers anyone who says his name. Your voice is still learned: switch it on again any time."}</Hint>
          {v.learned && last && <Hint>{last}</Hint>}
        </div>
        {v.learned && !v.missing && <Switch checked={v.on} onCheckedChange={(on) => switchOn(on).catch((e) => toast(String(e.message || e), true))}
          aria-label="Answer only my voice" />}
      </div>
      {!v.missing && (
        <div className="mt-2 flex flex-wrap gap-2">
          <Button type="button" size="sm" variant="outline" onClick={() => setLearning(true)}>
            <Mic />{v.learned ? "Learn my voice again" : "Learn my voice"}</Button>
          {v.learned && <Button type="button" size="sm" variant="ghost" onClick={() => forget().catch((e) => toast(String(e.message || e), true))}>Forget my voice</Button>}
        </div>
      )}
      {learning && <LearnVoice status={v} onClose={() => setLearning(false)}
        onDone={(next) => { setLearning(false); changed(next);
          toast(next.agree !== undefined && next.agree < 0.6
            ? "Chomu learned your voice, but the room was noisy. If he ignores you, learn it again somewhere quieter."
            : "Chomu learned your voice. Now he answers only you when you say his name."); }} />}
    </div>
  );
}

/** Three sentences, one at a time: press Start, read it out loud, press Done. Then the voiceprint is made. */
function LearnVoice({ status, onClose, onDone }: { status: VoiceIdStatus; onClose: () => void; onDone: (v: VoiceIdStatus) => void }) {
  const { toast } = useApp();
  const [clips, setClips] = useState<string[]>([]);
  const [rec, setRec] = useState<{ stop: () => void } | null>(null);
  const [level, setLevel] = useState(0);
  const [mic, setMic] = useState<"wait" | "ok" | "no">("wait");
  const line = status.lines[clips.length];
  useEffect(() => {
    holdWake(); // so reading "Chomu, …" out loud does not wake him
    let live = true;
    startTap().then((ok) => { if (live) setMic(ok ? "ok" : "no"); });
    return () => { live = false; stopTap(); releaseWake(); };
  }, []);
  const start = () => {
    const r = record(setLevel, 12);
    setRec(r);
    r.done.then((clip) => { setRec(null); setLevel(0); setClips((c) => [...c, clip]); });
  };
  const learn = async () => {
    const r = await post<{ voice_id: VoiceIdStatus }>("/api/voiceid/enroll", { clips });
    onDone(r.voice_id);
  };

  return (
    <Dialog open onOpenChange={(o) => { if (!o && !rec) onClose(); }}>
      <DialogContent id="learnVoice">
        <DialogHeader>
          <DialogTitle>Teach Chomu your voice</DialogTitle>
          <DialogDescription>
            {mic === "no" ? "The microphone can't be used. Allow it (the icon at the right of the address bar) and try again."
              : line ? `Sentence ${clips.length + 1} of ${status.lines.length}: press Start, read it out loud in your normal voice, then press Done.`
                : `Done reading. Press "Learn my voice"${status.model ? "" : ` (the first time, Chomu downloads his free ${status.model_mb} MB voice model)`}.`}
          </DialogDescription>
        </DialogHeader>
        {mic !== "no" && line && (
          <div className="space-y-3">
            <p className="rounded-lg border bg-muted/40 px-4 py-3 text-[15px] leading-relaxed">"{line}"</p>
            <div className="h-1.5 overflow-hidden rounded-full bg-muted" aria-hidden>
              <div className="h-full bg-primary transition-[width] duration-100" style={{ width: `${Math.round(level * 100)}%` }} />
            </div>
          </div>
        )}
        <DialogFooter>
          {clips.length > 0 && !rec && <Button type="button" variant="ghost" onClick={() => setClips([])}>Start over</Button>}
          {mic === "ok" && line && (rec
            ? <Button type="button" onClick={() => rec.stop()}><Square />Done</Button>
            : <Button type="button" onClick={start}><Mic />Start</Button>)}
          {!line && <BusyButton busyText="Learning your voice…" onClick={() => learn().catch((e) => { toast(String(e.message || e), true); setClips([]); })}>Learn my voice</BusyButton>}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
