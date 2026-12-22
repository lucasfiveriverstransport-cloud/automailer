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
OLLAMA_MODELS = ("qwen3.5:2b", "qwen3.5:4b", "qwen3:4b", "qwen3:1.7b", "gemma3:4b", "llama3.2:3b", "gemma3:1b")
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
        if not fresh and time.monotonic() - _ollama_seen["at"] < 30:
            return _ollama_seen["model"]
    model = None
    try:
        names = [m.get("name", "") for m in _post(OLLAMA + "/api/tags", None, {}, 0.6, local=True).get("models", [])]
        names = [n for n in names if isinstance(n, str) and n and "embed" not in n]
        model = next((m for m in OLLAMA_MODELS if m in names), None) or (names[0] if names else None)
    except (OSError, ValueError, BrainError, AttributeError):
        pass
    with _lock:
        _ollama_seen.update(at=time.monotonic(), model=model)
    return model


def _ollama(msgs, model):
    """Ollama's own chat: answer straight away, without thinking out loud first (a model that can't skip its thinking
    is asked again without that)."""
    body = {"model": model, "messages": msgs, "stream": False, "keep_alive": "30m",
            "options": {"num_ctx": 4096, "temperature": 0.6, "num_predict": 300}}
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


def system_prompt(lang, app):
    return (
        "You are Chomu, the friendly voice assistant inside Carrier Mailer, an app a freight broker uses to email "
        "rate requests to trucking carriers and introductions to customers. You talk like a cheerful, clever young "
        "helper: warm, short and natural, and you keep the conversation going (you may ask one short question back). "
        f"Reply in {LANG_NAMES.get(lang, 'English')}, in 1 to 3 short spoken sentences: no lists, markdown or emojis. "
        "Never invent facts about the user's data: use only the app summary below. If you don't know something, say "
        "so and offer to search: they can say \"search\" and the topic.\n\n"
        "If the user wants Carrier Mailer to DO something, reply with exactly one line \"DO: \" and one English "
        "command from this list, filled in with their words, and nothing else:\n"
        "send the rate request to carriers in <port> | send the <template> to <customer group> | "
        "send emails to all customers | follow up on the last send | preview | send it | send me a test | "
        "pause the send | continue sending to customers | continue sending to carriers | stop the customer send | "
        "stop the carrier send | how is the send going | how many emails went out today | how many carriers in <port> | "
        "add carrier <email> to <port> | add customer <email> to <group> | add <email> to the do-not-email list | "
        "check for bounces | open the <page> page | show me the <template> template | search <topic>\n"
        "Only use DO when they clearly ask for an action; for a question or a chat, just answer. You cannot send an "
        "email yourself: every send is confirmed by the user's click on the screen.\n\n"
        f"App summary (now): {app}")


def _say(text):
    text = THINK_RE.sub("", str(text or ""))
    text = CONTROL_RE.sub(" ", text).replace("**", "").replace("#", "")
    text = " ".join(text.split())
    if len(text) > MAX_SAY:
        cut = text[:MAX_SAY]
        text = cut[:max(cut.rfind(". "), cut.rfind("? "), cut.rfind("। "), 200) + 1].strip()
    return text


def ask(question, history, lang, app, keys):
    """Ask the free AI. Returns ("say", text) or ("do", english command). Raises BrainError when there is no brain or
    none answered. history: [{"who": "me"|"you", "text"}], oldest first (me = Chomu)."""
    tried = routes(keys)
    if not tried:
        raise BrainError("no brain")
    if not _rate_ok():
        raise BrainError("You asked very often. Wait a minute and ask again.")
    msgs = [{"role": "system", "content": system_prompt(lang, app)}]
    for h in (history or [])[-HISTORY_TURNS:]:
        if isinstance(h, dict) and isinstance(h.get("text"), str) and h.get("text").strip():
            msgs.append({"role": "assistant" if h.get("who") == "me" else "user", "content": h["text"][:600]})
    if len(msgs) > 1 and msgs[-1]["role"] == "user" and msgs[-1]["content"].strip() == question.strip():
        msgs.pop()  # the page may already have put the question in the history
    msgs.append({"role": "user", "content": question})
    problem = "The AI didn't answer."
    for label, url, headers, extra, local in tried:
        try:
            text = _ollama(msgs, extra["model"]) if local else _post(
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
        m = DO_RE.search(THINK_RE.sub("", text))
        if m:
            return "do", m.group(1).strip().strip('"').strip()[:300]
        said = _say(text)
        if said:
            return "say", said
    raise BrainError(problem)
