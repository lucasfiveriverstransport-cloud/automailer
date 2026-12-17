"""Chomu, Carrier Mailer's assistant: answers what you type or say, searches the web (Tavily, read out loud) and
opens normal Google searches in your browser. His voice is one of the free natural voices built into Edge, played by
the page itself, so nothing he says is sent anywhere.

He also takes commands ("send the rate request to carriers in Houston", "pause the send"). Nothing here sends:
answer() only works out what was asked, and the page then does it with its own buttons. A send, continuing one,
stopping one, a test email and the do-not-email list each ask you on the screen first, and the program itself
refuses a send that was not confirmed there (confirm_count). Only pausing happens straight away.

The Tavily key is kept outside the Carrier Mailer folder (next to the sign-in file), so it is never copied with the
program or uploaded to GitHub, and the page is only ever told whether it is saved and its last 4 letters.
"""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from collections import deque
from pathlib import Path

import chomu_lang
import mailer

KEYS_FILE = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "carrier-mailer" / "assistant_keys.json"
TAVILY_URL = "https://api.tavily.com/search"
SEARCHES_PER_MINUTE = 20  # a stuck microphone or a loop cannot use up the free searches
MAX_QUESTION = 300
MAX_REPLY_BYTES = 2_000_000
TIMEOUT = 25

KEY_RE = re.compile(r"^[A-Za-z0-9_\-]{16,200}$")
CONTROL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069]")  # hidden and direction-flipping letters
SERVICES = {"tavily": "Tavily"}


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
    return {k: v for k, v in data.items() if k in SERVICES and isinstance(v, str)}


def _write_keys(keys):
    KEYS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = KEYS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(keys), encoding="utf-8")
    os.replace(tmp, KEYS_FILE)


def save_keys(changes):
    """changes: {"tavily": key}. An empty key removes it. Returns keys_public()."""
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


# ------------------------------------------------------------------ calling the search service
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


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect could carry your key to another website: refuse it."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise AssistantError("The web service tried to send the request somewhere else, so it was stopped.")


_opener = urllib.request.build_opener(_NoRedirect)


def _call(service, url, body=None, headers=None, limit=MAX_REPLY_BYTES):
    """POST (or GET when body is None) to the service. Returns (content type, bytes)."""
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
        return f"Your {name} searches for this month are used up. It starts again next month."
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
HELP_SHORT = ("Ask me about any company, or tell me what to do, like: send the rate request to carriers in Houston. "
              "I set it up, and you press Send on the screen.")
HELP = ("I'm Chomu. Say \"Chomu\" and then what you want, or press the microphone.\n\n"
        "Ask about any company and I'll search the web: \"Who owns ABC Trucking?\". Say \"google ABC Trucking\" "
        "and I open normal Google results in your browser.\n\n"
        "Tell me what to do: \"send the rate request to carriers in Houston\", \"email all customers\", \"follow up "
        "on the last send\", \"send me a test\", \"pause the send\", \"continue sending\", \"stop the send\", "
        "\"add john@abc.com to the do-not-email list\", \"add carrier john@abc.com to Houston\", \"add customer "
        "jane@xyz.com to Importers\", \"check for bounces\", \"open the carrier list\".\n\n"
        "I fill everything in and show you the numbers. Before any email goes out, a box on the screen asks you, "
        "and only your click starts it. Pausing happens straight away.")
ACTION_RE = re.compile(r"^(?:send|resend|start sending|start the send|pause|unpause|resume|continue sending"
                       r"|continue the send|stop sending|stop the send|cancel the send|delete|remove|unsubscribe"
                       r"|add .* to the do.not.email"
                       r"|(?:e-?mail|mail|blast|message)(?! (?:address|addresses|id|ids|of|for|contact|format|domain)\b))\b",
                       re.I)
QUIET_RE = re.compile(r"^(?:stop|stop talking|be quiet|quiet|shut up|never mind|nevermind|cancel|enough|ok stop|"
                      r"hold on|wait|wait a (?:moment|minute|second|sec)|one (?:moment|minute|second|sec)|just a (?:moment|minute|second|sec)|"
                      r"that's all|that is all|thanks that's all)$", re.I)


def _norm(s):
    return re.sub(r"[^a-z0-9 ]+", " ", s.lower()).split()


LOOKUP_RE = re.compile(r"\b(?:who|what|where|when|which|why|how|is|are|does|do|can|find|search|look|tell|info|information|"
                       r"details?|mc|dot|phone|number|address|owner|website|contact|reviews?|rates?|price|weather)\b"
                       r"|\b(?:inc|llc|ltd|corp|co|logistics|trucking|transport|freight|shipping|lines|express)\b")


def _page_for(words):
    target = " ".join(w for w in words if w not in ("the", "my", "a", "page", "tab", "screen", "please", "to", "of"))
    for tab, names in PAGES.items():
        if target in names:
            return tab
    return None


def _count_words(n, one, many):
    return f"{n:,} {one if n == 1 else many}"


def answer(text, facts, last="", spoken=False, lang="en"):
    """What to say back, and maybe something for the page to do: {"say", "kind", "speak"?, "go"?, "action"?,
    "answer"?, "results"?, "google"?, "need_key"?, "lang"}. kind "do" carries an action for the page to carry out
    with its own buttons and confirmations (nothing here sends). last: the question before, for "google it".
    spoken: heard through the microphone, where a word or two is usually chatter rather than something to look up.
    lang: the language Chomu speaks, "en", "hi" (Hindi) or "pa" (Punjabi); Hindi or Punjabi words are understood
    whatever it is, and the reply comes in the language you used.
    facts: an object with first_name(), today() -> (sent, cap), jobs() -> {lane: job}, ports() -> [{name, count}],
    total() -> carrier addresses, groups() -> [{name, count}], templates() -> [names]."""
    lang = lang if lang in chomu_lang.LANGS else "en"
    try:
        q = clean_question(text)
    except AssistantError as e:
        return chomu_lang.translate_reply({"say": str(e), "kind": "problem"}, chomu_lang.reply_language(str(text or ""), lang))
    reply_lang = chomu_lang.reply_language(q, lang)
    switch = chomu_lang.language_switch(q)
    if switch:
        return chomu_lang.translate_reply({"say": chomu_lang.SWITCHED[switch], "kind": "do",
                                           "action": {"do": "language", "lang": switch}}, switch)
    if reply_lang == "en" and not chomu_lang.has_indic(q):  # English, or Hindi typed in English letters
        english = chomu_lang.to_english(q, facts) if chomu_lang.ROMAN_HINT_RE.search(q) else None
        return {**_answer(english or q, facts, last, spoken and not english), "lang": "en"}
    english = chomu_lang.to_english(q, facts) if chomu_lang.worth_translating(q) else None
    if english is not None:
        r = _answer(english or "chomu", facts, last, False)
    elif chomu_lang.has_indic(q):  # not a command: a question to look up, in the words you used
        r = _look_up(q, spoken and len(q.split()) < 2)
    else:
        r = _answer(q, facts, last, spoken)
    return chomu_lang.translate_reply(r, reply_lang)


def _answer(q, facts, last, spoken):
    plain = FILLER_RE.sub("", q.strip().rstrip("?!.").strip())
    low = plain.lower()
    words = _norm(plain)
    if QUIET_RE.match(low):
        return {"say": "", "kind": "quiet"}
    if not words:  # just "Chomu"
        return {"say": "Yes? What would you like to know?", "kind": "chat"}
    if re.search(r"\b(?:what(?:'s| is) your name|who are you|what are you|your name)\b", low):
        return {"say": "I'm Chomu, your Carrier Mailer helper! Ask me about any company, or tell me what to do, like "
                       "\"send the rate request to carriers in Houston\".", "kind": "chat"}
    if re.match(r"^(?:hi|hello|hey|hiya|good (?:morning|afternoon|evening))\b", low) and len(words) <= 4:
        name = facts.first_name()
        return {"say": f"Hi{' ' + name if name else ''}! I'm Chomu. What would you like to know? You can ask me "
                       "about any company.", "kind": "chat"}
    if re.match(r"^(?:thanks|thank you|thx|cheers|great thanks)\b", low) and len(words) <= 5:
        return {"say": "You're welcome. Just ask if you need anything else.", "kind": "chat"}
    if re.search(r"\b(?:help|what can you do|what can i (?:say|ask)|how do i use you)\b", low):
        return {"say": HELP, "kind": "help", "speak": HELP_SHORT}

    stats = _stats(low, words, facts)
    if stats:
        return stats

    g = _google_command(plain, low, last)
    if g:
        return g

    cmd = _command(plain, low, facts)
    if cmd:
        return cmd

    if re.match(r"^(?:delete|remove|erase|wipe|clear)\b", low):
        return {"say": "I don't delete anything, so nothing is lost by accident. Do that on the page itself: say "
                       "\"open the carrier list\", for example.", "kind": "refused"}
    if ACTION_RE.match(low) or re.search(r"\b(?:send|email) (?:it|them|this|that|the email|an email|emails) to\b", low):
        return {"say": "I can set that up for you. Say, for example: \"send the rate request to carriers in Houston\", "
                       "\"email all customers\" or \"follow up on the last send\".", "kind": "chat"}

    m = re.match(r"^(?:open|go to|go back to|show|show me|take me to|switch to|bring up|let me see)\s+(.+)$", low)
    if m:
        tab = _page_for(_norm(m.group(1)))
        if tab:
            return {"say": f"Here's the {PAGE_NAMES[tab]} page.", "kind": "go", "go": tab}

    return _look_up(plain, spoken and len(words) < 3 and not LOOKUP_RE.search(low))


def _look_up(plain, chatter=False):
    """A question for the web search; chatter: heard by the microphone, and too short to be one."""
    if chatter:  # "okay then", "yes": not something to look up
        return {"say": "Sorry, I didn't get that. Ask about a company, or say \"help\" to hear what I can do.", "kind": "chat"}
    try:
        found = search(plain)
    except AssistantError as e:  # no key, used up, busy...: open Google instead
        return _google_instead(plain, str(e), need_key=isinstance(e, NeedsKey))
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
        say = "I couldn't find anything on that. Try asking another way, or say \"google it\"."
    return {"say": say, "kind": "search", "answer": found["answer"], "results": found["results"],
            "google": google_link(plain), "topic": plain}


# ------------------------------------------------------------------ Google
# Normal Google search: the results page opens in your browser, like typing it into Google yourself. Google offers
# no search service for new users any more (its search API closes on 1 January 2027), so Chomu cannot read
# Google's results out loud; spoken answers come from Tavily.
GOOGLE_URL = "https://www.google.com/search?q="
_google_rate = _Rate(10)


def google_link(question):
    return GOOGLE_URL + urllib.parse.quote_plus(" ".join(str(question).split())[:MAX_QUESTION])


def open_url(url):
    """Opens a Google results page in your normal browser. Only ever given google_link() addresses."""
    webbrowser.open(url, new=2)


def google(question):
    q = clean_question(question)
    if not _google_rate.take():
        raise AssistantError("That is a lot of Google searches in one minute. Wait a moment and ask again.")
    url = google_link(q)
    assert url.startswith(GOOGLE_URL)
    open_url(url)
    return url


def _google_instead(question, why, need_key=False):
    try:
        url = google(question)
    except AssistantError as e:
        return {"say": str(e), "kind": "problem"}
    tip = (" For answers I can read out to you, add the free Tavily key in Settings, under Chomu." if need_key
           else f" ({why})")
    return {"say": "I've opened Google for that in your browser." + tip, "speak": "I've opened Google for that.",
            "kind": "google", "google": url, "topic": question, **({"need_key": "tavily"} if need_key else {})}


GOOGLE_RE = re.compile(r"^(?:google(?:\s+search)?(?:\s+for)?|(?:search|look)\s+(?:on\s+|in\s+|with\s+)?google\s*(?:for)?"
                       r"|open\s+google\s+(?:for|with)|google\s+it|google\s+that)(?:\s+(?P<q>.*))?$"
                       r"|^(?:search(?:\s+for)?|look\s+up|find|check)\s+(?P<q2>.+?)\s+(?:on|in|with|using)\s+google$")


def _google_command(plain, low, last):
    m = GOOGLE_RE.match(low)
    if not m:
        return None
    start = m.start("q") if m.group("q") is not None else m.start("q2") if m.group("q2") is not None else -1
    what = plain[start:start + len(m.group("q") or m.group("q2") or "")].strip() if start >= 0 else ""
    if what.lower() in ("", "it", "that", "this", "them"):
        what = FILLER_RE.sub("", " ".join(str(last or "").split())).rstrip("?!.")
    if len(what) < 2:
        return {"say": "What should I search Google for? Say, for example, \"google ABC Trucking\".", "kind": "chat"}
    try:
        url = google(what)
    except AssistantError as e:
        return {"say": str(e), "kind": "problem"}
    return {"say": f"I've opened Google for \"{what}\" in your browser.", "speak": "Okay! I've opened Google for that.",
            "kind": "google", "google": url}


# ------------------------------------------------------------------ doing things in Carrier Mailer
# Chomu only works out what you asked for. The page then does it with its own buttons, so the same checks apply as
# when you click: a send, continuing one, stopping one, a test email and the do-not-email list each ask you on the
# screen first, and the program refuses a send that was not confirmed there.
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
VERB_RE = re.compile(r"^(?P<verb>send|e-?mail|mail|set up|setup|prepare|get ready|start|make|create|do)\b\s*"
                     r"(?:(?:a|an|the|my|new|out)\s+)*(?P<rest>.*)$")
PREVIEW_RE = re.compile(r"^(?:preview|show (?:me )?(?:the )?preview|check (?:it|the send|the email)|let me see (?:it|the preview)"
                        r"|(?:show|open) (?:me )?the email)$")
SEND_NOW_RE = re.compile(r"^(?:send(?: it| this| that| them| the emails?| now| it now| the send| it out)?"
                         r"|go ahead(?: and send(?: it)?)?|start (?:the )?(?:send|sending)|ok send it|yes send it)$")
TEST_RE = re.compile(r"^(?:(?:send|e-?mail|mail)\s+(?:me\s+)?(?:a\s+)?test\b.*|(?:do|run)\s+(?:a\s+)?test(?: send| email)?)$")
PAUSE_RE = re.compile(r"^pause\b(?!.*\b(?:music|video)\b)|^put (?:the |my )?(?:\w+ )?(?:send|sending|emails?)\b.* on hold")
STOP_RE = re.compile(r"^(?:stop|cancel|end|abort)\s+(?:(?:the|my|all|this|that)\s+)*(?:(?:carriers?|customers?)\s+)?"
                     r"(?:send|sending|emails?|emailing|campaign|mailing)\b")
CONTINUE_RE = re.compile(r"^(?:continue|resume|unpause|carry on)(?:\s+(?:the|my|sending|send|emails?|emailing|"
                         r"carriers?|customers?|carrier|customer|with|to|it))*$")
UNSUB_RE = re.compile(r"^(?:add|put)\s+(?P<a>.+?)\s+(?:to|on)\s+(?:the\s+)?do.?not.?(?:e-?mail|contact)(?:\s+list)?$"
                      r"|^unsubscribe\s+(?P<b>.+)$|^(?:never|don't|do not)\s+(?:e-?mail|contact)\s+(?P<c>.+?)(?:\s+again)?$")
ADD_RE = re.compile(r"^add\s+(?:a\s+|the\s+|new\s+|one\s+)*(?P<who>carrier|customer)\s+(?P<e>.+?)\s+(?:to|in|into|for)\s+"
                    r"(?:the\s+)?(?P<w>.+?)(?:\s+(?:port|group|list))?$"
                    r"|^add\s+(?P<e2>.+?)\s+(?:as\s+)?(?:a\s+|the\s+|new\s+)*(?P<who2>carrier|customer)\s+(?:to|in|into|for)\s+"
                    r"(?:the\s+)?(?P<w2>.+?)(?:\s+(?:port|group|list))?$")
TEMPLATE_RE = re.compile(r"^(?:edit|open|change|show(?: me)?)\s+(?:the\s+|my\s+)?(?P<t>.+?)\s+template$")
BOUNCE_RE = re.compile(r"^(?:check|look)\s+(?:for\s+|the\s+|my\s+)*(?:bounces|bounced emails|bounce notices|replies|bounced)\b")
LAST_RE = re.compile(r"\s*,?\s*(?:with|using|use)\s+(?:the\s+)?(?:last|same|previous)\s+(?:shipment|details|shipment details)"
                     r"(?:\s+(?:as\s+)?(?:last time|again|before))?")
WHEN_WORDS_RE = re.compile(r"\s+(?:today|now|please|right now|for me|again)$")


def _lane(low):
    c, u = bool(re.search(r"\bcarriers?\b", low)), bool(re.search(r"\bcustomers?\b", low))
    return "carriers" if c and not u else "customers" if u and not c else None


def _spoken_email(s):
    s = re.sub(r"\s+(?:at)\s+", "@", " " + s.strip() + " ")
    s = re.sub(r"\s+(?:dot)\s+", ".", s)
    s = re.sub(r"\s*([@.])\s*", r"\1", s)
    m = EMAIL_RE.search(s)
    return m.group(0).lower() if m else ""


def _template_for(phrase, names):
    want = " ".join(w for w in _norm(phrase) if w not in ("email", "emails", "template", "mail", "message", "the", "it",
                                                          "this", "that", "them", "one", "same"))
    if not want:
        return None, ""
    exact = [n for n in names if " ".join(_norm(n.replace("_", " "))) == want]
    if exact:
        return exact[0], want
    near = [n for n in names if want in " ".join(_norm(n.replace("_", " ")))]
    return (near[0] if len(near) == 1 else None), want


def _pick(where, items):
    """Ports or customer groups whose name fits what was said: the exact one, else all that contain it."""
    want = " ".join(_norm(re.sub(r"\s+port$", "", where)))
    if not want:
        return []
    names = [(" ".join(_norm(i["name"])), i) for i in items]
    exact = [i for n, i in names if n == want or n.split(" ")[0] == want and len(want) > 2]
    if len(exact) == 1:
        return exact
    return [i for n, i in names if want in n]


def _label(name):
    return name.replace("_", " ").capitalize()


def _command(plain, low, facts):
    if PREVIEW_RE.match(low):
        return {"say": "Here's the preview. Nothing is sent yet.", "kind": "do", "action": {"do": "preview"}, "go": "send"}
    if SEND_NOW_RE.match(low):
        return {"say": "Okay, let me check it first.", "kind": "do", "action": {"do": "send"}, "go": "send"}
    if TEST_RE.match(low):
        return {"say": "Okay, a test email to you.", "kind": "do", "action": {"do": "test"}, "go": "send"}
    m = UNSUB_RE.match(low)
    if m:
        email = _spoken_email(m.group("a") or m.group("b") or m.group("c") or "")
        if not email:
            return {"say": "Which email address? Say or type it, like john@abc.com.", "kind": "chat"}
        return {"say": "Okay.", "kind": "do", "action": {"do": "unsub", "email": email}}
    m = ADD_RE.match(low)
    if m:
        return _add_one(m.group("who") or m.group("who2"), m.group("e") or m.group("e2"), m.group("w") or m.group("w2"), facts)
    if re.match(r"^add\s+(?:a\s+|the\s+|new\s+|one\s+)*(?:carrier|customer)s?\b", low):
        return {"say": "Tell me the email address and where it goes, like \"add carrier john at abc dot com to Houston\".",
                "kind": "chat"}
    if PAUSE_RE.match(low):
        return {"say": "Okay, pausing.", "kind": "do", "action": {"do": "pause", "lane": _lane(low)}}
    if STOP_RE.match(low):
        return {"say": "Okay.", "kind": "do", "action": {"do": "stop", "lane": _lane(low)}}
    if CONTINUE_RE.match(low):
        return {"say": "Okay.", "kind": "do", "action": {"do": "continue", "lane": _lane(low)}}
    if BOUNCE_RE.match(low):
        return {"say": "Checking your mailbox for bounces and replies.", "kind": "do", "action": {"do": "check_bounces"},
                "go": "unsub"}
    m = TEMPLATE_RE.match(low)
    if m:
        name, want = _template_for(m.group("t"), facts.templates())
        if name:
            return {"say": f"Here's the {_label(name)} template.", "kind": "do", "action": {"do": "template", "name": name},
                    "go": "templates"}
        if want:
            return {"say": f"I couldn't find a template called {want}. Your templates: "
                           f"{', '.join(_label(n) for n in facts.templates())}.", "kind": "chat"}
    if re.match(r"^(?:send |do |make |set up |start )?(?:a )?follow.?up\b", low):
        return {"say": "Okay! Setting up a follow-up of your last send.",
                "kind": "do", "action": {"do": "setup", "audience": "follow_up", "send": True}, "go": "send"}
    return _setup(plain, low, facts)


def _add_one(who, said_email, where, facts):
    """ "add carrier john@abc.com to Houston", "add customer john at abc dot com to Importers": only to a port or
    group that already exists, so a misheard name never makes a new one. The page asks you before it is added."""
    email = _spoken_email(said_email)
    if not email:
        return {"say": "Which email address? Say it like john at abc dot com, or type it.", "kind": "chat"}
    items = facts.ports() if who == "carrier" else facts.groups()
    kind = "port" if who == "carrier" else "customer group"
    hits = _pick(where, items)
    if not hits:
        return {"say": f"I couldn't find a {kind} called {where}. To start a new one, add it on the "
                       f"{'Carrier' if who == 'carrier' else 'Customer'} list page.", "kind": "chat"}
    if len(hits) > 1:
        return {"say": f"Which {kind}: {', '.join(h['name'] for h in hits[:5])}?", "kind": "chat"}
    name = hits[0]["name"]
    action = {"do": "add_carrier", "email": email, "port": name} if who == "carrier" else \
        {"do": "add_customer", "email": email, "group": name}
    return {"say": "Okay.", "kind": "do", "action": action}


def _setup(plain, low, facts):
    """ "send the rate request to carriers in Houston", "email all customers", "prepare the customer intro for the
    Companies customers"... -> fill in the Send page, preview, and (for "send") ask you on the screen."""
    last = bool(LAST_RE.search(low))
    m = VERB_RE.match(WHEN_WORDS_RE.sub("", LAST_RE.sub("", low)).strip())
    if not m:
        return None
    rest = m.group("rest")
    auds = list(re.finditer(r"\b(?P<a>carriers?|customers?)\b", rest))  # the last one: "the customer intro to customers"
    if not auds:
        return None
    aud = auds[-1]
    send = m.group("verb") not in ("set up", "setup", "prepare", "get ready", "make", "create")
    audience = "carriers" if aud.group("a").startswith("carrier") else "customers"
    before, after = rest[:aud.start()], rest[aud.end():]
    # the template: what comes before "to"/"for" ahead of the audience ("the rate request to ...")
    split = re.search(r"\b(?:to|for)\b(?!.*\b(?:to|for)\b)", before)
    tpl_part = before[:split.start()] if split else ""
    near = (before[split.end():] if split else before).strip()  # "Houston" in "to Houston carriers"
    template = None
    if tpl_part.strip():
        template, want = _template_for(tpl_part, facts.templates())
        if not template and want:
            return {"say": f"I couldn't find a template called {want}. Your templates: "
                           f"{', '.join(_label(n) for n in facts.templates())}.", "kind": "chat"}
    w = re.search(r"\b(?:in|at|for|from|near|of)\s+(?:the\s+)?(?:port\s+of\s+)?(?P<w>.+)$", after)
    # anything else after it must be a port or group too ("customers ABC Logistics" is not one, and is not "all")
    where = (w.group("w") if w else after).strip()
    if not where:
        where = re.sub(r"^(?:all|the|my|every)\s+|\b(?:all|the|my)\b", "", near).strip()
    what = f"the {_label(template)} email" if template else "the email"
    if audience == "carriers":
        ports = facts.ports()
        if not where:
            return {"say": "Which port should it go to? Say, for example: send the rate request to carriers in Houston.",
                    "kind": "do", "action": {"do": "setup", "audience": "carriers", "template": template, "send": False},
                    "go": "send"}
        hits = _pick(where, ports)
        if not hits:
            return {"say": f"I couldn't find a port called {where} in your carrier list.", "kind": "chat"}
        if len(hits) > 1:
            return {"say": f"Which port: {', '.join(p['name'] for p in hits[:5])}?", "kind": "chat"}
        port = hits[0]["name"]
        return {"say": f"Okay! Setting up {what} to carriers at {port}.",
                "kind": "do", "go": "send",
                "action": {"do": "setup", "audience": "carriers", "port": port, "template": template, "send": send,
                       "last": last}}
    groups = facts.groups()
    if not groups:
        return {"say": "You have no customers yet. Add them on the Customer list page.", "kind": "chat", "go": "customers"}
    if not where or re.fullmatch(r"(?:all|every(?:one|body)?|all groups|all of them)", where):
        chosen = [g["name"] for g in groups]
    else:
        hits = _pick(where, groups)
        if not hits:
            return {"say": f"I couldn't find a customer group called {where}. Your groups: "
                           f"{', '.join(g['name'] for g in groups[:8])}.", "kind": "chat"}
        chosen = [g["name"] for g in hits]
    who = "all your customers" if len(chosen) == len(groups) else f"customers in {', '.join(chosen)}"
    return {"say": f"Okay! Setting up {what} to {who}.",
            "kind": "do", "go": "send",
            "action": {"do": "setup", "audience": "customers", "groups": chosen, "template": template, "send": send,
                       "last": last}}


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
