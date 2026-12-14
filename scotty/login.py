"""Sign in to highlandmetal.ca as Fly's CLI does: the browser opens Highland's "Connect Scotty on this computer?" page,
the user clicks Approve, and Scotty finishes by itself. A native app in OAuth's terms (RFC 8252): one fixed public
client id, PKCE S256, and a callback server on 127.0.0.1 at a free port for this one sign-in.

The tokens are kept in Scotty's config folder, readable only by this user (on Windows, the user's own AppData). The
access token lasts an hour and is refreshed by itself; the refresh token rotates each time (a rotated one shown again
ends the connection, so only one Scotty refreshes at a time). Headless machines (no browser, or SSH) sign in with the
emailed code instead (highland.sign_in).
"""
from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import html
import http.server
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

from . import highland

CLIENT_ID = "scotty-cli"
SCOPE = "quotes:price quotes:send sims:read sims:run"
WAIT_S = 900                                  # 15 minutes: as long as the site keeps the sign-in, time to fetch the emailed code


def path():
    return highland.CONFIG / "highland-token.json"


def load():
    try:
        return json.loads(path().read_bytes())
    except (OSError, ValueError):
        return None


def save(t):
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = p.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(t, f)
    os.chmod(tmp, 0o600)                               # one left by a crash may have been made otherwise
    os.replace(tmp, p)


def post(base, route, form):
    """A form POST to the site's OAuth endpoints; SiteError with the server's error code (invalid_grant) on a refusal."""
    req = urllib.request.Request(base + route, method="POST", data=urllib.parse.urlencode(form).encode(),
                                 headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json",
                                          "User-Agent": highland.AGENT})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            err = json.loads(e.read() or b"{}")
        except ValueError:
            err = {}
        raise highland.SiteError(err.get("error_description") or err.get("error") or f"{route}: HTTP {e.code}", e.code) from None


def record(base, r):
    if not (isinstance(r.get("access_token"), str) and isinstance(r.get("refresh_token"), str)):
        raise highland.SiteError("the site's answer had no tokens")
    return dict(site=base, access_token=r["access_token"], refresh_token=r["refresh_token"], scope=r.get("scope", ""),
                expires_at=time.time() + int(r.get("expires_in") or 3600))


@contextlib.contextmanager
def locked():
    """One refresh at a time over every Scotty on this computer: a lock file; one a crash left goes after 60 s (well
    past the refresh's own 30 s timeout, so a slow refresh keeps its lock)."""
    f = path().with_suffix(".lock")
    f.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    for _ in range(300):
        try:
            os.close(os.open(f, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            break
        except FileExistsError:
            with contextlib.suppress(OSError):
                if time.time() - f.stat().st_mtime > 60:
                    f.unlink()
            time.sleep(0.1)
    else:
        raise highland.SiteError("another Scotty is signing in: try again in a moment")
    try:
        yield
    finally:
        f.unlink(missing_ok=True)


def access(base=None, force=False):
    """A live access token for base (the site), refreshed when it has under a minute left (force: the site refused it);
    None when Scotty isn't signed in this way, or the connection ended (revoked, or 30 days unused)."""
    base = base or highland.SITE
    t = load()
    if not t or t.get("site") != base:
        return None
    if not force and t.get("expires_at", 0) > time.time() + 60:
        return t["access_token"]
    with locked():
        now = load()                                   # another Scotty may have refreshed it while this one waited
        if not now or now.get("site") != base:
            return None
        if now["access_token"] != t["access_token"] and now.get("expires_at", 0) > time.time() + 60:
            return now["access_token"]
        try:
            r = post(base, "/api/oauth/token", dict(grant_type="refresh_token", refresh_token=now["refresh_token"], client_id=CLIENT_ID))
        except highland.SiteError as e:
            if e.status in (400, 401):                 # revoked, expired or reused: sign in again
                path().unlink(missing_ok=True)
                return None
            raise
        save(record(base, r))
        return r["access_token"]


def logout():
    """Ends the connection at the site when it can (revoking the refresh token ends the whole grant), and deletes this
    computer's copy either way. False when there was one and the site couldn't be reached."""
    t, reached = load(), True
    if t:
        try:
            post(t["site"], "/api/oauth/revoke", dict(token=t["refresh_token"], client_id=CLIENT_ID))
        except OSError:
            reached = False
        except highland.SiteError:
            pass
    path().unlink(missing_ok=True)
    return reached


# ------------------------------------------------------------------------------------------- the browser sign-in
PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title><style>
:root{{color-scheme:dark}}body{{margin:0;min-height:100vh;display:grid;place-items:center;background:#000;color:#8F8F8F;
font:400 18px/28px ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif;-webkit-font-smoothing:antialiased}}
main{{max-width:30em;padding:32px}}p.by{{margin:0 0 8px;font-size:13px;letter-spacing:.04em;text-transform:uppercase;color:#808080}}
h1{{margin:0 0 12px;color:#FFF;font-weight:500;font-size:28px;line-height:36px}}h1 b{{color:{mark};font-weight:500}}p{{margin:0}}
</style></head><body><main><p class="by">Highland · Scotty</p><h1><b>{icon}</b> {title}</h1><p>{text}</p></main></body></html>"""


def page(ok, title, text):
    return PAGE.format(title=html.escape(title, quote=False), text=html.escape(text, quote=False), icon="✓" if ok else "✕",
                       mark="#8CC8FF" if ok else "#FF8A7F").encode()


FAILED = {"access_denied": "You cancelled, so Scotty isn't connected. To connect it, start the sign-in again from Scotty."}


def has_browser():
    """Can Scotty open a browser here? Not over SSH, nor on Linux without a display, nor where Python knows none."""
    if os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY"):
        return False
    if sys.platform.startswith("linux") and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return False
    try:
        webbrowser.get()
        return True
    except webbrowser.Error:
        return False


def open_browser(url):
    """webbrowser.open; on Linux the browser it starts may print to stdout, which is the MCP server's channel."""
    if sys.platform.startswith("linux") and shutil.which("xdg-open"):
        subprocess.Popen(["xdg-open", url], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
        return True
    return webbrowser.open(url)


class Flow:
    """One browser sign-in: the callback server on 127.0.0.1 (a free port), the URL to open, and its result once done."""

    def __init__(self, base=None):
        self.base = base or highland.SITE
        if not highland.allowed(self.base):
            raise highland.SiteError(f"SCOTTY_HIGHLAND={self.base} is not Highland")
        self.verifier, self.state = base64.urlsafe_b64encode(os.urandom(48)).rstrip(b"=").decode(), base64.urlsafe_b64encode(os.urandom(32)).rstrip(b"=").decode()
        challenge = base64.urlsafe_b64encode(hashlib.sha256(self.verifier.encode()).digest()).rstrip(b"=").decode()
        self.done, self.result, self.deadline = threading.Event(), None, time.time() + WAIT_S
        self.lock = threading.Lock()
        flow = self

        class Callback(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                with flow.lock:                        # one answer at a time, as before the threads
                    flow.callback(self)

            def log_message(self, *a):                 # never logged: the request holds the code
                pass

        # Threads: a browser's idle preconnect would otherwise hold the one connection and stall the real callback.
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Callback)
        self.redirect = f"http://127.0.0.1:{self.server.server_port}/callback"
        self.url = self.base + "/api/oauth/authorize?" + urllib.parse.urlencode(dict(
            client_id=CLIENT_ID, redirect_uri=self.redirect, response_type="code", scope=SCOPE, state=self.state,
            code_challenge=challenge, code_challenge_method="S256"))
        threading.Thread(target=self.server.serve_forever, kwargs=dict(poll_interval=0.2), daemon=True).start()

    def answer(self, h, status, body):
        h.send_response(status)
        for k, v in (("Content-Type", "text/html; charset=utf-8"), ("Cache-Control", "no-store"), ("Referrer-Policy", "no-referrer"),
                     ("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'")):
            h.send_header(k, v)
        h.end_headers()
        h.wfile.write(body)
        h.wfile.flush()

    def callback(self, h):
        u = urllib.parse.urlsplit(h.path)
        if u.path != "/callback":
            return self.answer(h, 404, page(False, "Not here", "This address only finishes Scotty's sign-in."))
        q = dict(urllib.parse.parse_qsl(u.query))
        if self.done.is_set():
            return self.answer(h, 200, page(False, "Already finished", "This sign-in has ended. You can close this tab."))
        # Another page's request (or an old tab) is turned away without ending this sign-in.
        if not hmac.compare_digest(q.get("state", "").encode(), self.state.encode()):
            return self.answer(h, 400, page(False, "This link isn't Scotty's sign-in",
                                            "It doesn't match the sign-in Scotty started. Start it again from Scotty."))
        www = lambda s: s.replace("://www.", "://")
        if q.get("error") or www(q.get("iss", self.base)) != www(self.base) or not q.get("code"):
            why = FAILED.get(q.get("error"), "Highland didn't connect Scotty"
                             + (f" ({q['error_description'][:200]})" if q.get("error_description") else "")
                             + ". Start the sign-in again from Scotty.")
            self.answer(h, 400, page(False, "Scotty isn't connected", why))
            return self.finish(dict(signed_in=False, error=why))
        try:
            save(record(self.base, post(self.base, "/api/oauth/token", dict(
                grant_type="authorization_code", code=q["code"], code_verifier=self.verifier, redirect_uri=self.redirect, client_id=CLIENT_ID))))
            try:
                email = highland.Site(self.base).call("GET", "/api/auth/me").get("email")
            except (OSError, ValueError, highland.SiteError):
                email = None
        except (OSError, ValueError, highland.SiteError) as e:
            why = f"Highland didn't finish connecting Scotty ({e}). Start the sign-in again from Scotty."
            self.answer(h, 502, page(False, "Scotty isn't connected", why))
            return self.finish(dict(signed_in=False, error=why))
        # Connected: the browser goes on to the customer's dashboard on Highland, where they're already signed in.
        h.send_response(303)
        for k, v in (("Location", self.base + "/dashboard?connected=1"), ("Cache-Control", "no-store"), ("Referrer-Policy", "no-referrer")):
            h.send_header(k, v)
        h.end_headers()
        h.wfile.flush()
        # Only now: `scotty login` exits once finished, and an exit mid-reply left the browser a blank page.
        self.finish(dict(signed_in=email or True))

    def finish(self, result):
        self.result = result
        self.done.set()

    def wait(self, seconds=None):
        """The result once the user answers in the browser, or None when seconds pass first; the server closes at the
        deadline (15 minutes) or once done."""
        left = self.deadline - time.time()
        self.done.wait(max(0, left if seconds is None else min(seconds, left)))
        if not self.done.is_set() and time.time() >= self.deadline:
            self.finish(dict(signed_in=False, error="Nobody approved Scotty within 15 minutes. Start the sign-in again."))
        if self.done.is_set():
            threading.Thread(target=lambda: (self.server.shutdown(), self.server.server_close()), daemon=True).start()
        return self.result


def login(say=print):
    """scotty login: the browser opens Highland's Approve page and this returns once the user has answered (15 minutes)."""
    f = Flow()
    if open_browser(f.url):
        say("Opening your browser to connect Scotty to highlandmetal.ca. Click Approve there.")
    say(f"If your browser didn't open, go to: {f.url}")
    say("Waiting for you to approve…")
    return f.wait()


PENDING = None
PENDING_LOCK = threading.Lock()


def from_tool(wait=40):
    """A tool needs the account and Scotty isn't signed in: the same browser sign-in, one at a time. (True, None) once
    signed in within wait seconds; else (False, what to tell the user)."""
    global PENDING
    if not has_browser():
        return False, ("Not signed in to highlandmetal.ca, and this computer has no browser Scotty can open. Sign in with "
                       "highland_sign_in (Highland emails a code), or run `scotty login` in a terminal.")
    with PENDING_LOCK:
        fresh = PENDING is None or PENDING.done.is_set()
        if fresh:
            PENDING = Flow()
            open_browser(PENDING.url)
        f = PENDING
    # shortcut: a tool call waits up to `wait` s for the Approve click (hosts time calls out near 60 s); the rest of the 15 minutes runs on in the background
    r = f.wait(wait)
    if r and r.get("signed_in"):
        return True, None
    if r:
        return False, r["error"]
    threading.Thread(target=f.wait, daemon=True).start()
    if fresh:
        return False, (f"Approve Scotty in your browser: a tab opened on highlandmetal.ca. If it didn't, go to {f.url} . "
                       "Once you've clicked Approve, ask again.")
    return False, (f"Approve Scotty in the browser tab Highland opened earlier; if it's gone, go to {f.url} . "
                   "Once you've clicked Approve, ask again.")


def cli(cmd, args):
    """scotty login [--code] [email] | scotty logout | scotty whoami: plain lines for people; exit status 0 on success."""
    try:
        if cmd == "logout":
            r = highland.sign_out()
            print("Scotty is signed out of highlandmetal.ca on this computer." + (f" {r['note']}" if r.get("note") else ""))
            return 0
        if cmd == "whoami":
            a = highland.account(ask=False)
            print(f"Signed in to highlandmetal.ca as {a['email']}." if a.get("signed_in") else "Not signed in. Run: scotty login")
            return 0 if a.get("signed_in") else 1
        email = next((a for a in args if "@" in a), None)
        if "--code" in args or email or not has_browser():   # the emailed code, typed in this terminal (never in a chat)
            r = highland.login(email)
        else:
            r = login()
    except OSError as e:
        r = dict(error=f"Couldn't reach highlandmetal.ca ({getattr(e, 'reason', e)}). Check your connection and try again.")
    except highland.SiteError as e:
        r = dict(error=str(e))
    who = r.get("signed_in")
    print(f"Scotty is connected to highlandmetal.ca{f' as {who}' if isinstance(who, str) else ''}." if who
          else r.get("error") or r.get("note") or "Not signed in.")
    return 0 if who else 1
