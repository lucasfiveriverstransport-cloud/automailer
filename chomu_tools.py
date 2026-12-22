"""Chomu's extra tools, the way OpenUltron does them (https://github.com/codeWithNitish01/OpenUltron, Apache 2.0),
rewritten small for Carrier Mailer. All free, and all on this computer except the web search:

- search(): DuckDuckGo web results with no key and no monthly limit (OpenUltron's default search). Only the words
  of your question go to DuckDuckGo, in English, after scrub().
- scrub(): hides card numbers, one-time codes, passwords and keys (OpenUltron's credential stripper, grown for
  people: cards checked with the Luhn sum) in anything he reads, sends to the AI, shows or writes down.
- log()/recent(): the action log, what he was asked and what he did, kept on this computer (scrubbed, newest
  2,000 lines).
- Reminders: "remind me to call the carrier at 3". Kept on this computer; the page asks every half minute which
  are due, and Chomu says them out loud.
- media(): volume, mute and play/pause/next for music, by pressing the keyboard's media keys (OpenUltron's
  media_control)."""
import ctypes
import html
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta
from pathlib import Path

DATA = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "carrier-mailer"
LOG_FILE = DATA / "chomu_actions.log"
REMINDERS_FILE = DATA / "chomu_reminders.json"
LOG_KEEP = 2000
MAX_REMINDERS = 50
_lock = threading.Lock()


# ------------------------------------------------------------------ hiding secrets
def _luhn(digits):
    total, alt = 0, False
    for d in reversed(digits):
        n = int(d)
        if alt:
            n = n * 2 - 9 if n > 4 else n * 2
        total, alt = total + n, not alt
    return total % 10 == 0


_CARD_RE = re.compile(r"(?<![\d-])(?:\d[ -]?){12,18}\d(?![\d-])")
_SECRET_RES = [
    (re.compile(r"\b(?:sk|pk|rk)-[A-Za-z0-9_-]{20,}"), "[key hidden]"),
    (re.compile(r"\bsk-or-v1-[A-Za-z0-9]{20,}"), "[key hidden]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[key hidden]"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}"), "[key hidden]"),
    (re.compile(r"\bxox[abpr]-[A-Za-z0-9-]{10,}"), "[key hidden]"),
    (re.compile(r"\btvly-[A-Za-z0-9_-]{10,}"), "[key hidden]"),
    (re.compile(r"\bnvapi-[A-Za-z0-9_-]{20,}"), "[key hidden]"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{30,}"), "[key hidden]"),
    (re.compile(r"\bBearer\s+[A-Za-z0-9_.\-]{20,}", re.I), "Bearer [key hidden]"),
    # "password: hunter2", "my pin is 1234", "passcode = ..."
    (re.compile(r"\b(pass(?:word|code|phrase)?|pwd|pin)(\s*(?:is|:|=)\s*)\S+", re.I), r"\1\2[hidden]"),
    # "code 123456", "OTP: 482913", "verification code is 1234"
    (re.compile(r"\b((?:otp|one[- ]time (?:code|password)|verification code|security code|login code|code|cvv|cvc)"
                r"(?:\s+(?:is|was))?\s*[:#=]?\s*)\d{3,8}\b", re.I), r"\1[hidden]"),
]


def scrub(text):
    """The text with card numbers, one-time codes, passwords and keys hidden."""
    text = str(text or "")

    def card(m):
        digits = re.sub(r"\D", "", m.group(0))
        return "[card number hidden]" if 13 <= len(digits) <= 19 and _luhn(digits) else m.group(0)

    text = _CARD_RE.sub(card, text)
    for pattern, repl in _SECRET_RES:
        text = pattern.sub(repl, text)
    return text


# ------------------------------------------------------------------ action log
def log(said, reply, source):
    """One line in the action log: what he heard, what he answered or set up, and who decided (his rules, the AI,
    the web search, a reminder, the media keys). Scrubbed. Never fails loudly: the answer matters more."""
    action = reply.get("action") if isinstance(reply.get("action"), dict) else None
    entry = {"at": datetime.now().isoformat(timespec="seconds"), "heard": scrub(said)[:300],
             "kind": str(reply.get("kind", "")), "by": source,
             "did": scrub(json.dumps({k: v for k, v in action.items() if k != "values"}, ensure_ascii=False))[:300]
             if action else "",
             "said": scrub(reply.get("say", ""))[:300]}
    try:
        with _lock:
            LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
            with LOG_FILE.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
            if LOG_FILE.stat().st_size > 1_500_000:
                lines = LOG_FILE.read_text(encoding="utf-8").splitlines()[-LOG_KEEP:]
                tmp = LOG_FILE.with_suffix(".tmp")
                tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
                os.replace(tmp, LOG_FILE)
    except OSError:
        pass


def recent(n=50):
    """The newest n log lines, newest first."""
    try:
        lines = LOG_FILE.read_text(encoding="utf-8").splitlines()[-n:]
    except OSError:
        return []
    out = []
    for line in reversed(lines):
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


# ------------------------------------------------------------------ DuckDuckGo
DDG_URL = "https://html.duckduckgo.com/html/?q="
_RESULT_RE = re.compile(r'class="result__a"[^>]*href="(?P<href>[^"]+)"[^>]*>(?P<title>.*?)</a>.*?'
                        r'class="result__snippet"[^>]*>(?P<text>.*?)</a>', re.S)
_TAG_RE = re.compile(r"<[^>]+>")


class SearchError(Exception):
    pass


def _plain(s, most):
    s = html.unescape(_TAG_RE.sub("", s or ""))
    return " ".join(s.split())[:most]


def _real_url(href):
    href = html.unescape(href)
    if href.startswith("//"):
        href = "https:" + href
    parts = urllib.parse.urlsplit(href)
    if parts.hostname and parts.hostname.endswith("duckduckgo.com") and parts.path.startswith("/l/"):
        href = urllib.parse.parse_qs(parts.query).get("uddg", [""])[0]
    parts = urllib.parse.urlsplit(href)
    if parts.scheme not in ("http", "https") or not parts.hostname or len(href) > 600:
        return None
    if "duckduckgo.com" in parts.hostname and "/y.js" in parts.path:  # an advert
        return None
    return href


def search(query, most=5, timeout=15):
    """[{"title", "url", "site", "text"}] from DuckDuckGo, for an English query. When DuckDuckGo blocks us,
    the free ddgs package (if installed) tries other free search engines, as OpenUltron does."""
    q = scrub(" ".join(str(query).split()))[:300]
    try:
        found = _ddg_html(q, most, timeout)
        if found:
            return found
    except SearchError:
        if not _ddgs_ready():
            raise
    if not _ddgs_ready():
        return []
    return _ddgs(q, most, timeout)


def _ddgs_ready():
    try:
        import ddgs  # noqa: F401
        return True
    except ImportError:
        return False


def _ddgs(q, most, timeout):
    from ddgs import DDGS
    try:
        rows = DDGS(timeout=timeout).text(q, max_results=most) or []
    except Exception:
        raise SearchError("The web search is busy. Try again in a minute.") from None
    results = []
    for row in rows[:most]:
        url = str(row.get("href") or row.get("url") or "")
        if not url.startswith(("http://", "https://")):
            continue
        site = (urllib.parse.urlsplit(url).hostname or "").removeprefix("www.")
        results.append({"title": scrub(_plain(str(row.get("title") or ""), 160)) or site, "url": url, "site": site,
                        "text": scrub(_plain(str(row.get("body") or ""), 400))})
    return results


def _ddg_html(q, most, timeout):
    req = urllib.request.Request(DDG_URL + urllib.parse.quote_plus(q), headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140 Safari/537.36",
        "Accept-Language": "en-US,en;q=0.8"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            if r.status != 200:
                raise SearchError("DuckDuckGo is busy. Try again in a minute.")
            page = r.read(1_500_000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        e.close()
        raise SearchError("DuckDuckGo is busy. Try again in a minute.") from None
    results = []
    for m in _RESULT_RE.finditer(page):
        url = _real_url(m.group("href"))
        if not url:
            continue
        site = (urllib.parse.urlsplit(url).hostname or "").removeprefix("www.")
        results.append({"title": scrub(_plain(m.group("title"), 160)) or site, "url": url, "site": site,
                        "text": scrub(_plain(m.group("text"), 400))})
        if len(results) >= most:
            break
    return results


# ------------------------------------------------------------------ media keys
_VK = {"play_pause": 0xB3, "next": 0xB0, "previous": 0xB1, "stop": 0xB2, "mute": 0xAD, "volume_down": 0xAE,
       "volume_up": 0xAF}


def _tap(vk, times=1):
    for _ in range(times):
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk, 0, 2, 0)


def media(action, level=None):
    """Press the media keys. Returns what to say."""
    if action == "set_volume":
        level = max(0, min(int(level or 0), 100))
        _tap(_VK["volume_down"], 50)  # down to 0, then up in steps of 2
        _tap(_VK["volume_up"], round(level / 2))
        return f"Volume set to about {level} percent."
    if action in ("volume_up", "volume_down"):
        _tap(_VK[action], 5)
        return "Volume up." if action == "volume_up" else "Volume down."
    _tap(_VK[action])
    return {"play_pause": "Done: play or pause.", "next": "Next track.", "previous": "Previous track.",
            "stop": "Music stopped.", "mute": "Sound muted or unmuted."}[action]


MUSIC = r"(?:the\s+)?(?:music|song|songs|track|video|youtube|spotify|playback|media)"
MEDIA_RES = [
    (re.compile(rf"^(?:pause|stop|play|resume|unpause)\s+{MUSIC}(?:\s+please)?$|^{MUSIC}\s+(?:pause|play|stop)$", re.I),
     lambda m: ("play_pause", None)),
    (re.compile(rf"^(?:next|skip)(?:\s+(?:the\s+)?(?:song|track|video))?$|^skip\s+{MUSIC}$|^play\s+the\s+next\s+(?:song|track)$", re.I),
     lambda m: ("next", None)),
    (re.compile(r"^(?:previous|last|go back a)\s+(?:song|track)$|^play\s+the\s+previous\s+(?:song|track)$", re.I),
     lambda m: ("previous", None)),
    (re.compile(r"^(?:(?:turn|make)\s+(?:the\s+)?(?:volume|sound|it)\s+up|volume\s+up|louder|increase\s+(?:the\s+)?volume"
                r"|turn\s+up\s+(?:the\s+)?(?:volume|sound))$", re.I), lambda m: ("volume_up", None)),
    (re.compile(r"^(?:(?:turn|make)\s+(?:the\s+)?(?:volume|sound|it)\s+down|volume\s+down|quieter|softer"
                r"|decrease\s+(?:the\s+)?volume|lower\s+(?:the\s+)?volume|turn\s+down\s+(?:the\s+)?(?:volume|sound))$", re.I),
     lambda m: ("volume_down", None)),
    (re.compile(r"^(?:mute|unmute)(?:\s+(?:the\s+)?(?:sound|volume|computer|laptop|speakers?))?$", re.I),
     lambda m: ("mute", None)),
    (re.compile(r"^(?:set|turn|put)\s+(?:the\s+)?(?:volume|sound)\s+(?:to|at)\s+(?P<n>\d{1,3})\s*(?:%|percent)?$", re.I),
     lambda m: ("set_volume", int(m.group("n")))),
]


def media_command(low):
    """(action, level) for "pause the music", "volume up", "set volume to 40"...; None otherwise. "Pause" on its own
    is never music: that pauses the send."""
    for pattern, act in MEDIA_RES:
        m = pattern.match(low)
        if m:
            return act(m)
    return None


# ------------------------------------------------------------------ reminders
_NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
        "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "forty five": 45,
        "a": 1, "an": 1, "half an": 0.5, "a couple of": 2, "a few": 3}
_N = r"(?P<n>\d+(?:\.\d+)?|" + "|".join(sorted((re.escape(k) for k in _NUM), key=len, reverse=True)) + ")"
_IN_RE = re.compile(rf"\bin\s+{_N}\s+(?P<unit>min(?:ute)?s?|hours?|hrs?)\b", re.I)
_AT_RE = re.compile(r"\b(?:at|by|around)\s+(?P<h>\d{1,2})(?:[:.](?P<m>\d{2}))?\s*(?P<ap>a\.?m\.?|p\.?m\.?)?"
                    r"(?:\s+o'?clock)?\b", re.I)
_WORD_TIME_RE = re.compile(r"\b(?:at\s+)?(?P<w>noon|midday|midnight)\b", re.I)
_DAY_RE = re.compile(r"\b(?P<d>today|tonight|tomorrow(?:\s+morning|\s+afternoon|\s+evening)?|this\s+(?:morning|afternoon|evening))\b", re.I)
REMIND_RE = re.compile(r"^(?:set\s+(?:a\s+)?reminder\s+(?:for\s+me\s+)?(?:to\s+)?|remind\s+me\s+(?:to\s+|about\s+|that\s+)?)(?P<rest>.+)$", re.I)
LIST_RE = re.compile(r"^(?:(?:what are|show|list|read)\s+)?(?:my\s+|the\s+)?reminders(?:\s+for\s+today)?\??$"
                     r"|^(?:do i have|have i got|any)\s+(?:any\s+)?reminders\??$", re.I)
CANCEL_RE = re.compile(r"^(?:cancel|delete|remove|clear|forget)\s+(?:all\s+)?(?:my\s+|the\s+)?(?:(?P<all>all)\s+)?"
                       r"reminders?(?:\s+(?:about|for|to)\s+(?P<what>.+))?$", re.I)


def _when(text, now):
    """(datetime, the text without the time words), or (None, text) when no time was said."""
    rest = text
    m = _IN_RE.search(rest)
    if m:
        n = m.group("n").lower()
        n = _NUM.get(n, None) if not n[0].isdigit() else float(n)
        if n:
            unit = m.group("unit").lower()
            when = now + (timedelta(hours=n) if unit.startswith("h") else timedelta(minutes=n))
            return when.replace(microsecond=0), (rest[:m.start()] + rest[m.end():])
    day = _DAY_RE.search(rest)
    dword = day.group("d").lower() if day else ""
    if day:
        rest = rest[:day.start()] + rest[day.end():]
    m = _AT_RE.search(rest)
    w = None if m else _WORD_TIME_RE.search(rest)
    if not m and not w and not dword:
        return None, text
    if m:
        h, mi, ap = int(m.group("h")), int(m.group("m") or 0), (m.group("ap") or "").lower().replace(".", "")
        rest = rest[:m.start()] + rest[m.end():]
        if h > 23 or mi > 59:
            return None, text
    elif w:
        h, mi, ap = (0 if w.group("w").lower() == "midnight" else 12), 0, "x"
        rest = rest[:w.start()] + rest[w.end():]
    else:  # "tomorrow" alone: 9 in the morning; "this evening": 6 pm
        h, mi, ap = {"morning": 9, "afternoon": 14, "evening": 18, "tonight": 20}.get(dword.split()[-1], 9), 0, "x"
    base = now.date() + timedelta(days=1 if dword.startswith("tomorrow") else 0)
    evening = dword.endswith(("evening", "afternoon")) or dword == "tonight"
    if ap == "pm" and h < 12:
        h += 12
    elif ap == "am" and h == 12:
        h = 0
    elif ap == "" and h < 12 and (evening or (1 <= h <= 6)):
        h += 12  # "at 3" in office hours means 3 in the afternoon
    when = datetime.combine(base, datetime.min.time()).replace(hour=h, minute=mi)
    if when <= now and not dword:
        if ap == "" and h < 12 and when + timedelta(hours=12) > now:
            when += timedelta(hours=12)
        else:
            when += timedelta(days=1)
    return when, rest


def _clean_what(s):
    s = re.sub(r"\s+", " ", s).strip(" ,.!?")
    s = re.sub(r"^(?:to|about|that)\s+", "", s, flags=re.I)
    s = re.sub(r"\b(?:please|for me)$", "", s, flags=re.I).strip(" ,.")
    return s[:200]


def parse_reminder(text, now=None):
    """(datetime, what) from "remind me to call the carrier at 3"; (None, what) when no time was said; None when it
    isn't a reminder."""
    now = now or datetime.now()
    m = REMIND_RE.match(text.strip())
    if not m:
        return None
    when, rest = _when(m.group("rest"), now)
    return when, _clean_what(rest)


def _load():
    try:
        data = json.loads(REMINDERS_FILE.read_text(encoding="utf-8"))
        return [r for r in data if isinstance(r, dict) and {"id", "at", "what"} <= set(r)] if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _save(items):
    REMINDERS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = REMINDERS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, REMINDERS_FILE)


def add_reminder(when, what):
    with _lock:
        items = [r for r in _load() if not r.get("done")]
        if len(items) >= MAX_REMINDERS:
            raise ValueError(f"You already have {MAX_REMINDERS} reminders. Say \"cancel my reminders\" first.")
        item = {"id": uuid.uuid4().hex[:10], "at": when.isoformat(timespec="minutes"), "what": scrub(what)}
        _save(items + [item])
    return item


def reminders():
    """Reminders still to come, soonest first."""
    return sorted((r for r in _load() if not r.get("done")), key=lambda r: r["at"])


def cancel_reminders(what=None):
    """Cancels all reminders, or those whose words include what. Returns how many."""
    with _lock:
        items = _load()
        keep, gone = [], 0
        for r in items:
            if not r.get("done") and (not what or what.lower() in r["what"].lower()):
                gone += 1
            else:
                keep.append(r)
        _save(keep)
    return gone


def due(now=None):
    """Reminders whose time has come (each given once), and they are marked done."""
    now = (now or datetime.now()).isoformat(timespec="minutes")
    with _lock:
        items = _load()
        out = [r for r in items if not r.get("done") and r["at"] <= now]
        if out:
            for r in items:
                if r in out:
                    r["done"] = True
            # done ones older than a day are dropped
            cutoff = (datetime.now() - timedelta(days=1)).isoformat(timespec="minutes")
            _save([r for r in items if not (r.get("done") and r["at"] < cutoff)])
    return [{"id": r["id"], "at": r["at"], "what": r["what"]} for r in out]


def spoken_time(when, now=None):
    now = now or datetime.now()
    hour = when.strftime("%I").lstrip("0") or "12"
    clock = f"{hour}:{when.minute:02d} {when.strftime('%p')}" if when.minute else f"{hour} {when.strftime('%p')}"
    if when.date() == now.date():
        return f"at {clock}"
    if when.date() == now.date() + timedelta(days=1):
        return f"tomorrow at {clock}"
    return f"on {when.strftime('%A')} at {clock}"
