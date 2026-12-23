"""Chomu, Carrier Mailer's assistant: answers what you type or say, chats ("how are you?", chomu_chat.py, answered on
this computer), looks up company questions (Tavily, free, read out loud, if its key is saved) and opens normal Google
searches in your browser when you ask him to search, always in English. His voice is one of the free natural voices
built into Edge, played by the page itself, so nothing he says is sent anywhere. Nothing here costs money.

He also takes commands ("send the rate request to carriers in Houston", "pause the send"). Nothing here sends:
answer() only works out what was asked, and the page then does it with its own buttons. A send, continuing one,
stopping one, a test email and the do-not-email list each ask you on the screen first, and the program itself
refuses a send that was not confirmed there (confirm_count). Only pausing happens straight away.

The Tavily key is kept outside the Carrier Mailer folder (next to the sign-in file), so it is never copied with the
program or uploaded to GitHub, and the page is only ever told whether it is saved and its last 4 letters.
"""
import json
from datetime import datetime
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

import chomu_brain
import chomu_chat
import chomu_tools
import chomu_details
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
SERVICES = {"tavily": "Tavily", "nvidia": "NVIDIA", "openrouter": "OpenRouter", "google": "Google AI Studio"}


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


def english(question):
    """What to look up, in English (Google and Tavily are always asked in English)."""
    return chomu_lang.search_english(question, spell=chomu_details.english_letters) or question


def has_search_key():
    return bool(load_keys().get("tavily"))


def search(question):
    """{"answer": short written answer, "results": [{"title", "url", "site", "text"}]} from Tavily."""
    q = english(clean_question(question))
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
HELP_SHORT = ("Chat with me, ask me about any company, or tell me what to do, like: send the rate request to carriers in Houston. "
              "I set it up, and you press Send on the screen.")
HELP = ("I'm Chomu. Say \"Chomu\" and then what you want, or press the microphone.\n\n"
        "Chat with me: \"how are you?\", \"tell me a joke\". Ask about any company: \"Who owns ABC Trucking?\". "
        "Say \"search ABC Trucking\" and I open Google in your browser, in English.\n\n"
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


def answer(text, facts, last="", spoken=False, lang="en", pending=None, history=None, **_ignored):
    """What to say back, and maybe something for the page to do: {"say", "kind", "speak"?, "go"?, "action"?,
    "answer"?, "results"?, "google"?, "need_key"?, "lang"}. kind "do" carries an action for the page to carry out
    with its own buttons and confirmations (nothing here sends). last: the question before, for "google it".
    spoken: heard through the microphone, where a word or two is usually chatter rather than something to look up.
    lang: the language Chomu speaks, "en", "hi" (Hindi) or "pa" (Punjabi); Hindi or Punjabi words are understood
    whatever it is, and the reply comes in the language you used.
    history: the conversation so far ([{"who": "me" (Chomu) or "you", "text"}]), for the free AI brain.
    pending: the Send page's question waiting for an answer ({"fields", "missing", "field", "send"}: "What's the
    delivery?"), so "Atlanta Georgia 30336" goes in the Delivery box.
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
    pending = _pending(pending)
    if pending:
        r = _answer_pending(q, pending)
        if r:
            return chomu_lang.translate_reply(r, reply_lang)
    r = _details_command(q)
    if r:
        return chomu_lang.translate_reply(r, reply_lang)
    r = chomu_chat.reply(q, reply_lang, facts)  # "how are you?": he answers himself, for free
    if r:
        return r
    head, details = _split_details(q)
    if reply_lang == "en" and not chomu_lang.has_indic(head):  # English, or Hindi typed in English letters
        english = chomu_lang.to_english(head, facts) if chomu_lang.ROMAN_HINT_RE.search(head) else None
        r = _answer(english or head, facts, last, spoken and not english)
    else:
        english = chomu_lang.to_english(head, facts) if chomu_lang.worth_translating(head) else None
        if english is not None:
            r = _answer(english or "chomu", facts, last, False)
        elif chomu_lang.has_indic(head):  # not a command: a question to look up, in the words you used
            if _sounds_like_command(head):
                r = {"say": NOT_A_COMMAND, "kind": "chat", "fallback": True}
            else:
                r = _not_understood(head, spoken and len(head.split()) < 2, question=True)
        else:
            r = _answer(head, facts, last, spoken)
    if r.get("say") == SEARCH_OFFER and FACT_RE.search(q):
        pass  # who owns / who runs / phone / address...: the web didn't answer, and a small AI would guess, so he says so
    elif (r.get("fallback") or r.get("say") == SEARCH_OFFER) and not details:
        smart = _ask_brain(q, history, reply_lang, facts, last)
        if smart:
            return smart
    if r.get("kind") == "search" and r.get("results") and not r.get("answer"):
        smart = _ask_brain(q, history, reply_lang, facts, last, web=r["results"])
        if smart:
            return {**r, "say": smart["say"], "answer": smart["say"], "smart": True, "lang": reply_lang}
    r.pop("fallback", None)
    if details and isinstance(r.get("action"), dict) and r["action"].get("do") == "setup":
        r["action"]["values"] = details
    return chomu_lang.translate_reply(r, reply_lang)


def app_summary(facts):
    """What the free AI may know about the app: names and numbers only, never an address."""
    parts = [f"user's first name: {facts.first_name() or 'unknown'}"]
    try:
        sent, cap = facts.today()
        parts.append(f"emails sent today: {sent} of a daily limit of {cap}")
        for lane, j in (facts.jobs() or {}).items():
            done, total = j.get("sent", 0) + j.get("failed", 0), j.get("total", 0)
            state = ("PAUSED, not sending now" if j.get("paused") else "sending now") if j.get("running") else (
                "STOPPED, not sending now: not finished, it waits for the user to press Continue"
                if j.get("resumable") else "finished")
            parts.append(f"{lane} send to {j.get('port') or 'a list'}: {state}, {done:,} of {total:,} done")
        groups = facts.groups()
        parts.append("customer groups: " + (", ".join(f"{g['name']} ({g['count']:,})" for g in groups[:30]) or "none"))
        ports = facts.ports()
        parts.append(f"carrier list: {facts.total():,} addresses in {len(ports)} ports"
                     + (" (" + ", ".join(p["name"] for p in ports[:25]) + (", ..." if len(ports) > 25 else "") + ")"
                        if ports else ""))
        parts.append("email templates: " + ", ".join(_label(t) for t in facts.templates()))
    except Exception:  # noqa: BLE001 - a summary with less in it is still fine
        pass
    return "; ".join(parts) + "."


def _ask_brain(q, history, lang, facts, last, web=None):
    """When his rules don't understand: the free AI answers, or turns what you said into one of his commands (which
    his rules then carry out, with the usual boxes). None when there is no free AI or it didn't answer."""
    keys = load_keys()
    if not chomu_brain.routes(keys):
        return None
    try:
        kind, text = chomu_brain.ask(chomu_tools.scrub(q), [{**h, "text": chomu_tools.scrub(h.get("text"))}
                                                           for h in (history if isinstance(history, list) else [])
                                                           if isinstance(h, dict)],
                                     lang, app_summary(facts), keys, web=web)
    except chomu_brain.BrainError:
        return None
    if kind == "say" and chomu_brain.promises(text):
        return None  # it promised what it can't do: his own honest answer instead
    if web:  # answering from the web results: a reply, never a command
        return {"say": text, "kind": "chat", "lang": lang, "smart": True} if kind == "say" else None
    if kind == "do" and ASKED_SEARCH_CMD_RE.match(text.strip()) and not ASKED_SEARCH_RE.search(q):
        return None  # the AI wanted to open Google, but you didn't ask for a search: never open your browser for it
    if kind == "do":
        r = _answer(text, facts, last, False)
        if r.get("fallback") or r.get("say") == SEARCH_OFFER:
            return None
        r.pop("fallback", None)
        return chomu_lang.translate_reply(r, lang)
    return {"say": text, "kind": "chat", "lang": lang, "smart": True}


# questions about a real company or person, where only the web may answer (the small AI invents owners and CEOs)
FACT_RE = re.compile(r"\b(?:who|whose|whom|owner|owns|owned|ceo|founder|founded|president|headquarter\w*|address|phone|"
                     r"email|website|revenue|mc number|dot number|located|based in)\b", re.I)
ASKED_SEARCH_CMD_RE = re.compile(r"(?:google|search|look\s+up|look\s+for|find)\b", re.I)
ASKED_SEARCH_RE = re.compile(r"\b(?:google|search|look (?:it |that |this )?up|look for|on the (?:internet|web)|online)\b"
                             r"|गूगल|सर्च|ढूंढ|ਗੂਗਲ|ਸਰਚ|ਲੱਭ", re.I)


NOT_A_COMMAND = ("I didn't get that command. Say, for example: \"send the rate request to Houston\", then tell me the "
                 "delivery, equipment and so on when I ask.")
YES_RE = re.compile(r"^(?:yes|yeah|yep|yup|ok|okay|sure|go|go ahead|do it|alright|all right|fine|haan|han|ha|haa|ji|"
                    r"ji haan|theek hai|thik hai|हां|हाँ|हा|जी|जी हां|जी हाँ|ठीक है|ओके|ਹਾਂ|ਜੀ|ਠੀਕ ਹੈ)[.!]?$", re.I)
CANCEL_RE = re.compile(r"^(?:no|nope|not now|skip|skip it|cancel|cancel it|never mind|nevermind|forget it|leave it|stop|"
                       r"don't|do not|nahi|nahin|rehne do|chhodo|नहीं|नही|ना|रहने दो|छोड़ो|छोड़ दो|कैंसल|रुको|बस|"
                       r"ਨਹੀਂ|ਰਹਿਣ ਦਿਓ|ਛੱਡੋ|ਛੱਡ ਦਿਓ|ਕੈਂਸਲ)[.!]?$", re.I)
LAST_SHIPMENT_RE = re.compile(r"^(?:(?:use|fill in|take|same as)\s+)?(?:the\s+)?(?:last|same|previous)\s+"
                              r"(?:shipment|details|shipment details|one|time)(?:\s+(?:again|as before|as last time))?$"
                              r"|^same as (?:last time|before)$"
                              r"|^(?:पिछली|पिछला|पिछले|पहले वाली|पहले वाला|वही|ਪਿਛਲੀ|ਪਿਛਲਾ|ਓਹੀ)\s*(?:वाली|वाला|वाले|शिपमेंट|डिटेल्स|"
                              r"ਸ਼ਿਪਮੈਂਟ|ਵਾਲੀ|ਵਾਲਾ)?\s*(?:वाली|वाला|डालो|भरो|लगाओ|ਪਾਓ|ਭਰੋ)?$", re.I)
COMMAND_START_RE = re.compile(r"^(?:send|resend|e-?mail|mail|pause|stop|cancel the|continue|resume|unpause|open|show|go to|"
                              r"google|search|add|check|preview|help|what|who|how|when|where|why|is|are|can|speak|talk|"
                              r"switch|set up|setup|prepare|follow)\b", re.I)
FIELD_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,40}$")


def _pending(p):
    """The page's question, checked (it comes from the page)."""
    if not isinstance(p, dict):
        return None
    fields = [f for f in (p.get("fields") or [])[:30] if isinstance(f, dict) and isinstance(f.get("name"), str)
              and FIELD_NAME_RE.match(f["name"])]
    names = [f["name"] for f in fields]
    missing = [n for n in (p.get("missing") or [])[:30] if n in names]
    field = p.get("field") if p.get("field") in names else (missing[0] if missing else None)
    if not field:
        return None
    labels = {f["name"]: str(f.get("label") or f["name"])[:60] for f in fields}
    return {"fields": names, "labels": labels, "missing": missing, "field": field, "send": p.get("send") is True}


def _bare(q):
    s = FILLER_RE.sub("", q.strip()).strip(" ?!.,।")
    s = re.sub(rf"^(?:{chomu_lang.NAME_WORDS}|{chomu_lang.FILLER})\s*", "", chomu_lang._letters(s)) if chomu_lang.has_indic(s) else s
    return chomu_lang.gurmukhi_to_devanagari(s).strip(" ?!.,।") if chomu_lang.GURU_RE.search(s) else s


def _answer_pending(q, pending):
    """An answer to the page's question ("What's the delivery?"), or None when it is something else to do."""
    bare = _bare(q)
    low = bare.lower()
    if CANCEL_RE.match(low) or CANCEL_RE.match(q.strip(" ?!.,।")):
        return {"say": "Okay, I stopped asking. What you told me is filled in; finish the rest on the screen.",
                "kind": "do", "action": {"do": "fill_cancel"}}
    if LAST_SHIPMENT_RE.match(low) or LAST_SHIPMENT_RE.match(q.strip(" ?!.,।")):
        return {"say": "", "kind": "do", "action": {"do": "fill", "last": True}}
    values = chomu_details.parse(bare, pending["fields"])
    named = bool(values) and chomu_details._parse(bare, pending["fields"])[1]
    if named:
        return {"say": "", "kind": "do", "action": {"do": "fill", "values": values}}
    if YES_RE.match(low) or COMMAND_START_RE.match(low) or chomu_lang.language_switch(q):
        return None  # another command ("send it", "pause the send"): done as usual
    if chomu_lang.has_indic(bare) and chomu_lang.worth_translating(bare):
        english = chomu_lang.to_english(bare, _NO_FACTS)
        if english:
            return None
    values = chomu_details.said_alone(bare, pending["field"], pending["fields"])
    if not values:
        return None
    return {"say": "", "kind": "do", "action": {"do": "fill", "values": values}}


class _NoFacts:
    """For telling whether Hindi words are a command at all (no lists needed for that)."""
    def ports(self):
        return []

    def groups(self):
        return []

    def templates(self):
        return []

    def today(self):
        return 0, 0

    def jobs(self):
        return {}

    def first_name(self):
        return ""

    def total(self):
        return 0


_NO_FACTS = _NoFacts()
DETAIL_WORDS = ("delivery", "deliver to", "delivering to", "equipment", "commodity", "weight", "shipment type",
                "ready date", "pickup date", "pick up date", "notes", "डिलीवरी", "डिलिवरी", "इक्विपमेंट", "कमोडिटी",
                "वेट", "वजन", "शिपमेंट टाइप", "रेडी डेट", "नोट्स", "ਡਿਲੀਵਰੀ", "ਕਮੋਡਿਟੀ", "ਵੇਟ", "ਵਜ਼ਨ")
DETAIL_RE = re.compile(r"(?:^|,|\s)(?:(?:and|with|plus|और|के साथ)\s+)?(?:the\s+)?(?:" +
                       "|".join(re.escape(w) for w in sorted(DETAIL_WORDS, key=len, reverse=True)) +
                       r")(?![\w\u0900-\u097f\u0a00-\u0a7f])", re.I)


def _details_command(q):
    """ "delivery Atlanta Georgia 30336", "set the equipment to 40 high cube", "use the last shipment": for the
    boxes of the Send page."""
    bare = _bare(q)
    low = bare.lower()
    if LAST_SHIPMENT_RE.match(low):
        return {"say": "", "kind": "do", "action": {"do": "fill", "last": True}, "go": "send"}
    m = re.match(r"^(?:set|change|make|put|fill in|update)\s+(?:the\s+)?(?P<rest>.+)$", low)
    text = bare[m.start("rest"):] if m else bare
    text = re.sub(r"^(?P<f>\w+(?:\s\w+)?)\s+to\s+", r"\g<f> ", text) if m else text
    hit = DETAIL_RE.match(chomu_lang.gurmukhi_to_devanagari(text))
    if not hit or hit.start() != 0:
        return None
    values = chomu_details.parse(text)
    if not values:
        return None
    return {"say": "", "kind": "do", "action": {"do": "fill", "values": values}, "go": "send"}


def _split_details(q):
    """ "send the rate request to Houston, delivery Atlanta GA 30336, 40 high cube" -> the command, and the details."""
    s = chomu_lang.gurmukhi_to_devanagari(q) if chomu_lang.GURU_RE.search(q) else q
    m = DETAIL_RE.search(s)
    if not m or m.start() == 0 or not re.search(r"\b(?:send|e-?mail|mail|set up|setup|prepare)\b|भेज|ਭੇਜ|सेंड|ਸੈਂਡ",
                                                 s[:m.start()], re.I):
        return q, {}
    details = chomu_details.parse(s[m.start():])
    return (q[:m.start()].rstrip(" ,") if s is q else s[:m.start()].rstrip(" ,")), details


def _sounds_like_command(text):
    """Hindi or Punjabi words that ask for something to be done (not a question to look up)."""
    s = chomu_lang._clean(chomu_lang.gurmukhi_to_devanagari(text))
    return any(chomu_lang._has(p, s) for p in (chomu_lang.SEND, chomu_lang.PAUSE, chomu_lang.STOP, chomu_lang.CONTINUE)) \
        or bool(re.search(r"(?:करो|कर दो|कीजिए|करें|ਕਰੋ|ਕਰ ਦਿਓ)$", s))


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

    tool = _tools(plain, low)
    if tool:
        return tool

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
                       "\"email all customers\" or \"follow up on the last send\".", "kind": "chat", "fallback": True}

    m = re.match(r"^(?:open|go to|go back to|show|show me|take me to|switch to|bring up|let me see)\s+(.+)$", low)
    if m:
        tab = _page_for(_norm(m.group(1)))
        if tab:
            return {"say": f"Here's the {PAGE_NAMES[tab]} page.", "kind": "go", "go": tab}

    if spoken and (YES_RE.match(low) or CANCEL_RE.match(low)):  # "yes", "no", "okay": nothing to look up
        return {"say": "Sorry, I didn't get that. Ask about a company, or say \"help\" to hear what I can do.",
                "kind": "chat"}
    return _not_understood(plain, spoken and len(words) < 3 and not LOOKUP_RE.search(low), question=_web_question(q, low))


SEARCH_OFFER = "I don't know that one myself. Say \"search it\" and I'll open Google for it, in English."
NOT_UNDERSTOOD = ("Hmm, I didn't quite get that. You can chat with me, ask how the send is going, or give me a job like "
                  "\"send the rate request to Houston\". To look something up, say \"search\" and the words.")


def press_media(action, level=None):
    """The keyboard's media keys (the tests replace this, so they never change your volume)."""
    return chomu_tools.media(action, level)


def _tools(plain, low):
    """OpenUltron's instant commands and reminders: volume, mute, music; "remind me to call the carrier at 3"."""
    m = chomu_tools.media_command(low)
    if m:
        try:
            return {"say": press_media(*m), "kind": "chat", "by": "media keys"}
        except (OSError, AttributeError, ValueError):
            return {"say": "I couldn't reach this computer's volume keys.", "kind": "problem"}
    if chomu_tools.LIST_RE.match(low):
        items = chomu_tools.reminders()
        if not items:
            return {"say": "You have no reminders.", "kind": "chat", "by": "reminders"}
        now = datetime.now()
        said = "; ".join(f"{r['what']} {chomu_tools.spoken_time(datetime.fromisoformat(r['at']), now)}" for r in items[:5])
        more = f", and {len(items) - 5} more" if len(items) > 5 else ""
        return {"say": f"Your reminders: {said}{more}.", "kind": "chat", "by": "reminders"}
    m = chomu_tools.CANCEL_RE.match(low)
    if m:
        n = chomu_tools.cancel_reminders(None if m.group("all") else m.group("what"))
        return {"say": f"Okay, {_count_words(n, 'reminder', 'reminders')} cancelled." if n
                else "I couldn't find that reminder.", "kind": "chat", "by": "reminders"}
    r = chomu_tools.parse_reminder(plain)
    if r:
        when, what = r
        if not what:
            return {"say": "What should I remind you about? Say, for example: \"remind me to call the carrier at 3\".",
                    "kind": "chat", "by": "reminders"}
        if not when:
            return {"say": f"When should I remind you to {what}? Say, for example: \"remind me to {what} at 3\", or "
                           f"\"in 20 minutes\".", "kind": "chat", "by": "reminders"}
        try:
            chomu_tools.add_reminder(when, what)
        except ValueError as e:
            return {"say": str(e), "kind": "problem"}
        return {"say": f"Okay! I'll remind you to {what} {chomu_tools.spoken_time(when)}. Keep Carrier Mailer open, "
                       "and I'll say it out loud.", "kind": "chat", "by": "reminders"}
    return None


# a question for the web: about the world (a company, a word, a place), not about you, your sends or Chomu. Anything
# else goes straight to his AI, which answers in 2-3 seconds; a web search can take up to 6.
WEB_Q_RE = re.compile(r"^(?:who|whose|what|what's|whats|where|when|which|why|how|is|are|does|do|can|could|tell me|find|"
                      r"look up|info)\b", re.I)
ABOUT_US_RE = re.compile(r"\b(?:my|our|me|i|i'm|im|we|us|you|your|yours|send|sending|sent|emails?|customers?|carriers?|"
                         r"chomu|reminders?|today)\b", re.I)
INDIC_RE = re.compile(r"[\u0900-\u0a7f]")


def _web_question(q, low):
    if INDIC_RE.search(q):  # Hindi and Punjabi: a web question only when it says so with a question mark
        return q.rstrip().endswith("?") and not ABOUT_US_RE.search(english(q))
    if ABOUT_US_RE.search(low):
        return bool(re.search(r"\b(?:who owns|owner|ceo|founder|headquarter\w*|mc number|dot number)\b", low))
    return bool(WEB_Q_RE.search(low) or FACT_RE.search(low) or q.rstrip().endswith("?")
                or re.search(r"\b(?:inc|llc|ltd|corp|logistics|trucking|transport|freight|lines|express)\b", low))


def _not_understood(plain, chatter=False, question=False):
    """What his own rules don't understand. A question goes to the free web search when its key is saved; Google is
    never opened unless you ask him to search. Anything else gets a friendly "I didn't get that"."""
    if chatter:  # "okay then", "yes": not something to look up
        return {"say": "Sorry, I didn't get that. Ask about a company, or say \"help\" to hear what I can do.", "kind": "chat"}
    topic = english(plain)
    if not question:
        return {"say": NOT_UNDERSTOOD, "kind": "chat", "fallback": True, "topic": topic}
    return _look_up(plain)


def _look_up(plain):
    """A question for the web search, asked in English: Tavily when its free key is saved, else DuckDuckGo (free, no
    key, OpenUltron's default)."""
    if not has_search_key():
        return _ddg_look_up(plain)
    try:
        found = search(plain)
    except AssistantError as e:  # used up, busy...: say so; Google only if you ask
        return {"say": f"{e} Say \"search it\" and I'll open Google instead.", "kind": "problem",
                "topic": english(plain), "google": google_link(english(plain))}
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
            "google": google_link(english(plain)), "topic": english(plain)}


_DATE_LEAD_RE = re.compile(r"^(?:[A-Z][a-z]{2,8}\.? \d{1,2}, \d{4}|\d{1,2} [A-Z][a-z]{2,8} \d{4}|\d+ (?:days?|hours?|weeks?) ago)"
                           r"\s*[·\-–—:]\s*")


def _tidy(text):
    """A search snippet read out loud: no leading date, at most two sentences."""
    text = _DATE_LEAD_RE.sub("", str(text or "").strip())
    parts = re.split(r"(?<=[.!?])\s+", text)
    out = " ".join(parts[:2]).strip()
    return out if len(out) <= 320 else out[:317].rsplit(" ", 1)[0] + "…"


def _ddg_look_up(plain):
    topic = english(plain)
    offer = {"say": SEARCH_OFFER, "kind": "chat", "topic": topic, "google": google_link(topic)}
    if not _search_rate.take():
        return offer
    results = []
    for attempt in range(2):  # the free search engines answer unevenly: one more try after a quick refusal
        started = time.monotonic()
        try:
            results = [r for r in chomu_tools.search(topic) if _safe_url(r["url"])]
        except (chomu_tools.SearchError, OSError, ValueError):  # offline, or busy: the AI or Google can still help
            results = []
        if results or time.monotonic() - started > 3 or not _search_rate.take():
            break  # found, or it timed out (trying again would only make you wait longer)
        time.sleep(0.5)
    if not results:
        return offer
    first = results[0]
    return {"say": f"Here's what I found on {first['site']}: {_tidy(first['text']) or first['title']}", "kind": "search",
            "answer": "", "results": results, "google": google_link(topic), "topic": topic, "by": "DuckDuckGo"}


# ------------------------------------------------------------------ Google
# Normal Google search: the results page opens in your browser, like typing it into Google yourself. Google offers
# no search service for new users any more (its search API closes on 1 January 2027), so Chomu cannot read
# Google's results out loud; spoken answers come from Tavily.
GOOGLE_URL = "https://www.google.com/search?hl=en&q="  # results in English
_google_rate = _Rate(10)


def google_link(question):
    return GOOGLE_URL + urllib.parse.quote_plus(english(" ".join(str(question).split()))[:MAX_QUESTION])


def open_url(url):
    """Opens a Google results page in your normal browser. Only ever given google_link() addresses."""
    webbrowser.open(url, new=2)


def google(question):
    q = english(clean_question(question))
    if not _google_rate.take():
        raise AssistantError("That is a lot of Google searches in one minute. Wait a moment and ask again.")
    url = google_link(q)
    assert url.startswith(GOOGLE_URL)
    open_url(url)
    return url


GOOGLE_RE = re.compile(r"^(?:google(?:\s+search)?(?:\s+for)?|(?:search|look)\s+(?:on\s+|in\s+|with\s+)?google\s*(?:for)?"
                       r"|open\s+google\s+(?:for|with)|google\s+it|google\s+that"
                       r"|(?:yes,?\s+)?(?:search|look)\s+(?:it|that|this)(?:\s+up)?(?:\s+(?:on\s+google|online|for me))?"
                       r"|(?:do\s+a\s+|web\s+|internet\s+)?search(?:\s+(?:up|for|about|the\s+web\s+for|online\s+for|google\s+for"
                       r"|on\s+the\s+(?:web|internet)\s+for|the\s+internet\s+for))?"
                       r"|look\s+up|lookup|find\s+(?:online|on\s+the\s+(?:web|internet)))(?:\s+(?P<q>.*))?$"
                       r"|^(?:search(?:\s+for)?|look\s+up|find|check)\s+(?P<q2>.+?)\s+(?:on|in|with|using)\s+google$")


def _google_command(plain, low, last):
    m = GOOGLE_RE.match(low)
    if not m:
        return None
    start = m.start("q") if m.group("q") is not None else m.start("q2") if m.group("q2") is not None else -1
    what = plain[start:start + len(m.group("q") or m.group("q2") or "")].strip() if start >= 0 else ""
    what = re.sub(r"\s+(?:on|in|with|using)\s+google$|\s+online$|\s+on\s+the\s+(?:web|internet)$", "", what, flags=re.I)
    if re.fullmatch(r"(?:it|that|this|them)?(?:\s+(?:up|for me))*", what.lower().strip()):
        what = FILLER_RE.sub("", " ".join(str(last or "").split())).rstrip("?!.")
    if len(what) < 2:
        return {"say": "What should I search Google for? Say, for example, \"search ABC Trucking\".", "kind": "chat"}
    try:
        url = google(what)
    except AssistantError as e:
        return {"say": str(e), "kind": "problem"}
    return {"say": f"I've opened Google for \"{english(what)}\" in your browser.", "speak": "Okay! I've opened Google for that.",
            "kind": "google", "google": url, "topic": english(what)}


# ------------------------------------------------------------------ doing things in Carrier Mailer
# Chomu only works out what you asked for. The page then does it with its own buttons, so the same checks apply as
# when you click: a send, continuing one, stopping one, a test email and the do-not-email list each ask you on the
# screen first, and the program refuses a send that was not confirmed there.
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
VERB_RE = re.compile(r"^(?P<verb>send|e-?mail|mail|set up|setup|prepare|get ready|start|make|create|do)\b\s*"
                     r"(?:(?:a|an|the|new|out)\s+|(?P<my>my|our)\s+)*(?P<rest>.*)$")
PREVIEW_RE = re.compile(r"^(?:preview|show (?:me )?(?:the )?preview|check (?:it|the send|the email)|let me see (?:it|the preview)"
                        r"|(?:show|open) (?:me )?the email)$")
SEND_NOW_RE = re.compile(r"^(?:(?:yes|yeah|ok|okay|alright|sure|go ahead and|go ahead,?|now|please),?\s+)*"
                         r"(?:send|start sending|start the send|send out)(?:\s+(?:it|this|that|them|these|those|the emails?|the send|"
                         r"out|it out|them out|everything|all of them|all|the rate requests?))?(?:\s+(?:now|right now|please|out|then|"
                         r"too|already|off))*$"
                         r"|^(?:yes,?\s+)?go ahead(?: and send(?: it| them)?)?$|^(?:ok|okay|yes),?\s+go$")
TEST_RE = re.compile(r"^(?:(?:send|e-?mail|mail)\s+(?:me\s+)?(?:a\s+)?test\b.*|(?:do|run)\s+(?:a\s+)?test(?: send| email)?)$")
PAUSE_RE = re.compile(r"^pause\b(?!.*\b(?:music|video)\b)|^put (?:the |my )?(?:\w+ )?(?:send|sending|emails?)\b.* on hold"
                      r"|^(?:hold|freeze|halt)\s+(?:(?:the|my|all)\s+)*(?:(?:carriers?|customers?)\s+)?(?:send|sending|emails?)\b"
                      r"|^(?:stop|hold)\b.*\bfor\s+(?:now|a\s+(?:moment|minute|bit|while))$"
                      r"|^take\s+a\s+break\s+(?:from|with)\s+(?:the\s+)?(?:send|sending|emails?)")
STOP_RE = re.compile(r"^(?:stop|cancel|end|abort|kill)\s+(?:(?:the|my|all|this|that)\s+)*(?:(?:carriers?|customers?)\s+)?"
                     r"(?:send|sending|emails?|emailing|campaign|mailing)\b(?!\s+for\s+(?:now|a\s))"
                     r"|^(?:stop|cancel)\s+(?:(?:the|my|all)\s+)?(?:emailing\s+|sending\s+to\s+)?(?:the\s+)?(?:carriers?|customers?)"
                     r"(?:\s+(?:send|sending|emails?))?(?:\s+for\s+good)?$")
CONTINUE_RE = re.compile(r"^(?:continue|resume|unpause|carry on|keep sending|keep going)"
                         r"(?:\s+(?:the|my|sending|send|emails?|emailing|carriers?|customers?|carrier|customer|with|to|it|"
                         r"again|now|please|paused|unfinished|rest|of|sends))*$"
                         r"|^(?:start|restart)\s+(?:sending|emailing|the\s+(?:\w+\s+)?(?:send|sending|emails?))"
                         r"(?:\s+(?:to\s+)?(?:the\s+|my\s+)?(?:carriers?|customers?)(?:\s+(?:send|emails?))?)?\s+again\b"
                         r"|^(?:send|finish|complete)\s+(?:sending\s+|emailing\s+)?(?:the\s+)?(?:rest|remaining)\b"
                         r"|^(?:finish|complete)\s+(?:sending|emailing)\b")
# "...where I paused", "...from where it stopped": the paused send, carried on
CONTINUE_TAIL_RE = re.compile(r"\s+(?:from\s+)?(?:where|when)\s+(?:i|we|you|it|they)\s+(?:had\s+)?(?:paused|stopped|left\s+off"
                              r"|left\s+it|was\s+paused|were\s+paused|stopped\s+it|paused\s+it)(?:\s+(?:it|them|before|earlier))*$"
                              r"|\s+from\s+(?:the\s+)?(?:same|last)\s+(?:place|point|spot)$")
UNSUB_RE = re.compile(r"^(?:add|put)\s+(?P<a>.+?)\s+(?:to|on)\s+(?:the\s+)?do.?not.?(?:e-?mail|contact)(?:\s+list)?$"
                      r"|^unsubscribe\s+(?P<b>.+)$|^(?:never|don't|do not)\s+(?:e-?mail|contact)\s+(?P<c>.+?)(?:\s+again)?$")
ADD_RE = re.compile(r"^add\s+(?:a\s+|the\s+|new\s+|one\s+)*(?P<who>carrier|customer)\s+(?P<e>.+?)\s+(?:to|in|into|for)\s+"
                    r"(?:the\s+)?(?P<w>.+?)(?:\s+(?:port|group|list))?$"
                    r"|^add\s+(?P<e2>.+?)\s+(?:as\s+)?(?:a\s+|the\s+|new\s+)*(?P<who2>carrier|customer)\s+(?:to|in|into|for)\s+"
                    r"(?:the\s+)?(?P<w2>.+?)(?:\s+(?:port|group|list))?$")
TEMPLATE_RE = re.compile(r"^(?:edit|open|change|show(?: me)?)\s+(?:the\s+|my\s+)?(?P<t>.+?)\s+template$")
BOUNCE_RE = re.compile(r"^(?:check|look)\s+(?:for\s+|the\s+|my\s+)*(?:bounces|bounced emails|bounce notices|replies|bounced)\b")
LAST_RE = re.compile(r"\s*,?\s*(?:with|using|use)\s+(?:the\s+)?(?:last|same|previous)\s+(?:shipment details|shipment|details)"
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


def _template_in(text, names):
    """(name, start, end) of the longest template name said in text, or None."""
    best = None
    for n in names:
        phrase = r"\s*-?\s*".join(re.escape(w) for w in _norm(n.replace("_", " ")))
        for m in re.finditer(rf"\b{phrase}\b", text):
            if not best or m.end() - m.start() > best[2] - best[1]:
                best = (n, m.start(), m.end())
    return best


def _lane_of(template):
    """Who a template is for, by its name: customer_intro -> customers, rate_request -> carriers."""
    t = (template or "").lower()
    if "customer" in t:
        return "customers"
    if any(w in t for w in ("carrier", "rate", "hot_load", "load", "quote", "truck")):
        return "carriers"
    return None


def _pick(where, items):
    """Ports or customer groups whose name fits what was said: the exact one, else all that contain it."""
    want = " ".join(_norm(re.sub(r"\s+port$", "", where)))
    if not want:
        return []
    names = [(" ".join(_norm(i["name"])), i) for i in items]
    exact = [i for n, i in names if n == want or n.split(" ")[0] == want and len(want) > 2]
    if len(exact) == 1:
        return exact
    if 2 <= len(want) <= 3 and " " not in want:  # "LA": the first letters of "Los Angeles"
        initials = [i for _n, i in names if "".join(w[0] for w in _norm(i["name"].split(",")[0])) == want]
        if len(initials) == 1:
            return initials
    return [i for n, i in names if re.search(rf"\b{re.escape(want)}", n)]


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
    if CONTINUE_RE.match(CONTINUE_TAIL_RE.sub("", low)):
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
    """ "send the rate request to carriers in Houston", "send rate request to Houston", "email all customers",
    "prepare the customer intro for Companies"... -> fill in the Send page, preview, and (for "send") ask you on the
    screen. Without "carriers" or "customers", the port or group named (or the template) says who it is for."""
    last = bool(LAST_RE.search(low))
    m = VERB_RE.match(WHEN_WORDS_RE.sub("", LAST_RE.sub("", low)).strip())
    if not m:
        return None
    rest = re.sub(r"^(?:sending|emailing|e-?mails?|mails?)\b\s*", "", m.group("rest"))  # "start sending to customers"
    if m.group("my") and re.match(r"customers?\b", rest):
        rest = "my " + rest  # "email my customers": your "My customers" group, if you have one
    send = m.group("verb") not in ("set up", "setup", "prepare", "get ready", "make", "create")
    if last and re.fullmatch(r"\s*(?:it|this|that|them|the emails?|everything)?\s*", rest):
        # "send it with the last shipment": those details in the boxes, then the usual check and confirmation
        return {"say": "", "kind": "do", "action": {"do": "fill", "last": True, "send": send}, "go": "send"}
    names = facts.templates()
    hit = _template_in(rest, names)  # first, so "customer" in "customer intro" is not taken for who gets it
    scan = rest if not hit else rest[:hit[1]] + " " * (hit[2] - hit[1]) + rest[hit[2]:]
    auds = list(re.finditer(r"\b(?P<a>carriers?|customers?)\b", scan))
    template = hit[0] if hit else None
    if auds:
        aud = auds[-1]  # the last one: "the customer intro to customers"
        audience = "carriers" if aud.group("a").startswith("carrier") else "customers"
        before, after = scan[:aud.start()], scan[aud.end():]
        # the template: what comes before "to"/"for" ahead of the audience ("the rate request to ...")
        split = re.search(r"\b(?:to|for)\b(?!.*\b(?:to|for)\b)", before)
        tpl_part = before[:split.start()] if split else ""
        near = (before[split.end():] if split else before).strip()  # "Houston" in "to Houston carriers"
        w = re.search(r"\b(?:in|at|for|from|near|of)\s+(?:the\s+)?(?:port\s+of\s+)?(?P<w>.+)$", after)
        # anything else after it must be a port or group too ("customers ABC Logistics" is not one, and is not "all")
        where = (w.group("w") if w else after).strip()
        said_all = bool(re.search(r"\b(?:all|every(?:one|body)?|whole)\b", f"{near} {after}"))
        # a group whose name has "customers" in it: "my customers" is your "My customers" group, not everyone
        phrase = re.sub(r"^(?:all|the|every)\s+", "", f"{near} {aud.group('a')} {after}".strip())
        if not where:
            where = re.sub(r"^(?:all|the|my|every)\s+|\b(?:all|the|my)\b", "", near).strip()
    else:
        split = re.search(r"\b(?:to|for)\b(?!.*\b(?:to|for)\b)", scan)
        tpl_part = scan[:split.start()] if split else scan
        where = scan[split.end():] if split else ""
        where = re.sub(r"^\s*(?:the\s+)?(?:port\s+of\s+|people\s+(?:in|at)\s+|everyone\s+(?:in|at)\s+)?", "", where)
        where = re.sub(r"\s+(?:port|group|list|people|contacts)$", "", where.strip())
        if not template and tpl_part.strip():
            template, _want = _template_for(tpl_part, names)
        everyone = re.fullmatch(r"(?:all|everyone|everybody|all of them)", where.strip())
        said_all, phrase = bool(everyone), ""
        ports = _pick(where, facts.ports()) if where.strip() and not everyone else []
        groups = _pick(where, facts.groups()) if where.strip() and not everyone else []
        hint = _lane_of(template)
        if ports and not groups:
            audience = "carriers"
        elif groups and not ports:
            audience = "customers"
        elif not template:
            return None  # nothing here says it is a send ("email address of ABC Logistics" is a question)
        elif hint and (not where.strip() or everyone or (ports and groups)):
            audience = hint
        elif where.strip() and not ports and not groups:
            return {"say": f"I couldn't find a port or customer group called {where.strip()}. Say, for example: "
                           "\"send the rate request to Houston\".", "kind": "chat"}
        else:
            return {"say": "Carriers or customers? Say, for example: \"send the rate request to carriers in Houston\" "
                           "or \"send the customer intro to all customers\".", "kind": "chat"}
        if everyone:
            where = ""
        tpl_part = "" if template else tpl_part
    if not template and tpl_part.strip():
        template, want = _template_for(tpl_part, names)
        if not template and want:
            return {"say": f"I couldn't find a template called {want}. Your templates: "
                           f"{', '.join(_label(n) for n in names)}.", "kind": "chat"}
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
    named = _group_named(phrase, groups)
    if named:
        chosen = [named]
    elif re.fullmatch(r"(?:all|every(?:one|body)?|all groups|all of them)", where) or (not where and (said_all or len(groups) == 1)):
        chosen = [g["name"] for g in groups]
    elif not where:
        return _which_group(template, groups, facts)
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


def _group_named(phrase, groups):
    """The group whose name is what was said, "customers" and all ("my customers" -> "My customers"), or None."""
    want = " ".join(_norm(phrase))
    if not want or not re.search(r"\bcustomers?\b", want):
        return None
    forms = {want, re.sub(r"\bcustomer\b", "customers", want), re.sub(r"\bcustomers\b", "customer", want)}
    hits = [g["name"] for g in groups if " ".join(_norm(g["name"])) in forms]
    return hits[0] if len(hits) == 1 else None


def _which_group(template, groups, facts):
    """No group named and several to choose from: ask, rather than emailing every list at once."""
    names = [g["name"] for g in groups]
    what = f"the {_label(template)}" if template else "the email"
    say = (f"Which customers should get it? Your groups: {', '.join(names[:10])}{' and more' if len(names) > 10 else ''}. "
           f"Say, for example, \"send {what} to {names[0]}\", or \"send {what} to all customers\".")
    held = (facts.jobs() or {}).get("customers") or {}
    if held.get("resumable"):
        left = max(0, int(held.get("total") or 0) - int(held.get("sent") or 0) - int(held.get("failed") or 0))
        say += (f" Your send to {held.get('port') or 'customers'} isn't finished: {left:,} still to email. "
                "To carry on with it, say \"continue sending to customers\".")
    return {"say": say, "kind": "chat"}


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
