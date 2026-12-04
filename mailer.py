"""Shared logic for Carrier Mailer, used by both the web screen (web_app.py) and the
command line (send_emails.py): carrier list, templates (formatted HTML), signature,
shipment-detail fields, planning a campaign, sending, the sent log, the do-not-email
list and settings."""
import base64
import configparser
import csv
import difflib
import html
import re
import shutil
import time
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

from outlook_graph import GraphError, OutlookClient

HERE = Path(__file__).resolve().parent
DATA = HERE / "carrier_emails.csv"
SETTINGS = HERE / "settings.ini"
LOG = HERE / "sent_log.csv"
UNSUB = HERE / "unsubscribes.txt"
TEMPLATES = HERE / "templates"
PREVIEWS = HERE / "previews"
SIGNATURE = HERE / "signature.html"

LOG_FIELDS = ["timestamp", "campaign", "port", "services", "email", "status", "detail"]
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
FILL_ME_RE = re.compile(r"\[(?:your|company)[^\]]*\]", re.I)
FIELD_RE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
BUILTIN_FIELDS = ("port", "service", "name", "email")
TEMPLATE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _-]{0,59}$")
FILE_NAME_RE = re.compile(r'^[^\\/:*?"<>|\x00-\x1f]{1,120}$')
GUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
DOMAIN_RE = re.compile(r"^[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$")
DATA_IMG_RE = re.compile(r'src="data:(image/(?:png|jpe?g|gif|webp));base64,([A-Za-z0-9+/=\s]+)"', re.I)
MAX_ATTACH_BYTES = 3 * 1024 * 1024  # files + pictures per email (Microsoft's limit for this kind of send)
MIN_DELAY = 2.0  # Microsoft 365 allows at most 30 messages a minute

# Outlook's default look: Calibri 11pt. Every email is wrapped in this.
EMAIL_WRAPPER = ('<html><head><meta charset="utf-8"></head><body>'
                 '<div style="font-family:Calibri,Arial,Helvetica,sans-serif;font-size:11pt;color:#000000">'
                 '{content}</div></body></html>')


class UserError(Exception):
    """A problem the person using the tool can fix (unknown port, template problem, ...)."""


def norm(s):
    return re.sub(r"\s+", " ", s).strip().casefold()


# ------------------------------------------------------------------ HTML helpers
_ALLOWED_TAGS = {"p", "br", "div", "span", "b", "strong", "i", "em", "u", "s", "strike", "font", "a", "ul", "ol",
                 "li", "table", "thead", "tbody", "tfoot", "tr", "td", "th", "img", "h1", "h2", "h3", "h4",
                 "blockquote", "hr", "sub", "sup", "small", "big", "center", "colgroup", "col", "caption"}
_VOID_TAGS = {"br", "img", "hr", "col"}
_DROP_WITH_CONTENT = {"script", "style", "head", "title", "iframe", "object", "embed", "noscript", "template",
                      "svg", "math", "xml", "select", "textarea", "button"}
_ALLOWED_ATTRS = {"style", "href", "src", "alt", "title", "width", "height", "align", "valign", "border",
                  "cellpadding", "cellspacing", "colspan", "rowspan", "color", "face", "size", "bgcolor"}
_BAD_STYLE_RE = re.compile(r"expression|javascript:|url\s*\(|@import|behavior|-moz-binding", re.I)


class _Sanitizer(HTMLParser):
    """Keeps ordinary email formatting; drops scripts, event handlers, forms and anything unusual."""

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.out, self.skip = [], 0

    def _attrs(self, attrs):
        kept = []
        for k, v in attrs:
            if k not in _ALLOWED_ATTRS or v is None:
                continue
            v = v.strip()
            if k == "href" and not re.match(r"^(https?:|mailto:|tel:)", v, re.I):
                continue
            if k == "src" and not re.match(r"^(https:|cid:|data:image/(png|jpe?g|gif|webp);base64,)", v, re.I):
                continue
            if k == "style" and _BAD_STYLE_RE.search(v):
                continue
            kept.append(f'{k}="{html.escape(v, quote=True)}"')
        return kept

    def handle_starttag(self, tag, attrs):
        if tag in _DROP_WITH_CONTENT:
            self.skip += 1
            return
        if self.skip or tag not in _ALLOWED_TAGS:
            return
        self.out.append("<" + " ".join([tag] + self._attrs(attrs)) + ">")

    def handle_startendtag(self, tag, attrs):
        if tag in _DROP_WITH_CONTENT:
            return
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag in _DROP_WITH_CONTENT:
            self.skip = max(0, self.skip - 1)
            return
        if not self.skip and tag in _ALLOWED_TAGS and tag not in _VOID_TAGS:
            self.out.append(f"</{tag}>")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(html.escape(data, quote=False))

    def handle_entityref(self, name):
        if not self.skip:
            self.out.append(f"&{name};")

    def handle_charref(self, name):
        if not self.skip:
            self.out.append(f"&#{name};")


def sanitize_html(text):
    s = _Sanitizer()
    s.feed(text or "")
    s.close()
    return "".join(s.out).strip()


def text_to_html(text):
    """Plain text -> HTML that keeps every line and blank line, like Gmail/Outlook compose."""
    return "".join(f"<div>{html.escape(line.rstrip()) or '<br>'}</div>" for line in (text or "").strip("\n").split("\n"))


def html_to_text(text):
    t = re.sub(r"(?is)<(script|style)\b.*?</\1>", "", text or "")
    t = re.sub(r"(?i)<br\s*/?>", "\n", t)
    t = re.sub(r"(?i)<li\b[^>]*>", "\n• ", t)
    t = re.sub(r"(?i)</(p|div|tr|h[1-6]|table|blockquote|ul|ol)>", "\n", t)
    t = re.sub(r"(?i)</t[dh]>", "  ", t)
    t = re.sub(r"<[^>]+>", "", t)
    t = html.unescape(t).replace("\xa0", " ")
    t = re.sub(r"[ \t]+\n", "\n", t)
    return re.sub(r"\n{3,}", "\n\n", t).strip()


def extract_inline_images(body):
    """Pictures pasted into the template/signature travel as inline attachments (cid:),
    because Gmail and Outlook block pictures embedded as data: links."""
    images = []

    def swap(m):
        n = len(images) + 1
        mime = m.group(1).lower().replace("image/jpg", "image/jpeg")
        cid = f"img{n}@carriermailer"
        images.append({"name": f"image{n}.{mime.split('/')[1].replace('jpeg', 'jpg')}", "content_type": mime,
                       "content_id": cid, "b64": re.sub(r"\s+", "", m.group(2))})
        return f'src="cid:{cid}"'

    return DATA_IMG_RE.sub(swap, body), images


# ------------------------------------------------------------------ settings
SETTINGS_TEXT = """[microsoft]
# Copy these two values from your app registration's Overview page
# (see README.md, step 1). They are IDs, not passwords.
client_id = {client_id}
tenant_id = {tenant_id}

[sending]
# Seconds to wait between emails. Microsoft 365 allows at most 30 a minute,
# so anything below 2 is raised to 2.
delay_seconds = {delay_seconds:g}

# Most emails to send per day, across all campaigns. Microsoft's hard limit is
# 10,000 recipients a day, but a mailbox that suddenly emails hundreds of
# outside addresses can get blocked from sending, so start low and raise slowly.
daily_cap = {daily_cap}
"""


def load_settings():
    cfg = configparser.ConfigParser()
    cfg.read(SETTINGS, encoding="utf-8")
    try:
        delay = cfg.getfloat("sending", "delay_seconds", fallback=3.0)
        cap = cfg.getint("sending", "daily_cap", fallback=300)
    except ValueError as e:
        raise UserError(f"settings.ini has a value that is not a number: {e}") from None
    return {
        "client_id": cfg.get("microsoft", "client_id", fallback="").strip(),
        "tenant_id": cfg.get("microsoft", "tenant_id", fallback="").strip(),
        "delay_seconds": max(delay, MIN_DELAY),
        "daily_cap": cap,
    }


def save_settings(client_id, tenant_id, daily_cap, delay_seconds):
    client_id, tenant_id = (client_id or "").strip(), (tenant_id or "").strip()
    if client_id and not GUID_RE.match(client_id):
        raise UserError("The Application (client) ID should look like 1a2b3c4d-1234-5678-9abc-1234567890ab.")
    if tenant_id and not (GUID_RE.match(tenant_id) or DOMAIN_RE.match(tenant_id)):
        raise UserError("The Directory (tenant) ID should look like 1a2b3c4d-1234-5678-9abc-1234567890ab.")
    try:
        daily_cap, delay_seconds = int(daily_cap), float(delay_seconds)
    except (TypeError, ValueError):
        raise UserError("Daily limit and pause must be numbers.") from None
    if not 1 <= daily_cap <= 10000:
        raise UserError("Daily limit must be between 1 and 10,000.")
    if not MIN_DELAY <= delay_seconds <= 120:
        raise UserError("Pause between emails must be between 2 and 120 seconds.")
    SETTINGS.write_text(SETTINGS_TEXT.format(client_id=client_id, tenant_id=tenant_id,
                                             delay_seconds=delay_seconds, daily_cap=daily_cap),
                        encoding="utf-8")
    return load_settings()


def make_client(settings=None):
    s = settings or load_settings()
    return OutlookClient(s["client_id"], s["tenant_id"])


# ------------------------------------------------------------------ carrier list
_rows_cache = {"mtime": None, "rows": []}


def load_rows():
    if not DATA.exists():
        raise UserError("The carrier list has not been created yet. Upload the Excel file in Settings, "
                        'or run: python extract_emails.py "D:\\Carrier List (updated).xlsx"')
    mtime = DATA.stat().st_mtime
    if _rows_cache["mtime"] != mtime:
        with DATA.open(encoding="utf-8-sig", newline="") as f:
            _rows_cache["rows"] = list(csv.DictReader(f))
        _rows_cache["mtime"] = mtime
    return _rows_cache["rows"]


def list_info():
    rows = load_rows()
    return {"rows": len(rows), "unique_emails": len({r["email"] for r in rows}),
            "ports": len({r["port"] for r in rows}),
            "updated": datetime.fromtimestamp(DATA.stat().st_mtime).strftime("%Y-%m-%d %H:%M")}


def port_counts(rows):
    unique = Counter(port for port, _ in {(r["port"], r["email"]) for r in rows})
    return [{"name": p, "count": unique[p]} for p in sorted(unique, key=str.casefold)]


def service_counts(rows, port):
    mine = [r for r in rows if r["port"] == port]
    return [{"name": s, "count": n} for s, n in Counter(r["service"] for r in mine).most_common()]


def resolve_ports(wanted, all_ports):
    chosen = []
    for w in wanted:
        exact = [p for p in all_ports if norm(p) == norm(w)]
        if exact:
            chosen.append(exact[0])
            continue
        partial = [p for p in all_ports if norm(w) and norm(w) in norm(p)]
        if len(partial) == 1:
            chosen.append(partial[0])
            continue
        if partial:
            raise UserError(f'"{w}" matches several ports: ' + "; ".join(partial) + ". Use the full name.")
        close = difflib.get_close_matches(w, all_ports, n=5, cutoff=0.5)
        hint = " Did you mean: " + "; ".join(close) + "?" if close else ""
        raise UserError(f'No port called "{w}".{hint}')
    if not chosen:
        raise UserError("Choose a port.")
    return list(dict.fromkeys(chosen))


def resolve_services(wanted, available):
    chosen = []
    for w in (s for s in wanted if s and s.strip()):  # blank = all services
        match = [s for s in available if norm(s) == norm(w)]
        if not match:
            raise UserError(f'No service "{w}" at the chosen port. Available: ' + ", ".join(available))
        chosen.append(match[0])
    return list(dict.fromkeys(chosen))


def build_recipients(rows, ports, services):
    """One entry per unique email address, with every port/service it was listed under."""
    recips = {}
    for r in rows:
        if r["port"] in ports and (not services or r["service"] in services):
            rec = recips.setdefault(r["email"], {"email": r["email"], "name": "", "ports": [], "services": []})
            if r["name"] and not rec["name"]:
                rec["name"] = r["name"]
            for key, val in (("ports", r["port"]), ("services", r["service"])):
                if val not in rec[key]:
                    rec[key].append(val)
    return list(recips.values())


# ------------------------------------------------------------------ templates, fields, signature
def field_label(name):
    return name.replace("_", " ").strip().capitalize()


def template_fields(*texts):
    """Shipment-detail fields: every {field} that is not filled in automatically, in order of appearance."""
    seen = []
    for text in texts:
        for f in FIELD_RE.findall(text or ""):
            if f not in BUILTIN_FIELDS and f not in seen:
                seen.append(f)
    return seen


def list_templates():
    names = {p.stem for p in TEMPLATES.glob("*.txt")} | {p.stem for p in TEMPLATES.glob("*.html")}
    return sorted(names, key=str.casefold)


def _parse_template(path):
    text = path.read_text(encoding="utf-8-sig")
    first, _, body = text.partition("\n")
    if not first.lower().startswith("subject:"):
        raise UserError(f"{path.name}: the first line must start with 'Subject:'")
    is_html = path.suffix.lower() in (".html", ".htm")
    body = body.lstrip("\r\n")
    return {"name": path.stem, "path": path, "subject": first.split(":", 1)[1].strip(),
            "body": sanitize_html(body) if is_html else body, "html": is_html}


def load_template(name, strict=False):
    """strict=True (web screen): only names of files inside the templates folder."""
    if strict:
        if not TEMPLATE_NAME_RE.match(name or ""):
            raise UserError("Choose a template.")
        candidates = [TEMPLATES / f"{name}.html", TEMPLATES / f"{name}.txt"]
    else:
        candidates = [Path(name), HERE / name, TEMPLATES / name,
                      TEMPLATES / f"{name}.html", TEMPLATES / f"{name}.txt"]
    path = next((p for p in candidates if p.is_file()), None)
    if path is None:
        raise UserError(f"Template not found: {name}")
    return _parse_template(path)


def template_for_editing(name):
    t = load_template(name, strict=True)
    body = t["body"] if t["html"] else text_to_html(t["body"])
    return {"name": t["name"], "subject": t["subject"], "body": body, "was_text": not t["html"],
            "fields": [{"name": f, "label": field_label(f)} for f in template_fields(body, t["subject"])],
            "files": list_template_files(t["name"])}


def save_template(name, subject, body, old_name=None):
    name = (name or "").strip()
    if not TEMPLATE_NAME_RE.match(name):
        raise UserError("Template name: use letters, numbers, spaces, - or _ (up to 60 characters).")
    subject = " ".join((subject or "").split())
    if not subject:
        raise UserError("The subject cannot be empty.")
    body = sanitize_html(body)
    if not html_to_text(body) and "<img" not in body:
        raise UserError("The email text cannot be empty.")
    TEMPLATES.mkdir(exist_ok=True)
    path = TEMPLATES / f"{name}.html"
    path.write_text(f"Subject: {subject}\n\n{body}\n", encoding="utf-8")
    (TEMPLATES / f"{name}.txt").unlink(missing_ok=True)  # the formatted version replaces the plain one
    if old_name and old_name != name and TEMPLATE_NAME_RE.match(old_name):
        src, dst = template_files_dir(old_name), template_files_dir(name)
        if src.is_dir() and not dst.exists():
            shutil.copytree(src, dst)  # a renamed copy keeps its attached files
    return _parse_template(path)


def template_files_dir(name):
    return TEMPLATES / f"{name}_files"


def list_template_files(name):
    d = template_files_dir(name)
    if not d.is_dir():
        return []
    return [{"name": p.name, "size": p.stat().st_size} for p in sorted(d.iterdir()) if p.is_file()]


def read_template_files(name):
    d = template_files_dir(name)
    return [(p.name, p.read_bytes()) for p in sorted(d.iterdir()) if p.is_file()] if d.is_dir() else []


def _check_template_name_exists(name):
    if not TEMPLATE_NAME_RE.match(name or "") or not any(
            (TEMPLATES / f"{name}{ext}").exists() for ext in (".html", ".txt")):
        raise UserError("Save the template first, then attach files to it.")


def add_template_file(name, filename, data):
    _check_template_name_exists(name)
    filename = Path(filename or "").name.strip()
    if not filename or filename in (".", "..") or not FILE_NAME_RE.match(filename):
        raise UserError("That file name cannot be used. Rename the file and try again.")
    others = sum(f["size"] for f in list_template_files(name) if f["name"] != filename)
    if others + len(data) > MAX_ATTACH_BYTES:
        raise UserError("Files attached to a template must add up to 3 MB or less.")
    d = template_files_dir(name)
    d.mkdir(parents=True, exist_ok=True)
    (d / filename).write_bytes(data)
    return list_template_files(name)


def remove_template_file(name, filename):
    _check_template_name_exists(name)
    (template_files_dir(name) / Path(filename or "x").name).unlink(missing_ok=True)
    return list_template_files(name)


def load_signature():
    return sanitize_html(SIGNATURE.read_text(encoding="utf-8")) if SIGNATURE.exists() else ""


def save_signature(body):
    body = sanitize_html(body)
    if not html_to_text(body) and "<img" not in body:
        body = ""
    SIGNATURE.write_text(body, encoding="utf-8")
    return body


def fill(text, fields, escape=False):
    for key, val in fields.items():
        text = text.replace("{" + key + "}", html.escape(val) if escape else val)
    return text


def recipient_fields(rec):
    return {"port": " / ".join(rec["ports"]), "service": ", ".join(rec["services"]),
            "name": rec["name"], "email": rec["email"]}


def render_email(tpl, rec, values=None, signature=""):
    """Build one email. Returns subject, body (ready to send), html flag, inline pictures,
    a preview version (pictures still embedded) and the filled text used for checks."""
    fields = {k: v for k, v in (values or {}).items() if k not in BUILTIN_FIELDS}
    fields.update(recipient_fields(rec))
    subject = fill(tpl["subject"], fields)
    if tpl["html"]:
        filled = fill(tpl["body"], fields, escape=True)
        doc = EMAIL_WRAPPER.replace("{content}", filled + ("<div><br></div>" + signature if signature else ""))
        body, inline = extract_inline_images(doc)
        return {"subject": subject, "body": body, "html": True, "inline": inline, "preview": doc, "check": filled}
    filled = fill(tpl["body"], fields)
    body = filled.rstrip() + ("\n\n" + html_to_text(signature) if signature else "")
    return {"subject": subject, "body": body, "html": False, "inline": [], "preview": body, "check": filled}


def template_problems(subject, text, fields=(), values=None):
    problems = [f"Replace the placeholder {m} with your real details."
                for m in sorted(set(FILL_ME_RE.findall(subject + "\n" + text)))]
    values = values or {}
    problems += [f'Fill in "{field_label(f)}" in the shipment details.'
                 for f in fields if not str(values.get(f, "")).strip()]
    return problems


# ------------------------------------------------------------------ do-not-email list, log
def load_unsubscribes():
    if not UNSUB.exists():
        return set()
    found = set()
    for line in UNSUB.read_text(encoding="utf-8-sig").splitlines():
        found.update(e.lower() for e in EMAIL_RE.findall(line.split("#", 1)[0]))
    return found


def add_unsubscribes(text, note=""):
    """Add every address found in text. note becomes a # comment line above them."""
    existing = load_unsubscribes()
    new = sorted({e.lower() for e in EMAIL_RE.findall(text or "")} - existing)
    if new:
        current = UNSUB.read_text(encoding="utf-8-sig") if UNSUB.exists() else ""
        prefix = "" if not current or current.endswith("\n") else "\n"
        if note:
            prefix += f"# {note}\n"
        with UNSUB.open("a", encoding="utf-8") as f:
            f.write(prefix + "\n".join(new) + "\n")
    return new, len(existing) + len(new)


# ------------------------------------------------------------------ bounces
BOUNCE_SUBJECT_RE = re.compile(
    r"undeliver|not (?:be )?delivered|couldn't be delivered|delivery (?:status notification \(failure|failure|"
    r"has failed|failed|problem)|mail delivery failed|failure notice|returned mail|returned to sender|non-?delivery",
    re.I)
NOT_BOUNCE_SUBJECT_RE = re.compile(r"^\s*(?:delivered|read|relayed|delivery receipt|automatic reply|out of office)\b"
                                   r"|\bdelay(?:ed)?\b|\bwarning\b|still trying|will retry", re.I)
BOUNCE_SENDER_RE = re.compile(r"^(?:postmaster|mailer-daemon|mail-daemon|microsoftexchange[0-9a-f]*)@", re.I)
SOFT_BOUNCE_RE = re.compile(r"\b4\.\d{1,3}\.\d{1,3}\b|quota|mailbox (?:is )?full|insufficient (?:storage|space)|"
                            r"temporar|try again later", re.I)
_NDR_CUT_RE = re.compile(r"original message headers|-{3,}\s*original message|^received:\s", re.I | re.M)
_REMOTE_SAID_RE = re.compile(r"remote server returned '([^']+)'", re.I)
_SMTP_CODE_RE = re.compile(r"\b[45]\d\d\b[ -]+\(?[45]\.\d{1,3}\.\d{1,3}\b")
_REASON_HINT_RE = re.compile(r"wasn't found|does not exist|doesn't exist|no such|unknown|rejected|not found|"
                             r"unavailable|disabled|inactive|quota|full|blocked|refused|invalid|"
                             r"couldn't be delivered|could not be delivered|failed", re.I)


def is_bounce_notice(subject, sender):
    """True for an 'Undeliverable' style notice; false for replies, auto-replies, delays, receipts."""
    subject = subject or ""
    if NOT_BOUNCE_SUBJECT_RE.search(subject) and not re.search(r"undeliver|fail", subject, re.I):
        return False
    return bool(BOUNCE_SUBJECT_RE.search(subject) or BOUNCE_SENDER_RE.match(sender or ""))


def bounce_reason(text, subject=""):
    """A short, human-readable reason from a bounce notice."""
    head = _NDR_CUT_RE.split(text or "", 1)[0]
    lines = [" ".join(line.split()) for line in head.splitlines()]
    lines = [line for line in lines if line and len(line) < 400]
    for line in lines:
        if m := _REMOTE_SAID_RE.search(line):
            return m.group(1)[:180]
    for pattern in (_SMTP_CODE_RE, _REASON_HINT_RE):
        for line in lines:
            if pattern.search(line):
                return line[:180]
    return ("Bounce notice: " + subject)[:180]


def find_bounces(client, since=None):
    """Read bounce notices in the inbox (and junk) since the first send of the last 30 days and
    match them to carriers that were emailed. Only notices are opened; other mail is not read."""
    sent_rows = [r for r in read_log() if r["status"] == "sent"]
    sent = {}
    for r in sent_rows:
        sent.setdefault(r["email"].lower(), set()).update(p for p in r["port"].split(" / ") if p)
    if since is None:
        cutoff = datetime.now() - timedelta(days=30)
        recent = [t for t in (datetime.fromisoformat(r["timestamp"]) for r in sent_rows) if t >= cutoff]
        since = min(recent) - timedelta(hours=1) if recent else cutoff
    since_utc = since.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    unsub = load_unsubscribes()
    found, checked, notices, unmatched = {}, 0, 0, 0
    for folder in ("inbox", "junkemail"):
        for msg in client.iter_messages(folder, since_utc):
            checked += 1
            subject = msg.get("subject") or ""
            sender = ((msg.get("from") or {}).get("emailAddress") or {}).get("address") or ""
            if not is_bounce_notice(subject, sender):
                continue
            notices += 1
            text = client.message_text(msg["id"])
            emails = {e.lower() for e in EMAIL_RE.findall(subject + "\n" + text)} & sent.keys()
            if not emails:
                unmatched += 1
                continue
            reason = bounce_reason(text, subject)
            when = msg.get("receivedDateTime") or ""
            for e in emails:
                if e not in found or when > found[e]["date"]:
                    found[e] = {"email": e, "ports": sorted(sent[e]), "reason": reason, "date": when,
                                "soft": bool(SOFT_BOUNCE_RE.search(reason)), "listed": e in unsub}
    return {"since": since.strftime("%b %d, %Y %H:%M"), "checked": checked, "notices": notices,
            "unmatched": unmatched, "bounces": sorted(found.values(), key=lambda b: b["email"])}


def read_log():
    if not LOG.exists():
        return []
    with LOG.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


class SendLog:
    def __init__(self):
        new = not LOG.exists() or LOG.stat().st_size == 0
        self.f = LOG.open("a", encoding="utf-8-sig" if new else "utf-8", newline="")
        self.w = csv.DictWriter(self.f, fieldnames=LOG_FIELDS)
        if new:
            self.w.writeheader()

    def write(self, **row):
        row["timestamp"] = datetime.now().isoformat(timespec="seconds")
        self.w.writerow(row)
        self.f.flush()

    def close(self):
        self.f.close()


def sent_today(log_rows=None):
    today = date.today().isoformat()
    return sum(1 for r in (read_log() if log_rows is None else log_rows)
               if r["status"] == "sent" and r["timestamp"].startswith(today))


def history():
    by = {}
    for r in read_log():
        h = by.setdefault(r["campaign"], {"campaign": r["campaign"], "sent": 0, "failed": 0,
                                          "first": r["timestamp"], "last": r["timestamp"]})
        if r["status"] == "sent":
            h["sent"] += 1
        elif r["status"] == "failed":
            h["failed"] += 1
        h["first"], h["last"] = min(h["first"], r["timestamp"]), max(h["last"], r["timestamp"])
    return sorted(by.values(), key=lambda h: h["last"], reverse=True)


# ------------------------------------------------------------------ attachments
def read_files(paths):
    out = []
    for p in map(Path, paths):
        if not p.is_file():
            raise UserError(f"Attachment not found: {p}")
        out.append((p.name, p.read_bytes()))
    return out


def encode_attachments(files):
    """files: [(name, bytes)] -> [(name, base64_text)]."""
    return [(name, base64.b64encode(data).decode("ascii")) for name, data in files]


# ------------------------------------------------------------------ planning and sending
def plan_campaign(port_names, service_names, template_name, campaign=None, limit=None,
                  strict_template=False, settings=None, values=None, include_signature=True, extra_files=()):
    """Work out exactly who would get which email, without sending anything.
    values: shipment details for the template's own {fields}. extra_files: [(name, bytes)] for this send."""
    settings = settings or load_settings()
    rows = load_rows()
    ports = resolve_ports(port_names, sorted({r["port"] for r in rows}))
    services = resolve_services(service_names or [], sorted({r["service"] for r in rows if r["port"] in ports}))
    tpl = load_template(template_name, strict=strict_template)
    fields = template_fields(tpl["body"], tpl["subject"])  # boxes in the order they appear in the email
    values = {k: " ".join(str(v).split()) for k, v in (values or {}).items() if k in fields}
    detail = " / ".join(values[f] for f in fields if values.get(f))
    campaign = (campaign or "").strip() or " | ".join(
        x for x in (tpl["name"], " + ".join(ports), detail[:90]) if x)
    recips = build_recipients(rows, ports, services)
    if not recips:
        raise UserError("No emails found for that port and service.")
    signature = load_signature() if include_signature else ""
    files = read_template_files(tpl["name"]) + list(extra_files)

    unsub = load_unsubscribes()
    log_rows = read_log()
    already = {r["email"] for r in log_rows if r["campaign"] == campaign and r["status"] == "sent"}
    today_count = sent_today(log_rows)
    cap = settings["daily_cap"]
    room = max(cap - today_count, 0)
    limit = room if limit in (None, "") else min(room, max(int(limit), 0))

    status, todo = {}, []
    for rec in recips:
        if rec["email"] in unsub:
            status[rec["email"]] = "skip: on do-not-email list"
        elif rec["email"] in already:
            status[rec["email"]] = "skip: already sent in this campaign"
        else:
            todo.append(rec)
    for i, rec in enumerate(todo):
        status[rec["email"]] = ("will send" if i < limit else
                                "later: daily limit reached" if i >= room else "later: beyond limit")
    batch = todo[:limit]
    sample = batch[0] if batch else recips[0]
    first = render_email(tpl, sample, values, signature)
    picture_bytes = sum(len(i["b64"]) * 3 // 4 for i in first["inline"])
    if sum(len(d) for _, d in files) + picture_bytes > MAX_ATTACH_BYTES:
        raise UserError("Attachments and pictures must add up to 3 MB or less per email.")
    return {
        "campaign": campaign, "ports": ports, "services": services, "template": tpl,
        "fields": fields, "values": values, "signature": signature,
        "attachments": encode_attachments(files), "attachment_names": [n for n, _ in files],
        "recips": recips, "todo": todo, "batch": batch, "status": status,
        "n_unsub": sum(1 for r in recips if r["email"] in unsub),
        "n_done": sum(1 for r in recips if r["email"] in already and r["email"] not in unsub),
        "sent_today": today_count, "cap": cap, "delay": settings["delay_seconds"],
        "sample_email": first, "sample_to": sample["email"],
        "problems": template_problems(first["subject"], first["check"] + "\n" + html_to_text(signature),
                                      fields, values),
    }


def write_preview(plan):
    """Write the full recipient list with a status per address. Returns the path, or None."""
    PREVIEWS.mkdir(exist_ok=True)
    path = PREVIEWS / (re.sub(r"[^\w-]+", "_", plan["campaign"]).strip("_")[:80] + ".csv")
    try:
        with path.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["email", "name", "port", "services", "status"])
            for rec in plan["recips"]:
                w.writerow([rec["email"], rec["name"], " / ".join(rec["ports"]),
                            ", ".join(rec["services"]), plan["status"][rec["email"]]])
    except PermissionError:
        return None  # open in Excel
    return path


def send_one(client, plan, rec, to=None, subject_prefix=""):
    e = render_email(plan["template"], rec, plan["values"], plan["signature"])
    client.send_mail(to or rec["email"], subject_prefix + e["subject"], e["body"], html=e["html"],
                     to_name="" if to else rec["name"], attachments=plan["attachments"], inline=e["inline"])


def send_test(client, plan, to):
    sample = next(r for r in plan["recips"] if r["email"] == plan["sample_to"])
    send_one(client, plan, sample, to=to, subject_prefix="[TEST] ")


def send_batch(plan, client, on_event=None, should_stop=lambda: False):
    """Send plan['batch'] one email at a time, logging each attempt.
    on_event(kind, message) is called with kind 'sent' or 'failed'.
    Returns {'sent', 'failed', 'stopped', 'left'}."""
    on_event = on_event or (lambda kind, msg: print(msg))
    batch = plan["batch"]
    log = SendLog()
    sent = failed = streak = 0
    stopped = ""
    try:
        for i, rec in enumerate(batch, 1):
            if should_stop():
                stopped = "Stopped by you."
                break
            row = {"campaign": plan["campaign"], "port": " / ".join(rec["ports"]),
                   "services": ", ".join(rec["services"]), "email": rec["email"]}
            try:
                send_one(client, plan, rec)
            except (GraphError, OSError) as e:
                failed += 1
                streak += 1
                detail = str(e) if isinstance(e, GraphError) else f"network error, may or may not have gone out: {e}"
                log.write(**row, status="failed", detail=detail[:300])
                on_event("failed", f"[{i}/{len(batch)}] FAILED {rec['email']}: {detail}")
                if streak >= 3:
                    stopped = ("Stopped: 3 failures in a row. This usually means a sign-in, "
                               "permission or sending-limit problem.")
                    break
            else:
                sent += 1
                streak = 0
                log.write(**row, status="sent", detail="")
                on_event("sent", f"[{i}/{len(batch)}] sent   {rec['email']}")
            if i < len(batch):
                end = time.time() + plan["delay"]
                while time.time() < end and not should_stop():
                    time.sleep(0.2)
    except KeyboardInterrupt:
        stopped = "Stopped by you."
    finally:
        log.close()
    return {"sent": sent, "failed": failed, "stopped": stopped, "left": len(plan["todo"]) - sent}
