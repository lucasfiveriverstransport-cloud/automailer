"""Carrier Mailer - point-and-click screen.

desktop_app.py (the Carrier Mailer icon on the desktop) runs this in a window of its own. Or start it by
double-clicking "Start Carrier Mailer.bat" (or: python web_app.py): it then opens http://localhost:8765 in your
browser, and the black window has to stay open while you use it. Only this computer can reach it.
"""
import csv
import io
import json
import math
import secrets
import shutil
import sys
import threading
import time
import traceback
import urllib.parse
import uuid
import webbrowser
from collections import Counter
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import assistant  # noqa: E402
import voice_id  # noqa: E402
import customer_link  # noqa: E402
import customers  # noqa: E402
import extract_emails  # noqa: E402
import mailer  # noqa: E402
from outlook_graph import TOKEN_FILE, AuthError, GraphError  # noqa: E402

PORT = 8765
# Raise this whenever the page (ui/index.html) needs something new from this program. The page is read
# fresh on every load but this program is not, so an old black window left open would serve a new page.
APP_VERSION = "20"
UI_FILE = HERE / "ui" / "index.html"
UNFINISHED = HERE / "unfinished_sends"   # what each send was doing, so it can carry on after a restart
ERROR_LOG = HERE / "errors.log"          # details of unexpected problems, for fixing them later
API_TOKEN = secrets.token_urlsafe(24)  # put into the page; required on every API call
ALLOWED_HOSTS = {f"localhost:{PORT}", f"127.0.0.1:{PORT}"}  # blocks DNS-rebinding tricks
MAX_UPLOAD = 30 * 1024 * 1024
RAW_BODY_PATHS = {"/api/list/upload", "/api/customers/upload", "/api/attachment", "/api/template-file"}
MAX_KEPT_ATTACHMENTS = 40
CSP = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; "
       "img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
CHECK_MINUTES = 20  # how often failed sends and bounces are checked while the program is open
# Two sends can run at the same time: one to carriers and one to customers (a follow-up goes with
# the people it is for). Each has its own progress and Pause/Continue/Stop buttons; today's limit is shared.
LANES = {"carriers": "carriers", "customers": "customers"}


class App:
    lock = threading.Lock()
    jobs = {}                                # lane ("carriers"/"customers") -> its current/last send
    login = {"running": False, "error": ""}
    who = None                               # {"email", "name"} once known
    who_checked = False                      # True: asked, and the answer is final until you sign in again
    who_offline = False                      # True: could not ask (no internet): asked again by itself
    who_tried = 0.0                          # when that was (time.monotonic)
    who_lock = threading.Lock()
    unfinished_read = False                  # True once the cut-off sends were looked up after the start
    attachments = {}                         # id -> {"name", "data"}
    check = {"running": False, "time": "", "message": "", "error": ""}  # last failed/bounced check
    checked_ok = ""                          # when a check last worked (check["time"] is also set when one fails)
    check_wake = threading.Event()           # set to run the automatic check now (e.g. after a send)
    pending_list = None                      # an uploaded carrier file waiting for "Use this list"
    pending_customers = None                 # an uploaded customer file waiting to be added


# ------------------------------------------------------------------ helpers
ASK_AGAIN_AFTER = 5  # seconds before asking again who is signed in, when there was no internet


def _who_known():
    return bool(App.who or App.who_checked or App.login["running"]
                or (App.who_offline and time.monotonic() - App.who_tried < ASK_AGAIN_AFTER))


def current_user():
    """Who is signed in, or None. Asks Microsoft/Google once, then remembers. With no internet (the laptop has
    just woken up) App.who_offline is set and it is asked again later, so nobody has to sign in again."""
    if _who_known() or not App.who_lock.acquire(timeout=10):  # two pages opened at once: only one asks
        return App.who
    try:
        if _who_known():
            return App.who
        s = mailer.load_settings()
        offline = False
        if mailer.ids_ok(s):
            try:
                client = mailer.make_client(s)
                if client.has_token():
                    email, name = client.me()
                    App.who = {"email": email, "name": name}
            except AuthError:
                pass
            except Exception as e:
                # busy (429, 5xx) and network problems pass by themselves; any other refusal is final
                offline = bool(mailer.network_problem(e)) or (
                    isinstance(e, GraphError) and (e.status == 429 or e.status >= 500))
                if not offline and not isinstance(e, (GraphError, OSError)):
                    raise
        App.who_checked, App.who_offline, App.who_tried = not offline, offline, time.monotonic()
        return App.who
    finally:
        App.who_lock.release()


def forget_user(checked=False):
    """Ask again who is signed in the next time the page wants to know (checked=True: nobody is)."""
    App.who, App.who_checked, App.who_offline = None, checked, False


def plain_error(e):
    """What to show for a problem with the mail service or the network."""
    return mailer.network_problem(e) or (f"The mail service said: {e}" if isinstance(e, GraphError) else str(e))


def log_error(where):
    """Write the problem being handled now, with its details, to errors.log (kept under about 1 MB)."""
    try:
        if ERROR_LOG.exists() and ERROR_LOG.stat().st_size > 1_000_000:
            ERROR_LOG.replace(ERROR_LOG.with_name("errors.old.log"))
        with ERROR_LOG.open("a", encoding="utf-8") as f:
            f.write(f"--- {datetime.now().isoformat(timespec='seconds')} {where} (version {APP_VERSION})\n"
                    + traceback.format_exc() + "\n")
    except OSError:
        pass


# ------------------------------------------------------------------ sends that carry on after a restart
# While a send runs, unfinished_sends/<lane>/send.json holds what was asked for (and files/ the files attached
# to that send). It is removed when the send finishes or you stop it. If Carrier Mailer is closed first, the
# send shows up again on the next start, and "Continue sending" carries on with whoever was not emailed yet.
def _save_unfinished(lane, b, plan, files, started):
    folder = UNFINISHED / lane
    shutil.rmtree(folder, ignore_errors=True)
    (folder / "files").mkdir(parents=True)
    names = []
    for i, (name, data) in enumerate(files):
        names.append(f"{i:02d}_{name}")
        (folder / "files" / names[-1]).write_bytes(data)
    req = {k: v for k, v in b.items() if k not in ("attachments", "confirm_count")}
    state = {"request": req, "files": names, "campaign": plan["campaign"], "lane": lane,
             "audience": plan["audience"], "port": " + ".join(plan["ports"])[:200], "total": len(plan["batch"]),
             "started": started}
    _write_state(lane, state)


def _write_state(lane, state):
    tmp = UNFINISHED / lane / "send.tmp"
    tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
    extract_emails.swap_in(tmp, UNFINISHED / lane / "send.json")


def _load_unfinished(lane):
    """What was saved about a cut-off send, or None (nothing saved, or the file is damaged)."""
    try:
        state = json.loads((UNFINISHED / lane / "send.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    ok = (isinstance(state, dict) and state.get("lane") == lane and isinstance(state.get("request"), dict)
          and isinstance(state.get("total"), int) and all(isinstance(state.get(k), str) for k in ("campaign", "started")))
    return state if ok else None


def _fewer_unfinished(lane, n):
    """n people of this send went on the do-not-email or bounced list meanwhile: "Continue" must not count them."""
    state = _load_unfinished(lane)
    if state:
        state["total"] -= n
        _write_state(lane, state)


def _drop_unfinished(lane):
    shutil.rmtree(UNFINISHED / lane, ignore_errors=True)


def _forget_unfinished(lane):
    """There is nothing left to continue, or you chose not to: the "Not finished" card goes away too."""
    _drop_unfinished(lane)
    with App.lock:
        j = App.jobs.get(lane)
        if j and not j["running"] and j.get("interrupted"):
            del App.jobs[lane]


def _tried_since(state):
    """{email: status} for the addresses this send already sent to or tried (from the send log)."""
    return mailer.tried_in(state["campaign"], state["started"])


def load_unfinished():
    """At start-up: show sends that were cut off when Carrier Mailer was closed, ready to continue. When the send
    log cannot be read at that moment, it is tried again each time the page asks for its data."""
    try:
        _load_unfinished_jobs()
        App.unfinished_read = True
    except Exception as e:  # never a reason not to start
        if not isinstance(e, mailer.UserError):
            log_error("looking up unfinished sends")
        print(f"Unfinished sends could not be looked up yet: {e}")


def _load_unfinished_jobs():
    for lane in LANES:
        state = _load_unfinished(lane)
        if not state or lane in App.jobs:
            continue
        tried = _tried_since(state)
        if len(tried) >= state["total"]:  # closed right after the last email: nothing is left to do
            _drop_unfinished(lane)
            continue
        sent = sum(1 for s in tried.values() if s == "sent")
        App.jobs[lane] = {
            "id": "resume-" + uuid.uuid4().hex[:6], "campaign": state["campaign"], "port": state.get("port", ""),
            "audience": state.get("audience", lane), "lane": lane, "total": state["total"], "sent": sent,
            "failed": len(tried) - sent, "lines": [], "running": False, "interrupted": True,
            "message": "Carrier Mailer was closed before this send finished.", "error": "",
            "left": max(state["total"] - len(tried), 0), "from": "", "started": state["started"][11:19],
            "finished": "", "paused": False, "paused_at": "", "waiting": "", "resting": "", "stop": threading.Event()}


def _public(j):
    return {k: (list(v) if isinstance(v, list) else v) for k, v in j.items() if k not in ("stop", "began")}


def jobs_public():
    """{lane: send} for both send tasks (a lane is missing until it is first used)."""
    with App.lock:
        out = {lane: _public(j) for lane, j in App.jobs.items()}
    for lane, j in out.items():
        j["resumable"] = not j["running"] and (UNFINISHED / lane / "send.json").exists()
    return out


def running_lanes():
    with App.lock:
        return [lane for lane, j in App.jobs.items() if j["running"]]


def _still_to_send():
    """Emails that running sends will still send today (they count against today's limit).
    Call with App.lock held."""
    return sum(max(j["total"] - j["sent"] - j["failed"], 0) for j in App.jobs.values() if j["running"])


def plan_from(b, files=None, exclude=()):
    """The send asked for on the page. files: [(name, bytes)] instead of the page's attachments (when
    carrying on after a restart). exclude: addresses this same send already did."""
    limit = b.get("limit")
    if limit not in (None, ""):
        try:
            limit = int(limit)
        except (TypeError, ValueError):
            raise mailer.UserError("'Most emails this time' must be a whole number.") from None
        if limit < 1:
            raise mailer.UserError("'Most emails this time' must be at least 1.")
    values = b.get("values") or {}
    if not isinstance(values, dict):
        raise mailer.UserError("Bad shipment details.")
    audience = b.get("audience") or "carriers"
    follow_up = None
    if audience == "customers":
        groups = b.get("groups") or []
        if not isinstance(groups, list):
            raise mailer.UserError("Tick at least one customer group.")
        ports = [str(g) for g in groups]
    elif audience == "follow_up":
        f = b.get("follow_up") or {}
        try:
            days = int(f.get("days", 3))
        except (TypeError, ValueError):
            raise mailer.UserError("'Wait at least' must be a whole number of days.") from None
        if not 0 <= days <= 365:
            raise mailer.UserError("'Wait at least' must be between 0 and 365 days.")
        follow_up = {"campaign": str(f.get("campaign") or ""), "days": days, "skip_replied": f.get("skip_replied") is not False}
        ports = []
    else:
        ports = [b.get("port") or ""]
    try:
        rest_days = int(b.get("rest_days") or 0)
    except (TypeError, ValueError):
        raise mailer.UserError("The days to leave people alone must be a whole number.") from None
    if not 0 <= rest_days <= 365:
        raise mailer.UserError("The days to leave people alone must be between 0 and 365.")
    with App.lock:
        reserved = _still_to_send()
    return mailer.plan_campaign(ports, b.get("services") or [], b.get("template") or "",
                                audience=audience, follow_up=follow_up, reserved=reserved,
                                campaign=b.get("campaign"), limit=limit, strict_template=True,
                                values={str(k): str(v) for k, v in values.items()},
                                include_signature=b.get("signature", True) is not False,
                                extra_files=attachments_from(b) if files is None else files,
                                resend=b.get("resend") is True, importance=str(b.get("importance") or "auto"),
                                bcc_size=b.get("bcc") or 0, exclude=set(exclude), rest_days=rest_days)


def attachments_from(b):
    files = []
    for att_id in b.get("attachments") or []:
        att = App.attachments.get(att_id)
        if not att:
            raise mailer.UserError("An attached file is no longer available. Please attach it again.")
        files.append((att["name"], att["data"]))
    return files


def run_job(job, plan, client, rest=0):
    """Send plan in the background. rest: people of a continued send who do not fit in today's limit any more."""
    def on_event(kind, msg, n=1):
        with App.lock:
            if kind in ("sent", "failed"):
                job[kind] += n
            elif kind == "skipped":
                job["total"] -= n
            elif kind == "waiting":  # no internet: the send waits and carries on by itself
                job["waiting"] = datetime.now().strftime("%H:%M:%S")
            elif kind == "resting":  # the hourly limit is reached: it waits and carries on by itself
                job["resting"] = msg
            elif kind == "online":
                job["waiting"] = job["resting"] = ""
            job["lines"].append(msg)
            del job["lines"][:-200]
        if kind == "skipped":
            try:
                _fewer_unfinished(job["lane"], n)
            except OSError:  # only the count shown after a restart: not a reason to stop the send
                log_error("counting skipped people")

    try:
        res = mailer.send_batch(plan, client, on_event=on_event, should_stop=job["stop"].is_set,
                                is_paused=lambda: job["paused"])
        if not res["stopped"] and rest:
            job["message"] = (f"Today's limit is reached: {rest:,} more to go in this send. Press Continue sending "
                              "tomorrow (or raise the limit in Settings).")
        elif res["stopped"] and job.get("closing"):
            job["message"] = "Carrier Mailer was closed before this send finished."  # kept, to continue next time
        elif res["stopped"] and job.get("blocked"):
            job["message"] = "Stopped by itself: " + job["blocked"]  # kept as well
        else:
            job["message"] = res["stopped"] or "Finished."
        if job["message"] in ("Finished.", "Stopped by you."):
            _drop_unfinished(job["lane"])  # otherwise it can be carried on with "Continue sending"
    except Exception as e:  # e.g. the sign-in expired in the middle
        if mailer.network_problem(e):
            job["error"] = mailer.network_problem(e) + " Then press Continue sending."
        else:
            if isinstance(e, AuthError):
                forget_user()  # the page shows "Not signed in", with the button to sign in again
            elif not isinstance(e, (GraphError, mailer.UserError)):
                log_error(f"send to {job['lane']}")
            job["error"] = str(e)
    finally:
        skipped = len(plan["batch"]) - job["total"]
        job["left"] = max(len(plan["todo"]) - job["sent"] - skipped, 0)  # not emailed yet in this campaign
        try:
            state = _load_unfinished(job["lane"])
            if state:  # it can be continued: count the people of this send only, as Continue will
                job["left"] = max(state["total"] - len(_tried_since(state)), 0)
        except Exception:
            log_error("counting who is left")
        job["paused"] = False
        job["waiting"] = job["resting"] = ""
        job["running"] = False
        job["finished"] = datetime.now().strftime("%H:%M:%S")
        App.check_wake.set()  # record any failed addresses right away


def stop_for_closing(timeout=90):
    """Carrier Mailer is closing: each running send finishes the email it is on and ends there, so nobody gets an
    email twice. It can be carried on with "Continue sending" the next time."""
    with App.lock:
        for j in App.jobs.values():
            if j["running"] and not j["stop"].is_set():
                j["closing"] = True
                j["stop"].set()
    end = time.monotonic() + timeout
    while running_lanes() and time.monotonic() < end:
        time.sleep(0.1)


# ------------------------------------------------------------------ failed and bounced emails
def mail_reader_ok(s):
    """True when the inbox can be read for bounces and replies (Microsoft 365 with permission)."""
    try:
        return s["provider"] == "microsoft" and bool(s["client_id"] and s["tenant_id"] and TOKEN_FILE.exists()) \
            and mailer.make_client(s).can_read_mail()
    except Exception:
        return False


def mail_reader():
    """A client that may read bounce notices and move them, or None (not signed in, or not allowed yet)."""
    s = mailer.load_settings()
    if s["provider"] != "microsoft" or not (s["client_id"] and s["tenant_id"] and TOKEN_FILE.exists()):
        return None  # reading bounce notices works with Microsoft 365 only
    client = mailer.make_client(s)
    return client if client.can_read_mail() else None


def _mailbox_blocked(when):
    """Notices came in that the mail service is not letting your mailbox send. Emails sent meanwhile reach nobody,
    although sending seems to work, so sends that were already running at that moment are stopped (they can be
    continued later). Returns the sentence for the page."""
    try:
        at = datetime.fromisoformat(when.replace("Z", "+00:00")).astimezone().replace(tzinfo=None)
    except ValueError:
        at = datetime.now()
    with App.lock:
        for j in App.jobs.values():
            if j["running"] and not j["stop"].is_set() and at >= j["began"]:
                j["blocked"] = mailer.SENDER_BLOCKED
                j["stop"].set()
    return f"{at.strftime('%b %d, %H:%M')}: {mailer.SENDER_BLOCKED}"


def run_check(full=False):
    """Record failed and bounced addresses and take them off the carrier list."""
    with App.lock:
        if App.check["running"]:
            raise mailer.UserError("A check is already running. Try again in a minute.")
        App.check["running"] = True
    try:
        res = mailer.check_bad_emails(mail_reader(), full=full)
        n = len(res["new"])
        msg = (f"Found {n} new failed or bounced address{'es' if n != 1 else ''}"
               f"{f', took {res['removed']} off the carrier list' if res['removed'] else ''}." if n
               else "Nothing new.")
        if res["bounce"] and res["bounce"].get("stopped"):
            k = len(res["bounce"]["stopped"])
            msg += f" {k} {'person' if k == 1 else 'people'} replied STOP and went on the do-not-email list."
        if res["bounce"]:
            msg += f" Looked at {res['bounce']['checked']:,} Inbox emails received since {res['bounce']['since']}."
            if res["cleared"]:
                msg += (f" Moved {res['cleared']} bounce email{'s' if res['cleared'] != 1 else ''} "
                        "from your Inbox to Deleted Items.")
            if k := len(res["bounce"].get("spam") or ()):
                msg += f" {k} {'company' if k == 1 else 'companies'} refused an email as spam."
            if res["clear_failed"]:
                msg += f" {res['clear_failed']} bounce email(s) could not be moved; they are still in your Inbox."
        App.checked_ok = datetime.now().strftime("%b %d, %H:%M")
        problem = res["problem"]
        if res["bounce"] and res["bounce"].get("blocked"):
            problem = " ".join(x for x in (problem, _mailbox_blocked(res["bounce"]["blocked"])) if x)
        App.check.update(time=App.checked_ok, message=msg, error=problem)
        return res
    except Exception as e:
        App.check.update(time=datetime.now().strftime("%b %d, %H:%M"), message="", error=plain_error(e))
        raise
    finally:
        App.check["running"] = False


def auto_check_loop():
    """Every CHECK_MINUTES (and right after each send), check for failed and bounced addresses."""
    time.sleep(15)
    while True:
        App.check_wake.clear()
        try:
            run_check()
        except (mailer.UserError, GraphError, AuthError):
            pass  # shown on the screen through App.check
        except Exception as e:
            if not mailer.network_problem(e):  # the Wi-Fi being off is not a bug: the next check tries again
                log_error("automatic bounce check")
        App.check_wake.wait(CHECK_MINUTES * 60)


# ------------------------------------------------------------------ API
def api_state(h, q, b):
    s = mailer.load_settings()
    if not App.unfinished_read:
        load_unfinished()
    templates = mailer.list_templates()
    ready = []
    for name in templates:
        try:
            t = mailer.load_template(name, strict=True)
        except mailer.UserError:
            continue
        if not mailer.FILL_ME_RE.search(t["subject"] + t["body"]):
            ready.append(name)
    out = {
        "settings": {k: s[k] for k in ("provider", "client_id", "tenant_id", "google_client_id",
                                       "google_client_secret", "daily_cap", "delay_seconds", "hourly_cap", "hourly_cap_carriers",
                                       "opt_out_line", "postal_address")},
        "version": APP_VERSION,
        "provider": s["provider"], "provider_name": "Google" if s["provider"] == "google" else "Microsoft",
        "ids_ok": mailer.ids_ok(s),
        "user": current_user(),
        "user_offline": not App.who and (App.who_offline or App.who_lock.locked()),  # locked: still asking
        "login": dict(App.login),
        "templates": templates,
        "templates_ready": ready,
        "has_signature": bool(mailer.load_signature()),
        "can_read_mail": False,
        "today": {"sent": mailer.sent_today(), "cap": s["daily_cap"]},
        "jobs": jobs_public(),
        "ports": [], "list": None, "list_error": "",
        "can_undo_list": extract_emails.latest_backup() is not None,
        "services_all": [],
        "customers": None, "customer_groups": [], "customers_error": "",
        "can_undo_customers": customers.latest_backup() is not None,
        "customer_link": customer_link.status(),
        "replies_checked": App.checked_ok if mail_reader_ok(s) else "",
        "assistant": assistant.keys_public(),
    }
    if out["user"]:
        out["can_read_mail"] = mailer.make_client(s).can_read_mail()
    try:
        rows = mailer.load_rows()
        out["ports"] = mailer.port_counts(rows)
        out["list"] = mailer.list_info()
        out["services_all"] = sorted({r["service"] for r in rows}, key=str.casefold)
    except mailer.UserError as e:
        out["list_error"] = str(e)
    try:
        out["customer_groups"] = mailer.port_counts(mailer.load_rows("customers"))
        out["customers"] = mailer.customer_info()
    except mailer.UserError as e:
        out["customers_error"] = str(e)
    return out


def api_services(h, q, b):
    rows = mailer.load_rows()
    port = mailer.resolve_ports([q.get("port", "")], sorted({r["port"] for r in rows}))[0]
    return {"port": port, "services": mailer.service_counts(rows, port),
            "unique": len({r["email"] for r in rows if r["port"] == port})}


def api_template_get(h, q, b):
    return mailer.template_for_editing(q.get("name", ""))


def api_template_save(h, q, b):
    t = mailer.save_template(b.get("name"), b.get("subject"), b.get("body"), old_name=b.get("old_name"),
                             replace=b.get("replace") is True)
    return {"name": t["name"], "templates": mailer.list_templates(), **mailer.template_for_editing(t["name"])}


def api_template_file_add(h, q, raw):
    name = Path(urllib.parse.unquote(h.headers.get("X-Filename", "") or "")).name
    return {"files": mailer.add_template_file(q.get("name", ""), name, raw)}


def api_template_file_remove(h, q, b):
    return {"files": mailer.remove_template_file(b.get("name", ""), b.get("file", ""))}


def api_signature_get(h, q, b):
    return {"body": mailer.load_signature()}


def api_signature_save(h, q, b):
    return {"body": mailer.save_signature(b.get("body", ""))}


def api_preview(h, q, b):
    plan = plan_from(b)
    path = mailer.write_preview(plan)
    counts = Counter(plan["status"].values())
    n = len(plan["batch"])
    e = plan["sample_email"]
    gap = mailer.gap_after(plan["bcc_size"] or 1, plan["delay"], plan["hourly_cap"])
    s = mailer.load_settings()
    can_read = mail_reader_ok(s)
    if s["provider"] == "microsoft" and not can_read:
        plan["spam_check"].insert(0, {
            "id": "inbox", "title": "Dead addresses and STOP replies are not noticed",
            "text": "Carrier Mailer may not read your Inbox yet, so it keeps emailing addresses that bounce. Ask your email "
                    "admin to allow it (Bounced & do-not-email page). Until then, add people who reply STOP by hand."})
    return {
        "campaign": plan["campaign"], "port": " + ".join(plan["ports"]), "services": plan["services"],
        "audience": plan["audience"], "replied": plan["n_replied"], "recent": plan["n_recent"],
        "lane": plan["lane"], "reserved": plan["reserved"], "running": running_lanes(),
        "importance": plan["importance"], "bcc_size": plan["bcc_size"], "bcc_groups": plan["bcc_groups"],
        "bcc_note": plan["bcc_note"], "sample_bcc": plan["sample_bcc"],
        "can_check_replies": can_read, "replies_checked": App.checked_ok,
        "spam_check": plan["spam_check"], "rest_days": plan["rest_days"], "rested": plan["n_rested"],
        "recent_days": mailer.RECENT_DAYS, "hourly_cap": plan["hourly_cap"],
        "template": plan["template"]["name"], "html": e["html"],
        "total": len(plan["recips"]), "already": plan["n_done"], "unsub": plan["n_unsub"], "bad": plan["n_bad"],
        "resend": plan["resend"],
        "to_send": n, "later_cap": counts["later: daily limit reached"], "later_limit": counts["later: beyond limit"],
        "sent_today": plan["sent_today"], "cap": plan["cap"], "delay": round(gap, 1),
        "minutes": math.ceil((max((plan["bcc_groups"] or n) - 1, 0) * gap + (plan["bcc_groups"] or n) * 0.5) / 60),
        "sample": {"to": plan["sample_to"], "subject": e["subject"], "preview": e["preview"]},
        "attachments": plan["attachment_names"], "signature": bool(plan["signature"]),
        "problems": plan["problems"],
        "recipients": [{"email": r["email"], "name": r["name"], "company": r.get("company", ""),
                        "services": ", ".join(r["services"]) if plan["audience"] == "carriers" else " / ".join(r["ports"]),
                        "status": plan["status"][r["email"]]} for r in plan["recips"][:300]],
        "preview_file": str(path.relative_to(mailer.HERE)) if path else "",
    }


def api_test(h, q, b):
    to = extract_emails.clean_email(b.get("to"))
    if not to:
        raise mailer.UserError("Enter a valid email address for the test.")
    plan = plan_from(b)
    missing = [p for p in plan["problems"] if p.startswith("Fill in")]
    if missing:
        raise mailer.UserError(" ".join(missing))
    client = mailer.make_client()
    who, _ = client.me()
    mailer.send_test(client, plan, to)
    return {"message": f"Test email sent from {who} to {to}. Nobody on your lists was emailed."}


def _busy_message(lane):
    j = App.jobs.get(lane)
    if j and j.get("paused"):
        return (f"A send to {LANES[lane]} is paused. Press Continue sending or Stop on it first. "
                f"(You can send to {LANES['customers' if lane == 'carriers' else 'carriers']} at the same time.)")
    return (f"A send to {LANES[lane]} is already running. Wait for it to finish or stop it. "
            f"(You can send to {LANES['customers' if lane == 'carriers' else 'carriers']} at the same time.)")


def _check_sendable(plan):
    lane = plan["lane"]
    if lane in running_lanes():
        raise mailer.UserError(_busy_message(lane))
    if plan["problems"]:
        raise mailer.UserError("Fix the template first: " + " ".join(plan["problems"]))
    if not plan["batch"]:
        raise mailer.UserError("Nothing to send now (everyone is done, on the do-not-email list, "
                               "or today's limit is used up).")


def _start_job(plan, b, files, started=None, rest=0):
    """Start sending plan in its lane. b and files are saved so the send can carry on after a restart;
    started: when carrying on, the original send's start (its saved state is kept as it is).
    rest: when carrying on, how many people of that send have to wait for another day's limit."""
    _check_sendable(plan)
    lane, n = plan["lane"], len(plan["batch"])
    mailer.SendLog().close()  # fail now (in plain words) if the send log cannot be opened
    client = mailer.make_client()
    who, _ = client.me()  # fail now, not after starting, if the sign-in is missing
    job = {"id": uuid.uuid4().hex[:8], "campaign": plan["campaign"], "port": " + ".join(plan["ports"])[:200],
           "audience": plan["audience"], "lane": lane,
           "total": n, "sent": 0, "failed": 0, "lines": [], "running": True, "message": "", "error": "",
           "left": len(plan["todo"]), "from": who, "started": datetime.now().strftime("%H:%M:%S"),
           "finished": "", "paused": False, "paused_at": "", "waiting": "", "resting": "", "stop": threading.Event(),
           "bcc_size": plan["bcc_size"], "importance": plan["importance"], "began": datetime.now(),
           "gap": round(mailer.gap_after(plan["bcc_size"] or 1, plan["delay"], plan["hourly_cap"]), 1),
           "hourly_cap": plan["hourly_cap"]}
    with App.lock:  # check again: the other task may have started since the preview
        if (old := App.jobs.get(lane)) and old["running"]:
            raise mailer.UserError(_busy_message(lane))
        if n > max(plan["cap"] - mailer.sent_today() - _still_to_send(), 0):
            raise mailer.UserError("The other send that is running uses part of today's limit. Please preview again.")
        App.jobs[lane] = job
    if started is None:
        try:
            _save_unfinished(lane, b, plan, files, datetime.now().isoformat(timespec="seconds"))
        except OSError:
            log_error("saving the send so it can carry on after a restart")
    threading.Thread(target=run_job, args=(job, plan, client, rest), daemon=True).start()
    return {"jobs": jobs_public(), "lane": lane}


def api_send(h, q, b):
    files = attachments_from(b)
    plan = plan_from(b, files=files)
    _check_sendable(plan)
    n = len(plan["batch"])
    if b.get("confirm_count") != n:
        raise mailer.UserError(f"The numbers changed since your preview (now {n}). Please preview again.")
    return _start_job(plan, b, files)


def api_resume(h, q, b):
    """Carry on with a send that was cut off (Carrier Mailer closed, or a problem stopped it)."""
    lane = b.get("lane") if isinstance(b, dict) else None
    if lane not in LANES:
        raise mailer.UserError("Say which send to continue.")
    state = _load_unfinished(lane)
    if not state:
        raise mailer.UserError("There is no unfinished send to continue.")
    if lane in running_lanes():
        raise mailer.UserError(_busy_message(lane))
    tried = _tried_since(state)
    left = state["total"] - len(tried)
    if left <= 0:
        _forget_unfinished(lane)
        raise mailer.UserError("Everyone in that send has already been emailed.")
    files = []
    try:
        for name in state.get("files", []):
            files.append((name.split("_", 1)[1], (UNFINISHED / lane / "files" / name).read_bytes()))
    except OSError:
        raise mailer.UserError("A file attached to that send is missing. Preview and send it again instead.") from None
    req = dict(state["request"], campaign=state["campaign"], limit=left)
    plan = plan_from(req, files=files, exclude=tried)
    if not plan["todo"]:  # whoever was left is now on the do-not-email or bounced list, or off your list
        _forget_unfinished(lane)
        raise mailer.UserError("Nobody is left to email in that send: the others are on the do-not-email or "
                               "bounced list, or no longer on your list.")
    if not plan["batch"]:
        raise mailer.UserError("Today's limit is used up. Press Continue sending tomorrow, or raise the limit in Settings.")
    rest = min(left, len(plan["todo"])) - len(plan["batch"])
    return _start_job(plan, req, files, started=state["started"], rest=rest)


def api_resume_forget(h, q, b):
    """Do not carry on with a cut-off send (the people it reached stay in the send log)."""
    lane = b.get("lane") if isinstance(b, dict) else None
    if lane not in LANES:
        raise mailer.UserError("Say which send to forget.")
    _forget_unfinished(lane)
    return {"jobs": jobs_public()}


def api_job(h, q, b):
    return {"jobs": jobs_public()}


def api_stop(h, q, b):
    lane = (b or {}).get("lane") if isinstance(b, dict) else None
    with App.lock:
        for name, j in App.jobs.items():
            if j["running"] and lane in (None, name):  # no lane given: stop every send
                j["stop"].set()
    return {"jobs": jobs_public()}


def _set_paused(b, paused):
    """Pause or continue one send. A paused send keeps its place: the lane stays busy and the
    emails it still has to send stay set aside from today's limit."""
    lane = b.get("lane") if isinstance(b, dict) else None
    if lane not in LANES:
        raise mailer.UserError("Say which send to pause or continue.")
    with App.lock:
        j = App.jobs.get(lane)
        if not j or not j["running"]:
            raise mailer.UserError(f"The send to {LANES[lane]} has already ended.")
        if not j["stop"].is_set():
            j["paused"] = paused
            j["paused_at"] = datetime.now().strftime("%H:%M:%S") if paused else ""
    return {"jobs": jobs_public()}


def api_pause(h, q, b):
    return _set_paused(b, True)


def api_continue(h, q, b):
    return _set_paused(b, False)


def api_login(h, q, b):
    client = mailer.make_client()  # raises AuthError if the app IDs are missing
    read_mail = isinstance(b, dict) and b.get("read_mail") is True
    with App.lock:
        if App.login["running"]:
            return {"started": False}
        App.login = {"running": True, "error": ""}

    def run():
        try:
            email, name = client.login(read_mail=read_mail)
            App.who, App.who_checked, App.who_offline = {"email": email, "name": name}, True, False
            App.login = {"running": False, "error": ""}
        except Exception as e:
            App.login = {"running": False, "error": plain_error(e)}

    threading.Thread(target=run, daemon=True).start()
    return {"started": True}


def api_logout(h, q, b):
    try:
        mailer.make_client().logout()
    except AuthError:
        pass
    forget_user(checked=True)
    return {"ok": True}


def api_settings(h, q, b):
    old = mailer.load_settings()
    if running_lanes() and b.get("provider") not in (None, old["provider"]):
        raise mailer.UserError("Wait for the sends that are running to finish before switching mailbox.")
    new = mailer.save_settings(b.get("client_id"), b.get("tenant_id"), b.get("daily_cap"), b.get("delay_seconds"),
                               provider=b.get("provider"), google_client_id=b.get("google_client_id"),
                               google_client_secret=b.get("google_client_secret"), hourly_cap=b.get("hourly_cap"),
                               hourly_cap_carriers=b.get("hourly_cap_carriers"),
                               opt_out_line=b.get("opt_out_line"), postal_address=b.get("postal_address"))
    keys = ("provider", "client_id", "tenant_id", "google_client_id", "google_client_secret")
    if any(old[k] != new[k] for k in keys):
        forget_user()
    return {"ok": True}


def api_history(h, q, b):
    return {"campaigns": mailer.history()}


def api_history_download(h, q, b):
    return {"filename": f"sent_emails {datetime.now():%Y-%m-%d}.csv", "csv": mailer.log_csv()}


def api_unsub_get(h, q, b):
    return {"emails": sorted(mailer.load_unsubscribes())}


def api_unsub_add(h, q, b):
    added, total = mailer.add_unsubscribes(b.get("text", ""))
    return {"added": added, "total": total}


def api_bad_get(h, q, b):
    rows = sorted(mailer.load_bad(), key=lambda r: r["date"], reverse=True)
    return {"rows": rows, "check": dict(App.check), "minutes": CHECK_MINUTES,
            "removed": len(mailer.blocked_emails(rows)), "can_read_mail": mail_reader() is not None}


def api_bad_check(h, q, b):
    run_check(full=True)
    return api_bad_get(h, q, b)


def api_bad_put_back(h, q, b):
    ports = mailer.put_back(b.get("email", ""))
    return {"ports": ports, **api_bad_get(h, q, b)}


def api_bad_remove(h, q, b):
    mailer.remove_bad_now(b.get("email", ""))
    return api_bad_get(h, q, b)


def _list_check(port=""):
    p = App.pending_list
    if not p:
        raise mailer.UserError("Choose the file again: the upload is no longer available.")
    try:
        records, summary = extract_emails.read_file(p["filename"], p["raw"], port)
    except extract_emails.ListError as e:
        raise mailer.UserError(str(e)) from None
    current = extract_emails.load_current()
    have = {(r["port"].casefold(), r["service"].casefold(), r["email"]) for r in current}
    known_ports = {r["port"].casefold() for r in current}
    blocked = mailer.blocked_emails()
    summary.update({
        "blocked": len({r["email"] for r in records if r["email"] in blocked}),
        "new_blocked_rows": sum(1 for r in records if r["email"] in blocked
                                and (r["port"].casefold(), r["service"].casefold(), r["email"]) not in have),
        "id": p["id"], "filename": p["filename"], "port": port,
        "new_rows": sum(1 for r in records if (r["port"].casefold(), r["service"].casefold(), r["email"]) not in have),
        "new_ports": [x["name"] for x in summary["port_list"] if x["name"].casefold() not in known_ports],
        "current_rows": len(current),
    })
    return records, summary


def api_list_upload(h, q, raw):
    name = Path(urllib.parse.unquote(h.headers.get("X-Filename", "") or "")).name or "carriers.csv"
    App.pending_list = {"id": uuid.uuid4().hex, "filename": name, "raw": raw}
    return _list_check(q.get("port", "").strip())[1]


def api_list_check(h, q, b):
    if not App.pending_list or b.get("id") != App.pending_list["id"]:
        raise mailer.UserError("Choose the file again: the upload is no longer available.")
    return _list_check((b.get("port") or "").strip())[1]


def api_list_apply(h, q, b):
    if not App.pending_list or b.get("id") != App.pending_list["id"]:
        raise mailer.UserError("Choose the file again: the upload is no longer available.")
    mode = b.get("mode")
    if mode not in ("add", "replace"):
        raise mailer.UserError("Choose whether to add these carriers or replace the whole list.")
    records, summary = _list_check((b.get("port") or "").strip())
    if summary["needs_port"] or not records:
        raise mailer.UserError("Type the port these carriers are for first.")
    with mailer._bad_lock:  # leave out addresses that failed or bounced before
        records, left_out = extract_emails.drop_excluded(records, mailer.blocked_emails())
        final = extract_emails.merge(extract_emails.load_current(), records) if mode == "add" else records
        mailer.backup_removed(left_out)  # so "Put back" can restore them
        result = extract_emails.write_lists(final)
    p = App.pending_list
    if p["raw"].startswith(b"PK") and mode == "replace":
        try:
            (HERE / "carrier_list.xlsx").write_bytes(p["raw"])  # keep the last workbook, as before
        except OSError:
            pass
    App.pending_list = None
    result["mode"] = mode
    result["added"] = summary["new_rows"] - summary["new_blocked_rows"]
    result["excluded"] = len({r["email"] for r in left_out})
    return result


def api_list_add_one(h, q, b):
    email = extract_emails.clean_email(b.get("email"))
    port = extract_emails.clean_port(b.get("port") or "")
    if not email:
        raise mailer.UserError("Type a valid email address, like dispatch@carrier.com.")
    if not port:
        raise mailer.UserError("Type or choose the port this carrier serves.")
    service = extract_emails.clean_label(b.get("service") or "") or extract_emails.DEFAULT_SERVICE
    name = extract_emails.clean_label(b.get("name") or "")
    with mailer._bad_lock:  # not while the bounce check is taking addresses off the same list
        return _list_add_one(email, port, service, name)


def _list_add_one(email, port, service, name):
    current = extract_emails.load_current()
    # use the existing spelling of a port/service, so "savannah, ga" joins "Savannah, GA"
    ports = {r["port"].casefold(): r["port"] for r in current}
    services = {r["service"].casefold(): r["service"] for r in current}
    port, service = ports.get(port.casefold(), port), services.get(service.casefold(), service)
    if service.islower():
        service = service.title()  # "hazmat" -> "Hazmat" for a brand-new service type
    if email in mailer.blocked_emails():
        raise mailer.UserError(f"{email} was taken off the list because it failed or bounced. "
                               "Use Put back on the Bounced & do-not-email tab if that was a mistake.")
    if any((r["port"], r["service"], r["email"]) == (port, service, email) for r in current):
        raise mailer.UserError(f"{email} is already listed under {port} / {service}.")
    extract_emails.write_lists(extract_emails.merge(current, [{"port": port, "service": service,
                                                               "email": email, "name": name}]))
    return {"message": f"Added {email} to {port} ({service})."}


def api_list_undo(h, q, b):
    with mailer._bad_lock:
        src = extract_emails.latest_backup()
        if not src:
            raise mailer.UserError("There is no earlier version of the carrier list to go back to.")
        records = [{k: (r.get(k) or "").strip() for k in extract_emails.FIELDS}
                   for r in extract_emails.read_table(src, need=("port", "email"))]
        # addresses that failed or bounced since then stay off
        records, left_out = extract_emails.drop_excluded(records, mailer.blocked_emails())
        mailer.backup_removed(left_out)
        extract_emails.write_lists(records, backup=False)
        src.unlink(missing_ok=True)
    return {"message": "Went back to the previous carrier list."}


def api_list_download(h, q, b):
    rows = extract_emails.load_current()
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=extract_emails.FIELDS)
    w.writeheader()
    w.writerows(rows)
    return {"filename": "carrier_list.csv", "csv": out.getvalue()}


def api_list_example(h, q, b):
    return {"filename": "carrier_list_example.csv", "csv": (
        "port,service,email,name\r\n"
        "\"Savannah, GA\",Legal Weight,dispatch@examplecarrier.com,Example Carrier LLC\r\n"
        "\"Savannah, GA\",Hazmat,quotes@examplehaz.com,Example Haz Trucking\r\n"
        "\"Charleston, SC\",Overweight,rates@exampleow.com,\r\n")}


# ------------------------------------------------------------------ customer list
def _customers_pending(b):
    p = App.pending_customers
    if not p or b.get("id") != p["id"]:
        raise mailer.UserError("Choose the file again: the upload is no longer available.")
    return p


def api_customers_upload(h, q, raw):
    name = Path(urllib.parse.unquote(h.headers.get("X-Filename", "") or "")).name or "customers.csv"
    try:
        summary = customers.read_file(name, raw)
    except customers.ListError as e:
        raise mailer.UserError(str(e)) from None
    return _customers_check(name, summary)


def _customers_check(name, summary, path=None):
    """What the Customer list page shows before adding a file: the sheets, with what is new in each."""
    try:
        current = {r["email"] for r in customers.load_current()}
    except customers.ListError:
        current = set()
    blocked, unsub = mailer.blocked_emails(), mailer.load_unsubscribes()
    for s in summary["sheets"]:
        emails = {r["email"] for r in s["records"]}
        s["new"] = len(emails - current)
        s["skipped_later"] = len(emails & (blocked | unsub))
        s["dnd"] = [e for e in s["dnd"] if e not in unsub]
    App.pending_customers = {"id": customers.new_id(), "filename": name, "summary": summary, "path": path}
    return {"id": App.pending_customers["id"], "filename": name, "current": len(current),
            **customers.public(summary)}


# ------------------------------------------------------------------ the linked customer Excel file
def api_link_choose(h, q, b):
    return {"path": customer_link.choose_file()}


def api_link_read(h, q, b):
    p = customer_link.check_path(b.get("path"))
    out = _customers_check(p.name, customer_link.read_file(p), path=str(p))
    link = customer_link.load()
    if link and Path(link["path"]) == p:  # changing the sheets of the file already linked: start from them
        out["link_choices"] = link["choices"]
        out["link_add_dnd"] = bool(link.get("add_dnd"))
    out["path"] = str(p)
    return out


def api_link_apply(h, q, b):
    p = _customers_pending(b)
    if not p.get("path"):
        raise mailer.UserError("Choose the file again: the upload is no longer available.")
    choices = b.get("sheets") or []
    if not isinstance(choices, list):
        raise mailer.UserError("Tick at least one sheet to link.")
    result = customer_link.link_file(p["path"], choices, b.get("add_dnd") is True)
    App.pending_customers = None
    return {**result, "link": customer_link.status()}


def api_link_sync(h, q, b):
    result = customer_link.sync(force=True)
    return {**result, "link": customer_link.status()}


def api_link_remove(h, q, b):
    customer_link.unlink()
    return {"message": "The Excel file is no longer linked. Your customers stay on the list as they are."}


def api_customers_apply(h, q, b):
    with customer_link.LOCK:
        out = _customers_apply(b)
    customer_link.mark_dirty()  # the linked groups follow the file again at the next check
    return out


def _customers_apply(b):
    p = _customers_pending(b)
    mode = b.get("mode")
    if mode not in ("add", "replace"):
        raise mailer.UserError("Choose whether to add these customers or replace the whole list.")
    choices = b.get("sheets") or []
    if not isinstance(choices, list):
        raise mailer.UserError("Tick at least one sheet to add.")
    try:
        records, dnd = customers.records_from(p["summary"], choices)
        final = customers.merge(customers.load_current(), records) if mode == "add" else records
        result = customers.write_list(final)
    except customers.ListError as e:
        raise mailer.UserError(str(e)) from None
    added_dnd = []
    if b.get("add_dnd") is True and dnd:
        added_dnd, _ = mailer.add_unsubscribes(" ".join(sorted(dnd)), note=f"Marked DND in {p['filename']}")
    App.pending_customers = None
    return {**result, "mode": mode, "dnd_added": len(added_dnd)}


def api_customers_undo(h, q, b):
    with customer_link.LOCK:
        return _customers_undo()


def _customers_undo():
    src = customers.latest_backup()
    if not src:
        raise mailer.UserError("There is no earlier version of the customer list to go back to.")
    customers.write_list(customers.read_saved(src), backup=False)
    src.unlink(missing_ok=True)
    return {"message": "Went back to the previous customer list."}


def api_customers_download(h, q, b):
    try:
        rows = customers.load_current()
    except customers.ListError as e:
        raise mailer.UserError(str(e)) from None
    return {"filename": "customer_list.csv", "csv": customers.to_csv(rows)}


def api_customers_add_one(h, q, b):
    email = extract_emails.clean_email(b.get("email"))
    if not email:
        raise mailer.UserError("Type a valid email address, like john@customer.com.")
    try:
        group = customers.clean_group(b.get("group") or "")
    except customers.ListError:
        raise mailer.UserError("Type or choose the group this customer belongs in.") from None
    if customer_link.is_linked_group(group):
        name = customer_link.status()["name"]
        raise mailer.UserError(f'"{group}" comes from your linked Excel file ({name}). Add the customer there and '
                               "press Save in Excel: they show up here by themselves.")
    with customer_link.LOCK:
        return _customers_add_one(b, email, group)


def _customers_add_one(b, email, group):
    try:
        current = customers.load_current()
        groups = {r["group"].casefold(): r["group"] for r in current}
        group = groups.get(group.casefold(), group)
        if any(r["group"] == group and r["email"] == email for r in current):
            raise mailer.UserError(f"{email} is already in {group}.")
        one = {"group": group, "email": email, "name": customers.clean_person(b.get("name") or ""),
               "company": " ".join((b.get("company") or "").split())[:90], "city": ""}
        customers.write_list(customers.merge(current, [one]))
    except customers.ListError as e:
        raise mailer.UserError(str(e)) from None
    note = " It is on the do-not-email list, so it will be skipped." if email in mailer.load_unsubscribes() else ""
    return {"message": f"Added {email} to {group}.{note}"}


def api_campaigns(h, q, b):
    return {"campaigns": mailer.campaign_list()}


def api_attachment(h, q, raw):
    name = Path(urllib.parse.unquote(h.headers.get("X-Filename", "") or "file")).name.strip() or "file"
    if not raw:
        raise mailer.UserError(f"{name} is empty.")
    if len(raw) > mailer.MAX_ATTACH_BYTES:
        raise mailer.UserError(f"{name} is too big: attachments must add up to 3 MB or less per email.")
    while len(App.attachments) >= MAX_KEPT_ATTACHMENTS:  # forget files from long-closed pages
        App.attachments.pop(next(iter(App.attachments)))
    att_id = uuid.uuid4().hex
    App.attachments[att_id] = {"name": name, "data": raw}
    return {"id": att_id, "name": name, "size": len(raw)}


def api_attachment_remove(h, q, b):
    App.attachments.pop(b.get("id"), None)
    return {"ok": True}


class _Facts:
    """What the assistant may read out loud or match a command against. Reading only: nothing here can send, pause or
    stop a send (the page does those, with its own confirmations)."""
    def first_name(self):
        who = App.who or {}
        first = (who.get("name") or "").split(" ")[0]
        return first if len(first) > 1 and first.isalpha() else ""

    def today(self):
        return mailer.sent_today(), mailer.load_settings()["daily_cap"]

    def jobs(self):
        return jobs_public()

    def ports(self):
        return mailer.port_counts(mailer.load_rows())

    def total(self):
        return mailer.list_info()["unique_emails"]

    def groups(self):
        try:
            return mailer.port_counts(mailer.load_rows("customers"))
        except mailer.UserError:
            return []

    def templates(self):
        return mailer.list_templates()

    def fields(self, name):
        """A template's shipment detail boxes: [{name, label, optional}]."""
        t = mailer.load_template(name, strict=True)
        return mailer.field_info(t["body"], t["subject"])


def api_assistant_ask(h, q, b):
    last = b.get("last") if isinstance(b.get("last"), str) else ""
    r = _ask(b, last)
    by = r.pop("by", None) or ("the free AI" if r.get("smart") else "his rules")
    if r.get("kind") != "quiet":
        assistant.chomu_tools.log(b.get("text") if isinstance(b.get("text"), str) else "", r, by)
    return r


def api_assistant_reminders(h, q, b):
    """Reminders whose time has come (the page asks every half minute, and Chomu says them)."""
    return {"due": assistant.chomu_tools.due(), "next": assistant.chomu_tools.reminders()[:10]}


def api_assistant_log(h, q, b):
    """What Chomu was asked and did, newest first (secrets hidden)."""
    return {"log": assistant.chomu_tools.recent(100)}


def _ask(b, last):
    return assistant.answer(b.get("text"), _Facts(), last=last[:assistant.MAX_QUESTION], spoken=b.get("spoken") is True,
                            lang=b.get("lang") if b.get("lang") in ("en", "hi", "pa") else "en",
                            pending=b.get("pending"), history=_history(b.get("history")))


def _history(h):
    """The conversation the page sends along for Chomu's free AI: at most 12 short lines."""
    if not isinstance(h, list):
        return []
    return [{"who": "me" if x.get("who") == "me" else "you", "text": x["text"][:600]} for x in h[-12:]
            if isinstance(x, dict) and isinstance(x.get("text"), str)]


def api_assistant_brain(h, q, b):
    return {"brain": assistant.chomu_brain.status(assistant.load_keys())}


def api_assistant_google(h, q, b):
    """The "Search on Google" button: opens Google's results for this question in your normal browser."""
    return {"url": assistant.google(b.get("text"))}


def api_assistant_keys(h, q, b):
    return {"assistant": assistant.save_keys({k: b[k] for k in assistant.SERVICES if k in b})}


def _voice(fn, *args):
    try:
        return {"voice_id": fn(*args)}
    except voice_id.VoiceIdError as e:
        raise mailer.UserError(str(e)) from None


def api_voice_status(h, q, b):
    return {"voice_id": voice_id.status()}


def api_voice_enroll(h, q, b):
    clips = b.get("clips")
    if not isinstance(clips, list) or not all(isinstance(c, str) for c in clips) or len(clips) > 5:
        raise mailer.UserError("Bad request")
    return _voice(voice_id.enroll, clips)


def api_voice_check(h, q, b):
    return voice_id.check(b.get("clip") if isinstance(b.get("clip"), str) else "")


def api_voice_forget(h, q, b):
    return _voice(voice_id.forget)


def api_voice_on(h, q, b):
    return _voice(voice_id.set_on, b.get("on") is True)


ROUTES = {
    ("GET", "/api/state"): api_state,
    ("GET", "/api/services"): api_services,
    ("GET", "/api/template"): api_template_get,
    ("POST", "/api/template"): api_template_save,
    ("POST", "/api/template-file"): api_template_file_add,
    ("POST", "/api/template-file/remove"): api_template_file_remove,
    ("GET", "/api/signature"): api_signature_get,
    ("POST", "/api/signature"): api_signature_save,
    ("POST", "/api/preview"): api_preview,
    ("POST", "/api/test"): api_test,
    ("POST", "/api/send"): api_send,
    ("GET", "/api/job"): api_job,
    ("POST", "/api/stop"): api_stop,
    ("POST", "/api/pause"): api_pause,
    ("POST", "/api/continue"): api_continue,
    ("POST", "/api/resume"): api_resume,
    ("POST", "/api/resume/forget"): api_resume_forget,
    ("POST", "/api/login"): api_login,
    ("POST", "/api/logout"): api_logout,
    ("POST", "/api/settings"): api_settings,
    ("GET", "/api/history"): api_history,
    ("GET", "/api/history/download"): api_history_download,
    ("GET", "/api/unsubscribes"): api_unsub_get,
    ("POST", "/api/unsubscribes"): api_unsub_add,
    ("GET", "/api/bad-emails"): api_bad_get,
    ("POST", "/api/bad-emails/check"): api_bad_check,
    ("POST", "/api/bad-emails/put-back"): api_bad_put_back,
    ("POST", "/api/bad-emails/remove"): api_bad_remove,
    ("POST", "/api/list/upload"): api_list_upload,
    ("POST", "/api/list/check"): api_list_check,
    ("POST", "/api/list/apply"): api_list_apply,
    ("POST", "/api/list/add-one"): api_list_add_one,
    ("POST", "/api/list/undo"): api_list_undo,
    ("GET", "/api/list/download"): api_list_download,
    ("GET", "/api/list/example"): api_list_example,
    ("POST", "/api/customers/upload"): api_customers_upload,
    ("POST", "/api/customers/apply"): api_customers_apply,
    ("POST", "/api/customers/undo"): api_customers_undo,
    ("GET", "/api/customers/download"): api_customers_download,
    ("POST", "/api/customers/add-one"): api_customers_add_one,
    ("POST", "/api/customers/link/choose"): api_link_choose,
    ("POST", "/api/customers/link/read"): api_link_read,
    ("POST", "/api/customers/link/apply"): api_link_apply,
    ("POST", "/api/customers/link/sync"): api_link_sync,
    ("POST", "/api/customers/link/remove"): api_link_remove,
    ("GET", "/api/campaigns"): api_campaigns,
    ("POST", "/api/attachment"): api_attachment,
    ("POST", "/api/attachment/remove"): api_attachment_remove,
    ("POST", "/api/assistant/ask"): api_assistant_ask,
    ("POST", "/api/assistant/keys"): api_assistant_keys,
    ("GET", "/api/assistant/brain"): api_assistant_brain,
    ("GET", "/api/assistant/reminders"): api_assistant_reminders,
    ("GET", "/api/assistant/log"): api_assistant_log,
    ("POST", "/api/assistant/google"): api_assistant_google,
    ("GET", "/api/voiceid"): api_voice_status,
    ("POST", "/api/voiceid/enroll"): api_voice_enroll,
    ("POST", "/api/voiceid/check"): api_voice_check,
    ("POST", "/api/voiceid/forget"): api_voice_forget,
    ("POST", "/api/voiceid/on"): api_voice_on,
}


# ------------------------------------------------------------------ HTTP server
class Handler(BaseHTTPRequestHandler):
    server_version = "CarrierMailer"

    def log_message(self, fmt, *args):
        pass

    def _reply(self, status, body, ctype="application/json; charset=utf-8", extra=None):
        data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _too_large(self, length):
        """Say so, then read what the browser is still sending: it only looks at the answer once it is done."""
        self.close_connection = True
        self._reply(413, {"error": "That file is too large (over 30 MB)."})
        self.connection.settimeout(3)
        try:
            while length > 0 and (chunk := self.rfile.read(min(length, 1 << 20))):
                length -= len(chunk)
        except OSError:
            pass

    def _guard(self):
        if self.headers.get("Host", "") not in ALLOWED_HOSTS:
            self._reply(403, {"error": "Forbidden"})
            return False
        return True

    def do_GET(self):
        if not self._guard():
            return
        url = urllib.parse.urlparse(self.path)
        if url.path in ("/", "/index.html"):
            try:
                page = UI_FILE.read_text(encoding="utf-8").replace("__API_TOKEN__", API_TOKEN)
            except OSError:
                return self._reply(500, (f"Carrier Mailer's page is missing or cannot be read: {UI_FILE}\r\n"
                                         "Try again in a moment. If it stays away, put the file back.").encode("utf-8"),
                                   "text/plain; charset=utf-8")
            return self._reply(200, page.encode("utf-8"), "text/html; charset=utf-8",
                               {"Content-Security-Policy": CSP, "X-Frame-Options": "DENY",
                                "Referrer-Policy": "no-referrer"})
        if url.path.startswith("/api/"):
            return self._api("GET", url.path, dict(urllib.parse.parse_qsl(url.query)), None)
        self._reply(404, {"error": "Not found"})

    def do_POST(self):
        if not self._guard():
            return
        url = urllib.parse.urlparse(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_UPLOAD:
            return self._too_large(length)
        raw = self.rfile.read(length) if length else b""
        if url.path in RAW_BODY_PATHS:
            body = raw
        else:
            try:
                body = json.loads(raw or b"{}")
            except ValueError:
                return self._reply(400, {"error": "Bad request"})
            if not isinstance(body, dict):
                return self._reply(400, {"error": "Bad request"})
        self._api("POST", url.path, dict(urllib.parse.parse_qsl(url.query)), body)

    def _api(self, method, path, query, body):
        if not secrets.compare_digest(self.headers.get("X-Api-Token", ""), API_TOKEN):
            return self._reply(403, {"error": "This page is out of date. Please reload it."})
        route = ROUTES.get((method, path))
        if not route:
            return self._reply(404, {"error": "Not found"})
        try:
            status, out = 200, route(self, query, body) or {"ok": True}
        except mailer.TemplateExists as e:  # the page asks whether to replace it
            status, out = 409, {"error": str(e), "exists": True}
        except (mailer.UserError, AuthError, extract_emails.ListError, customers.ListError) as e:
            if isinstance(e, AuthError) and App.who:
                forget_user()  # signed out meanwhile: the page shows it the next time it asks
            status, out = 400, {"error": str(e)}
        except GraphError as e:
            status, out = 502, {"error": plain_error(e)}
        except Exception as e:
            if mailer.network_problem(e):  # Wi-Fi off, or the laptop just woke up: not a bug
                status, out = 503, {"error": mailer.network_problem(e)}
            else:
                traceback.print_exc()
                log_error(f"{method} {path}")
                status, out = 500, {"error": f"Something went wrong: {e}. The details were saved in errors.log."}
        self._reply(status, out)


class Server(ThreadingHTTPServer):
    allow_reuse_address = False  # on Windows, True would let a second copy share the port
    daemon_threads = True
    request_queue_size = 64  # with the usual 5, a busy moment made Windows refuse the page's next request

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], ConnectionError):  # the page was closed before the answer was ready
            super().handle_error(request, client_address)


def open_server():
    """Take this program's place on the computer. OSError when it is taken: Carrier Mailer is running already."""
    return Server(("127.0.0.1", PORT), Handler)


def start_background():
    """What goes on by itself while Carrier Mailer is open."""
    load_unfinished()
    threading.Thread(target=auto_check_loop, daemon=True).start()
    threading.Thread(target=customer_link.watch_loop, daemon=True).start()


def main():
    url = f"http://localhost:{PORT}"
    try:
        server = open_server()
    except OSError:
        print(f"Carrier Mailer already seems to be running. Opening {url}")
        webbrowser.open(url)
        return
    print(f"Carrier Mailer is running at {url}")
    print("Keep this window open while you use it. Close it to stop the program.")
    if "--no-browser" not in sys.argv:
        webbrowser.open(url)
    start_background()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
