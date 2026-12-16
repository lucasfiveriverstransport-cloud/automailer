"""Shared logic for Carrier Mailer, used by both the web screen (web_app.py) and the
command line (send_emails.py): carrier list, templates (formatted HTML), signature,
shipment-detail fields, planning a campaign, sending, the sent log, the do-not-email
list, the failed-and-bounced list and settings."""
import base64
import configparser
import csv
import difflib
import errno
import html
import http.client
import io
import json
import re
import shutil
import socket
import sqlite3
import ssl
import threading
import time
import urllib.error
from collections import Counter
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

import customers
import extract_emails
from gmail_api import GmailClient
from outlook_graph import GraphError, OutlookClient

HERE = Path(__file__).resolve().parent
DATA = HERE / "carrier_emails.csv"
SETTINGS = HERE / "settings.ini"
LOG_DB = HERE / "send_log.db"                               # every email sent or failed (SQLite)
LOG = HERE / "sent_log.csv"                                 # the old send log: moved into LOG_DB on first start
LOG_ARCHIVE = HERE / "backup" / "sent_log_before_database.csv"  # where the old file is kept after that
UNSUB = HERE / "unsubscribes.txt"
BAD = HERE / "bad_emails.csv"                               # every address that failed or bounced
REMOVED_BACKUP = HERE / "backup" / "removed_carriers.csv"  # carrier rows taken out, for "Put back"
BOUNCE_STATE = HERE / "bounce_check.json"                  # when the inbox was last checked
REPLIES = HERE / "replies.json"                            # who emailed back, and when (for follow-ups)
TEMPLATES = HERE / "templates"
PREVIEWS = HERE / "previews"
SIGNATURE = HERE / "signature.html"

LOG_FIELDS = ["timestamp", "campaign", "port", "services", "email", "status", "detail"]
EMAIL_RE = extract_emails.EMAIL_RE
FILL_ME_RE = re.compile(r"\[(?:your|company)[^\]]*\]", re.I)
# {delivery} = a detail you must fill in; {pickup_date|ASAP} = optional, "ASAP" when left empty;
# {notes|} = optional, and the whole line is left out of the email when it is empty.
FIELD_RE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)(?:\|([^{}<>\n]{0,80}))?\}")
BUILTIN_FIELDS = ("port", "service", "name", "email", "company", "first_name", "city", "group", "signature")
SIGNATURE_TOKEN = "{signature}"  # where the signature goes in a template; without it, it goes at the very end
AUDIENCES = ("carriers", "customers", "follow_up")
TEMPLATE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _-]{0,59}$")
# Names Windows keeps for devices: a file called con.html or nul.html can break or vanish
WINDOWS_RESERVED_RE = re.compile(r"^(con|prn|aux|nul|com[0-9]|lpt[0-9])$", re.I)
FILE_NAME_RE = re.compile(r'^[^\\/:*?"<>|\x00-\x1f]{1,120}$')
GUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
DOMAIN_RE = re.compile(r"^[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$")
DATA_IMG_RE = re.compile(r'src="data:(image/(?:png|jpe?g|gif|webp));base64,([A-Za-z0-9+/=\s]+)"', re.I)
MAX_ATTACH_BYTES = 3 * 1024 * 1024  # files + pictures per email (Microsoft's limit for this kind of send)
MIN_DELAY = 2.0  # Microsoft 365 allows at most 30 messages a minute
MAX_BCC = 50  # most carriers in one BCC email (Microsoft allows 500; fewer looks less like bulk mail)
IMPORTANCE = ("auto", "high", "normal", "low")  # auto: high for customers, normal for carriers
PERSONAL_FIELDS = ("name", "first_name", "company", "email", "city")  # differ per person: blank in a BCC email

# Outlook's default look: Calibri 11pt. Every email is wrapped in this.
EMAIL_WRAPPER = ('<html><head><meta charset="utf-8"></head><body>'
                 '<div style="font-family:Calibri,Arial,Helvetica,sans-serif;font-size:11pt;color:#000000">'
                 '{content}</div></body></html>')


class UserError(Exception):
    """A problem the person using the tool can fix (unknown port, template problem, ...)."""


class TemplateExists(UserError):
    """Saving would replace another template with the same name: the page asks first."""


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


# Text copied from a web page brings settings like "font-kerning: inherit" and "border-width: 0px" along on every
# word. They change nothing in how the email looks, but make it many times longer than its text, which is one of the
# things spam filters look at. Only settings that repeat what is already so are taken out.
_NO_EFFECT_RE = re.compile(r"font-(?:stretch|optical-sizing|size-adjust|kerning|feature-settings|variation-settings|"
                           r"language-override|variant(?:-[a-z-]+)?)")
_INHERITED = {"font-family", "font-size", "font-style", "font-weight", "line-height", "color", "letter-spacing",
              "word-spacing", "text-align", "text-indent", "text-transform", "white-space", "direction"}
_ZERO = {"0", "0px", "0pt", "0in", "0cm", "0em"}
_BOX_RE = re.compile(r"(margin|padding|border)(?:-[a-z-]+)?")


def _no_effect(tag, prop, value):
    if value == "inherit" and _NO_EFFECT_RE.fullmatch(prop):
        return True
    if tag not in ("span", "div"):  # others (links, tables, headings...) have a look of their own to override
        return False
    if value == "inherit":
        return prop in _INHERITED
    if box := _BOX_RE.fullmatch(prop):
        if box.group(1) != "border":
            return value in _ZERO
        return ((prop == "border" or prop.endswith("-width")) and value in _ZERO
                or (prop == "border" or prop.endswith(("-style", "-image"))) and value == "none"
                or prop.endswith("-color") and value == "currentcolor")
    return (prop, value) in (("vertical-align", "baseline"), ("direction", "ltr"))


def clean_style(tag, style):
    """The style without the settings that change nothing. Left exactly as it is when there are none."""
    parts = [p.strip() for p in style.split(";") if p.strip()]
    if any(p.count(q) % 2 for p in parts for q in "'\"") or any(":" not in p for p in parts):
        return style  # a ; inside quotes, or not a normal style: leave it alone
    items = [(k.strip().lower(), re.sub(r"\s*!important$", "", v.strip().lower()), p)
             for p in parts for k, v in [p.split(":", 1)]]
    names = Counter(k for k, _, _ in items)
    drop = {i for i, (k, v, _) in enumerate(items)
            if _no_effect(tag, k, v) and names[k] == 1 and not (k.startswith("font-") and "font" in names)}
    for box in ("margin", "padding", "border"):  # "margin: 0" may undo a "margin-left" next to it: all or nothing
        mine = {i for i, (k, _, _) in enumerate(items) if (m := _BOX_RE.fullmatch(k)) and m.group(1) == box}
        if not mine <= drop:
            drop -= mine
    return "; ".join(p for i, (_, _, p) in enumerate(items) if i not in drop) if drop else style


class _Sanitizer(HTMLParser):
    """Keeps ordinary email formatting; drops scripts, event handlers, forms and anything unusual."""

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.out, self.skip = [], 0
        self.spans = []  # for each open <span>: was it kept?

    def _attrs(self, tag, attrs):
        kept = []
        for k, v in attrs:
            if k not in _ALLOWED_ATTRS or v is None:
                continue
            v = v.strip()
            if k == "href" and not re.match(r"^(https?:|mailto:|tel:)", v, re.I):
                continue
            if k == "src" and not re.match(r"^(https:|cid:|data:image/(png|jpe?g|gif|webp);base64,)", v, re.I):
                continue
            if k == "style":
                if _BAD_STYLE_RE.search(v):
                    continue
                v = clean_style(tag, v)
                if not v:
                    continue
            kept.append(f'{k}="{html.escape(v, quote=True)}"')
        return kept

    def handle_starttag(self, tag, attrs):
        if tag in _DROP_WITH_CONTENT:
            self.skip += 1
            return
        if self.skip or tag not in _ALLOWED_TAGS:
            return
        kept = self._attrs(tag, attrs)
        if tag == "span":
            self.spans.append(bool(kept))
            if not kept:  # a <span> that says nothing
                return
        self.out.append("<" + " ".join([tag] + kept) + ">")

    def handle_startendtag(self, tag, attrs):
        if tag in _DROP_WITH_CONTENT:
            return
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag in _DROP_WITH_CONTENT:
            self.skip = max(0, self.skip - 1)
            return
        if not self.skip and tag in _ALLOWED_TAGS and tag not in _VOID_TAGS:
            if tag == "span" and not (self.spans.pop() if self.spans else False):
                return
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
PROVIDERS = {"microsoft": "Microsoft 365 / Outlook", "google": "Google Workspace / Gmail"}
GOOGLE_ID_RE = re.compile(r"^[0-9]+-[A-Za-z0-9_]+\.apps\.googleusercontent\.com$")

SETTINGS_TEXT = """[account]
# Which mailbox sends the emails: microsoft (Microsoft 365 / Outlook) or google (Google Workspace / Gmail)
provider = {provider}

[microsoft]
# Copy these two values from your app registration's Overview page
# (see README.md, step 1). They are IDs, not passwords.
client_id = {client_id}
tenant_id = {tenant_id}

[google]
# From Google Cloud console > APIs & Services > Credentials > OAuth client ID (type: Desktop app).
# For a desktop app the "secret" is not really secret, but keep this file to yourself anyway.
client_id = {google_client_id}
client_secret = {google_client_secret}

[sending]
# Seconds to wait between emails. Microsoft 365 allows at most 30 a minute,
# so anything below 2 is raised to 2.
delay_seconds = {delay_seconds:g}

# Most emails to send per day, across all campaigns. Microsoft's hard limit is
# 10,000 recipients a day; Google Workspace allows 2,000 and a free Gmail account
# 500. A mailbox that suddenly emails hundreds of outside addresses can get
# blocked from sending, so start low and raise slowly.
daily_cap = {daily_cap}

# Most people to email per hour (everyone in a BCC email counts): one limit for
# sends to customers, one for sends to carriers. The carriers' limit counts every
# email of the last hour, the customers' limit only those to customers.
# Microsoft advises at most 400 to 500 outside people an hour for one mailbox.
# 0 = no hourly limit.
hourly_cap = {hourly_cap}
hourly_cap_carriers = {hourly_cap_carriers}

[footer]
# Adds "If you would rather not hear from us, reply STOP..." under every email
# that does not say how to opt out yet: yes or no
opt_out_line = {opt_out_line}

# Your company's postal address, shown in small print under every email.
# Empty = left out. (US law asks for one in every commercial email.)
postal_address = {postal_address}
"""

HOURLY_CAP = 400      # Microsoft's strict advice for outside people per hour from one mailbox
DAILY_ADVICE = 1000   # and its standard advice per day


def load_settings():
    cfg = configparser.ConfigParser(interpolation=None)  # a % in a value is just a %
    try:
        cfg.read(SETTINGS, encoding="utf-8-sig")
    except (configparser.Error, UnicodeDecodeError) as e:
        raise UserError("settings.ini is damaged and cannot be read. Fix it in Notepad, or delete it and fill in "
                        f"the Settings page again. ({str(e).splitlines()[0]})") from None
    try:
        delay = cfg.getfloat("sending", "delay_seconds", fallback=3.0)
        cap = cfg.getint("sending", "daily_cap", fallback=300)
        hourly = cfg.getint("sending", "hourly_cap", fallback=HOURLY_CAP)
        carriers = cfg.getint("sending", "hourly_cap_carriers", fallback=hourly)  # one limit for all before version 15
    except ValueError as e:
        raise UserError(f"settings.ini has a value that is not a number: {e}") from None
    provider = cfg.get("account", "provider", fallback="microsoft").strip().lower()
    return {
        "provider": provider if provider in PROVIDERS else "microsoft",
        "client_id": cfg.get("microsoft", "client_id", fallback="").strip(),
        "tenant_id": cfg.get("microsoft", "tenant_id", fallback="").strip(),
        "google_client_id": cfg.get("google", "client_id", fallback="").strip(),
        "google_client_secret": cfg.get("google", "client_secret", fallback="").strip(),
        "delay_seconds": max(delay, MIN_DELAY),
        "daily_cap": cap,
        "hourly_cap": max(hourly, 0), "hourly_cap_carriers": max(carriers, 0),
        "opt_out_line": cfg.get("footer", "opt_out_line", fallback="yes").strip().lower() not in ("no", "off", "false", "0"),
        "postal_address": cfg.get("footer", "postal_address", fallback="").strip(),
    }


def save_settings(client_id, tenant_id, daily_cap, delay_seconds, provider=None,
                  google_client_id=None, google_client_secret=None, hourly_cap=None, opt_out_line=None,
                  postal_address=None, hourly_cap_carriers=None):
    """Values left as None keep what is saved now."""
    old = load_settings()
    provider = (provider or old["provider"]).strip().lower()
    if provider not in PROVIDERS:
        raise UserError("Choose Microsoft 365 or Google Workspace.")
    g_id = (old["google_client_id"] if google_client_id is None else google_client_id).strip()
    g_secret = (old["google_client_secret"] if google_client_secret is None else google_client_secret).strip()
    if g_id and not GOOGLE_ID_RE.match(g_id):
        raise UserError("The Google client ID should end in .apps.googleusercontent.com "
                        "(copy it from Google Cloud console > Credentials).")
    if g_secret and (len(g_secret) < 10 or " " in g_secret):
        raise UserError("The Google client secret looks wrong. It usually starts with GOCSPX-.")
    client_id, tenant_id = (client_id or "").strip(), (tenant_id or "").strip()
    if client_id and not GUID_RE.match(client_id):
        raise UserError("The Application (client) ID should look like 1a2b3c4d-1234-5678-9abc-1234567890ab.")
    if tenant_id and not (GUID_RE.match(tenant_id) or DOMAIN_RE.match(tenant_id)):
        raise UserError("The Directory (tenant) ID should look like 1a2b3c4d-1234-5678-9abc-1234567890ab.")
    try:
        daily_cap, delay_seconds = int(daily_cap), float(delay_seconds)
        hourly_cap = old["hourly_cap"] if hourly_cap is None else int(hourly_cap)
        hourly_cap_carriers = old["hourly_cap_carriers"] if hourly_cap_carriers is None else int(hourly_cap_carriers)
    except (TypeError, ValueError):
        raise UserError("The daily limit, the hourly limit and the pause must be numbers.") from None
    if not 1 <= daily_cap <= 10000:
        raise UserError("Daily limit must be between 1 and 10,000.")
    if not MIN_DELAY <= delay_seconds <= 120:
        raise UserError("Pause between emails must be between 2 and 120 seconds.")
    if any(cap != 0 and not MAX_BCC <= cap <= 10000 for cap in (hourly_cap, hourly_cap_carriers)):
        raise UserError(f"The hourly limit must be between {MAX_BCC} and 10,000 people, or 0 for no hourly limit.")
    opt_out_line = old["opt_out_line"] if opt_out_line is None else bool(opt_out_line)
    postal_address = " ".join(str(old["postal_address"] if postal_address is None else postal_address).split())
    if len(postal_address) > 200:
        raise UserError("The postal address can be up to 200 characters.")
    tmp = SETTINGS.with_suffix(".tmp")
    tmp.write_text(SETTINGS_TEXT.format(provider=provider, client_id=client_id, tenant_id=tenant_id,
                                        google_client_id=g_id, google_client_secret=g_secret,
                                        delay_seconds=delay_seconds, daily_cap=daily_cap, hourly_cap=hourly_cap,
                                        hourly_cap_carriers=hourly_cap_carriers,
                                        opt_out_line="yes" if opt_out_line else "no",
                                        postal_address=postal_address), encoding="utf-8")
    try:
        extract_emails.swap_in(tmp, SETTINGS)
    except PermissionError:
        tmp.unlink(missing_ok=True)
        raise UserError("settings.ini is open in another program. Close it and try again.") from None
    return load_settings()


def ids_ok(s):
    if s["provider"] == "google":
        return bool(s["google_client_id"] and s["google_client_secret"])
    return bool(s["client_id"] and s["tenant_id"])


def make_client(settings=None):
    """The sending client for the chosen mailbox: Microsoft 365 or Google. Both have the same methods."""
    s = settings or load_settings()
    if s["provider"] == "google":
        return GmailClient(s["google_client_id"], s["google_client_secret"])
    return OutlookClient(s["client_id"], s["tenant_id"])


# ------------------------------------------------------------------ carrier list
_rows_cache = {"mtime": None, "rows": []}
_customer_cache = {"mtime": None, "rows": []}


def load_customer_rows():
    """The customer list in the same shape as carrier rows: the group stands where the port is."""
    path = customers.DATA
    if not path.exists():
        raise UserError("The customer list has not been added yet. Upload it on the Customer list tab.")
    mtime = path.stat().st_mtime
    if _customer_cache["mtime"] != mtime:
        try:
            records = customers.load_current()
        except customers.ListError as e:
            raise UserError(str(e)) from None
        rows, seen = [], set()
        for r in records:
            email = r["email"].strip("<>").lower()
            if not r["group"] or not EMAIL_RE.fullmatch(email) or (r["group"], email) in seen:
                continue
            seen.add((r["group"], email))
            name, company = r["name"].lstrip("'"), r["company"].lstrip("'")
            rows.append({"port": r["group"], "service": "Customer", "email": email, "name": name,
                         "first_name": customers.first_name(name), "company": company, "city": r["city"].lstrip("'")})
        _customer_cache.update(mtime=mtime, rows=rows)
    if not _customer_cache["rows"]:
        raise UserError("The customer list is empty. Upload your customers on the Customer list tab.")
    return _customer_cache["rows"]


def customer_info():
    rows = load_customer_rows()
    return {"unique_emails": len({r["email"] for r in rows}), "groups": len({r["port"] for r in rows}),
            "updated": datetime.fromtimestamp(customers.DATA.stat().st_mtime).strftime("%Y-%m-%d %H:%M")}


def load_rows(kind="carriers"):
    if kind == "customers":
        return load_customer_rows()
    if not DATA.exists():
        raise UserError("The carrier list has not been added yet. Upload it on the Carrier list tab, "
                        'or run: python extract_emails.py "D:\\Carrier List (updated).xlsx"')
    mtime = DATA.stat().st_mtime
    if _rows_cache["mtime"] != mtime:
        rows, seen = [], set()
        for r in _read_carriers():
            # the file may have been edited by hand in Excel: tidy it up the same way every time
            email = r["email"].strip("<>").lower()
            port = " ".join(r["port"].split())
            service = " ".join(r["service"].split()) or "General"
            if not port or not EMAIL_RE.fullmatch(email) or (port, service, email) in seen:
                continue
            seen.add((port, service, email))
            rows.append({"port": port, "service": service, "email": email, "name": " ".join(r["name"].split())})
        _rows_cache["rows"] = rows
        _rows_cache["mtime"] = mtime
    if not _rows_cache["rows"]:
        raise UserError("The carrier list is empty. Upload your carrier list on the Carrier list tab.")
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
            rec = recips.setdefault(r["email"], {"email": r["email"], "name": "", "ports": [], "services": [],
                                                 "first_name": "", "company": "", "city": ""})
            for key in ("name", "first_name", "company", "city"):
                if r.get(key) and not rec[key]:
                    rec[key] = r[key]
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
        for f, _ in FIELD_RE.findall(text or ""):
            if f not in BUILTIN_FIELDS and f not in seen:
                seen.append(f)
    return seen


def optional_fields(*texts):
    """Fields that only ever appear with a fallback ({field|...}), so they may be left empty."""
    required, optional = set(), set()
    for text in texts:
        for m in FIELD_RE.finditer(text or ""):
            (optional if m.group(2) is not None else required).add(m.group(1))
    return optional - required


def field_info(*texts):
    opt = optional_fields(*texts)
    return [{"name": f, "label": field_label(f), "optional": f in opt} for f in template_fields(*texts)]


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
            "fields": field_info(body, t["subject"]),
            "files": list_template_files(t["name"])}


def save_template(name, subject, body, old_name=None, replace=False):
    """old_name: the template that was open (None for a new one). Saving under the name of a different template
    that already exists raises TemplateExists, unless replace is True (you said yes to replacing it)."""
    name = (name or "").strip()
    if not TEMPLATE_NAME_RE.match(name):
        raise UserError("Template name: use letters, numbers, spaces, - or _ (up to 60 characters).")
    if WINDOWS_RESERVED_RE.match(name.strip()):
        raise UserError(f'"{name}" is a name Windows keeps for itself. Choose another template name.')
    same = {t.casefold(): t for t in list_templates()}.get(name.casefold())  # Windows ignores upper/lower case
    if same and same.casefold() != (old_name or "").strip().casefold() and not replace:
        raise TemplateExists(f'There is already a template called "{same}". Replace it with this one?')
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


_BLOCK_TAGS = ("tr", "li", "p", "div")


def drop_blank_lines(text, fields, is_html):
    """Leave out every line (or table row) holding an optional {field|} that is empty."""
    for key in {m.group(1) for m in FIELD_RE.finditer(text) if m.group(2) == ""}:
        if (fields.get(key) or "").strip():
            continue
        tok = re.escape("{" + key + "|}")
        if is_html:
            for tag in _BLOCK_TAGS:
                inner = rf"(?:(?!<{tag}\b|</{tag}>).)*?"
                text = re.sub(rf"<{tag}\b[^>]*>{inner}{tok}{inner}</{tag}>", "", text, flags=re.S | re.I)
        else:
            text = re.sub(rf"^[^\n]*{tok}[^\n]*(?:\n|$)", "", text, flags=re.M)
    return text


def fill(text, fields, escape=False):
    """Put the values into {field} and {field|fallback} in one pass, so a value that itself
    contains {something} is never filled in again. Unknown fields are left as they are."""
    def swap(m):
        key, fallback = m.group(1), m.group(2)
        val = (fields.get(key) or "").strip()
        if not val:
            if fallback is None:
                return m.group(0) if key not in fields else ""
            val = html.unescape(fallback) if escape else fallback
        return html.escape(val) if escape else val
    return FIELD_RE.sub(swap, text)


OPT_OUT = "If you would rather not hear from us, reply STOP and we will not email you again."
HAS_OPT_OUT_RE = re.compile(r"\bunsubscribe\b|\bopt(?:ing)?[ -]?out\b|\brepl(?:y|ying)\s+(?:with\s+)?\W?(?:stop|remove)\b|"
                            r"\brather not (?:hear|receive|get)\b|\bno longer (?:wish|want) to (?:receive|hear|get)\b|"
                            r"\b(?:remove|take) (?:me|you) (?:from|off)\b", re.I)


def has_opt_out(tpl, signature=""):
    """Does the email itself already say how to stop getting emails?"""
    text = tpl["body"] + "\n" + signature
    return bool(HAS_OPT_OUT_RE.search(" ".join(html_to_text(text).split()) if tpl["html"] else text))


def footer_lines(tpl, signature, settings):
    """The small print to add under an email: how to opt out and the postal address, each only when it is
    switched on (or filled in) in Settings and the email does not have it yet."""
    out = []
    if settings["opt_out_line"] and not has_opt_out(tpl, signature):
        out.append(OPT_OUT)
    address = settings["postal_address"]
    if address and norm(address) not in norm(html_to_text(tpl["body"] + " " + signature)):
        out.append(address)
    return out


def recipient_fields(rec):
    return {"port": " / ".join(rec["ports"]), "group": " / ".join(rec["ports"]),
            "service": ", ".join(rec["services"]), "name": rec["name"], "email": rec["email"],
            "first_name": rec.get("first_name", ""), "company": rec.get("company", ""), "city": rec.get("city", "")}


def render_email(tpl, rec, values=None, signature="", footer=()):
    """Build one email. Returns subject, body (ready to send), html flag, inline pictures,
    a preview version (pictures still embedded) and the filled text used for checks.
    footer: lines of small print at the very end (see footer_lines)."""
    fields = {k: v for k, v in (values or {}).items() if k not in BUILTIN_FIELDS}
    fields.update(recipient_fields(rec))
    subject = " ".join(fill(tpl["subject"], fields).split())
    if tpl["html"]:
        filled = fill(drop_blank_lines(tpl["body"], fields, True), fields, escape=True)
        if SIGNATURE_TOKEN in filled:  # the template says where the signature goes
            content = filled.replace(SIGNATURE_TOKEN, signature, 1).replace(SIGNATURE_TOKEN, "")
        else:
            content = filled + ("<div><br></div>" + signature if signature else "")
        if footer:
            content += ('<div><br></div><div style="color:#777777;font-size:9pt">'
                        + "<br>".join(html.escape(x, quote=False) for x in footer) + "</div>")
        doc = EMAIL_WRAPPER.replace("{content}", content)
        body, inline = extract_inline_images(doc)
        return {"subject": subject, "body": body, "html": True, "inline": inline, "preview": doc,
                "check": filled.replace(SIGNATURE_TOKEN, "")}
    filled = fill(drop_blank_lines(tpl["body"], fields, False), fields)
    if SIGNATURE_TOKEN in filled:
        body = filled.replace(SIGNATURE_TOKEN, html_to_text(signature), 1).replace(SIGNATURE_TOKEN, "").rstrip()
    else:
        body = filled.rstrip() + ("\n\n" + html_to_text(signature) if signature else "")
    if footer:
        body += "\n\n" + "\n".join(footer)
    return {"subject": subject, "body": body, "html": False, "inline": [], "preview": body,
            "check": filled.replace(SIGNATURE_TOKEN, "")}


def template_problems(subject, text, fields=(), values=None):
    problems = [f"Replace the placeholder {m} with your real details."
                for m in sorted(set(FILL_ME_RE.findall(subject + "\n" + text)))]
    values = values or {}
    problems += [f'Fill in "{field_label(f)}" in the shipment details.'
                 for f in fields if not str(values.get(f, "")).strip()]
    leftover = sorted({m.group(0) for m in FIELD_RE.finditer(subject + "\n" + text)
                       if m.group(1) not in BUILTIN_FIELDS and m.group(1) not in fields})
    problems += [f"The email still contains {x}, which nothing fills in. Check its spelling in the template."
                 for x in leftover]
    return problems


# ------------------------------------------------------------------ do-not-email list, log
def load_unsubscribes():
    if not UNSUB.exists():
        return set()
    found = set()
    for line in extract_emails.decode_text(UNSUB.read_bytes()).splitlines():
        found.update(extract_emails.find_emails(line.split("#", 1)[0]))
    return found


def add_unsubscribes(text, note=""):
    """Add every address found in text. note becomes a # comment line above them."""
    existing = load_unsubscribes()
    new = sorted(set(extract_emails.find_emails(text)) - existing)
    if new:
        raw = UNSUB.read_bytes() if UNSUB.exists() else b""
        current = extract_emails.decode_text(raw)
        prefix = "" if not current or current.endswith("\n") else "\n"
        if note:
            prefix += f"# {note}\n"
        try:
            try:
                raw.decode("utf-8")
            except UnicodeDecodeError:  # saved by Notepad as "Unicode" or "ANSI": adding to it as it is would damage it
                tmp = UNSUB.with_suffix(".tmp")
                tmp.write_text("\n".join(current.splitlines()) + "\n", encoding="utf-8")
                extract_emails.swap_in(tmp, UNSUB)
            with UNSUB.open("a", encoding="utf-8") as f:
                f.write(prefix + "\n".join(new) + "\n")
        except PermissionError:
            raise UserError("unsubscribes.txt is open in another program. Close it and try again.") from None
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
# Notices about YOUR mailbox, not about the address: the mail service stopped it from sending.
SENDER_BLOCKED_RE = re.compile(r"\b5\.1\.8\s+access denied|bad outbound sender|\b5\.1\.90\b|\b5\.7\.70[58]\b|"
                               r"ErrorExceededMessageLimit|ErrorMessageSubmissionBlocked", re.I)
# The other side took the email for spam: the address itself may be fine...
SPAM_REJECT_RE = re.compile(r"\b5\.7\.350\b|detected as spam|suspects? your message is spam|"
                            r"(?:looks like|considered|classified as|identified as|because of) spam", re.I)
# ...unless the notice also says that the address is not there
DEAD_ADDRESS_RE = re.compile(r"\b5\.1\.(?:0|1|10)\b|\b5\.4\.1\b|recipient address rejected|user unknown|"
                             r"does not exist|doesn't exist|wasn't found", re.I)
SENDER_BLOCKED = ("The mail service is blocking your mailbox from sending, because it suspects spam or a limit was "
                  "reached. Ask your email admin to check \"Restricted entities\" in Microsoft Defender "
                  "(security.microsoft.com) before you send more.")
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


AUTO_REPLY_RE = re.compile(r"^\W*(?:automatic reply|auto(?:matic)?[ -]?(?:reply|response)|out of (?:the )?office|"
                           r"autoreply|away from (?:the )?office|on vacation|accepted:|declined:|read:)", re.I)
STOP_RE = re.compile(r"^\W*stop\b\W*(?:$|please\b|sending\b|e-?mailing\b|from\b|on\b|sent\b|>)|"
                     r"^\W*(?:unsubscribe|remove me|opt[ -]?out)\b|\bunsubscribe\b|"
                     r"\bremove (?:me|us|my email) from (?:your|the|this) (?:list|mailing|emails?)\b|"
                     r"\b(?:do not|don't|please stop) (?:e-?mail|contact)(?:ing)? (?:me|us)\b", re.I)


def email_domain(email):
    return email.rsplit("@", 1)[-1].lower()


def is_stop_request(subject, preview):
    """A reply asking not to be emailed: "STOP", "unsubscribe", "remove me from your list"..."""
    subject = re.sub(r"^\s*(?:re|aw|sv|fw|fwd)\s*:\s*", "", subject or "", flags=re.I)
    return bool(re.fullmatch(r"\W*(?:stop|unsubscribe|remove me)\W*", subject, re.I)
                or STOP_RE.search(" ".join((preview or "").split())[:160]))


def find_bounces(client, after=None):
    """Read bounce notices in the Inbox and match them to carriers that were emailed.
    Looks at mail received since the first send of the last 30 days, or since `after` when that is
    later. Only notices are opened. For other mail only the sender, subject and first line are looked
    at, to note who replied (for follow-ups) and who asked to be taken off the list ("STOP").
    "blocked" is when the last notice came in that says YOUR mailbox may not send ("" = none), and "spam" lists the
    addresses whose mail service took the email for spam; neither is the address's fault.
    "matched" in the result lists each notice that matched a carrier ({"id", "emails"}), so it can be
    cleared once recorded."""
    sent_rows = read_log("WHERE status = 'sent'")
    sent, last_campaign = {}, {}
    for r in sent_rows:
        e = r["email"].lower()
        sent.setdefault(e, set()).update(p for p in r["port"].split(" / ") if p)
        last_campaign[e] = r["campaign"]
    sent_domains = {email_domain(e) for e in sent} - customers.FREE_DOMAINS
    replies, stops = {}, set()
    cutoff = datetime.now() - timedelta(days=30)
    recent = [t for t in (datetime.fromisoformat(r["timestamp"]) for r in sent_rows) if t >= cutoff]
    since = min(recent) - timedelta(hours=1) if recent else datetime.now()
    if after and after > since:
        since = after
    found, matched, checked, notices, unmatched, blocked, spam = {}, [], 0, 0, 0, "", set()
    if recent:  # nothing sent in the last 30 days: nothing to look for
        since_utc = since.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        for msg in client.iter_messages("inbox", since_utc):
            checked += 1
            subject = msg.get("subject") or ""
            sender = ((msg.get("from") or {}).get("emailAddress") or {}).get("address") or ""
            if not is_bounce_notice(subject, sender):
                s = sender.lower()
                if s and not AUTO_REPLY_RE.search(subject) and (s in sent or email_domain(s) in sent_domains):
                    when = msg.get("receivedDateTime") or ""
                    replies[s] = max(replies.get(s, ""), when)
                    if s in sent and is_stop_request(subject, msg.get("bodyPreview")):
                        stops.add(s)
                continue
            notices += 1
            text = client.message_text(msg["id"])
            head = _NDR_CUT_RE.split(text or "", 1)[0]
            if SENDER_BLOCKED_RE.search(head):  # nothing wrong with the address: your mailbox may not send
                blocked = max(blocked, msg.get("receivedDateTime") or "")
                continue
            emails = set(extract_emails.find_emails(subject + "\n" + text)) & sent.keys()
            if not emails:
                unmatched += 1  # not about a carrier: left alone
                continue
            matched.append({"id": msg["id"], "emails": sorted(emails)})
            reason = bounce_reason(text, subject)
            when = msg.get("receivedDateTime") or ""
            as_spam = bool(SPAM_REJECT_RE.search(head)) and not DEAD_ADDRESS_RE.search(head)
            if as_spam:
                spam |= emails
                reason = "Refused as spam: " + reason
            for e in emails:
                if e not in found or when > found[e]["date"]:
                    found[e] = {"email": e, "ports": sorted(sent[e]), "reason": reason, "date": when,
                                "soft": as_spam or bool(SOFT_BOUNCE_RE.search(reason)),
                                "campaign": last_campaign[e]}
    return {"since": since.strftime("%b %d, %Y %H:%M"), "checked": checked, "notices": notices,
            "unmatched": unmatched, "bounces": sorted(found.values(), key=lambda b: b["email"]),
            "replies": replies, "stops": sorted(stops), "matched": matched,
            "blocked": blocked, "spam": sorted(spam)}


# ------------------------------------------------------------------ replies (for follow-ups)
def load_replies():
    """{sender address: last time they emailed you (UTC, ISO)} from the inbox checks."""
    try:
        data = json.loads(REPLIES.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_replies(new):
    if not new:
        return
    data = load_replies()
    for e, when in new.items():
        data[e] = max(data.get(e, ""), when)
    tmp = REPLIES.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=0, sort_keys=True), encoding="utf-8")
    extract_emails.swap_in(tmp, REPLIES)


def _utc(ts):
    """A sent_log time (local, no zone) or a received time ("...Z") as a comparable UTC string."""
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return ""
    return (dt if dt.tzinfo else dt.astimezone()).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


def who_replied(first_sent):
    """first_sent: {email: when it was first emailed (sent_log time)}. Returns {email: reason} for everyone
    who wrote back after that: the address itself, or someone else at the same company (not gmail etc.)."""
    by_addr, by_domain = {}, {}
    for sender, when in load_replies().items():
        w = _utc(when)
        by_addr[sender] = w
        d = email_domain(sender)
        if d not in customers.FREE_DOMAINS:
            by_domain[d] = max(by_domain.get(d, ""), w)
    out = {}
    for e, ts in first_sent.items():
        start = _utc(ts)
        if by_addr.get(e, "") > start:
            out[e] = "skip: replied"
        elif by_domain.get(email_domain(e), "") > start:
            out[e] = "skip: someone at the same company replied"
    return out


# ------------------------------------------------------------------ failed and bounced list
# bad_emails.csv holds every address that failed to send (the address itself was refused) or
# bounced. A row's status says what happened to the address in the carrier list:
#   waiting      is being taken off the list (carrier_emails.csv was open in Excel)
#   removed      taken off the carrier list; never emailed again
#   not removed  bounced once in a way that may be temporary (for example a full mailbox);
#                a second such bounce on another day removes it
#   put back     you put it back on the list
BAD_FIELDS = ["date", "email", "what", "reason", "ports", "campaign", "status", "status_date"]
BLOCKED = ("removed", "waiting")
BAD_ADDRESS_RE = re.compile(r"recipient[^.]{0,40}(?:isn't|is not|not) valid|invalid recipient|invalidrecipients|"
                            r"invalid (?:smtp |e-?mail )?address|malformed (?:e-?mail )?address", re.I)
_bad_lock = threading.RLock()


def _stamp(dt=None):
    return (dt or datetime.now()).strftime("%Y-%m-%d %H:%M")


def _cell(text):
    """Text from a bounce notice, made safe to open in Excel (no formulas)."""
    text = " ".join(str(text or "").split())[:180]
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


def load_bad():
    if not BAD.exists():
        return []
    return [{k: (r.get(k) or "").strip() for k in BAD_FIELDS} for r in _read_table(BAD, need=("email", "status"))]


def _save_bad(rows):
    tmp = BAD.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=BAD_FIELDS)
        w.writeheader()
        w.writerows(rows)
    try:
        extract_emails.swap_in(tmp, BAD)
    except PermissionError:
        tmp.unlink(missing_ok=True)
        raise UserError(f"Close {BAD.name} in Excel so Carrier Mailer can update it.") from None


def blocked_emails(rows=None):
    """Addresses taken off the carrier list because they failed or bounced."""
    return {r["email"] for r in (load_bad() if rows is None else rows) if r["status"] in BLOCKED}


def _merge(rows, entry):
    """Add one failure or bounce to rows unless it is already known. Returns the new row or None."""
    soft = entry.pop("soft", False)
    mine = [r for r in rows if r["email"] == entry["email"]]
    if any(r["date"] == entry["date"] for r in mine) or any(r["status"] in BLOCKED for r in mine):
        return None  # recorded before, or already off the list
    put_back = max((r["status_date"] for r in mine if r["status"] == "put back"), default="")
    if entry["date"] <= put_back:
        return None  # happened before you put the address back
    kept = [r for r in mine if r["status"] == "not removed" and r["date"] > put_back]
    status = "waiting"
    if soft:
        if not kept:
            status = "not removed"
        elif all(r["date"][:10] == entry["date"][:10] for r in kept):
            return None  # the same temporary problem again on the same day
        else:
            entry["what"] = "Bounced twice, may be temporary"
    row = {**entry, "status": status, "status_date": _stamp()}
    if status == "waiting":
        for r in kept:
            r.update(status="waiting", status_date=row["status_date"])
    rows.append(row)
    return row


def _failure_entries():
    """Sends that Microsoft refused because of the address itself (not sign-in or limit problems)."""
    for r in read_log("WHERE status = 'failed'"):
        if BAD_ADDRESS_RE.search(r["detail"] or ""):
            yield {"date": r["timestamp"][:16].replace("T", " "), "email": r["email"].lower(),
                   "what": "Failed to send", "reason": _cell(r["detail"]), "ports": r["port"],
                   "campaign": r["campaign"]}


def _bounce_entry(b):
    try:
        when = _stamp(datetime.fromisoformat(b["date"].replace("Z", "+00:00")).astimezone())
    except ValueError:
        when = _stamp()
    return {"date": when, "email": b["email"], "what": "Bounced, may be temporary" if b["soft"] else "Bounced",
            "reason": _cell(b["reason"]), "ports": " / ".join(b["ports"]), "campaign": b["campaign"],
            "soft": b["soft"]}


def _read_table(path, need=()):
    try:
        return extract_emails.read_table(path, need)
    except extract_emails.ListError as e:
        raise UserError(str(e)) from None


def _read_carriers():
    """The rows of carrier_emails.csv as they are in the file."""
    return [{k: (r.get(k) or "").strip() for k in extract_emails.FIELDS} for r in _read_table(DATA, need=("port", "email"))]


def backup_removed(carrier_rows):
    """Keep the carrier rows that are taken out, so an address can be put back."""
    new = not REMOVED_BACKUP.exists()
    have = set()
    if not new:
        have = {(r.get("port"), r.get("service"), r.get("email")) for r in _read_table(REMOVED_BACKUP)}
    todo = {(c["port"], c["service"], c["email"].lower()): c.get("name", "") for c in carrier_rows}
    todo = {k: v for k, v in todo.items() if k not in have}
    if not todo:
        return
    REMOVED_BACKUP.parent.mkdir(exist_ok=True)
    try:
        with REMOVED_BACKUP.open("a", encoding="utf-8-sig" if new else "utf-8", newline="") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["removed_on", "port", "service", "email", "name"])
            for (port, service, email), name in todo.items():
                w.writerow([_stamp(), port, service, email, name])
    except PermissionError:
        raise UserError(f"{REMOVED_BACKUP.name} (in the backup folder) is open in Excel. Close it there and "
                        "try again.") from None


def _apply_removals(rows):
    """Take every 'waiting' address off carrier_emails.csv and emails_by_port.csv.
    Returns (number of addresses taken off, problem text or '')."""
    waiting = {r["email"] for r in rows if r["status"] == "waiting"}
    if not waiting:
        return 0, ""
    gone = []
    if DATA.exists():
        carriers = _read_carriers()
        gone = [c for c in carriers if c["email"].lower() in waiting]
        if gone:
            try:
                backup_removed(gone)
                extract_emails.write_lists([c for c in carriers if c["email"].lower() not in waiting],
                                           backup=False)  # "Undo last change" stays for your own edits
            except (extract_emails.ListError, UserError):
                return 0, (f"Close {DATA.name}, emails_by_port.csv and {REMOVED_BACKUP.name} in Excel: {len(waiting)} "
                           "bad address(es) will be taken off the list after that. They are not emailed in the meantime.")
    now = _stamp()
    for r in rows:
        if r["status"] == "waiting":
            r.update(status="removed", status_date=now)
    return len({c["email"].lower() for c in gone}), ""


def _load_state():
    try:
        return json.loads(BOUNCE_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def check_bad_emails(client=None, full=False):
    """Record sends that failed and emails that bounced in bad_emails.csv, and take those addresses
    off the carrier list. client: an OutlookClient allowed to read and move mail, or None to look at
    failed sends only; with a client, the recorded bounce emails are moved from the Inbox to Deleted
    Items. full: look at all bounce notices since the first send of the last 30 days instead of
    only the ones that came in since the last check."""
    bounce, started = None, datetime.now()
    if client is not None:  # reading the Inbox can take minutes: done first, so the lists stay free meanwhile
        last = _load_state().get("last")
        after = None if full or not last else datetime.fromisoformat(last) - timedelta(hours=1)
        bounce = find_bounces(client, after=after)
    with _bad_lock:
        rows = load_bad()
        new = [row for e in _failure_entries() if (row := _merge(rows, e))]
        if bounce is not None:
            new += [row for b in bounce["bounces"] if (row := _merge(rows, _bounce_entry(b)))]
            save_replies(bounce["replies"])
            if bounce["stops"]:
                added, _ = add_unsubscribes(" ".join(bounce["stops"]),
                                            note=f"Replied STOP or unsubscribe ({_stamp()})")
                bounce["stopped"] = added
        removed, problem = 0, ""
        if new or any(r["status"] == "waiting" for r in rows):
            _save_bad(rows)  # first, so nothing leaves the carrier list without being recorded
            removed, problem = _apply_removals(rows)
            _save_bad(rows)
        cleared, clear_failed = 0, 0
        if bounce is not None:
            # The bounce emails are recorded now: move them out of the Inbox to Deleted Items
            # (still restorable from Outlook). Never one whose address is not in bad_emails.csv.
            recorded = {r["email"] for r in rows}
            for notice in bounce["matched"]:
                if not set(notice["emails"]) <= recorded:
                    continue
                try:
                    client.move_to_deleted(notice["id"])
                    cleared += 1
                except GraphError as e:
                    clear_failed += e.status != 404  # 404: already moved
            BOUNCE_STATE.write_text(json.dumps({"last": started.isoformat(timespec="seconds")}), encoding="utf-8")
        return {"new": new, "removed": removed, "problem": problem, "bounce": bounce,
                "cleared": cleared, "clear_failed": clear_failed}


def remove_bad_now(email):
    """Take an address that bounced in a way that may be temporary off the carrier list anyway."""
    email = (email or "").strip().lower()
    with _bad_lock:
        rows = load_bad()
        mine = [r for r in rows if r["email"] == email and r["status"] == "not removed"]
        if not mine:
            raise UserError("That address is not waiting for a decision.")
        for r in mine:
            r.update(status="waiting", status_date=_stamp())
        _save_bad(rows)
        removed, problem = _apply_removals(rows)
        _save_bad(rows)
        if problem:
            raise UserError(problem)
        return removed


def put_back(email):
    """Put a removed address back on the carrier list, under the ports and services it had."""
    email = (email or "").strip().lower()
    with _bad_lock:
        rows = load_bad()
        mine = [r for r in rows if r["email"] == email and r["status"] in BLOCKED]
        if not mine:
            raise UserError("That address is not removed.")
        saved = []
        if REMOVED_BACKUP.exists():
            saved = [{k: r.get(k) or "" for k in extract_emails.FIELDS} for r in _read_table(REMOVED_BACKUP)
                     if (r.get("email") or "").lower() == email]
        added = []
        if saved and DATA.exists():
            carriers = _read_carriers()
            have = {(c["port"], c["service"], c["email"].lower()) for c in carriers}
            for s in saved:
                key = (s["port"], s["service"], email)
                if key not in have:
                    have.add(key)
                    added.append({"port": s["port"], "service": s["service"], "email": email, "name": s["name"]})
            if added:
                try:
                    extract_emails.write_lists(carriers + added, backup=False)
                except extract_emails.ListError as e:
                    raise UserError(str(e)) from None
        now = _stamp()
        for r in mine:
            r.update(status="put back", status_date=now)
        _save_bad(rows)
        return sorted({a["port"] for a in added})


# ------------------------------------------------------------------ the send log
# Every email sent or failed is one row in send_log.db, a SQLite database (built into Python, free).
# Unlike the old sent_log.csv, Excel cannot lock it, a crash cannot leave half a line, and looking things
# up stays fast however many emails are sent. "Download every email" on the History page gives it as a
# file that opens in Excel. Two sends can run at the same time; SQLite keeps their rows apart.
_log_lock = threading.RLock()
_log_ready = False
_INSERT = f"INSERT INTO sends ({', '.join(LOG_FIELDS)}) VALUES ({', '.join('?' * len(LOG_FIELDS))})"


def _read_csv_log(path):
    try:
        rows = extract_emails.read_table(path)
    except extract_emails.ListError:
        raise UserError(f"{path.name} is open in Excel. Close it there and try again: Carrier Mailer "
                        "is moving your send history into its database (once only).") from None
    # rows edited by hand may miss columns; fill them so nothing below trips over them
    return [{k: (r.get(k) or "") for k in LOG_FIELDS} for r in rows]


def _setup_log(con):
    """Make the table the first time, and bring in the rows of the old sent_log.csv once."""
    con.execute("PRAGMA journal_mode=WAL")  # reading the history never waits for a send that is writing
    con.executescript(f"""
        CREATE TABLE IF NOT EXISTS sends (id INTEGER PRIMARY KEY,
            {', '.join(f"{k} TEXT NOT NULL DEFAULT ''" for k in LOG_FIELDS)});
        CREATE INDEX IF NOT EXISTS sends_by_campaign ON sends (campaign, status);
        CREATE INDEX IF NOT EXISTS sends_by_time ON sends (timestamp);
        CREATE TABLE IF NOT EXISTS info (key TEXT PRIMARY KEY, value TEXT NOT NULL);""")
    if not LOG.exists():
        return
    if not con.execute("SELECT 1 FROM info WHERE key = 'imported sent_log.csv'").fetchone():
        rows = _read_csv_log(LOG)
        with con:  # all of it or nothing
            con.executemany(_INSERT, [tuple(r[k] for k in LOG_FIELDS) for r in rows])
            con.execute("INSERT INTO info VALUES ('imported sent_log.csv', ?)",
                        (f"{len(rows)} rows, {datetime.now().isoformat(timespec='seconds')}",))
    try:  # keep the old file, out of the way, so nobody keeps reading a list that no longer grows
        LOG_ARCHIVE.parent.mkdir(exist_ok=True)
        target = LOG_ARCHIVE if not LOG_ARCHIVE.exists() else \
            LOG_ARCHIVE.with_name(f"{LOG_ARCHIVE.stem} {datetime.now():%Y-%m-%d %H%M%S}.csv")
        LOG.replace(target)
    except OSError:
        pass  # open in Excel: moved next time


def _log_db():
    """An open connection to send_log.db (made, and filled from sent_log.csv, the first time)."""
    global _log_ready
    con = None
    try:
        new_file = not LOG_DB.exists()
        # one connection may be made in one thread and used in another; writes are kept apart by _log_lock
        con = sqlite3.connect(LOG_DB, timeout=30, check_same_thread=False)
        con.row_factory = sqlite3.Row
        if not _log_ready or new_file or LOG.exists():
            with _log_lock:
                _setup_log(con)
                _log_ready = True
        return con
    except BaseException as e:
        if con is not None:
            con.close()
        if isinstance(e, sqlite3.Error):
            raise UserError(f"The send log (send_log.db) could not be opened: {e}") from None
        raise


def read_log(where="", params=()):
    """The send log rows (oldest first), as dicts with LOG_FIELDS; `where` narrows it, e.g.
    read_log("WHERE campaign = ? AND status = 'sent'", (name,))."""
    with closing(_log_db()) as con:
        return [dict(r) for r in con.execute(f"SELECT {', '.join(LOG_FIELDS)} FROM sends {where} ORDER BY id", params)]


class SendLog:
    """Records each email the moment it is sent (or fails)."""
    def __init__(self):
        self.con = _log_db()

    def write(self, **row):
        row["timestamp"] = datetime.now().isoformat(timespec="seconds")
        with _log_lock, self.con:  # saved for good before the next email goes out
            self.con.execute(_INSERT, tuple(str(row.get(k) or "") for k in LOG_FIELDS))

    def close(self):
        self.con.close()


# Failures after which the email certainly did not go out: this PC could not reach the mail service at all, or the
# mail service turned the whole request down (signed out, not allowed to send, too many emails, too busy).
NEVER_LEFT_RE = re.compile(r"getaddrinfo failed|\[WinError 100(?:50|51|65)\]|^HTTP (?:401|403|429|503):")


def tried_in(campaign, started):
    """{email: "sent" or "failed"} for everyone a send reached or tried since `started`. Left out: failures where
    the email certainly never left, so carrying on with the send tries those people again."""
    out = {}
    for r in read_log("WHERE campaign = ? AND timestamp >= ?", (campaign, started)):
        if r["status"] == "sent" or (out.get(r["email"]) != "sent" and not NEVER_LEFT_RE.search(r["detail"])):
            out[r["email"]] = r["status"]
    return out


def sent_today(log_rows=None):
    today = date.today().isoformat()
    if log_rows is not None:
        return sum(1 for r in log_rows if r["status"] == "sent" and r["timestamp"].startswith(today))
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    with closing(_log_db()) as con:
        return con.execute("SELECT COUNT(*) FROM sends WHERE status = 'sent' AND timestamp >= ? AND timestamp < ?",
                           (today, tomorrow)).fetchone()[0]


def emailed_since(days):
    """Everyone emailed in the last `days` days, in any campaign."""
    since = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
    with closing(_log_db()) as con:
        return {r[0].lower() for r in con.execute(
            "SELECT DISTINCT email FROM sends WHERE status = 'sent' AND timestamp > ?", (since,))}


def hour_wait(n, cap, lane="carriers"):
    """Seconds to wait until n more people fit under the hourly limit (0 = send now). The carriers' limit counts
    every send; the customers' limit only sends to customers, so a big carrier send does not hold those up."""
    if not cap:
        return 0
    now = datetime.now()
    with closing(_log_db()) as con:
        times = [r[0] for r in con.execute(
            "SELECT timestamp FROM sends WHERE status = 'sent' AND timestamp > ? "
            + ("AND services = 'Customer' " if lane == "customers" else "") + "ORDER BY timestamp",
            ((now - timedelta(hours=1)).isoformat(timespec="seconds"),))]
    over = len(times) + n - cap
    if over <= 0 or not times:
        return 0
    free = datetime.fromisoformat(times[min(over, len(times)) - 1]) + timedelta(hours=1)
    return min(max((free - now).total_seconds(), 0) + 1, 3601)


def gap_after(n, delay, hourly_cap):
    """Seconds to wait after an email to n people. A BCC email to 20 counts as 20 people, so it waits longer:
    that spreads the hourly limit evenly instead of sending hundreds in a burst."""
    return max(delay, n * 3600 / hourly_cap if hourly_cap else 0)


def history():
    """One line per campaign: emails sent and failed, first and last time, and whether it went to customers
    only (a follow-up of a campaign that reached carriers goes to carriers, see task_lane)."""
    with closing(_log_db()) as con:
        rows = con.execute("""
            SELECT campaign, SUM(status = 'sent') AS sent, SUM(status = 'failed') AS failed,
                   MIN(timestamp) AS "first", MAX(timestamp) AS "last",
                   SUM(status = 'sent' AND services != 'Customer') = 0 AS to_customers
            FROM sends GROUP BY campaign ORDER BY MIN(id)""").fetchall()
    out = [{**dict(r), "to_customers": bool(r["to_customers"])} for r in rows]
    return sorted(out, key=lambda h: h["last"], reverse=True)


def log_csv():
    """The whole send log as CSV text for Excel (cells starting with = + - @ cannot run as formulas)."""
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(LOG_FIELDS)
    for r in read_log():
        w.writerow(["'" + v if v[:1] in ("=", "+", "-", "@") else v for v in (r[k] for k in LOG_FIELDS)])
    return out.getvalue()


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
def _contact_details():
    """{email: {name, first_name, company, city}} from the customer and carrier lists, for follow-ups."""
    out = {}
    for kind in ("customers", "carriers"):
        try:
            rows = load_rows(kind)
        except UserError:
            continue
        for r in rows:
            d = out.setdefault(r["email"], {"name": "", "first_name": "", "company": "", "city": ""})
            for k in d:
                if r.get(k) and not d[k]:
                    d[k] = r[k]
    return out


def campaign_list():
    """Earlier campaigns that can be followed up: name, people emailed, first and last send."""
    return [h for h in history() if h["sent"]]


def follow_up_recipients(source, days, skip_replied=True):
    """Everyone emailed in campaign `source`. Returns (recipients, {email: status} for people to leave out:
    emailed less than `days` days ago, or (skip_replied) people who wrote back since)."""
    sent = read_log("WHERE campaign = ? AND status = 'sent'", (source,))
    if not sent:
        raise UserError(f'Nobody was emailed in the campaign "{source}". Pick another one.')
    first, last, recips = {}, {}, {}
    details = _contact_details()
    for r in sent:
        e = r["email"].lower()
        first.setdefault(e, r["timestamp"])
        last[e] = max(last.get(e, ""), r["timestamp"])
        rec = recips.setdefault(e, {"email": e, "ports": [], "services": [], **details.get(
            e, {"name": "", "first_name": "", "company": "", "city": ""})})
        for key, vals in (("ports", r["port"].split(" / ")), ("services", r["services"].split(", "))):
            rec[key] += [v for v in vals if v and v not in rec[key]]
    hold = who_replied(first) if skip_replied else {}
    cutoff = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
    for e, ts in last.items():
        if e not in hold and ts > cutoff:
            hold[e] = f"later: emailed less than {days} day{'s' if days != 1 else ''} ago"
    return list(recips.values()), hold


def task_lane(audience, recips):
    """Which of the two send tasks a send belongs to: "carriers" or "customers". A follow-up goes with
    the people it is for (customers are listed under the service "Customer")."""
    if audience in ("carriers", "customers"):
        return audience
    return "customers" if recips and all(r["services"] == ["Customer"] for r in recips) else "carriers"


def plan_campaign(port_names, service_names, template_name, campaign=None, limit=None,
                  strict_template=False, settings=None, values=None, include_signature=True, extra_files=(),
                  resend=False, audience="carriers", follow_up=None, reserved=0, importance="auto",
                  bcc_size=0, exclude=(), rest_days=0):
    """Work out exactly who would get which email, without sending anything.
    values: shipment details for the template's own {fields}. extra_files: [(name, bytes)] for this send.
    resend: also email carriers already emailed in this campaign (the do-not-email list still applies).
    audience: "carriers" (port_names = ports), "customers" (port_names = customer groups) or "follow_up"
    (follow_up = {"campaign": earlier campaign, "days": wait at least this long, "skip_replied": bool}).
    reserved: emails another send running at the same time is still going to send today; they count
    against today's limit too.
    importance: "high", "normal", "low", or "auto" (high for customers, normal for carriers).
    bcc_size: carriers only. Send one email to yourself with up to this many carriers in BCC, instead of
    one email per carrier. Everyone in a group gets the same email.
    exclude: addresses already sent or tried in this same send (when carrying on after a restart).
    rest_days: leave out everyone emailed in the last so many days, in any campaign (0 = do not look)."""
    settings = settings or load_settings()
    if audience not in AUDIENCES:
        raise UserError("Choose who the email is for.")
    tpl = load_template(template_name, strict=strict_template)
    fields = template_fields(tpl["body"], tpl["subject"])  # boxes in the order they appear in the email
    optional = optional_fields(tpl["body"], tpl["subject"])
    values = {k: " ".join(str(v).split()) for k, v in (values or {}).items() if k in fields}
    detail = " / ".join(values[f] for f in fields if values.get(f))
    hold = {}
    if audience == "follow_up":
        follow_up = follow_up or {}
        source = (follow_up.get("campaign") or "").strip()
        if not source:
            raise UserError("Choose the earlier send to follow up.")
        days = follow_up.get("days", 3)
        recips, hold = follow_up_recipients(source, days, follow_up.get("skip_replied", True))
        ports, services = [f"Follow-up of {source}"], []
        campaign = (campaign or "").strip() or f"{tpl['name']} | follow-up of {source}"[:200]
    else:
        rows = load_rows(audience)
        if audience == "customers" and not [p for p in port_names if p and p.strip()]:
            raise UserError("Tick at least one customer group.")
        ports = resolve_ports(port_names, sorted({r["port"] for r in rows}))
        services = (resolve_services(service_names or [], sorted({r["service"] for r in rows if r["port"] in ports}))
                    if audience == "carriers" else [])
        campaign = (campaign or "").strip() or " | ".join(
            x for x in (tpl["name"], " + ".join(ports), detail[:90]) if x)
        recips = build_recipients(rows, ports, services)
    if not recips:
        raise UserError("No emails found for that port and service." if audience == "carriers"
                        else "No emails found in those groups.")
    signature = load_signature() if include_signature else ""
    files = read_template_files(tpl["name"]) + list(extra_files)

    footer = footer_lines(tpl, signature, settings)
    unsub = load_unsubscribes()
    bad = blocked_emails()
    resting = emailed_since(rest_days) if rest_days else set()
    rested = f"later: emailed in the last {rest_days} day{'s' if rest_days != 1 else ''}"
    already = {r["email"] for r in read_log("WHERE campaign = ? AND status = 'sent'", (campaign,))}
    today_count = sent_today()
    cap = settings["daily_cap"]
    reserved = max(int(reserved or 0), 0)
    room = max(cap - today_count - reserved, 0)
    limit = room if limit in (None, "") else min(room, max(int(limit), 0))

    status, todo = {}, []
    for rec in recips:
        if rec["email"] in unsub:
            status[rec["email"]] = "skip: on do-not-email list"
        elif rec["email"] in bad:
            status[rec["email"]] = "skip: failed or bounced before"
        elif rec["email"] in exclude:
            status[rec["email"]] = "skip: already done in this send"
        elif rec["email"] in already and not resend:
            status[rec["email"]] = "skip: already sent in this campaign"
        elif rec["email"] in hold:
            status[rec["email"]] = hold[rec["email"]]
        elif rec["email"] in resting:
            status[rec["email"]] = rested
        else:
            todo.append(rec)
    for i, rec in enumerate(todo):
        again = " again" if rec["email"] in already else ""
        status[rec["email"]] = ("will send" + again if i < limit else
                                "later: daily limit reached" if i >= room else "later: beyond limit")
    batch = todo[:limit]
    sample = batch[0] if batch else recips[0]
    lane = task_lane(audience, recips)
    importance = (importance or "auto").lower()
    if importance not in IMPORTANCE:
        raise UserError("Choose High, Normal or Low importance.")
    if importance == "auto":
        importance = "high" if lane == "customers" else "normal"
    try:
        bcc_size = int(bcc_size or 0)
    except (TypeError, ValueError):
        raise UserError("The BCC group size must be a whole number.") from None
    bcc_note = ""
    if bcc_size:
        if audience != "carriers":
            raise UserError("BCC groups are for sends to carriers only.")
        if not 2 <= bcc_size <= MAX_BCC:
            raise UserError(f"A BCC group must have between 2 and {MAX_BCC} carriers.")
        blank = personal_fields_without_fallback(tpl["subject"], tpl["body"])
        if blank:
            ex = next((f for f in ("name", "first_name") if f in blank), blank[0])
            word = {"name": "there", "first_name": "there", "company": "your company"}.get(ex, "...")
            names = [f"{{{f}}}" for f in blank]
            bcc_note = (f"In a BCC email everyone gets the same text, so "
                        f"{', '.join(names[:-1]) + ' and ' + names[-1] if len(names) > 1 else names[0]} "
                        f"will be left blank. To show a word instead, write it like {{{ex}|{word}}} in the template.")
    groups = [batch[i:i + bcc_size] for i in range(0, len(batch), bcc_size)] if bcc_size else []
    first = render_email(tpl, group_recipient(groups[0] if groups else [sample]) if bcc_size else sample,
                         values, signature, footer)
    picture_bytes = sum(len(i["b64"]) * 3 // 4 for i in first["inline"])
    if sum(len(d) for _, d in files) + picture_bytes > MAX_ATTACH_BYTES:
        raise UserError("Attachments and pictures must add up to 3 MB or less per email.")
    lately = emailed_since(RECENT_DAYS)
    plan = {
        "audience": audience, "lane": lane, "reserved": reserved, "importance": importance, "footer": footer,
        "rest_days": rest_days, "n_rested": sum(1 for v in status.values() if v == rested),
        "n_lately": sum(1 for r in batch if r["email"] in lately), 
        "hourly_cap": settings["hourly_cap_carriers" if lane == "carriers" else "hourly_cap"],
        "bcc_size": bcc_size, "bcc_groups": len(groups), "bcc_note": bcc_note,
        "sample_bcc": [r["email"] for r in groups[0]] if groups else [],
        "n_replied": sum(1 for v in hold.values() if v.startswith("skip")),
        "n_recent": sum(1 for v in hold.values() if v.startswith("later")),
        "campaign": campaign, "resend": bool(resend), "ports": ports, "services": services, "template": tpl,
        "fields": fields, "optional": sorted(optional), "values": values, "signature": signature,
        "attachments": encode_attachments(files), "attachment_names": [n for n, _ in files],
        "recips": recips, "todo": todo, "batch": batch, "status": status,
        "n_unsub": sum(1 for r in recips if r["email"] in unsub),
        "n_bad": sum(1 for r in recips if r["email"] in bad and r["email"] not in unsub),
        "n_done": sum(1 for r in recips if r["email"] in already and r["email"] not in unsub | bad),
        "sent_today": today_count, "cap": cap, "delay": settings["delay_seconds"],
        "sample_email": first, "sample_to": sample["email"],
        "problems": template_problems(first["subject"], first["check"] + "\n" + html_to_text(signature),
                                      [f for f in fields if f not in optional], values),
    }
    plan["spam_check"] = spam_check(plan, settings)
    return plan


RECENT_DAYS = 3  # emailed again within this many days: pointed out in the preview
_LOUD_RE = re.compile(r"!{2,}|\${2,}|\b(?:urgent|act now|free|guarantee[d]?|limited time|winner)\b", re.I)


def spam_check(plan, settings):
    """What could push this send into spam folders, most important first: [{"id", "title", "text"}]. It only
    points things out: nothing here stops a send. "recent" comes with a button to leave those people out."""
    out = []

    def add(key, title, text):
        out.append({"id": key, "title": title, "text": text})

    tpl, n, bcc = plan["template"], len(plan["batch"]), plan["bcc_size"]
    subject = plan["sample_email"]["subject"]
    today = plan["sent_today"] + plan["reserved"] + n
    if today > DAILY_ADVICE:
        add("volume", f"{today:,} people today is a lot for one mailbox",
            (f"Microsoft advises at most {DAILY_ADVICE:,} outside people a day, and can block a mailbox that sends more. "
             if settings["provider"] == "microsoft" else "The mail service can block a mailbox that suddenly sends this much. ")
            + "Spread it over several days with \"Most emails this time\".")
    if plan["n_lately"]:
        k = plan["n_lately"]
        add("recent", f"{k:,} of these people {'was' if k == 1 else 'were'} emailed in the last {RECENT_DAYS} days",
            "People who get email too often press \"Report spam\", and that hurts every email after it.")
    if not settings["opt_out_line"] and not has_opt_out(tpl, plan["signature"]):
        add("opt_out", "It does not say how to stop getting emails",
            "Without a way out, people press \"Report spam\". Switch the opt-out line on in Settings.")
    if not settings["postal_address"]:
        add("address", "Your company's postal address is missing",
            "US law asks for one in every commercial email, and spam filters look for it too. Fill it in once in Settings.")
    if bcc:
        add("bcc", "BCC emails land in spam more easily",
            "The people who get it do not see their own address in \"To\", as with most bulk mail. One email per carrier is safer.")
    elif n >= 20 and not any(f.group(1) in PERSONAL_FIELDS for f in FIELD_RE.finditer(tpl["subject"] + tpl["body"])):
        add("same", "Everyone gets exactly the same text",
            "Greet people by name: write {first_name|there} in the template, for example \"Good day {first_name|there},\".")
    if plan["importance"] == "high" and n >= 20:
        add("importance", f"Marked High importance for {n:,} people",
            "A red ! on an email people did not ask for looks pushy. Keep it for loads that really are urgent.")
    letters = [c for c in subject if c.isalpha()]
    shouting = len(letters) >= 12 and sum(c.isupper() for c in letters) > 0.7 * len(letters)
    if shouting or _LOUD_RE.search(subject):
        add("subject", "The subject looks like advertising",
            "Words like URGENT or FREE, all capitals and !! are typical of spam. A plain subject does better.")
    if plan["attachment_names"]:
        add("files", "Files are attached",
            "Filters are strict about files from people they do not know. Offer to send them when someone answers.")
    return out


def write_preview(plan):
    """Write the full recipient list with a status per address. Returns the path, or None."""
    PREVIEWS.mkdir(exist_ok=True)
    path = PREVIEWS / (re.sub(r"[^\w-]+", "_", plan["campaign"]).strip("_")[:80] + ".csv")
    try:
        with path.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["email", "name", "company", "port or group", "services", "status"])
            for rec in plan["recips"]:
                w.writerow([customers._cell(x) for x in (  # opened in Excel: nothing may run as a formula
                    rec["email"], rec["name"], rec.get("company", ""), " / ".join(rec["ports"]),
                    ", ".join(rec["services"]), plan["status"][rec["email"]])])
    except PermissionError:
        return None  # open in Excel
    return path


# One mailbox, however many sends run at once: emails go out one at a time and at least MIN_DELAY
# seconds apart in total, so two sends side by side stay under Microsoft's 30 emails a minute.
_send_gate = threading.Lock()
_last_send = [0.0]


def group_recipient(recs):
    """What a BCC email is filled in with: the ports and services the group shares. Names, companies and
    addresses differ per carrier, so they are left empty (a {name|there} field shows its word instead)."""
    ports, services = [], []
    for r in recs:
        ports += [p for p in r["ports"] if p not in ports]
        services += [s for s in r["services"] if s not in services]
    return {"email": "", "name": "", "first_name": "", "company": "", "city": "", "ports": ports, "services": services}


def personal_fields_without_fallback(*texts):
    """Fields like {name} (without |word) that would come out blank in a BCC email."""
    out = []
    for text in texts:
        for m in FIELD_RE.finditer(text):
            if m.group(1) in PERSONAL_FIELDS and m.group(2) is None and m.group(1) not in out:
                out.append(m.group(1))
    return out


def send_one(client, plan, rec, to=None, subject_prefix="", bcc=()):
    """bcc: carriers hidden in BCC (rec is then the group_recipient of them)."""
    e = render_email(plan["template"], rec, plan["values"], plan["signature"], plan["footer"])
    with _send_gate:
        wait = _last_send[0] + MIN_DELAY - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        try:
            client.send_mail(to or rec["email"], subject_prefix + e["subject"], e["body"], html=e["html"],
                             to_name="" if to else rec["name"], attachments=plan["attachments"], inline=e["inline"],
                             bcc=bcc, importance=plan.get("importance", "normal"))
        finally:
            _last_send[0] = time.monotonic()


def send_test(client, plan, to):
    """One sample to `to` only: the first carrier's email, or for BCC groups the group email (no BCC)."""
    if plan.get("bcc_size"):
        group = [r for r in plan["recips"] if r["email"] in set(plan["sample_bcc"])] or plan["recips"][:plan["bcc_size"]]
        send_one(client, plan, group_recipient(group), to=to, subject_prefix="[TEST] ")
        return
    sample = next(r for r in plan["recips"] if r["email"] == plan["sample_to"])
    send_one(client, plan, sample, to=to, subject_prefix="[TEST] ")


OFFLINE = ("No internet connection: this PC can't reach the mail service right now (the Wi-Fi may be off, "
           "or the laptop has just woken up and is still reconnecting). Check the Wi-Fi, then try again.")
CUT_OFF = ("The connection to the mail service was cut off or took too long. Check the Wi-Fi, wait a minute and "
           "try again.")
RETRY_OFFLINE_EVERY = 15  # seconds between tries while there is no internet


def is_offline(e):
    """True when the PC could not reach the mail service at all (no internet, Wi-Fi off, just woke from sleep).
    The email then certainly did not go out, so trying it again cannot send it twice."""
    if getattr(e, "nothing_sent", False):  # the sign-in could not be renewed, which comes before the email
        return True
    r = e.reason if isinstance(e, urllib.error.URLError) else e
    if isinstance(r, socket.gaierror):  # the name lookup failed: nothing was sent
        return True
    return isinstance(r, OSError) and (getattr(r, "winerror", None) in (10050, 10051, 10065)
                                       or r.errno in (errno.ENETDOWN, errno.ENETUNREACH, errno.EHOSTUNREACH))


def network_problem(e):
    """Plain words for a network problem (no internet, connection cut off, too slow), or "" for anything else."""
    if isinstance(e, OSError) and is_offline(e):
        return OFFLINE
    network = (urllib.error.URLError, ConnectionError, TimeoutError, ssl.SSLError, http.client.HTTPException)
    return CUT_OFF if isinstance(e, network) else ""


def _skip_lists(known):
    """(do-not-email list, bounced addresses) as they are right now: both can grow while a long send is going.
    known: the last ones read, kept when a file cannot be read at this moment (it is being saved)."""
    out = []
    for read, last in zip((load_unsubscribes, blocked_emails), known):
        try:
            out.append(read())
        except (OSError, ValueError, UserError):
            out.append(last)
    return out


def send_batch(plan, client, on_event=None, should_stop=lambda: False, is_paused=lambda: False):
    """Send plan['batch'], logging each address. One email per person, or with plan['bcc_size'] one email
    to yourself per group of carriers in BCC.
    on_event(kind, message, n) is called with kind 'sent' or 'failed' and how many addresses it was, and with
    'waiting' (n=0) when the internet is gone, then 'online' when it is back. Kind 'skipped' is for addresses that
    went on the do-not-email or bounced list after the send started: they are left out. Kind 'resting' (n=0) is when
    the hourly limit is reached: it waits and carries on by itself ('online').
    While is_paused() is true nothing more is sent; it carries on when that turns false (or ends on a stop).
    With no internet it waits and tries the same email again, so a Wi-Fi drop or the laptop sleeping does not
    fail or stop the send.
    Returns {'sent', 'failed', 'skipped', 'stopped', 'left'} (counted in addresses)."""
    on_event = on_event or (lambda kind, msg, n=1: print(msg))
    batch = plan["batch"]
    size = plan.get("bcc_size") or 0
    hourly = plan.get("hourly_cap") or 0
    units = [batch[i:i + size] for i in range(0, len(batch), size)] if size else [[r] for r in batch]
    me = client.me()[0] if size else ""  # a BCC email goes "to" you, so you get a copy too
    log = SendLog()
    sent = failed = skipped = streak = 0
    stopped = ""
    unsub, bad = set(), set()
    try:
        for i, unit in enumerate(units, 1):
            resting = False
            while not should_stop() and (wait := hour_wait(len(unit), hourly, plan["lane"])):
                if not resting:
                    resting = True
                    on_event("resting", f"Your limit of {hourly:,} people an hour is reached. "
                                        f"Sending carries on by itself at about "
                                        f"{(datetime.now() + timedelta(seconds=wait)).strftime('%H:%M')}.", 0)
                end = time.time() + min(wait, 30)
                while time.time() < end and not should_stop():
                    time.sleep(0.2)
            if resting and not should_stop():
                on_event("online", "Carrying on.", 0)
            while is_paused() and not should_stop():
                time.sleep(0.2)
            if should_stop():
                stopped = "Stopped by you."
                break
            unsub, bad = _skip_lists((unsub, bad))
            gone = [r["email"] for r in unit if r["email"] in unsub or r["email"] in bad]
            if gone:
                unit = [r for r in unit if r["email"] not in gone]
                skipped += len(gone)
                on_event("skipped", f"[{i}/{len(units)}] skipped {', '.join(gone)}: now on the do-not-email or bounced "
                                    "list", len(gone))
                if not unit:
                    continue
            rows = [{"campaign": plan["campaign"], "port": " / ".join(r["ports"]),
                     "services": ", ".join(r["services"]), "email": r["email"]} for r in unit]
            who = (f"BCC group of {len(unit)}: {unit[0]['email']}" + (f" and {len(unit) - 1} more" if len(unit) > 1 else "")
                   if size else unit[0]["email"])
            outcome, waited = None, False
            while outcome is None:
                try:
                    if size:
                        send_one(client, plan, group_recipient(unit), to=me, bcc=[r["email"] for r in unit])
                    else:
                        send_one(client, plan, unit[0])
                    outcome = "sent"
                except (GraphError, OSError, http.client.HTTPException) as e:
                    if not (isinstance(e, OSError) and is_offline(e)):
                        outcome = e
                        continue
                    if should_stop():  # it did not go out: leave it for later, not "failed"
                        outcome = "stopped"
                        continue
                    if not waited:
                        waited = True
                        on_event("waiting", f"[{i}/{len(units)}] No internet connection: waiting for it to come back, "
                                            f"then carrying on (nothing went to {who} yet).", 0)
                    end = time.time() + RETRY_OFFLINE_EVERY
                    while (time.time() < end or is_paused()) and not should_stop():
                        time.sleep(0.2)
                    if should_stop():
                        outcome = "stopped"
            if waited and outcome != "stopped":
                on_event("online", "Internet is back: carrying on.", 0)
            if outcome == "stopped":
                stopped = "Stopped by you."
                break
            if outcome != "sent":
                e = outcome
                failed += len(unit)
                streak += 1
                detail = str(e) if isinstance(e, GraphError) else f"network error, may or may not have gone out: {e}"
                for row in rows:
                    log.write(**row, status="failed", detail=detail[:300])
                on_event("failed", f"[{i}/{len(units)}] FAILED {who}: {detail}", len(unit))
                if SENDER_BLOCKED_RE.search(detail):  # trying the others would only make it worse
                    stopped = "Stopped: " + SENDER_BLOCKED[0].lower() + SENDER_BLOCKED[1:]
                    break
                if streak >= 3:
                    stopped = ("Stopped: 3 failures in a row. This usually means a sign-in, "
                               "permission or sending-limit problem.")
                    break
            else:
                sent += len(unit)
                streak = 0
                for row in rows:
                    log.write(**row, status="sent", detail=f"bcc group {i} of {len(units)}" if size else "")
                on_event("sent", f"[{i}/{len(units)}] sent   {who}", len(unit))
            if i < len(units):
                end = time.time() + gap_after(len(unit), plan["delay"], hourly)
                while time.time() < end and not should_stop():
                    time.sleep(0.2)
    except KeyboardInterrupt:
        stopped = "Stopped by you."
    finally:
        log.close()
    return {"sent": sent, "failed": failed, "skipped": skipped, "stopped": stopped,
            "left": len(plan["todo"]) - sent - skipped}
