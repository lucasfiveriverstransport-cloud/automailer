"""Chomu, Carrier Mailer's assistant: answers what you type or say, searches the web (Tavily) and, if you add a key,
talks with an ElevenLabs voice. Without that key the page uses the free natural voices built into Edge.

It can open pages and read out numbers, but it can never send, pause, continue or stop emails: there is no code
path from here to sending. Those stay on the buttons, behind their confirmation.

Keys are kept outside the Carrier Mailer folder (next to the sign-in file), so they are never copied with the
program or uploaded to GitHub, and the page is only ever told whether a key is saved and its last 4 letters.
"""
import base64
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from pathlib import Path

import mailer

KEYS_FILE = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "carrier-mailer" / "assistant_keys.json"
TAVILY_URL = "https://api.tavily.com/search"
ELEVEN_URL = "https://api.elevenlabs.io"
ELEVEN_MODEL = "eleven_flash_v2_5"  # fast, and costs fewer credits than the default model
SEARCHES_PER_MINUTE = 20  # a stuck microphone or a loop cannot use up the free searches
SPEECHES_PER_MINUTE = 30
MAX_QUESTION = 300
MAX_SPOKEN = 700          # letters sent to ElevenLabs at a time (its free plan counts letters)
MAX_REPLY_BYTES = 2_000_000
MAX_AUDIO_BYTES = 5_000_000
TIMEOUT = 25

KEY_RE = re.compile(r"^[A-Za-z0-9_\-]{16,200}$")
VOICE_ID_RE = re.compile(r"^[A-Za-z0-9]{10,40}$")
CONTROL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069]")  # hidden and direction-flipping letters
SERVICES = {"tavily": "Tavily", "elevenlabs": "ElevenLabs"}


class AssistantError(mailer.UserError):
    """Something to tell you in plain words."""


class NeedsKey(AssistantError):
    pass


# ------------------------------------------------------------------ keys
_keys_lock = threading.Lock()


def load_keys():
    try:
        data = json.loads(KEYS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if k in ("tavily", "elevenlabs", "voice_id") and isinstance(v, str)}


def _write_keys(keys):
    KEYS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = KEYS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(keys), encoding="utf-8")
    os.replace(tmp, KEYS_FILE)


def save_keys(changes):
    """changes: {"tavily": key, "elevenlabs": key}. An empty key removes it. Returns keys_public()."""
    if not isinstance(changes, dict):
        raise AssistantError("Bad request.")
    with _keys_lock:
        keys = load_keys()
        for name, label in SERVICES.items():
            if name not in changes:
                continue
            value = changes[name]
            if not isinstance(value, str):
                raise AssistantError(f"Bad {label} key.")
            value = value.strip()
            if name == "elevenlabs":
                keys.pop("voice_id", None)  # a new account has its own voices
            if not value:
                keys.pop(name, None)
                continue
            if not KEY_RE.match(value):
                raise AssistantError(f"That does not look like a {label} key. Copy it again: it is one long word "
                                     "of letters and numbers, without spaces.")
            keys[name] = value
        _write_keys(keys)
    return keys_public()


def keys_public():
    """What the page may know: whether each key is saved, and its last 4 letters. Never the key itself."""
    keys = load_keys()
    out = {}
    for name in SERVICES:
        key = keys.get(name, "")
        out[name] = {"saved": bool(key), "end": key[-4:] if key else ""}
    return out


# ------------------------------------------------------------------ calling the two services
class _Rate:
    def __init__(self, most, seconds=60):
        self.most, self.seconds, self.times, self.lock = most, seconds, deque(), threading.Lock()

    def take(self):
        with self.lock:
            now = time.monotonic()
            while self.times and now - self.times[0] > self.seconds:
                self.times.popleft()
            if len(self.times) >= self.most:
                return False
            self.times.append(now)
            return True


_search_rate = _Rate(SEARCHES_PER_MINUTE)
_speech_rate = _Rate(SPEECHES_PER_MINUTE)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect could carry your key to another website: refuse it."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise AssistantError("The web service tried to send the request somewhere else, so it was stopped.")


_opener = urllib.request.build_opener(_NoRedirect)


def _call(service, url, body=None, headers=None, limit=MAX_REPLY_BYTES):
    """POST (or GET when body is None) to one of the two services. Returns (content type, bytes)."""
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="GET" if body is None else "POST",
                                 headers={"Content-Type": "application/json", "User-Agent": "CarrierMailer",
                                          **(headers or {})})
    try:
        with _opener.open(req, timeout=TIMEOUT) as r:
            raw = r.read(limit + 1)
            if len(raw) > limit:
                raise AssistantError(f"{SERVICES[service]} sent back far more than expected, so it was ignored.")
            return r.headers.get("Content-Type", ""), raw
    except urllib.error.HTTPError as e:
        code = e.code
        e.close()
        raise AssistantError(_http_problem(service, code)) from None


def _http_problem(service, code):
    name = SERVICES[service]
    if code in (401, 403):
        return f"Your {name} key was not accepted. Check it in Settings, under Chomu."
    if code in (402, 432, 433):
        what = "searches" if service == "tavily" else "voice letters"
        return f"Your {name} {what} for this month are used up. It starts again next month."
    if code == 429:
        return f"{name} is busy or you asked too often. Wait a minute and try again."
    return f"{name} had a problem (error {code}). Try again in a minute."


def _clean(text, most):
    text = CONTROL_RE.sub("", str(text or ""))
    text = " ".join(text.split())
    return text if len(text) <= most else text[:most - 1].rsplit(" ", 1)[0] + "…"


def _safe_url(url):
    url = str(url or "").strip()
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname or len(url) > 600 or CONTROL_RE.search(url):
        return None
    return url


def clean_question(text):
    text = " ".join(CONTROL_RE.sub("", str(text or "")).split())
    if len(text) < 2:
        raise AssistantError("Type or say a question first.")
    if len(text) > MAX_QUESTION:
        raise AssistantError(f"That is too long for one question. Keep it under {MAX_QUESTION} letters.")
    return text


def search(question):
    """{"answer": short written answer, "results": [{"title", "url", "site", "text"}]} from Tavily."""
    q = clean_question(question)
    key = load_keys().get("tavily")
    if not key:
        raise NeedsKey("To search the web I need your free Tavily key. Add it in Settings, under Chomu.")
    if not _search_rate.take():
        raise AssistantError("That is a lot of searches in one minute. Wait a moment and ask again.")
    _, raw = _call("tavily", TAVILY_URL, {"query": q, "search_depth": "basic", "include_answer": "basic",
                                          "max_results": 5, "topic": "general"},
                   {"Authorization": "Bearer " + key})
    try:
        d = json.loads(raw)
    except ValueError:
        raise AssistantError("Tavily sent back something unreadable. Try again in a minute.") from None
    results = []
    for r in (d.get("results") or [])[:5] if isinstance(d, dict) else []:
        url = _safe_url(r.get("url")) if isinstance(r, dict) else None
        if not url:
            continue
        site = (urllib.parse.urlsplit(url).hostname or "").removeprefix("www.")
        results.append({"title": _clean(r.get("title"), 160) or site, "url": url, "site": site,
                        "text": _clean(r.get("content"), 400)})
    return {"answer": _clean(d.get("answer") if isinstance(d, dict) else "", 1200), "results": results}


def _voice_id(key):
    keys = load_keys()
    if VOICE_ID_RE.match(keys.get("voice_id", "")):
        return keys["voice_id"]
    _, raw = _call("elevenlabs", f"{ELEVEN_URL}/v2/voices?voice_type=default&page_size=30", None, {"xi-api-key": key})
    try:
        voices = json.loads(raw).get("voices") or []
    except (ValueError, AttributeError):
        voices = []
    ids = [v.get("voice_id", "") for v in voices if isinstance(v, dict)]
    ids = [i for i in ids if VOICE_ID_RE.match(i)]
    if not ids:
        raise AssistantError("Your ElevenLabs account has no voice to use yet. Add one on elevenlabs.io.")
    with _keys_lock:
        keys = load_keys()
        if keys.get("elevenlabs") == key:
            keys["voice_id"] = ids[0]
            _write_keys(keys)
    return ids[0]


def speak(text):
    """The text as speech from ElevenLabs: base64 MP3."""
    key = load_keys().get("elevenlabs")
    if not key:
        raise NeedsKey("No ElevenLabs key is saved.")
    text = _clean(text, MAX_SPOKEN)
    if not text:
        raise AssistantError("Nothing to say.")
    if not _speech_rate.take():
        raise AssistantError("Too much talking in one minute. Wait a moment.")
    url = f"{ELEVEN_URL}/v1/text-to-speech/{_voice_id(key)}?output_format=mp3_44100_128"
    head = {"xi-api-key": key, "Accept": "audio/mpeg"}
    try:
        ctype, audio = _call("elevenlabs", url, {"text": text, "model_id": ELEVEN_MODEL}, head, MAX_AUDIO_BYTES)
    except AssistantError as e:
        if "error 4" not in str(e):  # 400/422: that model may not be offered; try the account's default one
            raise
        ctype, audio = _call("elevenlabs", url, {"text": text}, head, MAX_AUDIO_BYTES)
    if not ctype.startswith("audio/") or not audio:
        raise AssistantError("ElevenLabs did not send back sound. Try again in a minute.")
    return base64.b64encode(audio).decode("ascii")


# ------------------------------------------------------------------ understanding what you say
PAGES = {  # words you might use -> page
    "send": ("send", "send emails", "send email", "send page", "sending", "compose", "new email"),
    "history": ("history", "sent emails", "past sends", "campaigns", "log", "send log"),
    "templates": ("templates", "template", "signature", "templates and signature", "my signature"),
    "list": ("carrier list", "carriers", "carrier emails", "carrier", "list of carriers"),
    "customers": ("customer list", "customers", "customer", "customer emails", "list of customers"),
    "unsub": ("bounced", "bounces", "do not email", "do-not-email", "bounced and do not email", "unsubscribes",
              "unsubscribed", "stop list"),
    "settings": ("settings", "setting", "limits", "options", "preferences"),
}
PAGE_NAMES = {"send": "Send emails", "history": "History", "templates": "Templates & signature",
              "list": "Carrier list", "customers": "Customer list", "unsub": "Bounced & do-not-email",
              "settings": "Settings"}
NAME = "Chomu"
FILLER_RE = re.compile(r"^(?:(?:(?:hey|hi|hello|ok|okay|yo)\s+)?(?:assistant|carrier mailer|chomu)\b[,.!]?\s*|please\s+|can you\s+"
                       r"|could you\s+"
                       r"|would you\s+|will you\s+|i want to\s+|i'd like to\s+|let's\s+)+", re.I)
HELP = ("I'm Chomu. Say \"Chomu\" and then your question, or press the microphone. You can ask me about any company, and I'll search the web, for example: \"Who is the owner of ABC "
        "Trucking?\" or \"What's the MC number of XYZ Logistics?\". I can also open a page, like \"open the "
        "carrier list\", and tell you how many emails went out today, how a send is going, or how many carriers "
        "a port has. I never send or stop emails myself: that stays on the buttons.")
ACTION_RE = re.compile(r"^(?:send|resend|start sending|start the send|pause|unpause|resume|continue sending"
                       r"|continue the send|stop sending|stop the send|cancel the send|delete|remove|unsubscribe"
                       r"|add .* to the do.not.email"
                       r"|(?:e-?mail|mail|blast|message)(?! (?:address|addresses|id|ids|of|for|contact|format|domain)\b))\b",
                       re.I)
QUIET_RE = re.compile(r"^(?:stop|stop talking|be quiet|quiet|shut up|never mind|nevermind|cancel|enough|ok stop|"
                      r"that's all|that is all|thanks that's all)$", re.I)


def _norm(s):
    return re.sub(r"[^a-z0-9 ]+", " ", s.lower()).split()


def _page_for(words):
    target = " ".join(w for w in words if w not in ("the", "my", "a", "page", "tab", "screen", "please", "to", "of"))
    for tab, names in PAGES.items():
        if target in names:
            return tab
    return None


def _count_words(n, one, many):
    return f"{n:,} {one if n == 1 else many}"


def answer(text, facts):
    """What to say back, and maybe a page to open: {"say", "kind", "go"?, "answer"?, "results"?, "need_key"?}.
    facts: an object with first_name(), today() -> (sent, cap), jobs() -> {lane: job}, ports() -> [{name, count}],
    total() -> carrier addresses."""
    try:
        q = clean_question(text)
    except AssistantError as e:
        return {"say": str(e), "kind": "problem"}
    plain = FILLER_RE.sub("", q.strip().rstrip("?!.").strip())
    low = plain.lower()
    words = _norm(plain)
    if QUIET_RE.match(low):
        return {"say": "", "kind": "quiet"}
    if not words:  # just "Chomu"
        return {"say": "Yes? What would you like to know?", "kind": "chat"}
    if re.search(r"\b(?:what(?:'s| is) your name|who are you|what are you|your name)\b", low):
        return {"say": "I'm Chomu, your Carrier Mailer helper! Ask me about any company and I'll look it up for you.",
                "kind": "chat"}
    if re.match(r"^(?:hi|hello|hey|hiya|good (?:morning|afternoon|evening))\b", low) and len(words) <= 4:
        name = facts.first_name()
        return {"say": f"Hi{' ' + name if name else ''}! I'm Chomu. What would you like to know? You can ask me "
                       "about any company.", "kind": "chat"}
    if re.match(r"^(?:thanks|thank you|thx|cheers|great thanks)\b", low) and len(words) <= 5:
        return {"say": "You're welcome. Just ask if you need anything else.", "kind": "chat"}
    if re.search(r"\b(?:help|what can you do|what can i (?:say|ask)|how do i use you)\b", low):
        return {"say": HELP, "kind": "help"}

    stats = _stats(low, words, facts)
    if stats:
        return stats

    if re.match(r"^(?:delete|remove|unsubscribe|add .* to the do.not.email)\b", low):
        return {"say": "I don't delete or change anything myself, so nothing is lost by accident. Do it on the page "
                       "itself: say \"open the carrier list\", for example.", "kind": "refused"}
    if ACTION_RE.match(low) or re.search(r"\b(?:send|email) (?:it|them|this|that|the email|an email|emails) to\b", low):
        return {"say": "I don't send, pause or stop emails myself, so nothing can go out by accident. I've opened the "
                       "Send emails page for you: choose who gets it, press Preview, then send from there.",
                "kind": "refused", "go": "send"}

    m = re.match(r"^(?:open|go to|go back to|show|show me|take me to|switch to|bring up|let me see)\s+(.+)$", low)
    if m:
        tab = _page_for(_norm(m.group(1)))
        if tab:
            return {"say": f"Here's the {PAGE_NAMES[tab]} page.", "kind": "go", "go": tab}

    try:
        found = search(plain)
    except NeedsKey as e:
        return {"say": str(e), "kind": "problem", "need_key": "tavily"}
    except AssistantError as e:
        return {"say": str(e), "kind": "problem"}
    except Exception as e:  # noqa: BLE001 - no internet and the like: say so in plain words
        problem = mailer.network_problem(e)
        if not problem:
            raise
        return {"say": problem, "kind": "problem"}
    if found["answer"]:
        say = found["answer"]
    elif found["results"]:
        first = found["results"][0]
        say = f"Here's what I found on {first['site']}: {first['text'] or first['title']}"
    else:
        say = "I couldn't find anything on that. Try asking another way."
    return {"say": say, "kind": "search", "answer": found["answer"], "results": found["results"]}


def _stats(low, words, facts):
    if ("today" in words and re.search(r"\b(?:sent|went out|gone out|emails?|send)\b", low)
            and not re.match(r"^(?:send|email|mail)\b", low)):
        sent, cap = facts.today()
        return {"say": f"{_count_words(sent, 'email', 'emails')} went out today, out of your daily limit of {cap:,}.",
                "kind": "stats"}
    if re.search(r"\b(?:how(?:'s| is| are)? (?:the |my )?(?:send|sending|emails? going)|(?:send|sending) status"
                  r"|status of (?:the |my )?(?:send|sending|emails)|progress of (?:the |my )?send"
                  r"|is (?:it|anything|something) (?:still )?sending|are (?:the |my )?emails (?:still )?going)\b", low):
        jobs = facts.jobs() or {}
        parts = []
        for lane, j in jobs.items():
            done = j.get("sent", 0)
            total = j.get("total", 0)
            if j.get("running"):
                state = "paused" if j.get("paused") else "going"
                parts.append(f"the send to {lane} is {state}: {done:,} of {total:,} sent")
            elif j.get("resumable"):
                parts.append(f"the send to {lane} was cut off with {max(total - done, 0):,} left; press Continue "
                             "sending on the Send page")
        if not parts:
            return {"say": "No send is going right now.", "kind": "stats"}
        text = "; ".join(parts)
        return {"say": text[0].upper() + text[1:] + ".", "kind": "stats", "go": "send"}
    m = re.search(r"\bhow many (?:carriers?|carrier emails?|carrier addresses|addresses)\b"
                  r"(?:.*?\b(?:in|at|for|from|near) (?:the )?(?:port of )?(.+)|.*)$", low)
    if m:
        try:
            ports = facts.ports()
        except mailer.UserError as e:
            return {"say": str(e), "kind": "problem"}
        where = (m.group(1) or "").strip()
        if not where:
            return {"say": f"Your carrier list has {_count_words(facts.total(), 'address', 'addresses')} in "
                           f"{_count_words(len(ports), 'port', 'ports')}.", "kind": "stats"}
        want = " ".join(_norm(where.removesuffix(" port")))
        hits = [p for p in ports if want and want in " ".join(_norm(p["name"]))]
        if not hits:
            return {"say": f"I couldn't find a port called {where} in your carrier list.", "kind": "stats"}
        said = "; ".join(f"{p['name']} has {_count_words(p['count'], 'carrier address', 'carrier addresses')}"
                         for p in hits[:3])
        more = f", and {len(hits) - 3} more ports match" if len(hits) > 3 else ""
        return {"say": said + more + ".", "kind": "stats"}
    return None
