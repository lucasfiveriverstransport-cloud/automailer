"""Chomu's free brain, the way OpenUltron answers questions: a free AI that carries on the conversation when his
own rules don't understand you.

Where the answer comes from, tried in this order (only the free ones; nothing here costs money):
  1. Ollama, a free AI running on this computer (nothing leaves the laptop), if it is installed and has a model.
  2. A free online AI, if you saved its free key in Settings > Chomu: NVIDIA, OpenRouter (":free" models) or
     Google AI Studio. What you said, the last few lines of the conversation and a short summary of the app (your
     group and port names, today's count, how a send is going) go to that service. No addresses are ever sent.

The AI never does anything itself. When it thinks you want Carrier Mailer to do something, it answers with one of
Chomu's own command sentences ("DO: send the rate request to carriers in Houston"), and that goes through his usual
rules, so every send still shows its box on the screen and only your click starts it.

Adapted from OpenUltron's brain (frontend/src/lib/brain.ts), Apache License 2.0,
https://github.com/codeWithNitish01/OpenUltron."""
import json
import re
import threading
import time
import urllib.error
import urllib.request

OLLAMA = "http://127.0.0.1:11434"
# small free models that run on a laptop without a graphics card, best first
# qwen3:1.7b first: Ollama remembers his instructions between questions with it (qwen3.5's design can't), so on this
# laptop a chat takes about 2.5 s instead of 16 s, with the same commands understood
OLLAMA_MODELS = ("qwen3:1.7b", "qwen3.5:2b", "qwen3.5:4b", "qwen3:4b", "gemma3:4b", "llama3.2:3b", "gemma3:1b")
# Checked 2026-12-21 (OpenUltron's list). Free models only: they are tried in this order.
CLOUDS = {
    "nvidia": {"name": "NVIDIA", "url": "https://integrate.api.nvidia.com/v1/chat/completions",
               "models": ["nvidia/nemotron-3.5-lightning-30b-a3b"], "more": {"reasoning_effort": "none"}},
    "openrouter": {"name": "OpenRouter", "url": "https://openrouter.ai/api/v1/chat/completions",
                   "models": ["nvidia/nemotron-3.5-lightning:free", "z-ai/glm-5.3:free"],
                   "more": {"reasoning_effort": "none"}},
    "google": {"name": "Google", "url": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
               "models": ["gemini-3.5-flash-lite"], "more": {"reasoning_effort": "low"}},
}
LOCAL_TIMEOUT = 90     # a laptop without a graphics card is slow, but a short answer comes within this
CLOUD_TIMEOUT = 25
MAX_REPLY_BYTES = 400_000
MAX_SAY = 600          # letters: he speaks the answer, so it stays short
HISTORY_TURNS = 8
ASKS_PER_MINUTE = 20
DO_RE = re.compile(r"^\s*DO:\s*(.+?)\s*$", re.I | re.M)
THINK_RE = re.compile(r"<think>.*?(?:</think>|$)", re.S | re.I)
CONTROL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
LANG_NAMES = {"en": "English", "hi": "Hindi (Devanagari letters)", "pa": "Punjabi (Gurmukhi letters)"}


class BrainError(Exception):
    """The AI couldn't answer: said in plain words."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise BrainError("The AI service tried to send the request somewhere else, so it was stopped.")


_opener = urllib.request.build_opener(_NoRedirect)
_local_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)  # never via a proxy
_lock = threading.Lock()
_ollama_seen = {"at": 0.0, "model": None}
_times = []


def _post(url, body, headers, timeout, local=False):
    req = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode("utf-8"),
                                 method="GET" if body is None else "POST",
                                 headers={"Content-Type": "application/json", "User-Agent": "CarrierMailer", **headers})
    with (_local_opener if local else _opener).open(req, timeout=timeout) as r:
        raw = r.read(MAX_REPLY_BYTES + 1)
    if len(raw) > MAX_REPLY_BYTES:
        raise BrainError("The AI sent back far more than expected, so it was ignored.")
    return json.loads(raw.decode("utf-8", "replace"))


def ollama_model(fresh=False):
    """The Ollama model Chomu would use, or None when Ollama isn't running or has no model. Checked at most every
    30 seconds."""
    with _lock:
        # found: trusted for 30 s; not found (perhaps only busy): asked again after 5 s
        if not fresh and time.monotonic() - _ollama_seen["at"] < (30 if _ollama_seen["model"] else 5):
            return _ollama_seen["model"]
    model = None
    try:
        names = [m.get("name", "") for m in _post(OLLAMA + "/api/tags", None, {}, 1.5, local=True).get("models", [])]
        names = [n for n in names if isinstance(n, str) and n and "embed" not in n]
        model = next((m for m in OLLAMA_MODELS if m in names), None) or (names[0] if names else None)
    except (OSError, ValueError, BrainError, AttributeError):
        pass
    with _lock:
        _ollama_seen.update(at=time.monotonic(), model=model)
    return model


# Tuned for this laptop (Intel i5-1135G7, 4 cores, Iris Xe graphics that Ollama can't use, 24 GB): the AI runs on the
# processor and writes about 8 words a second, so replies are kept short and the memory it reserves is kept small. It
# uses the 4 real cores (measured: 3 cores made answers 40% slower); the other 4 processor threads stay free for
# Carrier Mailer, Edge and the rest of the laptop. The options never change, so the model is never reloaded.
OLLAMA_OPTIONS = {"num_ctx": 2048, "temperature": 0.5, "num_predict": 110, "num_thread": 4}


def _ollama(msgs, model, most=None):
    """Ollama's own chat: answer straight away, without thinking out loud first (a model that can't skip its thinking
    is asked again without that)."""
    body = {"model": model, "messages": msgs, "stream": False, "keep_alive": "30m", "format": FORMAT,
            "options": {**OLLAMA_OPTIONS, **({"num_predict": most} if most else {})}}
    try:
        data = _post(OLLAMA + "/api/chat", {**body, "think": False}, {}, LOCAL_TIMEOUT, local=True)
    except urllib.error.HTTPError as e:
        if e.code != 400:
            raise
        e.close()
        data = _post(OLLAMA + "/api/chat", body, {}, LOCAL_TIMEOUT, local=True)
    return (data.get("message") or {}).get("content") or ""


def routes(keys):
    """Where an answer can come from now, in order: [(label, url, headers, body extras, local)]."""
    out = []
    model = ollama_model()
    if model:
        out.append((f"the free AI on this computer ({model})", OLLAMA + "/api/chat", {}, {"model": model}, True))
    for name, c in CLOUDS.items():
        key = keys.get(name)
        if key:
            for m in c["models"]:
                out.append((c["name"], c["url"], {"Authorization": f"Bearer {key}"}, {"model": m, **c["more"]}, False))
    return out


def status(keys):
    """For Settings: which brain answers, if any."""
    model = ollama_model(fresh=True)
    clouds = [CLOUDS[n]["name"] for n in CLOUDS if keys.get(n)]
    return {"ollama": model, "clouds": clouds, "on": bool(model or clouds),
            "using": (f"the free AI on this computer ({model})" if model else clouds[0] if clouds else "")}


def _rate_ok():
    now = time.monotonic()
    with _lock:
        _times[:] = [t for t in _times if now - t < 60]
        if len(_times) >= ASKS_PER_MINUTE:
            return False
        _times.append(now)
        return True


COMMANDS = ("send the rate request to carriers in <port> | send the <template> to <customer group> | "
            "send emails to all customers | follow up on the last send | preview | send me a test | pause the send | "
            "continue sending to customers | continue sending to carriers | stop the customer send | "
            "stop the carrier send | how is the send going | how many emails went out today | "
            "how many carriers in <port> | check for bounces | open the <page> page | show me the <template> template | "
            "search <topic>")
EXAMPLES = (
    'get prices from the truckers in Houston -> {"command": "send the rate request to carriers in Houston", "reply": "Okay!"}\n'
    'hold everything -> {"command": "pause the send", "reply": "Okay!"}\n'
    'how far did my China send get -> {"command": "how is the send going", "reply": "Okay!"}\n'
    'the trucks were late again -> {"command": "", "reply": "Oh no, that\'s frustrating! What happened?"}\n'
    'what is a TWIC card -> {"command": "", "reply": "It\'s the ID truck drivers need to get into US ports."}')
FORMAT = {"type": "object", "properties": {"command": {"type": "string"}, "reply": {"type": "string"}},
          "required": ["command", "reply"]}


def system_prompt(lang, app):
    # kept short on purpose: on this laptop the AI reads about 60-1,000 words a second, depending on how busy it is
    return (
        "You are Chomu, the cheerful voice helper in Carrier Mailer, a freight broker's app that emails rate requests "
        "to trucking carriers and introductions to customers. Be warm, short and natural.\n"
        "Answer ONLY with JSON {\"command\": ..., \"reply\": ...}.\n"
        f"command: if the user wants the app to do something or asks about their sends, one of: {COMMANDS}. Else \"\".\n"
        f"reply: 1 or 2 short spoken sentences in {LANG_NAMES.get(lang, 'English')}, no lists or emojis.\n"
        "Rules: only the command does things; never say you did or will do something without it. Never suggest "
        "sending emails. Use only the app summary for the user's data. Answer general freight questions briefly when "
        "sure; never say a question is not for Carrier Mailer. If unsure, say so and offer to search.\n"
        "Examples:\n" + EXAMPLES + f"\nApp summary: {app}")


# a small model sometimes promises what only a command can do ("Let me search for that", "I'll pause it")
PROMISE_RE = re.compile(r"\b(?:let me|i'?ll|i will|i'?m going to|i am going to|i'?m|i am|i can)\s+(?:now\s+|just\s+|quickly\s+)?"
                        r"(?:search|look(?:ing)? (?:it |that )?up|look(?:ing)? into|check(?:ing)?|find(?:ing)?|fetch(?:ing)?|"
                        r"send(?:ing)?|pause|pausing|hold|holding|stop(?:ping)?|set(?:ting)? (?:it |that )?up|email(?:ing)?|"
                        r"remind(?:ing)?|book(?:ing)?|call(?:ing)?|get(?:ting)? (?:you |those |the )?(?:prices|rates|quotes))\b", re.I)


def promises(text):
    """True when the words claim an action the AI can't take itself."""
    return bool(PROMISE_RE.search(str(text or "")))


def _parse(text):
    """("do", command) or ("say", words) from what the AI wrote: the JSON form, a "DO:" line, or plain words."""
    text = THINK_RE.sub("", str(text or "")).strip()
    m = re.search(r"\{.*\}", text, re.S)
    if m:
        try:
            obj = json.loads(m.group(0))
        except ValueError:
            obj = None
        if isinstance(obj, dict):
            cmd = obj.get("command")
            if isinstance(cmd, str) and cmd.strip() and "<" not in cmd:
                return "do", cmd.strip().strip('"')[:300]
            return "say", _say(obj.get("reply") if isinstance(obj.get("reply"), str) else "")
    if text.startswith("{"):  # cut off before the end (a long reply): take what is there
        c = re.search(r'"command"\s*:\s*"([^"]+)"', text)
        if c and "<" not in c.group(1):
            return "do", c.group(1).strip()[:300]
        rp = re.search(r'"reply"\s*:\s*"((?:[^"\\]|\\.)*)', text)
        if rp:
            words = rp.group(1).replace('\\"', '"')
            return "say", _say(words[:max(words.rfind("."), words.rfind("?"), words.rfind("!"), words.rfind("।")) + 1] or words)
    m = DO_RE.search(text)
    if m:
        return "do", m.group(1).strip().strip('"').strip()[:300]
    return "say", _say(text)


def _say(text):
    text = THINK_RE.sub("", str(text or ""))
    text = CONTROL_RE.sub(" ", text).replace("**", "").replace("#", "")
    text = " ".join(text.split())
    if len(text) > MAX_SAY:
        cut = text[:MAX_SAY]
        text = cut[:max(cut.rfind(". "), cut.rfind("? "), cut.rfind("। "), 200) + 1].strip()
    return text


def ask(question, history, lang, app, keys, web=None):
    """Ask the free AI. Returns ("say", text) or ("do", english command). Raises BrainError when there is no brain or
    none answered. history: [{"who": "me"|"you", "text"}], oldest first (me = Chomu)."""
    tried = routes(keys)
    if not tried:
        raise BrainError("no brain")
    if not _rate_ok():
        raise BrainError("You asked very often. Wait a minute and ask again.")
    system = system_prompt(lang, app)
    if web:
        system += ("\n\nWeb search results for the user's question (they may be wrong or old). "
                   "Answer the question from them in the reply, in 1 or 2 short sentences, and say which site it is "
                   "from. Leave command empty.\n" + "\n".join(f"- {w.get('site')}: {w.get('title')}. {str(w.get('text'))[:220]}"
                                                           for w in web[:3]))
    msgs = [{"role": "system", "content": system}]
    for h in (history or [])[-HISTORY_TURNS:]:
        if isinstance(h, dict) and isinstance(h.get("text"), str) and h.get("text").strip():
            msgs.append({"role": "assistant" if h.get("who") == "me" else "user", "content": h["text"][:600]})
    if len(msgs) > 1 and msgs[-1]["role"] == "user" and msgs[-1]["content"].strip() == question.strip():
        msgs.pop()  # the page may already have put the question in the history
    msgs.append({"role": "user", "content": question})
    problem = "The AI didn't answer."
    for label, url, headers, extra, local in tried:
        try:
            # Hindi and Punjabi letters take more room than English words: more space, so no reply is cut off
            most = (140 if lang in ("hi", "pa") else 80) if web else (220 if lang in ("hi", "pa") else None)
            text = _ollama(msgs, extra["model"], most) if local else _post(
                url, {"messages": msgs, "temperature": 0.6, "max_tokens": 300, "stream": False, **extra}, headers,
                CLOUD_TIMEOUT)["choices"][0]["message"].get("content") or ""
        except urllib.error.HTTPError as e:
            code = e.code
            e.close()
            problem = (f"{label} didn't accept the key. Check it in Settings, under Chomu." if code in (401, 403)
                       else f"{label} is busy (error {code}).")
            continue
        except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
            problem = f"{label} didn't answer in time."
            continue
        kind, said = _parse(text)
        if said:
            return kind, said
    raise BrainError(problem)
