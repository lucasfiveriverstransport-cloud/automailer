"""Sign in to Google (Gmail / Google Workspace) and send mail through the Gmail API.

Standard library only. Works like outlook_graph.py: your browser opens Google's own
sign-in page (OAuth "authorization code + PKCE" with a local loopback redirect), so this
program never sees your password. The token is kept in
%LOCALAPPDATA%\\carrier-mailer\\google_token.json (delete that file to sign out).
Every email sent this way also appears in the Gmail "Sent" folder.
"""
import base64
import json
import mimetypes
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from email.message import EmailMessage
from email.utils import formataddr
from html import unescape
from pathlib import Path

from outlook_graph import TOKEN_FILE, TOKEN_LOCK, AuthError, GraphError, loopback_signin, pkce_pair

SCOPES = "openid email profile https://www.googleapis.com/auth/gmail.send"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
SEND_URL = "https://gmail.googleapis.com/upload/gmail/v1/users/me/messages/send?uploadType=media"
GOOGLE_TOKEN_FILE = Path(TOKEN_FILE).with_name("google_token.json")

# Google says "slow down" with these; the message was NOT accepted, so it is safe to try again.
RETRY_REASONS = {"rateLimitExceeded", "userRateLimitExceeded", "backendError"}


def html_to_plain(html):
    """A plain-text copy of the HTML email, sent alongside it (helps with spam filters)."""
    t = re.sub(r"(?is)<(script|style)\b.*?</\1>", "", html or "")
    t = re.sub(r"(?i)<br\s*/?>", "\n", t)
    t = re.sub(r"(?i)<li\b[^>]*>", "\n- ", t)
    t = re.sub(r"(?i)</(p|div|tr|h[1-6]|table|blockquote|ul|ol)>", "\n", t)
    t = re.sub(r"(?i)</t[dh]>", "  ", t)
    t = unescape(re.sub(r"<[^>]+>", "", t)).replace("\xa0", " ")
    t = re.sub(r"[ \t]+\n", "\n", t)
    return re.sub(r"\n{3,}", "\n\n", t).strip() + "\n"


# How Outlook, Gmail and others mark an email as high or low importance
IMPORTANCE_HEADERS = {
    "high": {"Importance": "High", "X-Priority": "1 (Highest)", "X-MSMail-Priority": "High"},
    "low": {"Importance": "Low", "X-Priority": "5 (Lowest)", "X-MSMail-Priority": "Low"},
}


def build_message(to, subject, body, html=False, to_name="", attachments=(), inline=(), sender="", bcc=(),
                  importance="normal"):
    """Build the email as a standard MIME message (bytes).
    attachments: [(filename, base64_text)]; inline: [{"name", "content_type", "content_id", "b64"}].
    bcc: hidden addresses (Gmail sends to them and removes the Bcc line). importance: high, normal or low."""
    msg = EmailMessage()
    msg["To"] = formataddr((to_name, to)) if to_name else to
    if bcc:
        msg["Bcc"] = ", ".join(bcc)
    if sender:
        msg["From"] = sender
    msg["Subject"] = subject
    for name, value in IMPORTANCE_HEADERS.get(importance, {}).items():
        msg[name] = value
    if html:
        msg.set_content(html_to_plain(body))
        msg.add_alternative(body, subtype="html")
        if inline:
            html_part = msg.get_payload()[1]
            for img in inline:
                maintype, _, subtype = img["content_type"].partition("/")
                html_part.add_related(base64.b64decode(img["b64"]), maintype=maintype, subtype=subtype,
                                      cid=f"<{img['content_id']}>", filename=img["name"], disposition="inline")
    else:
        msg.set_content(body)
    for name, b64 in attachments:
        ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
        maintype, _, subtype = ctype.partition("/")
        msg.add_attachment(base64.b64decode(b64), maintype=maintype, subtype=subtype, filename=name)
    return msg.as_bytes()


class GmailClient:
    """Same methods as outlook_graph.OutlookClient, so the rest of the program does not care which is used."""
    provider = "google"

    def __init__(self, client_id, client_secret):
        if not client_id or not client_secret:
            raise AuthError("The Google client ID and client secret are not filled in yet (Settings).")
        self.client_id = client_id
        self.client_secret = client_secret
        self._token = None
        self._me = None

    # ------------------------------------------------------------ tokens
    def has_token(self):
        return self._load() is not None

    def _load(self):
        try:
            with TOKEN_LOCK:
                data = json.loads(GOOGLE_TOKEN_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if data.get("client_id") == self.client_id else None

    def _token_request(self, fields):
        body = urllib.parse.urlencode({"client_id": self.client_id, "client_secret": self.client_secret,
                                       **fields}).encode()
        req = urllib.request.Request(TOKEN_URL, data=body,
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
        with TOKEN_LOCK:
            GOOGLE_TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
            GOOGLE_TOKEN_FILE.write_text(json.dumps(tok), encoding="utf-8")
            self._token = tok
        return tok

    def auth_url(self, redirect, state, challenge):
        params = {
            "client_id": self.client_id,
            "response_type": "code",
            "redirect_uri": redirect,
            "scope": SCOPES,
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "access_type": "offline",                 # gives a refresh token, so you stay signed in
            "prompt": "consent select_account",
        }
        return f"{AUTH_URL}?{urllib.parse.urlencode(params)}"

    def can_read_mail(self):
        """Finding bounced emails reads the inbox through Microsoft only; with Google it is off."""
        return False

    def login(self, read_mail=False):
        """read_mail is accepted so both clients can be used the same way; Google never asks for it."""
        verifier, challenge = pkce_pair()
        state = secrets.token_urlsafe(16)
        result, redirect = loopback_signin(lambda r: self.auth_url(r, state, challenge), state)
        if not result:
            raise AuthError("Timed out waiting for the Google sign-in to finish. Please sign in again.")
        if "error" in result:
            hint = (" Your Google app may be in 'Testing' mode: add your address under Test users on the "
                    "OAuth consent screen.") if result["error"] == "access_denied" else ""
            raise AuthError(f"Google sign-in failed: {result['error']}.{hint}")
        if result.get("state") != state:
            raise AuthError("Sign-in response did not match this request. Please sign in again.")
        scopes = result.get("scope", "")
        if scopes and "gmail.send" not in scopes:
            raise AuthError("Google sign-in finished, but permission to send email was not ticked. "
                            "Sign in again and allow \"Send email on your behalf\".")
        try:
            self._token_request({"grant_type": "authorization_code", "code": result["code"],
                                 "redirect_uri": redirect, "code_verifier": verifier})
        except GraphError as e:
            raise AuthError(f"Google sign-in failed while getting the token: {e}") from None
        return self.me()

    def logout(self):
        self._token = None
        GOOGLE_TOKEN_FILE.unlink(missing_ok=True)

    def access_token(self):
        tok = self._token or self._load()
        if not tok:
            raise AuthError("Not signed in to Google yet.")
        if time.time() < tok.get("expires_at", 0):
            self._token = tok
            return tok["access_token"]
        with TOKEN_LOCK:
            fresh = self._load()  # another send running at the same time may have just renewed it
            if fresh and time.time() < fresh.get("expires_at", 0):
                self._token = fresh
                return fresh["access_token"]
            tok = fresh or tok
            try:
                return self._token_request({"grant_type": "refresh_token",
                                            "refresh_token": tok["refresh_token"]})["access_token"]
            except (GraphError, KeyError) as e:
                raise AuthError(f"Your Google sign-in has expired ({e}). Please sign in again.") from None

    # ------------------------------------------------------------ API calls
    def _call(self, url, data=None, content_type="application/json"):
        headers = {"Authorization": "Bearer " + self.access_token()}
        if data is not None:
            headers["Content-Type"] = content_type
        req = urllib.request.Request(url, data=data, method="POST" if data is not None else "GET", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                body = r.read()
                return json.loads(body) if body else None
        except urllib.error.HTTPError as e:
            raw = e.read()
            reason = ""
            try:
                err = json.loads(raw)["error"]
                msg = err.get("message") or str(err)
                reason = ((err.get("errors") or [{}])[0]).get("reason", "")
            except (ValueError, KeyError, TypeError, AttributeError):
                msg = raw[:300].decode("utf-8", "replace")
            if e.code == 401:
                raise AuthError("Your Google sign-in has expired. Please sign in again.") from None
            ra = e.headers.get("Retry-After")
            err = GraphError(e.code, msg, int(ra) if ra and ra.isdigit() else None)
            err.reason = reason
            raise err from None

    def me(self):
        if not self._me:
            d = self._call(USERINFO_URL)
            self._me = (d.get("email") or "", d.get("name") or "")
        return self._me

    def send_mail(self, to, subject, body, html=False, to_name="", attachments=(), inline=(), bcc=(),
                  importance="normal"):
        """Send one message. Retries only when Google says it did not accept it (rate limits)."""
        raw = build_message(to, subject, body, html=html, to_name=to_name, attachments=attachments, inline=inline,
                            bcc=bcc, importance=importance)
        for attempt in range(4):
            try:
                self._call(SEND_URL, data=raw, content_type="message/rfc822")
                return
            except GraphError as e:
                slow_down = e.status in (429, 503) or getattr(e, "reason", "") in RETRY_REASONS
                if slow_down and attempt < 3:
                    time.sleep(e.retry_after or 15 * (attempt + 1))
                    continue
                if "quota" in str(e).lower() or "limit exceeded" in str(e).lower():
                    raise GraphError(e.status, str(e).split(": ", 1)[-1] + " (Google's daily sending limit "
                                     "was reached; try again tomorrow)") from None
                raise
