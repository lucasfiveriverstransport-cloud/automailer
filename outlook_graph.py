"""Sign in to Microsoft 365 and send mail through Microsoft Graph.

Standard library only. Sign-in uses the OAuth "authorization code + PKCE" flow:
your browser opens Microsoft's own sign-in page, so this program never sees
your password. The resulting token is kept in
%LOCALAPPDATA%\\carrier-mailer\\token.json (delete that file to sign out).
"""
import base64
import hashlib
import http.server
import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

SCOPES = "offline_access User.Read Mail.Send"
GRAPH = "https://graph.microsoft.com/v1.0"
TOKEN_FILE = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "carrier-mailer" / "token.json"


class AuthError(Exception):
    """Sign-in problem the user can fix: missing app IDs, not signed in, expired, cancelled."""


class GraphError(Exception):
    def __init__(self, status, message, retry_after=None):
        super().__init__(f"HTTP {status}: {message}")
        self.status = status
        self.retry_after = retry_after


def pkce_pair():
    """Return (code_verifier, code_challenge) as defined in RFC 7636 (S256)."""
    verifier = secrets.token_urlsafe(64)
    return verifier, pkce_challenge(verifier)


def pkce_challenge(verifier):
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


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
    def __init__(self, client_id, tenant_id):
        if not client_id or not tenant_id:
            raise AuthError("The Microsoft app IDs are not filled in yet (Settings, or settings.ini).")
        self.client_id = client_id
        self.authority = f"https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0"
        self._token = None

    # ------------------------------------------------------------ tokens
    def _load(self):
        try:
            data = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if data.get("client_id") == self.client_id else None

    def _token_request(self, fields):
        body = urllib.parse.urlencode({"client_id": self.client_id, "scope": SCOPES, **fields}).encode()
        req = urllib.request.Request(f"{self.authority}/token", data=body,
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                tok = json.load(r)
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
        TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
        TOKEN_FILE.write_text(json.dumps(tok), encoding="utf-8")
        self._token = tok
        return tok

    def auth_url(self, redirect, state, challenge):
        params = {
            "client_id": self.client_id,
            "response_type": "code",
            "redirect_uri": redirect,
            "response_mode": "query",
            "scope": SCOPES,
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "prompt": "select_account",
        }
        return f"{self.authority}/authorize?{urllib.parse.urlencode(params)}"

    def login(self):
        verifier, challenge = pkce_pair()
        state = secrets.token_urlsafe(16)
        result, redirect = loopback_signin(lambda r: self.auth_url(r, state, challenge), state)
        if not result:
            raise AuthError("Timed out waiting for the sign-in to finish. Please sign in again.")
        if "error" in result:
            raise AuthError(f"Sign-in failed: {result['error']}: {result.get('error_description', '')}")
        if result.get("state") != state:
            raise AuthError("Sign-in response did not match this request. Please sign in again.")
        try:
            self._token_request({"grant_type": "authorization_code", "code": result["code"],
                                 "redirect_uri": redirect, "code_verifier": verifier})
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
        try:
            return self._token_request({"grant_type": "refresh_token",
                                        "refresh_token": tok["refresh_token"]})["access_token"]
        except (GraphError, KeyError) as e:
            raise AuthError(f"Your Microsoft sign-in has expired ({e}). Please sign in again.") from None

    # ------------------------------------------------------------ Graph calls
    def _graph(self, method, path, payload=None):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(GRAPH + path, data=data, method=method, headers={
            "Authorization": "Bearer " + self.access_token(),
            "Content-Type": "application/json",
        })
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                body = r.read()
                return json.loads(body) if body else None
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                msg = json.loads(raw)["error"]["message"]
            except (ValueError, KeyError, TypeError):
                msg = raw[:300].decode("utf-8", "replace")
            ra = e.headers.get("Retry-After")
            raise GraphError(e.code, msg, int(ra) if ra and ra.isdigit() else None) from None

    def me(self):
        d = self._graph("GET", "/me?$select=displayName,mail,userPrincipalName")
        return d.get("mail") or d.get("userPrincipalName"), d.get("displayName") or ""

    def send_mail(self, to, subject, body, html=False, to_name="", attachments=(), inline=()):
        """Send one message. Retries on throttling.
        attachments: [(filename, base64_text)]
        inline: pictures shown inside an HTML body via <img src="cid:...">:
                [{"name", "content_type", "content_id", "b64"}]"""
        address = {"address": to}
        if to_name:
            address["name"] = to_name
        msg = {
            "subject": subject,
            "body": {"contentType": "HTML" if html else "Text", "content": body},
            "toRecipients": [{"emailAddress": address}],
        }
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
