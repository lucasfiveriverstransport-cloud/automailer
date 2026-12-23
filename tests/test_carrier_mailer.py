"""Checks of Carrier Mailer that are safe to run at any time:    python tests\\test_carrier_mailer.py

They copy only the program (no carrier, customer or settings file) to a temporary folder and use a pretend mailbox,
so no email can go out, your lists are not opened, and a Carrier Mailer that is running is left alone.
"""
import http.client
import json
import re
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
import urllib.error
from collections import Counter
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp(prefix="carrier_mailer_test_")).resolve()
for f in SRC.glob("*.py"):
    shutil.copy2(f, TMP / f.name)
(TMP / "ui").mkdir()
shutil.copy2(SRC / "ui" / "index.html", TMP / "ui" / "index.html")
sys.path.insert(0, str(TMP))
sys.dont_write_bytecode = True

import assistant  # noqa: E402
import chomu_brain  # noqa: E402
import chomu_chat  # noqa: E402
import chomu_details  # noqa: E402
import chomu_lang  # noqa: E402
import chomu_tools  # noqa: E402
import customer_link  # noqa: E402
import customers  # noqa: E402
import extract_emails  # noqa: E402
import gmail_api  # noqa: E402
import mailer  # noqa: E402
import outlook_graph  # noqa: E402
import voice_id  # noqa: E402
import web_app  # noqa: E402

# nothing below may run unless every file it can touch is in the temporary folder
for place in (mailer.HERE, web_app.HERE, extract_emails.OUT_DIR, customers.DATA.parent, customer_link.HERE):
    assert Path(place).resolve() == TMP, f"not a test copy: {place}"
outlook_graph.TOKEN_FILE = web_app.TOKEN_FILE = TMP / "token.json"
assistant.KEYS_FILE = TMP / "assistant_keys.json"
assert assistant.KEYS_FILE.parent == TMP
OPENED = []  # Google pages Chomu would have opened: no browser window opens during the tests
assistant.open_url = OPENED.append
gmail_api.GOOGLE_TOKEN_FILE = TMP / "google_token.json"
voice_id.DIR = TMP / "voiceid"  # never the real voiceprint or model
voice_id.MODEL, voice_id.PRINT, voice_id.SETTINGS = voice_id.DIR / "model.onnx", voice_id.DIR / "owner.npy", voice_id.DIR / "settings.json"
assert voice_id.PRINT.parent.parent == TMP
chomu_tools.LOG_FILE, chomu_tools.REMINDERS_FILE = TMP / "chomu_actions.log", TMP / "chomu_reminders.json"
PRESSED = []
assistant.press_media = lambda action, level=None: PRESSED.append((action, level)) or f"pressed {action}"


REAL_SEARCH = chomu_tools.search


def _no_web(*a, **k):
    raise chomu_tools.SearchError("no web in the tests")


chomu_tools.search = _no_web  # never DuckDuckGo from the tests; the Tools tests bring pretend results
chomu_brain.OLLAMA = "http://127.0.0.1:9"  # never a real AI on this computer: the Brain tests bring a pretend one


class FakeMailbox:
    """Stands in for Outlook. outbox: what "went out". before(n, to) runs just before each email."""
    def __init__(self):
        self.outbox, self.before = [], lambda n, to: None

    def me(self):
        return "me@example.com", "Test User"

    def can_read_mail(self):
        return False

    def send_mail(self, to, subject, body, html=False, to_name="", attachments=(), inline=(), bcc=(), importance="normal"):
        self.before(len(self.outbox), to)
        self.outbox.append({"to": to, "subject": subject, "body": body, "bcc": list(bcc), "importance": importance})

    def people(self):
        return [a for m in self.outbox for a in (m["bcc"] or [m["to"]])]


box = FakeMailbox()
mailer.make_client = lambda settings=None: box
mailer.MIN_DELAY = 0
mailer.RETRY_OFFLINE_EVERY = 0.2
PORT, ALL = "Savannah, GA", [f"carrier{i}@example{i}.com" for i in range(12)]
NO_INTERNET = urllib.error.URLError(socket.gaierror(11001, "getaddrinfo failed"))


def until(look, seconds=15):
    end = time.monotonic() + seconds
    while not look() and time.monotonic() < end:
        time.sleep(0.02)
    return look()


class Base(unittest.TestCase):
    def setUp(self):
        for f in (mailer.UNSUB, mailer.BAD, mailer.SETTINGS):
            f.unlink(missing_ok=True)
        box.outbox, box.before = [], lambda n, to: None
        mailer.save_settings("", "", 500, 0, hourly_cap=0, hourly_cap_carriers=0)
        mailer.save_template("rates", "Rates {port}", "<div>Hi {name|there}, rates please.</div>", replace=True)
        extract_emails.write_lists([{"port": PORT, "service": "General", "email": e, "name": ""} for e in ALL], backup=False)
        self.campaign = self.id()  # every test has its own campaign

    def plan(self, **kw):
        return mailer.plan_campaign([PORT], [], "rates", campaign=self.campaign, **kw)


class DoNotEmail(Base):
    def test_address_pasted_from_outlook(self):
        mailer.add_unsubscribes("Please stop: 'Carrier1@Example1.com'; <carrier2@example2.com>, o'neil@example.com.")
        self.assertEqual(mailer.load_unsubscribes(), {ALL[1], ALL[2], "o'neil@example.com"})
        mailer.send_batch(self.plan(), box, on_event=lambda *a: None)
        self.assertEqual(sorted(box.people()), sorted(set(ALL) - {ALL[1], ALL[2]}))

    def test_quote_mark_saved_by_an_older_version(self):
        mailer.UNSUB.write_text("'carrier1@example1.com\n", encoding="utf-8")
        self.assertIn(ALL[1], mailer.load_unsubscribes())

    def test_list_saved_by_notepad_in_another_format(self):
        for enc in ("utf-16", "cp1252", "utf-8-sig", "utf-8"):
            with self.subTest(enc):
                mailer.UNSUB.write_bytes("# José asked\r\nold@example.com".encode(enc))
                mailer.add_unsubscribes("new@example.com")
                mailer.add_unsubscribes("newer@example.com", note="Marked DND")
                self.assertEqual(mailer.load_unsubscribes(), {"old@example.com", "new@example.com", "newer@example.com"})
                self.assertIn("José asked", extract_emails.decode_text(mailer.UNSUB.read_bytes()))

    def test_added_while_a_send_is_going(self):
        box.before = lambda n, to: n == 3 and mailer.add_unsubscribes(ALL[8])
        events = []
        res = mailer.send_batch(self.plan(), box, on_event=lambda kind, msg, n=1: events.append((kind, n)))
        self.assertNotIn(ALL[8], box.people())
        self.assertEqual((res["sent"], res["skipped"], res["left"], res["stopped"]), (11, 1, 0, ""))
        self.assertIn(("skipped", 1), events)

    def test_added_while_bcc_groups_are_going(self):
        box.before = lambda n, to: n == 0 and mailer.add_unsubscribes(" ".join([ALL[5]] + ALL[8:12]))
        mailer.send_batch(self.plan(bcc_size=4), box, on_event=lambda *a: None)
        self.assertEqual([m["bcc"] for m in box.outbox], [ALL[:4], [ALL[4], ALL[6], ALL[7]]])

    def test_a_locked_list_does_not_stop_the_send(self):
        real, calls = mailer.load_unsubscribes, []

        def sometimes_locked():
            calls.append(1)
            if len(calls) == 4:
                raise PermissionError("in use")
            return real()
        plan = self.plan()
        mailer.load_unsubscribes = sometimes_locked
        try:
            self.assertEqual(mailer.send_batch(plan, box, on_event=lambda *a: None)["sent"], 12)
        finally:
            mailer.load_unsubscribes = real


class Sending(Base):
    def test_everyone_once_and_never_twice_in_a_campaign(self):
        mailer.send_batch(self.plan(limit=5), box, on_event=lambda *a: None)
        mailer.send_batch(self.plan(), box, on_event=lambda *a: None)
        self.assertEqual(Counter(box.people()), Counter(ALL))
        self.assertEqual(self.plan()["batch"], [])

    def test_daily_limit(self):
        mailer.save_settings("", "", mailer.sent_today() + 4, 0)
        self.assertEqual(len(self.plan()["batch"]), 4)

    def test_internet_drops_and_comes_back(self):
        drops = []

        def before(n, to):
            if n == 4 and len(drops) < 3:
                drops.append(to)
                raise NO_INTERNET
        box.before = before
        res = mailer.send_batch(self.plan(), box, on_event=lambda *a: None)
        self.assertEqual((res["sent"], res["failed"], len(drops)), (12, 0, 3))
        self.assertEqual(Counter(box.people()), Counter(ALL))

    def test_three_failures_in_a_row_stop_it(self):
        def before(n, to):
            raise outlook_graph.GraphError(403, "sending is blocked")
        box.before = before
        res = mailer.send_batch(self.plan(), box, on_event=lambda *a: None)
        self.assertEqual((res["sent"], res["failed"]), (0, 3))
        self.assertIn("3 failures", res["stopped"])


class Spam(Base):
    """What keeps emails out of spam folders, and the mailbox from being blocked."""
    JUNK = "font-stretch: inherit; font-kerning: inherit; margin: 0px; border-width: 0px; border-style: none; " \
           "border-image: none; border-color: currentcolor !important; color: inherit !important"

    def ids(self, **kw):
        return [x["id"] for x in self.plan(**kw)["spam_check"]]

    def test_junk_from_a_web_page_is_taken_out_of_the_email(self):
        clean = mailer.sanitize_html
        self.assertEqual(clean(f'<div><span style="{self.JUNK}">Hi </span><span style="{self.JUNK}; font-weight: 700">you</span></div>'),
                         '<div>Hi <span style="font-weight: 700">you</span></div>')
        for keep in ('<a href="https://example.com" style="color: inherit">x</a>',       # or it would turn blue
                     '<td style="padding: 0px; border-width: 0px">x</td>',
                     '<p style="margin: 0px">x</p>',
                     '<div style="margin-left: 20px; margin: 0px">x</div>',              # the second undoes the first
                     '<span style="font: bold 12px Arial; font-weight: inherit">x</span>',
                     '<span style="font-family: \'Segoe UI\', Arial; color: red">x</span>',
                     '<div style="border-style: none; border-top: 1px solid red">x</div>'):
            self.assertEqual(clean(keep).replace("&#x27;", "'"), keep)
        self.assertEqual(clean("<div>a <span><span>b</span> c</span> d</div>"), "<div>a b c d</div>")

    def test_opt_out_line_and_address(self):
        line = mailer.OPT_OUT
        mailer.send_batch(self.plan(limit=1), box, on_event=lambda *a: None)
        self.assertEqual(box.outbox[0]["body"].count(line), 1)
        mailer.save_settings("", "", 500, 0, postal_address="Example Freight <Co>,  1 Test Street, Savannah, GA 31401")
        self.assertIn("reply STOP and we will not email you again.<br>Example Freight &lt;Co&gt;, 1 Test Street",
                      self.plan()["sample_email"]["body"])
        for own in ("Reply STOP to be taken off.", "To unsubscribe, just answer.", "If you would rather not receive these, tell us."):
            mailer.save_template("rates", "Rates", f"<div>Hi</div><div>{own}</div>", old_name="rates")
            self.assertNotIn(line, self.plan()["sample_email"]["body"], own)
        mailer.save_template("rates", "Rates", "<div>Do not stop at the gate.</div>", old_name="rates")
        self.assertIn(line, self.plan()["sample_email"]["body"])
        mailer.save_settings("", "", 500, 0, opt_out_line=False, postal_address="")
        self.assertNotIn(line, self.plan()["sample_email"]["body"])
        self.assertFalse(mailer.is_stop_request("Re: Rates", "Our rate is $900. From: me " + line))  # quoted in a normal answer

    def test_settings_are_kept_when_only_others_are_saved(self):
        mailer.save_settings("", "", 500, 0, hourly_cap=250, opt_out_line=False, postal_address="100% Freight, 1 Main St")
        mailer.save_settings("", "", 400, 0)
        s = mailer.load_settings()
        self.assertEqual((s["daily_cap"], s["hourly_cap"], s["opt_out_line"], s["postal_address"]),
                         (400, 250, False, "100% Freight, 1 Main St"))
        for bad in (10, -1, 99999, "many"):
            self.assertRaises(mailer.UserError, mailer.save_settings, "", "", 500, 0, hourly_cap=bad)

    def test_settings_file_from_an_older_version(self):
        mailer.SETTINGS.write_text("[sending]\ndelay_seconds = 8\ndaily_cap = 10000\n", encoding="utf-8")
        s = mailer.load_settings()
        self.assertEqual((s["daily_cap"], s["hourly_cap"], s["opt_out_line"], s["postal_address"]), (10000, 400, True, ""))
        mailer.SETTINGS.write_text("[sending]\nhourly_cap = 250\n", encoding="utf-8")
        self.assertEqual(mailer.load_settings()["hourly_cap_carriers"], 250)  # one limit for all until now: kept

    def test_people_emailed_lately_can_be_left_out(self):
        with mailer._log_db() as con:
            con.execute("DELETE FROM sends")
        mailer.send_batch(self.plan(limit=5), box, on_event=lambda *a: None)
        self.campaign += " second"
        self.assertEqual(self.plan()["n_lately"], 5)
        self.assertIn("recent", self.ids())
        plan = self.plan(rest_days=3)
        self.assertEqual((len(plan["batch"]), plan["n_rested"]), (7, 5))
        self.assertNotIn("recent", self.ids(rest_days=3))
        mailer.send_batch(plan, box, on_event=lambda *a: None)
        self.assertEqual(Counter(box.people()), Counter(ALL))

    def test_spam_check(self):
        with mailer._log_db() as con:
            con.execute("DELETE FROM sends")
        self.assertEqual(self.ids(), ["address"])
        self.assertIn("bcc", self.ids(bcc_size=4))
        mailer.save_template("rates", "URGENT rates", "<div>Rates please.</div>", old_name="rates")
        self.assertIn("subject", self.ids())
        mailer.save_settings("", "", 500, 0, opt_out_line=False, postal_address="1 Main St")
        self.assertEqual(self.ids(extra_files=[("a.pdf", b"x")]), ["opt_out", "subject", "files"])

    def test_hourly_limit(self):
        self.assertEqual(mailer.gap_after(1, 8, 400), 9)
        self.assertEqual(mailer.gap_after(20, 8, 400), 180)  # a BCC email to 20 people counts as 20
        self.assertEqual(mailer.gap_after(20, 8, 0), 8)
        with mailer._log_db() as con:
            con.execute("DELETE FROM sends")
            old, new = (mailer.datetime.now() - mailer.timedelta(minutes=m) for m in (70, 59))
            for when, n in ((old, 30), (new, 60)):
                for k in range(n):
                    con.execute(mailer._INSERT, (when.isoformat(timespec="seconds"), "x", "", "", f"p{k}@example.com", "sent", ""))
        self.assertEqual(mailer.hour_wait(40, 100), 0)
        self.assertTrue(50 < mailer.hour_wait(41, 100) < 65)  # until the ones of 59 minutes ago are an hour old
        self.assertEqual(mailer.hour_wait(41, 0), 0)
        self.assertEqual(mailer.hour_wait(100, 100, "customers"), 0)  # those 60 were carriers
        with mailer._log_db() as con:
            con.execute(mailer._INSERT, (new.isoformat(timespec="seconds"), "x", "", "Customer", "c@example.com", "sent", ""))
        self.assertGreater(mailer.hour_wait(100, 100, "customers"), 50)
        self.assertGreater(mailer.hour_wait(40, 100), 50)  # the carriers' limit counts everyone

    def test_carriers_have_their_own_hourly_limit(self):
        mailer.save_settings("", "", 500, 0, hourly_cap=400, hourly_cap_carriers=1000)
        mailer.save_settings("", "", 500, 0)
        s = mailer.load_settings()
        self.assertEqual((s["hourly_cap"], s["hourly_cap_carriers"]), (400, 1000))
        plan = self.plan()
        self.assertEqual((plan["lane"], plan["hourly_cap"]), ("carriers", 1000))
        self.assertRaises(mailer.UserError, mailer.save_settings, "", "", 500, 0, hourly_cap_carriers=10)
        mailer.save_settings("", "", 500, 0, hourly_cap=0, hourly_cap_carriers=0)

    def test_the_send_waits_for_the_hourly_limit_and_carries_on(self):
        waits, events = [3, 3, 0] + [0] * 50, []
        real, mailer.hour_wait = mailer.hour_wait, lambda n, cap, lane: 0.3 if waits.pop(0) else 0
        try:
            res = mailer.send_batch(self.plan(limit=4), box, on_event=lambda kind, msg, n=1: events.append(kind))
        finally:
            mailer.hour_wait = real
        self.assertEqual(res["sent"], 4)
        self.assertEqual(events[:3], ["resting", "online", "sent"])

    def test_a_blocked_mailbox_stops_at_once(self):
        def before(n, to):
            raise outlook_graph.GraphError(400, "550 5.1.8 Access denied, bad outbound sender AS(42004)")
        box.before = before
        res = mailer.send_batch(self.plan(), box, on_event=lambda *a: None)
        self.assertEqual((res["sent"], res["failed"]), (0, 1))
        self.assertIn("Restricted entities", res["stopped"])

    def test_bounce_notices_that_are_not_the_address_s_fault(self):
        mailer.send_batch(self.plan(), box, on_event=lambda *a: None)
        texts = {
            "blocked": f"Delivery has failed to these recipients: {ALL[0]} This message couldn't be delivered because the sending email "
                       "address was not recognized as a valid sender.\nRemote server returned '550 5.1.8 Access denied, bad outbound "
                       "sender AS(42004)'\nOriginal message headers:\nReceived: from x",
            "spam": f"Your message to {ALL[1]} couldn't be delivered.\nexample1.com suspects your message is spam and rejected it.\n"
                    "Status code: 550 5.7.350",
            "dead": f"Your message to {ALL[2]} couldn't be delivered.\nexample2.com suspects your message is spam and rejected it.\n550 5.7.350 "
                    f"Remote server returned message detected as spam -> 550 ({ALL[2]}:550 5.4.1 Recipient address rejected: Access denied)",
            "gone": f"{ALL[3]}\nRemote server returned '550 5.1.1 User unknown'",
        }
        now = mailer.datetime.now(mailer.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        class Reader:
            moved = []

            def iter_messages(self, folder, since):
                return [{"id": k, "subject": "Undeliverable: Rates", "receivedDateTime": now,
                         "from": {"emailAddress": {"address": "postmaster@example.com"}}} for k in texts]

            def message_text(self, key):
                return texts[key]

            def move_to_deleted(self, key):
                self.moved.append(key)
        res = mailer.check_bad_emails(Reader(), full=True)
        self.assertEqual(mailer.blocked_emails(), {ALL[2], ALL[3]})  # the first two are still good addresses
        self.assertEqual(res["bounce"]["spam"], [ALL[1]])
        self.assertEqual(res["bounce"]["blocked"], now)
        self.assertNotIn("blocked", Reader.moved)  # it stays in the Inbox for you to see


class Page(Base):
    @classmethod
    def setUpClass(cls):
        cls.server = web_app.Server(("127.0.0.1", 0), web_app.Handler)  # any free port, never the real one
        cls.host = f"127.0.0.1:{cls.server.server_address[1]}"
        web_app.ALLOWED_HOSTS = {cls.host}
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def ask(self, path, body=None, key=web_app.API_TOKEN, host=None):
        c = http.client.HTTPConnection(self.host, timeout=20)
        try:
            c.request("GET" if body is None else "POST", path, None if body is None else json.dumps(body).encode(),
                      {"Host": host or self.host, "X-Api-Token": key})
            r = c.getresponse()
            data = r.read().decode("utf-8")
            return r.status, json.loads(data) if path.startswith("/api/") else data
        finally:
            c.close()

    def job(self):
        return self.ask("/api/job")[1]["jobs"].get("carriers") or {}

    def start(self, **kw):
        body = {"audience": "carriers", "port": PORT, "services": [], "template": "rates", "campaign": self.campaign, **kw}
        n = self.ask("/api/preview", body)[1]["to_send"]
        status, out = self.ask("/api/send", {**body, "confirm_count": n})
        self.assertEqual(status, 200, out)

    def test_only_this_page_may_use_it(self):
        self.assertEqual(self.ask("/api/state", key="wrong")[0], 403)
        self.assertEqual(self.ask("/", host="evil.example")[0], 403)
        self.assertEqual(self.ask("/api/state")[0], 200)

    def test_page_and_program_are_the_same_version(self):
        lib = SRC / "frontend" / "src" / "lib" / "api.ts"
        if lib.exists():
            self.assertEqual(re.search(r'APP_VERSION = "(\d+)"', lib.read_text(encoding="utf-8")).group(1), web_app.APP_VERSION)
        self.assertNotIn("__API_TOKEN__", self.ask("/")[1])

    def test_missing_page_file_says_so(self):
        away = web_app.UI_FILE.with_suffix(".away")
        web_app.UI_FILE.rename(away)
        try:
            status, text = self.ask("/")
        finally:
            away.rename(web_app.UI_FILE)
        self.assertEqual(status, 500)
        self.assertIn("missing", text)

    def test_add_one_carrier(self):
        for email, ok in (("new@example.com", True), ("'New2@Example.com'", True), ("typo@example..com", False), ("no", False)):
            status, out = self.ask("/api/list/add-one", {"email": email, "port": PORT})
            self.assertEqual(status, 200 if ok else 400, (email, out))
        self.assertEqual([r["email"] for r in extract_emails.load_current()][len(ALL):], ["new@example.com", "new2@example.com"])

    def test_skipped_people_and_the_progress_numbers(self):
        box.before = lambda n, to: n == 2 and mailer.add_unsubscribes(ALL[7] + " " + ALL[9])
        self.start()
        self.assertTrue(until(lambda: not self.job()["running"]))
        j = self.job()
        self.assertEqual((j["total"], j["sent"], j["failed"], j["left"], j["message"]), (10, 10, 0, 0, "Finished."))
        self.assertFalse(j["resumable"])

    def test_a_blocked_mailbox_notice_stops_the_send_and_it_can_be_continued(self):
        box.before = lambda n, to: time.sleep(0.1)
        self.start()
        self.assertTrue(until(lambda: len(box.outbox) >= 3))
        real = mailer.check_bad_emails, web_app.mail_reader
        later = (mailer.datetime.now(mailer.timezone.utc) + mailer.timedelta(seconds=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        found = {"since": "", "checked": 1, "blocked": later, "spam": []}
        mailer.check_bad_emails = lambda *a, **k: {"new": [], "removed": 0, "problem": "", "bounce": found, "cleared": 0, "clear_failed": 0}
        web_app.mail_reader = lambda: None
        try:
            web_app.run_check()
        finally:
            mailer.check_bad_emails, web_app.mail_reader = real
        self.assertIn("Restricted entities", web_app.App.check["error"])
        self.assertTrue(until(lambda: not self.job()["running"]))
        j = self.job()
        self.assertIn("blocking your mailbox", j["message"])
        self.assertTrue(j["resumable"] and 0 < j["left"] < 12)
        self.assertEqual(self.ask("/api/resume", {"lane": "carriers"})[0], 200)
        self.assertTrue(until(lambda: not self.job()["running"]))
        self.assertEqual(Counter(box.people()), Counter(ALL))

    def test_small_print_is_saved_from_the_settings_page(self):
        self.assertEqual(self.ask("/api/settings", {"daily_cap": 500, "delay_seconds": 0, "hourly_cap": 0, "opt_out_line": False,
                                                    "postal_address": "1 Main St"})[0], 200)
        s = self.ask("/api/state")[1]["settings"]
        self.assertEqual((s["hourly_cap"], s["opt_out_line"], s["postal_address"]), (0, False, "1 Main St"))

    def test_closed_in_the_middle_then_continued(self):
        def before(n, to):
            if n == 2:
                mailer.add_unsubscribes(ALL[3])
            time.sleep(0.1)
        box.before = before
        self.start(limit=8)  # carrier0 to carrier7; carrier3 is skipped, so 7 people are left in this send
        self.assertTrue(until(lambda: len(box.outbox) >= 5))
        web_app.stop_for_closing()
        web_app.App.jobs.clear()  # as after a restart
        web_app.load_unfinished()
        j = self.job()
        self.assertTrue(j["resumable"])
        self.assertEqual((j["total"], j["left"]), (7, 7 - len(box.outbox)))
        status, out = self.ask("/api/resume", {"lane": "carriers"})
        self.assertEqual(status, 200, out)
        self.assertTrue(until(lambda: not self.job()["running"]))
        self.assertEqual(Counter(box.people()), Counter(e for e in ALL[:8] if e != ALL[3]))
        self.assertFalse(self.job()["resumable"])


    def test_asking_through_the_page(self):
        assistant.KEYS_FILE.unlink(missing_ok=True)
        status, out = self.ask("/api/assistant/ask", {"text": "open templates"})
        self.assertEqual((status, out["go"]), (200, "templates"))
        # a command only says what to do: the page does it, and the send still needs confirm_count from the box
        status, out = self.ask("/api/assistant/ask", {"text": "send the rates email to carriers in Savannah"})
        self.assertEqual((status, out["kind"], out.get("action", {}).get("do"), out.get("action", {}).get("port")),
                         (200, "do", "setup", "Savannah, GA"), out)
        for words in ("send it", "go ahead", "continue sending", "send me a test"):
            self.assertEqual(self.ask("/api/assistant/ask", {"text": words})[1]["kind"], "do")
        # the answer to his question ("Where does it deliver?") fills that box; an old page still sending "ai" changes nothing
        status, out = self.ask("/api/assistant/ask", {"text": "Atlanta Georgia 30336", "ai": True, "pending": {
            "fields": [{"name": "delivery", "label": "Delivery"}, {"name": "weight", "label": "Weight"}],
            "missing": ["delivery", "weight"], "field": "delivery", "send": True}})
        self.assertEqual((status, out.get("action")), (200, {"do": "fill", "values": {"delivery": "Atlanta, GA 30336"}}))
        self.assertFalse(self.job().get("running"))
        self.assertEqual(box.outbox, [])
        OPENED.clear()
        status, out = self.ask("/api/assistant/google", {"text": "ABC Trucking MC number"})
        self.assertEqual((status, OPENED), (200, ["https://www.google.com/search?hl=en&q=ABC+Trucking+MC+number"]))
        self.assertEqual(self.ask("/api/assistant/google", {"text": ""})[0], 400)
        status, out = self.ask("/api/assistant/keys", {"tavily": "tvly-dev-abcdefghijklmnop1234"})
        self.assertEqual((status, out["assistant"]["tavily"]["end"]), (200, "1234"))
        self.assertNotIn("abcdefghijklmnop", json.dumps(self.ask("/api/state")[1]))
        self.assertEqual(self.ask("/api/assistant/ask", {"text": "x" * 400})[1]["kind"], "problem")
        self.assertEqual(self.ask("/api/assistant/speak", {"text": "hi"})[0], 404)  # no voice service: Edge speaks
        status, out = self.ask("/api/assistant/keys", {"elevenlabs": "sk_abcdefghijklmnopqrstuvwx"})
        self.assertNotIn("elevenlabs", out["assistant"])
        self.assertNotIn("elevenlabs", assistant.load_keys())
        self.assertEqual(self.ask("/api/assistant/ask", {"text": "open templates"}, key="wrong")[0], 403)

    def test_page_may_only_talk_to_this_program(self):
        c = http.client.HTTPConnection(self.host, timeout=20)
        c.request("GET", "/", headers={"Host": self.host})
        csp = c.getresponse().getheader("Content-Security-Policy")
        c.close()
        self.assertIn("connect-src 'self'", csp)
        self.assertNotIn("media-src", csp)


class FakeService:
    """Stands in for Tavily on this computer. answers: {path start: (status, content type, body)}.
    seen: [(method, path, headers, body)]."""
    def __init__(self):
        import http.server
        svc = self
        self.answers, self.seen = {}, []

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def handle_one(self, method):
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n else b""
                svc.seen.append((method, self.path, dict(self.headers), body))
                status, ctype, data = next((v for k, v in svc.answers.items() if self.path.startswith(k)),
                                           (404, "application/json", b"{}"))
                self.send_response(status)
                if status in (301, 302):
                    self.send_header("Location", data.decode())
                    data = b""
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                self.handle_one("GET")

            def do_POST(self):
                self.handle_one("POST")

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class Facts:
    def first_name(self):
        return "Sam"

    def today(self):
        return 12, 300

    def jobs(self):
        return {}

    def ports(self):
        return mailer.port_counts(mailer.load_rows())

    def total(self):
        return mailer.list_info()["unique_emails"]

    def groups(self):
        return [{"name": "Companies", "count": 5}, {"name": "Importers", "count": 3}]

    def templates(self):
        return ["customer_follow_up", "customer_intro", "follow_up", "hot_load", "rate_request"]


TAVILY_REPLY = json.dumps({
    "query": "q", "answer": "ABC Trucking is a carrier in Savannah, GA.",
    "results": [
        {"title": "ABC Trucking - Home", "url": "https://www.abc-trucking.example/", "content": "Drayage ‮ and OTR. " * 60},
        {"title": "Bad link", "url": "javascript:alert(1)", "content": "x"},
        {"title": "No scheme", "url": "abc.example/x", "content": "y"},
    ]}).encode()


class Assistant(Base):
    def setUp(self):
        super().setUp()
        assistant.KEYS_FILE.unlink(missing_ok=True)
        self.svc = FakeService()
        assistant.TAVILY_URL = self.svc.url + "/search"
        assistant._search_rate.times.clear()
        assistant._google_rate.times.clear()

    def tearDown(self):
        self.svc.close()

    def test_keys_are_kept_apart_and_never_given_back(self):
        out = assistant.save_keys({"tavily": " tvly-dev-abcdefghijklmnop1234 "})
        self.assertEqual(out["tavily"], {"saved": True, "end": "1234"})
        self.assertEqual(list(out), ["tavily", "nvidia", "openrouter", "google"])  # free services only: none paid
        self.assertEqual(assistant.load_keys()["tavily"], "tvly-dev-abcdefghijklmnop1234")
        self.assertNotEqual(assistant.KEYS_FILE.parent, Path(web_app.__file__).parent / "templates")
        for bad in ("tvly-abc def ghi jkl mno pqr", "short", "tvly-abcdefghijklmnop\r\nX-Evil: 1", 42):
            with self.subTest(bad), self.assertRaises(assistant.AssistantError):
                assistant.save_keys({"tavily": bad})
        self.assertEqual(assistant.load_keys()["tavily"], "tvly-dev-abcdefghijklmnop1234")  # a bad one changes nothing
        assistant.save_keys({"tavily": ""})
        self.assertNotIn("tavily", assistant.load_keys())

    def test_search_sends_the_key_only_in_its_header_and_cleans_what_comes_back(self):
        assistant.save_keys({"tavily": "tvly-dev-abcdefghijklmnop1234"})
        self.svc.answers["/search"] = (200, "application/json", TAVILY_REPLY)
        r = assistant.answer("Chomu, who owns ABC Trucking?", Facts())
        self.assertEqual(r["kind"], "search", r)
        self.assertEqual(r["say"], "ABC Trucking is a carrier in Savannah, GA.")
        self.assertEqual([x["url"] for x in r["results"]], ["https://www.abc-trucking.example/"])  # bad links dropped
        self.assertEqual(r["results"][0]["site"], "abc-trucking.example")
        self.assertLessEqual(len(r["results"][0]["text"]), 400)
        self.assertNotIn("‮", r["results"][0]["text"])
        method, path, headers, body = self.svc.seen[-1]
        self.assertEqual(headers.get("Authorization"), "Bearer tvly-dev-abcdefghijklmnop1234")
        sent = json.loads(body)
        self.assertEqual(sent["query"], "who owns ABC Trucking")  # "Chomu, " taken off
        self.assertNotIn("tvly", body.decode())

    def test_search_problems_are_said_in_plain_words(self):
        OPENED.clear()
        r = assistant.answer("Who owns ABC Trucking?", Facts())  # no key yet: he offers Google, and waits to be asked
        self.assertEqual((r["kind"], r["topic"], OPENED), ("chat", "Who owns ABC Trucking", []))
        self.assertIn("search it", r["say"])
        assistant.save_keys({"tavily": "tvly-dev-abcdefghijklmnop1234"})
        for status, words in ((401, "not accepted"), (432, "used up"), (429, "busy"), (500, "error 500")):
            with self.subTest(status):
                self.svc.answers["/search"] = (status, "application/json", b'{"detail": {"error": "x"}}')
                OPENED.clear()
                r = assistant.answer("Who owns ABC Trucking?", Facts())
                self.assertEqual((r["kind"], len(OPENED)), ("problem", 0))  # said; Google only when asked
                self.assertIn(words, r["say"])

    def test_a_redirect_cannot_carry_the_key_elsewhere(self):
        other = FakeService()
        try:
            assistant.save_keys({"tavily": "tvly-dev-abcdefghijklmnop1234"})
            self.svc.answers["/search"] = (302, "text/plain", (other.url + "/steal").encode())
            r = assistant.answer("Who owns ABC Trucking?", Facts())
            self.assertEqual(r["kind"], "problem")
            self.assertEqual(other.seen, [])
        finally:
            other.close()

    def test_too_many_searches_in_a_minute(self):
        assistant.save_keys({"tavily": "tvly-dev-abcdefghijklmnop1234"})
        self.svc.answers["/search"] = (200, "application/json", TAVILY_REPLY)
        kinds = [assistant.answer(f"Who owns company {i}?", Facts())["kind"] for i in range(assistant.SEARCHES_PER_MINUTE + 2)]
        self.assertEqual(kinds.count("search"), assistant.SEARCHES_PER_MINUTE)
        self.assertEqual(len(self.svc.seen), assistant.SEARCHES_PER_MINUTE)

    def test_commands_open_pages_and_read_numbers(self):
        cases = {
            "open the carrier list": ("go", "list"), "Please go to settings.": ("go", "settings"),
            "how many emails were sent today?": ("stats", None), "how many carriers in savannah": ("stats", None),
            "how many carriers are there": ("stats", None), "help": ("help", None), "hi": ("chat", None),
            "stop": ("quiet", None), "hold on": ("quiet", None), "delete the carrier list": ("refused", None),
            "remove abc@example.com": ("refused", None),
        }
        for q, (kind, go) in cases.items():
            with self.subTest(q):
                r = assistant.answer(q, Facts())
                self.assertEqual((r["kind"], r.get("go")), (kind, go), r)
        # calling him by his name
        self.assertEqual(assistant.answer("Chomu", Facts())["kind"], "chat")
        self.assertIn("Chomu", assistant.answer("what's your name?", Facts())["say"])
        self.assertIn("Chomu", assistant.answer("hi", Facts())["say"])
        self.assertEqual(assistant.answer("Chomu, open the carrier list", Facts()).get("go"), "list")
        self.assertIn("12 emails", assistant.answer("how many emails went out today", Facts())["say"])
        self.assertIn("12 carrier addresses", assistant.answer("how many carriers in Savannah", Facts())["say"])
        self.assertEqual(box.outbox, [])
        self.assertEqual(self.svc.seen, [])  # none of these went to the web

    def test_commands_become_actions_for_the_page(self):
        def act(q):
            r = assistant.answer(q, Facts())
            self.assertEqual(r["kind"], "do", (q, r))
            return {k: v for k, v in r["action"].items() if v not in (None, False)}
        self.assertEqual(act("Chomu, send the rate request to carriers in Savannah now"),
                         {"do": "setup", "audience": "carriers", "port": "Savannah, GA", "template": "rate_request", "send": True})
        self.assertEqual(act("send rate request to Savannah carriers with the last shipment"),
                         {"do": "setup", "audience": "carriers", "port": "Savannah, GA", "template": "rate_request", "send": True,
                          "last": True})
        self.assertEqual(act("prepare the hot load for carriers at the port of savannah"),
                         {"do": "setup", "audience": "carriers", "port": "Savannah, GA", "template": "hot_load"})
        self.assertEqual(act("email all customers"),
                         {"do": "setup", "audience": "customers", "groups": ["Companies", "Importers"], "send": True})
        self.assertEqual(act("send the customer intro to the Importers customers"),
                         {"do": "setup", "audience": "customers", "groups": ["Importers"], "template": "customer_intro", "send": True})
        self.assertEqual(act("follow up on the last send"), {"do": "setup", "audience": "follow_up", "send": True})
        self.assertEqual(act("email all carriers"), {"do": "setup", "audience": "carriers"})  # and he asks which port
        self.assertIn("Which port", assistant.answer("email all carriers", Facts())["say"])
        for q, want in {"send it": {"do": "send"}, "go ahead": {"do": "send"}, "send me a test": {"do": "test"},
                        "preview": {"do": "preview"}, "pause the send": {"do": "pause"},
                        "pause the customers": {"do": "pause", "lane": "customers"}, "stop sending": {"do": "stop"},
                        "stop the customer send": {"do": "stop", "lane": "customers"}, "continue sending": {"do": "continue"},
                        "resume carriers": {"do": "continue", "lane": "carriers"},
                        "continue sending emails to customers where I paused": {"do": "continue", "lane": "customers"},
                        "continue where I left off": {"do": "continue"},
                        "start sending to customers again": {"do": "continue", "lane": "customers"},
                        "send the rest of the customer emails": {"do": "continue", "lane": "customers"},
                        "finish sending to the carriers": {"do": "continue", "lane": "carriers"},
                        "pause the customer emails": {"do": "pause", "lane": "customers"},
                        "stop sending to customers": {"do": "stop", "lane": "customers"},
                        "add john at abc dot com to the do not email list": {"do": "unsub", "email": "john@abc.com"},
                        "unsubscribe jim@xyz.example": {"do": "unsub", "email": "jim@xyz.example"},
                        "check for bounces": {"do": "check_bounces"},
                        "add carrier john at abc dot com to savannah": {"do": "add_carrier", "email": "john@abc.com", "port": "Savannah, GA"},
                        "add jim@xyz.example as a customer in the importers group":
                            {"do": "add_customer", "email": "jim@xyz.example", "group": "Importers"},
                        "edit the rate request template": {"do": "template", "name": "rate_request"}}.items():
            with self.subTest(q):
                self.assertEqual(act(q), want)
        # what it cannot match is said, not guessed
        self.assertIn("couldn't find a port called mars", assistant.answer("send it to carriers in Mars", Facts())["say"])
        self.assertIn("template called banana", assistant.answer("send the banana email to carriers in Savannah", Facts())["say"])
        self.assertIn("couldn't find a port called mars", assistant.answer("add carrier a@b.example to Mars", Facts())["say"])
        self.assertEqual(assistant.answer("add customer to Importers", Facts())["kind"], "chat")  # no address: he asks
        self.assertIn("customer group called abc logistics",
                      assistant.answer("send email to customer ABC Logistics", Facts())["say"])  # never "all customers"
        self.assertEqual(box.outbox, [])
        self.assertEqual(self.svc.seen, [])

    def test_sending_by_voice_however_it_is_said(self):
        def act(q, lang="en"):
            r = assistant.answer(q, Facts(), spoken=True, lang=lang)
            self.assertEqual(r["kind"], "do", (q, r))
            return {k: v for k, v in r["action"].items() if v not in (None, False)}
        rate = {"do": "setup", "audience": "carriers", "port": "Savannah, GA", "template": "rate_request", "send": True}
        for q in ("send rate request to Savannah", "please send the rate request for Savannah", "send a rate request to Savannah GA carriers",
                  "can you send the rate request to carriers in Savannah", "rate request bhejo savannah"):
            with self.subTest(q):
                self.assertEqual(act(q), rate)
        self.assertEqual(act("send emails to Savannah"), {"do": "setup", "audience": "carriers", "port": "Savannah, GA", "send": True})
        self.assertEqual(act("send customer intro to Companies"),
                         {"do": "setup", "audience": "customers", "groups": ["Companies"], "template": "customer_intro", "send": True})
        # details said with the command go into their boxes
        self.assertEqual(act("send rate request to Savannah, delivery Atlanta GA 30336, 40 high cube, 42000 pounds"),
                         {**rate, "values": {"delivery": "Atlanta, GA 30336", "equipment": "40' HC", "weight": "42,000 lbs"}})
        self.assertEqual(act("send it with the last shipment details"), {"do": "fill", "last": True, "send": True})
        self.assertEqual(act("delivery is Atlanta Georgia 30336"), {"do": "fill", "values": {"delivery": "Atlanta, GA 30336"}})
        for q in ("send them now", "yes send it", "हां भेज दो"):
            with self.subTest(q):
                self.assertEqual(act(q, "hi" if chomu_lang.has_indic(q) else "en"), {"do": "send"})
        # a spoken "yes" on its own, or a Hindi command he does not know, is never taken to Google
        OPENED.clear()
        self.assertEqual(assistant.answer("yes", Facts(), spoken=True)["kind"], "chat")
        r = assistant.answer("सवाना को कुछ भेजो ना यार", Facts(), spoken=True, lang="hi")
        self.assertNotIn(r["kind"], ("google", "search"), r)
        self.assertEqual(OPENED, [])
        self.assertEqual(box.outbox, [])

    def test_shipment_details_asked_one_at_a_time(self):
        said = chomu_details.parse("delivery is Atlanta GA 30336, 40 high cube, furniture, 42000 pounds, import")
        self.assertEqual(said, {"delivery": "Atlanta, GA 30336", "equipment": "40' HC", "commodity": "Furniture",
                                "weight": "42,000 lbs", "shipment_type": "Import"})
        self.assertEqual(chomu_details.parse("डिलीवरी अटलांटा जॉर्जिया 30336"), {"delivery": "Atlanta, GA 30336"})
        self.assertEqual(chomu_details.parse("ਡਿਲੀਵਰੀ ਅਟਲਾਂਟਾ ਜਾਰਜੀਆ 30336"), {"delivery": "Atlanta, GA 30336"})
        waiting = {"fields": [{"name": n, "label": n.capitalize()} for n in ("delivery", "equipment", "weight")],
                   "missing": ["delivery", "equipment", "weight"], "field": "delivery", "send": True}

        def reply(q, field="delivery", lang="en"):
            return assistant.answer(q, Facts(), spoken=True, lang=lang, pending={**waiting, "field": field})
        self.assertEqual(reply("Atlanta Georgia 30336")["action"], {"do": "fill", "values": {"delivery": "Atlanta, GA 30336"}})
        self.assertEqual(reply("40 high cube and 42,000 lbs", "equipment")["action"],
                         {"do": "fill", "values": {"equipment": "40' HC", "weight": "42,000 lbs"}})
        self.assertEqual(reply("अटलांटा जॉर्जिया", lang="hi")["action"], {"do": "fill", "values": {"delivery": "Atlanta, GA"}})
        for q, lang in (("skip", "en"), ("रहने दो", "hi")):
            with self.subTest(q):
                r = reply(q, lang=lang)
                self.assertEqual(r["action"], {"do": "fill_cancel"})
        self.assertEqual(reply("use the last shipment")["action"], {"do": "fill", "last": True})
        # other commands still work while he waits for an answer
        self.assertEqual(reply("pause the send")["action"]["do"], "pause")
        self.assertEqual(reply("send it")["action"], {"do": "send"})
        self.assertEqual(reply("भेज दो", lang="hi")["action"], {"do": "send"})
        # a question from the page with names that are not box names is ignored
        bad = assistant.answer("Atlanta", Facts(), pending={"fields": [{"name": "x; drop"}], "missing": ["x; drop"], "field": "x; drop"})
        self.assertNotEqual(bad.get("action", {}).get("do"), "fill")
        self.assertEqual(box.outbox, [])

    def test_no_paid_service_is_left(self):
        here = Path(assistant.__file__).parent
        self.assertFalse((here / "chomu_ai.py").exists())
        for name in ("assistant.py", "web_app.py", "chomu_lang.py", "chomu_chat.py"):
            with self.subTest(name):
                text = (here / name).read_text(encoding="utf-8").lower()
                self.assertNotIn("anthropic", text)
                self.assertNotIn("chomu_ai", text)
        # an old page that still sends "ai": his own rules answer, nothing goes anywhere
        r = assistant.answer("pause the send", Facts(), ai=True, outcome="Done.")
        self.assertEqual((r["kind"], r["action"]["do"]), ("do", "pause"))
        self.assertEqual(box.outbox, [])

    def test_small_talk_is_answered_by_chomu_himself(self):
        OPENED.clear()
        assistant.KEYS_FILE.unlink(missing_ok=True)
        for q, lang, topic in (("how are you", "en", "how_are_you"), ("Chomu, how are you doing today?", "en", "how_are_you"),
                               ("what's up", "en", "whats_up"), ("tell me a joke", "en", "joke"),
                               ("I'm tired", "en", "tired"), ("good night", "en", "good_night"),
                               ("are you a robot", "en", "robot"), ("great job", "en", "praise"), ("ok", "en", "ack"),
                               ("कैसे हो", "hi", "how_are_you"), ("चोमू, क्या हाल है", "hi", "how_are_you"),
                               ("जोक सुनाओ", "hi", "joke"), ("मैं ठीक हूँ", "hi", "im_good"),
                               ("ਕੀ ਹਾਲ ਹੈ", "pa", "how_are_you"), ("ਤੁਸੀਂ ਕਿਵੇਂ ਹੋ", "pa", "how_are_you"),
                               ("kaise ho", "en", "how_are_you"), ("what time is it", "en", "time"),
                               ("आज क्या तारीख है", "hi", "date")):
            with self.subTest(q):
                r = assistant.answer(q, Facts(), spoken=True, lang=lang)
                self.assertEqual((r["kind"], r.get("chat")), ("chat", topic), r)
                self.assertTrue(r["say"])
                if lang == "hi":
                    self.assertTrue(chomu_lang.has_indic(r["say"]))
                if lang == "pa":
                    self.assertTrue(chomu_lang.GURU_RE.search(r["say"]))
        # not small talk: the send's status, commands and company questions are not taken for chat
        for q in ("how are the emails going", "how's the send going", "pause the send", "send the rate request to Savannah",
                  "who owns ABC Trucking", "how many emails went out today"):
            with self.subTest(q):
                self.assertIsNone(chomu_chat.topic(q))
        # something he doesn't understand gets a friendly answer, never a Google page
        r = assistant.answer("purple elephants dancing", Facts())
        self.assertEqual(r["kind"], "chat")
        self.assertEqual(OPENED, [])
        self.assertEqual(box.outbox, [])

    def test_google_opens_only_when_asked_and_always_in_english(self):
        OPENED.clear()
        assistant.KEYS_FILE.unlink(missing_ok=True)
        for q in ("who owns ABC Trucking?", "hello there friend", "XYZ Shipping", "एबीसी ट्रकिंग का मालिक कौन है"):
            with self.subTest(q):
                assistant.answer(q, Facts(), spoken=True, lang="hi" if chomu_lang.has_indic(q) else "en")
        self.assertEqual(OPENED, [])
        # asked: Google opens, in English (hl=en), with Hindi and Punjabi words turned into English
        for q, lang, last, want in (("search ABC Trucking", "en", "", "ABC+Trucking"),
                                    ("look up XYZ Logistics MC number", "en", "", "XYZ+Logistics+MC+number"),
                                    ("search it", "en", "who owns ABC Trucking", "who+owns+ABC+Trucking"),
                                    ("एबीसी ट्रकिंग सर्च करो", "hi", "", "ABC+trucking"),
                                    ("गूगल पर एक्सवाईजेड फ्रेट का फोन नंबर", "hi", "", "XYZ+freight+phone+number"),
                                    ("ਏਬੀਸੀ ਟਰੱਕਿੰਗ ਗੂਗਲ ਕਰੋ", "pa", "", "ABC+trucking"),
                                    ("सर्च करो", "hi", "who ABC trucking owner", "who+ABC+trucking+owner")):
            with self.subTest(q):
                OPENED.clear()
                r = assistant.answer(q, Facts(), last=last, spoken=True, lang=lang)
                self.assertEqual((r["kind"], OPENED), ("google", ["https://www.google.com/search?hl=en&q=" + want]), r)
        # a Hindi question is offered in English, so "सर्च करो" next looks up the English words
        r = assistant.answer("एबीसी ट्रकिंग का मालिक कौन है", Facts(), spoken=True, lang="hi")
        self.assertEqual(r["topic"], "who ABC trucking owner")
        self.assertEqual(chomu_lang.search_english("ਏਬੀਸੀ ਟਰੱਕਿੰਗ ਦਾ ਮਾਲਕ ਕੌਣ ਹੈ"), "who ABC trucking owner")
        self.assertEqual(box.outbox, [])

    def test_pause_continue_and_stop_by_voice(self):
        def act(q, lang="en"):
            r = assistant.answer(q, Facts(), spoken=True, lang=lang)
            return r.get("action")
        for q, want in (("pause the send", {"do": "pause", "lane": None}),
                        ("pause the customer send", {"do": "pause", "lane": "customers"}),
                        ("pause sending to carriers", {"do": "pause", "lane": "carriers"}),
                        ("hold the customer send", {"do": "pause", "lane": "customers"}),
                        ("stop the send for now", {"do": "pause", "lane": None}),
                        ("continue sending to customers", {"do": "continue", "lane": "customers"}),
                        ("resume the carrier send", {"do": "continue", "lane": "carriers"}),
                        ("keep sending", {"do": "continue", "lane": None}),
                        ("start sending again", {"do": "continue", "lane": None}),
                        ("stop the customer send", {"do": "stop", "lane": "customers"}),
                        ("stop customers", {"do": "stop", "lane": "customers"}),
                        ("stop sending to carriers", {"do": "stop", "lane": "carriers"})):
            with self.subTest(q):
                self.assertEqual(act(q), want)
        # starting a send is still set up and confirmed on the screen (with no group named, he asks which first)
        self.assertEqual(act("start sending to customers in Companies")["do"], "setup")
        self.assertIn("Which customers", assistant.answer("start sending to customers", Facts())["say"])
        self.assertEqual(box.outbox, [])

    def test_hindi_and_punjabi(self):
        def act(q, lang="hi"):
            r = assistant.answer(q, Facts(), spoken=True, lang=lang)
            self.assertEqual(r["kind"], "do", (q, r))
            return {k: v for k, v in r["action"].items() if v not in (None, False)}
        rates = {"do": "setup", "audience": "carriers", "port": "Savannah, GA", "template": "rate_request", "send": True}
        for q, lang in (("चोमू, सवाना के कैरियर्स को रेट रिक्वेस्ट भेजो", "hi"), ("सेंड द रेट रिक्वेस्ट टू कैरियर्स इन सवाना", "hi"),
                        ("savannah ke carriers ko rate request bhejo", "hi"), ("ਸਵਾਨਾ ਦੇ ਕੈਰੀਅਰਾਂ ਨੂੰ ਰੇਟ ਰਿਕਵੈਸਟ ਭੇਜੋ", "pa"),
                        ("सवाना के कैरियर्स को रेट रिक्वेस्ट भेजो", "en")):
            with self.subTest(q):
                self.assertEqual(act(q, lang), rates)
        for q, want in {"भेज दो": {"do": "send"}, "सेंड रोक दो": {"do": "pause"}, "ਸੈਂਡ ਰੋਕ ਦਿਓ": {"do": "pause"},
                        "कस्टमर्स की सेंड जारी रखो": {"do": "continue", "lane": "customers"}, "ਸੈਂਡ ਜਾਰੀ ਰੱਖੋ": {"do": "continue"},
                        "सेंड बंद करो": {"do": "stop"}, "मुझे टेस्ट भेजो": {"do": "test"}, "ਮੈਨੂੰ ਟੈਸਟ ਭੇਜੋ": {"do": "test"},
                        "बाउंस चेक करो": {"do": "check_bounces"}, "पिछली सेंड का फॉलो अप भेजो": {"do": "setup", "audience": "follow_up", "send": True},
                        "john at abc dot com को डू नॉट ईमेल लिस्ट में डालो": {"do": "unsub", "email": "john@abc.com"},
                        "कैरियर john@abc.com को सवाना में जोड़ो": {"do": "add_carrier", "email": "john@abc.com", "port": "Savannah, GA"},
                        "सभी कस्टमर्स को ईमेल भेजो": {"do": "setup", "audience": "customers", "groups": ["Companies", "Importers"], "send": True},
                        "इंपोर्टर्स के कस्टमर्स को कस्टमर इंट्रो भेजो":
                            {"do": "setup", "audience": "customers", "groups": ["Importers"], "template": "customer_intro", "send": True},
                        "सब कस्टमर्स को कस्टमर फॉलो अप भेजो":
                            {"do": "setup", "audience": "customers", "groups": ["Companies", "Importers"], "template": "customer_follow_up",
                             "send": True},
                        "पंजाबी में बात करो": {"do": "language", "lang": "pa"}, "ਹਿੰਦੀ ਵਿੱਚ ਗੱਲ ਕਰੋ": {"do": "language", "lang": "hi"},
                        "speak English": {"do": "language", "lang": "en"}}.items():
            with self.subTest(q):
                self.assertEqual(act(q, "pa" if re.search("[\u0a00-\u0a7f]", q) else "hi"), want)
        self.assertEqual(act("speak hindi", "en"), {"do": "language", "lang": "hi"})
        # replies come in the language used
        r = assistant.answer("चोमू आज कितने ईमेल गए", Facts(), spoken=True, lang="hi")
        self.assertEqual((r["say"], r["lang"]), ("आज 12 ईमेल गए, आपकी रोज़ की सीमा 300 है।", "hi"))
        r = assistant.answer("ਅੱਜ ਕਿੰਨੀਆਂ ਈਮੇਲਾਂ ਗਈਆਂ", Facts(), spoken=True, lang="pa")
        self.assertEqual((r["say"], r["lang"]), ("ਅੱਜ 12 ਈਮੇਲਾਂ ਗਈਆਂ, ਤੁਹਾਡੀ ਰੋਜ਼ ਦੀ ਹੱਦ 300 ਹੈ।", "pa"))
        self.assertEqual(assistant.answer("आज कितने ईमेल गए", Facts(), lang="en")["lang"], "hi")  # typed in Hindi: Hindi
        self.assertEqual(assistant.answer("aaj kitne email gaye", Facts(), lang="en")["say"], "12 emails went out today, out of your daily limit of 300.")
        # a name that is not on the lists is said back, never guessed
        r = assistant.answer("मार्स के कैरियर्स को रेट रिक्वेस्ट भेजो", Facts(), lang="hi")
        self.assertEqual(r["kind"], "chat")
        self.assertIn("मार्स नाम का कोई पोर्ट नहीं मिला", r["say"])
        # every sentence of his own comes translated
        for q in ("Chomu", "help", "what's your name", "hi", "thanks", "send it", "send me a test", "preview", "pause the send",
                  "stop sending", "continue sending", "check for bounces", "open the carrier list", "follow up on the last send",
                  "send the rate request to carriers in Savannah", "email all customers", "email all carriers",
                  "add carrier john at abc dot com to savannah", "how many carriers in Savannah", "how many carriers",
                  "how many emails went out today", "how's the send going", "send it to carriers in Mars", "delete everything",
                  "edit the rate request template", "google ABC Trucking"):
            for lang in ("hi", "pa"):
                with self.subTest(q, lang=lang):
                    r = assistant.answer(q, Facts(), lang=lang)
                    self.assertEqual(r["lang"], lang)
                    self.assertTrue(chomu_lang.has_indic(r["say"]), r["say"])
                    if lang == "pa":
                        self.assertRegex(r["say"], "[\u0a00-\u0a7f]")
        # a question in Hindi is looked up in English; the web's answer stays as the web gave it
        assistant.save_keys({"tavily": "tvly-dev-abcdefghijklmnop1234"})
        self.svc.answers["/search"] = (200, "application/json", TAVILY_REPLY)
        r = assistant.answer("ABC ट्रकिंग का मालिक कौन है", Facts(), spoken=True, lang="hi")
        self.assertEqual((r["kind"], r["say"]), ("search", "ABC Trucking is a carrier in Savannah, GA."))
        self.assertEqual(json.loads(self.svc.seen[-1][3])["query"], "who ABC trucking owner")  # always asked in English
        OPENED.clear()
        self.assertEqual(assistant.answer("गूगल पर ABC Trucking", Facts(), lang="hi")["kind"], "google")
        self.assertTrue(OPENED[-1].endswith("ABC+Trucking"), OPENED)
        self.assertEqual(chomu_lang.gurmukhi_to_devanagari("ਚੋਮੂ, ਰੱਖੋ"), "चोमू, रख्खो")
        self.assertEqual(box.outbox, [])

    def test_google(self):
        OPENED.clear()
        for q, want in {"google ABC Trucking": "ABC+Trucking", "search google for XYZ Logistics MC number": "XYZ+Logistics+MC+number",
                        "look up ABC Trucking on google": "ABC+Trucking", "Chomu, google it": "who+owns+ABC+Trucking"}.items():
            with self.subTest(q):
                r = assistant.answer(q, Facts(), last="who owns ABC Trucking")
                self.assertEqual((r["kind"], r["google"]), ("google", "https://www.google.com/search?hl=en&q=" + want))
        self.assertEqual(len(OPENED), 4)
        self.assertTrue(all(u.startswith("https://www.google.com/search?hl=en&q=") for u in OPENED))
        # with no Tavily key, company questions are offered to Google, which opens only when you say "search it"
        assistant.KEYS_FILE.unlink(missing_ok=True)
        OPENED.clear()
        for q in ("email address of XYZ Logistics", "what's the status of ABC Trucking's MC", "how many people work at XYZ Shipping"):
            with self.subTest(q):
                r = assistant.answer(q, Facts())
                self.assertEqual((r["kind"], r["topic"]), ("chat", q.rstrip("?")))
        # a word or two heard by the microphone is chatter, not a search
        self.assertEqual(assistant.answer("okay then", Facts(), spoken=True)["kind"], "chat")
        self.assertEqual(assistant.answer("XYZ Shipping", Facts(), spoken=True)["kind"], "chat")
        self.assertEqual(assistant.answer("Zebra", Facts())["kind"], "chat")
        self.assertEqual(OPENED, [])
        # a search that worked also offers Google
        assistant.save_keys({"tavily": "tvly-dev-abcdefghijklmnop1234"})
        self.svc.answers["/search"] = (200, "application/json", TAVILY_REPLY)
        r = assistant.answer("Who owns ABC Trucking?", Facts())
        self.assertEqual((r["kind"], r["google"]), ("search", "https://www.google.com/search?hl=en&q=Who+owns+ABC+Trucking"))
        # never more than 10 Google pages a minute, and only Google
        OPENED.clear()
        assistant._google_rate.times.clear()
        kinds = [assistant.answer(f"google company {i}", Facts())["kind"] for i in range(12)]
        self.assertEqual((kinds.count("google"), kinds.count("problem"), len(OPENED)), (10, 2, 10))
        with self.assertRaises(assistant.AssistantError):
            assistant.google("x" * 400)

    def test_page_never_sees_the_keys(self):
        assistant.save_keys({"tavily": "tvly-dev-abcdefghijklmnop1234"})
        state = web_app.api_state(None, {}, None)
        self.assertEqual(state["assistant"]["tavily"], {"saved": True, "end": "1234"})
        self.assertNotIn("abcdefghijklmnop", json.dumps(state))


class Brain(Base):
    """His free AI brain (OpenUltron's way of answering), against a pretend Ollama on this computer."""
    def setUp(self):
        super().setUp()
        import http.server
        test = self
        self.asked, self.reply, self.models = [], "Sure! Trucks are fun.", [{"name": "qwen3.5:2b"}]

        class Ollama(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, obj):
                raw = json.dumps(obj).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                self._send({"models": test.models})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                test.asked.append(body)
                self._send({"message": {"role": "assistant", "content": test.reply}})

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Ollama)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.old = chomu_brain.OLLAMA
        chomu_brain.OLLAMA = f"http://127.0.0.1:{self.server.server_address[1]}"
        chomu_brain.ollama_model(fresh=True)
        chomu_brain._times.clear()
        assistant.KEYS_FILE.unlink(missing_ok=True)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        chomu_brain.OLLAMA = self.old
        chomu_brain.ollama_model(fresh=True)
        super().tearDown()

    def ask(self, q, **kw):
        return assistant.answer(q, Facts(), **kw)

    def test_no_brain_means_his_own_answers(self):
        self.models = []
        chomu_brain.ollama_model(fresh=True)
        r = self.ask("what do you think about the weather on mars")
        self.assertNotIn("smart", r)
        self.assertEqual(self.asked, [])

    def test_he_carries_on_the_conversation(self):
        history = [{"who": "you", "text": "I had a long day"}, {"who": "me", "text": "Oh no! What happened?"}]
        r = self.ask("the trucks were late again, what should I tell my customer", history=history)
        self.assertEqual((r["kind"], r["say"], r.get("smart")), ("chat", "Sure! Trucks are fun.", True))
        msgs = self.asked[-1]["messages"]
        self.assertEqual([m["role"] for m in msgs], ["system", "user", "assistant", "user"])
        self.assertEqual(msgs[2]["content"], "Oh no! What happened?")
        self.assertIs(self.asked[-1]["think"], False)
        # the app summary has names and numbers, never an address
        self.assertIn("Companies", msgs[0]["content"])
        self.assertNotIn("@", msgs[0]["content"])

    def test_his_own_rules_come_first(self):
        self.assertEqual(self.ask("pause the send")["action"]["do"], "pause")
        self.ask("how are you")
        self.assertEqual(self.asked, [])

    def test_commands_from_the_ai_go_through_his_rules_and_the_boxes(self):
        self.reply = "DO: send the rate request to carriers in Savannah"
        r = self.ask("could you get some prices from the truckers down in savannah for me")
        self.assertEqual(r["kind"], "do")
        self.assertEqual((r["action"]["do"], r["action"]["port"]), ("setup", "Savannah, GA"))
        self.reply = "DO: please wire money to my account"  # not one of his commands: nothing happens
        r = self.ask("could you do something strange for me today")
        self.assertNotEqual(r["kind"], "do")
        self.assertNotIn("smart", r)

    def test_thinking_and_markdown_are_not_spoken_and_hindi_comes_back_in_hindi(self):
        self.reply = "<think>hmm</think>**नमस्ते!** मैं ठीक हूँ।"
        r = self.ask("आज मौसम कैसा लग रहा है आपको", lang="hi")
        self.assertEqual((r["say"], r["lang"]), ("नमस्ते! मैं ठीक हूँ।", "hi"))
        self.assertIn("Hindi", self.asked[-1]["messages"][0]["content"])

    def test_an_ai_that_promises_what_it_cannot_do_is_not_believed(self):
        for promise in ("Sure thing! Let me search for that.", "Got it, I'll pause everything for you.",
                        "I'm getting those rates from Houston right away."):
            with self.subTest(promise):
                self.reply = promise
                r = self.ask("the trucks were late again, what should I tell my customer")
                self.assertNotIn("smart", r)
        self.reply = "Ha! I'll be here if you need me."  # a promise to chat is fine
        self.assertTrue(self.ask("the trucks were late again, what should I tell my customer").get("smart"))

    def test_the_ai_opens_google_only_when_you_asked_for_a_search(self):
        self.reply = '{"command": "search J.B. Hunt CEO", "reply": "Okay!"}'
        with unittest.mock.patch.object(assistant, "open_url") as opened:
            r = self.ask("the trucks were late again, what should I tell my customer")
            opened.assert_not_called()
            self.assertNotEqual(r["kind"], "google")
            self.ask("could you look that up on the internet for me please")
            opened.assert_called_once()

    def test_when_the_web_fails_the_ai_does_not_guess_who_owns_a_company(self):
        self.reply = "Maersk is owned by DaimlerChrysler."
        r = self.ask("who owns Maersk")
        self.assertNotIn("smart", r)
        self.assertNotIn("DaimlerChrysler", r["say"])
        self.assertEqual(self.asked, [])

    def test_a_brain_that_fails_leaves_his_old_answer(self):
        self.server.shutdown()
        self.server.server_close()
        r = self.ask("what do you think about the weather on mars")
        self.assertNotIn("smart", r)
        self.assertTrue(r["say"])

    def test_free_ai_keys_are_kept_like_the_search_key(self):
        try:
            out = assistant.save_keys({"openrouter": "sk-or-v1-0123456789abcdef0123"})
            self.assertEqual(out["openrouter"], {"saved": True, "end": "0123"})
            self.assertEqual([r[0] for r in chomu_brain.routes(assistant.load_keys())],
                             ["the free AI on this computer (qwen3.5:2b)", "OpenRouter", "OpenRouter"])
            self.assertEqual(chomu_brain.status(assistant.load_keys())["using"], "the free AI on this computer (qwen3.5:2b)")
        finally:
            assistant.KEYS_FILE.unlink(missing_ok=True)


class Tools(unittest.TestCase):
    """OpenUltron's extras: secret hiding, the action log, reminders, media keys and free DuckDuckGo search."""
    def setUp(self):
        chomu_tools.REMINDERS_FILE.unlink(missing_ok=True)
        chomu_tools.LOG_FILE.unlink(missing_ok=True)
        PRESSED.clear()
        assistant.KEYS_FILE.unlink(missing_ok=True)  # no Tavily key: questions go to DuckDuckGo
        assistant._search_rate.times.clear()

    def tearDown(self):
        chomu_tools.search = _no_web

    def test_secrets_are_hidden(self):
        s = chomu_tools.scrub
        self.assertEqual(s("my card is 4111 1111 1111 1111 exp 12/29"), "my card is [card number hidden] exp 12/29")
        self.assertEqual(s("call 9876543210 or 1-800-555-0199"), "call 9876543210 or 1-800-555-0199")  # phones stay
        self.assertEqual(s("container MSKU1234567, 40 HC, 30336"), "container MSKU1234567, 40 HC, 30336")
        self.assertEqual(s("the code is 482913"), "the code is [hidden]")
        self.assertEqual(s("OTP: 1234"), "OTP: [hidden]")
        self.assertEqual(s("password: hunter2 thanks"), "password: [hidden] thanks")
        self.assertEqual(s("key sk-abcdefghijklmnopqrstuvwxyz123"), "key [key hidden]")
        self.assertEqual(s("tvly-abcdefghijklmnop"), "[key hidden]")

    def test_reminders_understand_the_time(self):
        now = chomu_tools.datetime(2026, 12, 22, 10, 0)
        p = lambda t: chomu_tools.parse_reminder(t, now)  # noqa: E731
        self.assertEqual(p("remind me to call the carrier at 3"), (chomu_tools.datetime(2026, 12, 22, 15, 0), "call the carrier"))
        self.assertEqual(p("remind me in 20 minutes to check the send"),
                         (chomu_tools.datetime(2026, 12, 22, 10, 20), "check the send"))
        self.assertEqual(p("remind me to email John tomorrow at 9 am"), (chomu_tools.datetime(2026, 12, 23, 9, 0), "email John"))
        self.assertEqual(p("remind me at 4:30 pm to send the invoice"),
                         (chomu_tools.datetime(2026, 12, 22, 16, 30), "send the invoice"))
        self.assertEqual(p("set a reminder to follow up with ABC Logistics in an hour"),
                         (chomu_tools.datetime(2026, 12, 22, 11, 0), "follow up with ABC Logistics"))
        self.assertEqual(p("remind me at 8 to lock up"), (chomu_tools.datetime(2026, 12, 22, 20, 0), "lock up"))  # 8 am passed
        self.assertEqual(p("remind me to call the carrier"), (None, "call the carrier"))
        self.assertIsNone(p("send the rate request to Houston"))

    def test_reminders_are_kept_said_when_due_and_cancelled(self):
        r = assistant.answer("remind me in 5 minutes to call the carrier", Facts())
        self.assertIn("I'll remind you to call the carrier at", r["say"])
        self.assertIn("call the carrier", assistant.answer("what are my reminders", Facts())["say"])
        self.assertEqual(chomu_tools.due(), [])  # not yet
        later = chomu_tools.datetime.now() + chomu_tools.timedelta(minutes=6)
        self.assertEqual([d["what"] for d in chomu_tools.due(later)], ["call the carrier"])
        self.assertEqual(chomu_tools.due(later), [])  # said once
        assistant.answer("remind me tomorrow at 9 to send the invoice", Facts())
        self.assertEqual(assistant.answer("cancel my reminders", Facts())["say"], "Okay, 1 reminder cancelled.")
        self.assertIn("When should I remind you", assistant.answer("remind me to call John", Facts())["say"])

    def test_instant_media_commands_and_pause_still_pauses_the_send(self):
        for q, want in (("pause the music", "play_pause"), ("play the music", "play_pause"), ("next song", "next"),
                        ("volume up", "volume_up"), ("turn the volume down", "volume_down"), ("mute", "mute")):
            with self.subTest(q):
                PRESSED.clear()
                self.assertEqual(assistant.answer(q, Facts())["kind"], "chat")
                self.assertEqual(PRESSED, [(want, None)])
        PRESSED.clear()
        assistant.answer("set the volume to 40", Facts())
        self.assertEqual(PRESSED, [("set_volume", 40)])
        PRESSED.clear()
        for q in ("pause", "pause the send", "stop the carrier send", "continue sending"):
            with self.subTest(q):
                self.assertEqual(assistant.answer(q, Facts())["kind"], "do")
        self.assertEqual(PRESSED, [])

    def test_free_duckduckgo_answers_questions_without_a_key(self):
        asked = []

        def fake(q, most=5, timeout=15):
            asked.append(q)
            return [{"title": "A.P. Moller-Maersk", "url": "https://en.wikipedia.org/wiki/Maersk", "site": "en.wikipedia.org",
                     "text": "Maersk is owned by the A.P. Moller Holding and the Moller family."}]

        chomu_tools.search = fake
        r = assistant.answer("who owns Maersk", Facts())
        self.assertEqual(r["kind"], "search", r)
        self.assertEqual(r["say"], "Here's what I found on en.wikipedia.org: Maersk is owned by the A.P. Moller Holding "
                                   "and the Moller family.")
        self.assertEqual(asked, ["who owns Maersk"])
        # "search ..." still opens Google, as you asked for it
        with unittest.mock.patch.object(assistant, "open_url") as opened:
            self.assertEqual(assistant.answer("search ABC Trucking", Facts())["kind"], "google")
            opened.assert_called_once()

    def test_when_duckduckgo_blocks_the_ddgs_package_answers(self):
        import sys
        import types
        real = REAL_SEARCH
        fake = types.ModuleType("ddgs")

        class DDGS:
            def __init__(self, timeout=None):
                pass

            def text(self, q, max_results=5):
                return [{"title": "Maersk - Wikipedia", "href": "https://en.wikipedia.org/wiki/Maersk",
                         "body": "Owned by A.P. Moller Holding. Card 4111 1111 1111 1111."}]

        fake.DDGS = DDGS
        with unittest.mock.patch.dict(sys.modules, {"ddgs": fake}), \
                unittest.mock.patch.object(chomu_tools, "_ddg_html", side_effect=chomu_tools.SearchError("busy")):
            got = real("who owns Maersk")
        self.assertEqual(got, [{"title": "Maersk - Wikipedia", "url": "https://en.wikipedia.org/wiki/Maersk",
                                "site": "en.wikipedia.org", "text": "Owned by A.P. Moller Holding. Card [card number hidden]."}])
        with unittest.mock.patch.dict(sys.modules, {"ddgs": None}), \
                unittest.mock.patch.object(chomu_tools, "_ddg_html", side_effect=chomu_tools.SearchError("busy")):
            self.assertRaises(chomu_tools.SearchError, real, "who owns Maersk")  # not installed: his old answer

    def test_a_busy_search_is_tried_once_more_and_the_snippet_is_tidied(self):
        calls = []

        def flaky(q, most=5, timeout=15):
            calls.append(q)
            if len(calls) == 1:
                raise chomu_tools.SearchError("busy")
            return [{"title": "FTL vs LTL", "url": "https://www.maersk.com/news/ftl", "site": "maersk.com",
                     "text": "Mar 11, 2024 · FTL stands for full truckload. One shipper fills the truck. More text here."}]

        chomu_tools.search = flaky
        with unittest.mock.patch.object(assistant.time, "sleep"):
            r = assistant.answer("what does FTL mean in trucking", Facts())
        self.assertEqual(len(calls), 2)
        self.assertEqual(r["say"], "Here's what I found on maersk.com: FTL stands for full truckload. One shipper fills the truck.")

    def test_only_questions_about_the_world_go_to_the_web(self):
        w = lambda q: assistant._web_question(q, q.lower())  # noqa: E731
        for q in ("who owns Maersk", "what is a bill of lading", "how far is Houston from Dallas", "ABC Trucking LLC",
                  "who is the CEO of my carrier ABC Trucking"):
            self.assertTrue(w(q), q)
        for q in ("how far did my customer emails get", "I had a long day", "who are you", "what is my customers email count",
                  "मेरा दिन बहुत खराब था", "how many emails went out today"):
            self.assertFalse(w(q), q)

    def test_the_log_writes_down_what_he_did_with_secrets_hidden(self):
        page = web_app.api_assistant_ask(None, {}, {"text": "pause the send", "lang": "en"})
        self.assertEqual(page["action"]["do"], "pause")
        self.assertNotIn("by", page)
        web_app.api_assistant_ask(None, {}, {"text": "my card is 4111111111111111 remind me at 5 to pay it", "lang": "en"})
        log = chomu_tools.recent()
        self.assertEqual([(l["heard"], l["by"]) for l in log][-1], ("pause the send", "his rules"))
        self.assertNotIn("4111111111111111", json.dumps(log))
        self.assertIn('"do": "pause"', log[-1]["did"])


class CustomerGroups(unittest.TestCase):
    """ "Send emails to my customers" with groups like the user's: never every list at once by mistake."""
    class Mine(Facts):
        def groups(self):
            return [{"name": n, "count": 10} for n in ("China", "Companies", "Korea", "My customers", "My customers (sorted)")]

        def jobs(self):
            return {"customers": {"running": False, "resumable": True, "sent": 128, "failed": 0, "total": 2784,
                                  "port": "China + JC Vietnam + Korea"}}

    def groups_for(self, q, lang="en"):
        r = assistant.answer(q, self.Mine(), spoken=True, lang=lang)
        return r["action"]["groups"] if r["kind"] == "do" else r["say"]

    def test_my_customers_is_the_group_of_that_name(self):
        for q in ("send emails to my customers", "email my customers", "send the customer intro to my customers",
                  "send email to my customer"):
            with self.subTest(q):
                self.assertEqual(self.groups_for(q), ["My customers"])
        self.assertEqual(self.groups_for("send emails to my customers sorted"), ["My customers (sorted)"])
        self.assertEqual(self.groups_for("send emails to China"), ["China"])
        self.assertEqual(len(self.groups_for("send emails to all customers")), 5)

    def test_no_group_named_means_he_asks_and_mentions_the_held_send(self):
        say = self.groups_for("send emails to customers")
        self.assertIn("Which customers should get it? Your groups: China, Companies, Korea, My customers", say)
        self.assertIn("Your send to China + JC Vietnam + Korea isn't finished: 2,656 still to email.", say)
        self.assertIn("continue sending to customers", say)
        hi = self.groups_for("कस्टमर्स को ईमेल भेजो", "hi")
        self.assertTrue(hi.startswith("किन कस्टमर्स को भेजूँ?") and "2,656" in hi, hi)
        pa = self.groups_for("ਕਸਟਮਰਾਂ ਨੂੰ ਈਮੇਲ ਭੇਜੋ", "pa")
        self.assertTrue(pa.startswith("ਕਿਹੜੇ ਕਸਟਮਰਾਂ ਨੂੰ ਭੇਜਾਂ?") and "2,656" in pa, pa)

    def test_hindi_and_punjabi_my(self):
        for q, lang in (("मेरे कस्टमर्स को ईमेल भेजो", "hi"), ("माय कस्टमर्स को ईमेल भेजो", "hi"), ("ਮੇਰੇ ਕਸਟਮਰਾਂ ਨੂੰ ਈਮੇਲ ਭੇਜੋ", "pa")):
            with self.subTest(q):
                self.assertEqual(self.groups_for(q, lang), ["My customers"])
        self.assertEqual(len(self.groups_for("सब कस्टमर्स को ईमेल भेजो", "hi")), 5)


class VoiceId(unittest.TestCase):
    """Voice ID with a pretend voice model: each "voice" is a fixed direction, so who is speaking is known."""
    setUpClass = classmethod(Page.setUpClass.__func__)
    tearDownClass = classmethod(Page.tearDownClass.__func__)
    ask = Page.ask
    @staticmethod
    def clip(voice, seconds=2.0):
        import base64
        import numpy as np
        t = np.arange(int(16000 * seconds)) / 16000
        a = 0.3 * np.sin(2 * np.pi * (180 if voice == "me" else 330) * t)  # the pitch stands for the voice
        return base64.b64encode((a * 32767).astype("<i2").tobytes()).decode()

    def setUp(self):
        import numpy as np
        shutil.rmtree(voice_id.DIR, ignore_errors=True)
        voice_id.last.clear()
        voice_id._owner.cache_clear()
        self.real = voice_id.embed, voice_id.ensure_model

        def embed(audio):  # "me" and "tv" come out nearly at right angles, like two different people
            f = np.abs(np.fft.rfft(audio))
            v = np.array([1.0, 0.1]) if f.argmax() * 16000 / len(audio) < 250 else np.array([0.1, 1.0])
            return v / np.linalg.norm(v)

        def ensure_model(opener=None):
            voice_id.DIR.mkdir(parents=True, exist_ok=True)
            voice_id.MODEL.write_bytes(b"pretend")
        voice_id.embed, voice_id.ensure_model = embed, ensure_model

    def tearDown(self):
        voice_id.embed, voice_id.ensure_model = self.real
        shutil.rmtree(voice_id.DIR, ignore_errors=True)

    def test_everyone_is_heard_until_the_voice_is_learned(self):
        self.assertEqual(self.ask("/api/voiceid/check", {"clip": self.clip("tv")})[1]["owner"], True)
        st = self.ask("/api/voiceid")[1]["voice_id"]
        self.assertFalse(st["learned"])
        self.assertFalse(st["on"])

    def test_only_my_voice_wakes_him_once_learned(self):
        status, out = self.ask("/api/voiceid/enroll", {"clips": [self.clip("me")] * 3})
        self.assertEqual(status, 200, out)
        self.assertTrue(out["voice_id"]["on"])
        self.assertTrue(self.ask("/api/voiceid/check", {"clip": self.clip("me")})[1]["owner"])
        self.assertFalse(self.ask("/api/voiceid/check", {"clip": self.clip("tv")})[1]["owner"])
        self.assertTrue(self.ask("/api/voiceid/check", {"clip": self.clip("tv", 0.4)})[1]["owner"], "too short to tell: let through")
        self.assertEqual(self.ask("/api/voiceid")[1]["voice_id"]["last"]["owner"], True)
        self.ask("/api/voiceid/on", {"on": False})  # switched off: everyone again, the voice stays learned
        self.assertTrue(self.ask("/api/voiceid/check", {"clip": self.clip("tv")})[1]["owner"])
        self.assertTrue(self.ask("/api/voiceid")[1]["voice_id"]["learned"])
        self.ask("/api/voiceid/on", {"on": True})
        self.ask("/api/voiceid/forget", {})
        self.assertTrue(self.ask("/api/voiceid/check", {"clip": self.clip("tv")})[1]["owner"])
        self.assertFalse(voice_id.PRINT.exists())

    def test_he_never_goes_deaf(self):
        self.ask("/api/voiceid/enroll", {"clips": [self.clip("me")] * 3})
        voice_id.embed = lambda audio: 1 / 0  # a broken model
        self.assertTrue(self.ask("/api/voiceid/check", {"clip": self.clip("tv")})[1]["owner"])
        self.assertTrue(self.ask("/api/voiceid/check", {"clip": "not sound!"})[1]["owner"])
        self.assertTrue(self.ask("/api/voiceid/check", {})[1]["owner"])

    def test_learning_needs_real_speech(self):
        status, out = self.ask("/api/voiceid/enroll", {"clips": [self.clip("me", 0.3)] * 3})
        self.assertEqual(status, 400)
        self.assertIn("couldn't hear you", out["error"])
        self.assertEqual(self.ask("/api/voiceid/enroll", {"clips": "x"})[0], 400)
        self.assertFalse(voice_id.PRINT.exists())

    def test_a_wrong_model_download_is_refused(self):
        import io
        voice_id.ensure_model = self.real[1]

        class Reply(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *a): self.close()
        with self.assertRaises(voice_id.VoiceIdError):
            voice_id.ensure_model(opener=lambda url, timeout: Reply(b"not the real model"))
        self.assertFalse(voice_id.MODEL.exists())
        self.assertFalse(voice_id.MODEL.with_suffix(".part").exists())

    def test_reading_lines_are_not_commands(self):
        for line in voice_id.LINES:
            r = assistant.answer(line.split(",", 1)[1], Facts())
            self.assertNotEqual(r.get("kind"), "do", line)


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
