"""Sign in to Microsoft 365 and send mail through Microsoft Graph.

Standard library only. Sign-in uses the OAuth "authorization code + PKCE" flow:
your browser opens Microsoft's own sign-in page, so this program never sees
your password. The resulting token is kept in
%LOCALAPPDATA%\\carrier-mailer\\token.json (delete that file to sign out).
"""
import base64
import hashlib
import http.client
import http.server
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

SCOPES = "offline_access User.Read Mail.Send"
# Asked for only for bounce emails: read the "Undeliverable" notices in the Inbox, then move the
# ones that were recorded to Deleted Items. Reading alone (Mail.Read) cannot move or delete mail.
READ_SCOPE = "Mail.ReadWrite"
GRAPH = "https://graph.microsoft.com/v1.0"
TOKEN_FILE = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "carrier-mailer" / "token.json"
# Sends can run side by side and share the saved sign-in: it is read, renewed and saved under this
# lock, so one task never reads a half-written file and the sign-in is renewed only once.
TOKEN_LOCK = threading.RLock()


class AuthError(Exception):
    """Sign-in problem the user can fix: missing app IDs, not signed in, expired, cancelled."""


class GraphError(Exception):
    def __init__(self, status, message, retry_after=None):
        super().__init__(f"HTTP {status}: {message}")
        self.status = status
        self.retry_after = retry_after


def open_signin(req):
    """Ask the sign-in server for a token. When it cannot be reached, the error is marked `nothing_sent`:
    signing in comes before the email, so the email certainly did not go out and can be tried again."""
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError:
        raise  # the server answered: the caller reads why
    except (OSError, ValueError, http.client.HTTPException) as e:
        # ValueError: not the sign-in server's answer, e.g. the log-in page of a hotel Wi-Fi
        err = e if isinstance(e, OSError) else urllib.error.URLError(f"unexpected answer while signing in ({e})")
        err.nothing_sent = True
        raise err from None


def read_reply(r):
    """The JSON in a reply (None when it is empty). A cut-off or unreadable one is a network problem."""
    try:
        body = r.read()
        return json.loads(body) if body else None
    except (ValueError, http.client.HTTPException) as e:
        raise ConnectionError(f"the reply from the mail service was cut off ({type(e).__name__})") from None


def signin_refused(e, who):
    """The error to raise when renewing the sign-in failed: "busy" (tried again by itself) or "sign in again"."""
    if isinstance(e, GraphError) and (e.status == 429 or e.status >= 500):
        return GraphError(503, f"{who}'s sign-in service is busy right now ({e}). Try again in a few minutes.", e.retry_after)
    return AuthError(f"Your {who} sign-in has expired ({e}). Please sign in again.")


def pkce_pair():
    """Return (code_verifier, code_challenge) as defined in RFC 7636 (S256)."""
    verifier = secrets.token_urlsafe(64)
    return verifier, pkce_challenge(verifier)


def pkce_challenge(verifier):
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def has_read_scope(tok):
    """True when the saved sign-in may read bounce notices and move them to Deleted Items."""
    return any(s.rsplit("/", 1)[-1].lower() == READ_SCOPE.lower() for s in (tok or {}).get("scope", "").split())


def loopback_signin(make_auth_url, state, opener=webbrowser.open, timeout=300):
    """Listen on a local port, open the sign-in page, and wait for Microsoft to
    redirect back with ?code=... Returns (query_params, redirect_uri)."""
    result = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if "code" not in q and "error" not in q:
                self.send_response(404)  # e.g. /favicon.ico
                self.end_headers()
                return
            result.update({k: v[0] for k, v in q.items()})
            ok = "code" in q and result.get("state") == state
            msg = ("Signed in. You can close this tab and go back to Carrier Mailer."
                   if ok else "Sign-in did not complete. Go back to Carrier Mailer and try again.")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(f"<html><body style='font-family:sans-serif;margin:3em'><h3>{msg}</h3>"
                             "</body></html>".encode("utf-8"))

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    redirect = f"http://localhost:{server.server_address[1]}"
    url = make_auth_url(redirect)
    print("Opening your browser for the Microsoft sign-in page...")
    print("If it does not open, copy this address into your browser:\n" + url + "\n")
    opener(url)
    server.timeout = 1
    deadline = time.time() + timeout
    try:
        while not result and time.time() < deadline:
            server.handle_request()
    finally:
        server.server_close()
    return result, redirect


class OutlookClient:
    provider = "microsoft"

    def __init__(self, client_id, tenant_id):
        if not client_id or not tenant_id:
            raise AuthError("The Microsoft app IDs are not filled in yet (Settings, or settings.ini).")
        self.client_id = client_id
        self.authority = f"https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0"
        self._token = None

    # ------------------------------------------------------------ tokens
    def has_token(self):
        return self._load() is not None

    def _load(self):
        try:
            with TOKEN_LOCK:
                data = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if data.get("client_id") == self.client_id else None

    def _token_request(self, fields, scopes=SCOPES):
        body = urllib.parse.urlencode({"client_id": self.client_id, "scope": scopes, **fields}).encode()
        req = urllib.request.Request(f"{self.authority}/token", data=body,
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})
        try:
            tok = open_signin(req)
        except urllib.error.HTTPError as e:
            try:
                err = json.loads(e.read() or b"{}")
            except ValueError:
                err = {}
            desc = (err.get("error_description") or err.get("error") or "token request failed").splitlines()[0]
            raise GraphError(e.code, desc) from None
        if "refresh_token" not in tok and "refresh_token" in fields:
            tok["refresh_token"] = fields["refresh_token"]
        tok["expires_at"] = time.time() + int(tok.get("expires_in", 3600)) - 120
        tok["client_id"] = self.client_id
        with TOKEN_LOCK:
            TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
            TOKEN_FILE.write_text(json.dumps(tok), encoding="utf-8")
            self._token = tok
        return tok

    def auth_url(self, redirect, state, challenge, scopes=SCOPES):
        params = {
            "client_id": self.client_id,
            "response_type": "code",
            "redirect_uri": redirect,
            "response_mode": "query",
            "scope": scopes,
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "prompt": "select_account",
        }
        return f"{self.authority}/authorize?{urllib.parse.urlencode(params)}"

    def can_read_mail(self):
        return has_read_scope(self._token or self._load())

    def login(self, read_mail=False):
        """read_mail=True also asks for permission to read and tidy mail (bounce notices).
        A sign-in that already had it keeps it."""
        scopes = SCOPES + (" " + READ_SCOPE if read_mail or self.can_read_mail() else "")
        verifier, challenge = pkce_pair()
        state = secrets.token_urlsafe(16)
        result, redirect = loopback_signin(lambda r: self.auth_url(r, state, challenge, scopes), state)
        if not result:
            raise AuthError("Timed out waiting for the sign-in to finish. Please sign in again.")
        if "error" in result:
            raise AuthError(f"Sign-in failed: {result['error']}: {result.get('error_description', '')}")
        if result.get("state") != state:
            raise AuthError("Sign-in response did not match this request. Please sign in again.")
        try:
            self._token_request({"grant_type": "authorization_code", "code": result["code"],
                                 "redirect_uri": redirect, "code_verifier": verifier}, scopes)
        except GraphError as e:
            raise AuthError(f"Sign-in failed while getting the token: {e}") from None
        return self.me()

    def logout(self):
        self._token = None
        TOKEN_FILE.unlink(missing_ok=True)

    def access_token(self):
        tok = self._token or self._load()
        if not tok:
            raise AuthError("Not signed in to Microsoft yet.")
        if time.time() < tok.get("expires_at", 0):
            self._token = tok
            return tok["access_token"]
        with TOKEN_LOCK:
            fresh = self._load()  # another send running at the same time may have just renewed it
            if fresh and time.time() < fresh.get("expires_at", 0):
                self._token = fresh
                return fresh["access_token"]
            tok = fresh or tok
            scopes = SCOPES + (" " + READ_SCOPE if has_read_scope(tok) else "")
            try:
                return self._token_request({"grant_type": "refresh_token",
                                            "refresh_token": tok["refresh_token"]}, scopes)["access_token"]
            except (GraphError, KeyError) as e:
                raise signin_refused(e, "Microsoft") from None

    # ------------------------------------------------------------ Graph calls
    def _graph(self, method, path, payload=None, headers=None):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        url = path if path.startswith(GRAPH + "/") else GRAPH + path  # paging links are full URLs
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Authorization": "Bearer " + self.access_token(),
            "Content-Type": "application/json",
            **(headers or {}),
        })
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return read_reply(r)
        except urllib.error.HTTPError as e:
            raw = e.read()
            if e.code == 401:  # signed out or password changed: stop, instead of failing one address after another
                raise AuthError("Your Microsoft sign-in has expired. Please sign in again.") from None
            try:
                msg = json.loads(raw)["error"]["message"]
            except (ValueError, KeyError, TypeError):
                msg = raw[:300].decode("utf-8", "replace")
            ra = e.headers.get("Retry-After")
            raise GraphError(e.code, msg, int(ra) if ra and ra.isdigit() else None) from None

    def me(self):
        d = self._graph("GET", "/me?$select=displayName,mail,userPrincipalName")
        return d.get("mail") or d.get("userPrincipalName"), d.get("displayName") or ""

    def iter_messages(self, folder, since_utc):
        """Messages received since since_utc ("2026-12-04T13:00:00Z") in a mail folder
        ("inbox"). Subject, sender, date and the first line (bodyPreview)."""
        query = urllib.parse.urlencode({"$filter": f"receivedDateTime ge {since_utc}",
                                        "$select": "id,subject,from,receivedDateTime,bodyPreview", "$top": "100"},
                                       quote_via=urllib.parse.quote)
        url = f"/me/mailFolders/{folder}/messages?{query}"
        while url:
            page = self._graph("GET", url)
            yield from page.get("value", [])
            url = page.get("@odata.nextLink")

    def message_text(self, message_id):
        """The text of one message, as plain text."""
        d = self._graph("GET", f"/me/messages/{urllib.parse.quote(message_id, safe='')}?$select=body",
                        headers={"Prefer": 'outlook.body-content-type="text"'})
        return ((d or {}).get("body") or {}).get("content", "")

    def move_to_deleted(self, message_id):
        """Move one message to Deleted Items, where it can still be restored from Outlook."""
        self._graph("POST", f"/me/messages/{urllib.parse.quote(message_id, safe='')}/move",
                    {"destinationId": "deleteditems"})

    def send_mail(self, to, subject, body, html=False, to_name="", attachments=(), inline=(), bcc=(),
                  importance="normal"):
        """Send one message. Retries on throttling.
        attachments: [(filename, base64_text)]
        inline: pictures shown inside an HTML body via <img src="cid:...">:
                [{"name", "content_type", "content_id", "b64"}]
        bcc: more addresses, hidden from each other. importance: "high", "normal" or "low"."""
        address = {"address": to}
        if to_name:
            address["name"] = to_name
        msg = {
            "subject": subject,
            "body": {"contentType": "HTML" if html else "Text", "content": body},
            "toRecipients": [{"emailAddress": address}],
            "importance": importance if importance in ("high", "low") else "normal",
        }
        if bcc:
            msg["bccRecipients"] = [{"emailAddress": {"address": a}} for a in bcc]
        files = [{"@odata.type": "#microsoft.graph.fileAttachment", "name": name, "contentBytes": b64}
                 for name, b64 in attachments]
        files += [{"@odata.type": "#microsoft.graph.fileAttachment", "name": i["name"],
                   "contentType": i["content_type"], "contentBytes": i["b64"],
                   "contentId": i["content_id"], "isInline": True} for i in inline]
        if files:
            msg["attachments"] = files
        for attempt in range(4):
            try:
                self._graph("POST", "/me/sendMail", {"message": msg, "saveToSentItems": True})
                return
            except GraphError as e:
                # Only retry when Microsoft says the message was NOT accepted (throttled /
                # unavailable); retrying other errors could send the same email twice.
                if e.status in (429, 503) and attempt < 3:
                    time.sleep(e.retry_after or 15 * (attempt + 1))
                    continue
                raise
