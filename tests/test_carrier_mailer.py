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

import customer_link  # noqa: E402
import customers  # noqa: E402
import extract_emails  # noqa: E402
import gmail_api  # noqa: E402
import mailer  # noqa: E402
import outlook_graph  # noqa: E402
import web_app  # noqa: E402

# nothing below may run unless every file it can touch is in the temporary folder
for place in (mailer.HERE, web_app.HERE, extract_emails.OUT_DIR, customers.DATA.parent, customer_link.HERE):
    assert Path(place).resolve() == TMP, f"not a test copy: {place}"
outlook_graph.TOKEN_FILE = web_app.TOKEN_FILE = TMP / "token.json"
gmail_api.GOOGLE_TOKEN_FILE = TMP / "google_token.json"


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
        mailer.save_settings("", "", 500, 0)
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


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
