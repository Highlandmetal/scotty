"""Machined parts priced and sent to Highland (highlandmetal.ca) from here, through the site's own steps.

price(): each STEP or IGES is read on this computer and priced with the site's own pricing (its quote-engine.js and
price list, fetched from the site each time; no customer data goes out). Nothing is sent.
Signing in: `scotty login` approves Scotty in the browser (login.py); its token goes with every call to the site.
sign_in(), for machines without a browser: the site emails a 6-digit code; the user gives it back. The session is kept
in Scotty's config folder, readable only by this user, for the site's 30 days.
send(): a draft, each model uploaded to it, then the request. A machinist confirms the price within a business day;
the customer accepts and pays by card on the quote's page (highlandmetal.ca/jobs/{ref}), never here.
"""
from __future__ import annotations

import contextlib
import contextvars
import functools
import hashlib
import hmac
import http.cookiejar
import json
import os
import re
import secrets
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from importlib import metadata
from pathlib import Path

from . import machining

SITE = os.environ.get("SCOTTY_HIGHLAND", "https://highlandmetal.ca").rstrip("/")


def config_folder():
    """~/.config/scotty; on Windows %APPDATA%\\scotty, the user's own (chmod does nothing there). One an older Scotty kept
    in %USERPROFILE%\\.config\\scotty moves over, so nobody is signed out."""
    if os.environ.get("SCOTTY_CONFIG"):
        return Path(os.environ["SCOTTY_CONFIG"])
    old = Path.home() / ".config" / "scotty"
    if sys.platform != "win32" or not os.environ.get("APPDATA"):
        return old
    new = Path(os.environ["APPDATA"]) / "scotty"
    if old.exists() and not new.exists():
        try:
            new.parent.mkdir(parents=True, exist_ok=True)
            os.replace(old, new)
        except OSError:
            return old                                 # in use by another Scotty: it moves next time
    return new


CONFIG = config_folder()
PRICER = Path(__file__).with_name("dfm") / "price.mjs"
try:
    VERSION = metadata.version("scotty")
except metadata.PackageNotFoundError:
    VERSION = "0+unknown"
AGENT = f"scotty/{VERSION}"                            # the site tells Scotty from a browser by this (admins can't sign in)
DASHBOARD = "highlandmetal.ca/dashboard#sims"
SIGN_IN_NOTE = "sign in to use your dashboard settings"


def allowed(base):
    """Sign-in, uploads and runs off this computer go only to Highland; SCOTTY_DEV=1 adds a site on this computer,
    for testing."""
    if base in ("https://highlandmetal.ca", "https://www.highlandmetal.ca"):
        return True
    return os.environ.get("SCOTTY_DEV") == "1" and re.fullmatch(r"http://(localhost|127\.0\.0\.1)(:\d+)?", base) is not None


class SiteError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


class Site:
    """highlandmetal.ca's API as the dashboard calls it, with its cookies kept between calls."""

    def __init__(self, base=None, config=None):
        self.base = (base or SITE).rstrip("/")
        if not allowed(self.base):
            raise SiteError(f"SCOTTY_HIGHLAND={self.base} is not Highland: only https://highlandmetal.ca is used "
                            "(SCOTTY_DEV=1 also allows http://localhost)")
        config = config or CONFIG
        config.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.jar = http.cookiejar.MozillaCookieJar(str(config / "highland-cookies.txt"))
        if Path(self.jar.filename).exists():
            os.chmod(self.jar.filename, 0o600)             # a session saved by an older Scotty may be readable by others
            self.jar.load(ignore_discard=True)
        self.http = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def call(self, method, path, body=None):
        """The site's answer; with the browser sign-in's token when there is one (refreshed once if the site refuses it)."""
        from . import login, offline
        if offline.on() and not offline.local(urllib.parse.urlsplit(self.base).hostname or ""):
            raise OSError(f"Scotty is offline (SCOTTY_OFFLINE): {self.base} is not called")    # not even tried
        token = login.access(self.base)
        try:
            return self.send(method, path, body, token)
        except SiteError as e:
            if e.status != 401 or not token or not (token := login.access(self.base, force=True)):
                raise
            return self.send(method, path, body, token)

    def send(self, method, path, body, token=None):
        # The site's origin check guards browsers against other sites' forms; this client is the user's own.
        headers = {"Origin": self.base, "Content-Type": "application/json", "User-Agent": AGENT}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(self.base + path, method=method, data=None if body is None else json.dumps(body).encode(), headers=headers)
        try:
            with self.http.open(req, timeout=60) as r:
                out = json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                err = json.loads(e.read() or b"{}")
            except ValueError:
                err = {}
            raise SiteError(err.get("message") or err.get("error") or f"{path}: HTTP {e.code}", e.code) from None
        finally:
            old = os.umask(0o077)                          # the session is a key to the user's account
            try:
                self.jar.save(ignore_discard=True)
            finally:
                os.umask(old)
            os.chmod(self.jar.filename, 0o600)
        return out

    def put(self, url, headers, data):
        req = urllib.request.Request(url, method="PUT", data=data, headers={**headers, "User-Agent": AGENT})
        with urllib.request.urlopen(req, timeout=600) as r:
            return r.status


def fetch(url, limit=None):
    """The body, or None when it is over limit bytes."""
    req = urllib.request.Request(url, headers={"User-Agent": AGENT})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read() if limit is None else r.read(limit + 1)
    return None if limit is not None and len(data) > limit else data


def engine():
    """The site's quote-engine.js (SCOTTY_SITE_DIR: a local copy of the site, for tests)."""
    local = os.environ.get("SCOTTY_SITE_DIR")
    if local:
        return Path(local) / "quote-engine.js"
    if not allowed(SITE):
        raise RuntimeError(f"SCOTTY_HIGHLAND={SITE} is not Highland: the price is fetched only from https://highlandmetal.ca")
    f = Path.home() / ".cache" / "scotty" / "site" / "quote-engine.js"    # the user's own folder, not a shared temp one
    f.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = f.with_name(f"quote-engine.{os.getpid()}.{secrets.token_hex(4)}.tmp")
    tmp.write_bytes(fetch(SITE + "/quote-engine.js"))
    os.replace(tmp, f)                                     # whole, never half-written while another price reads it (hosted)
    return f


@functools.cache
def permission_flag():
    """Node's permission model: --permission from Node 23.5, --experimental-permission before; None before Node 20."""
    for flag in ("--permission", "--experimental-permission"):
        if subprocess.run(["node", flag, "-e", "0"], capture_output=True, stdin=subprocess.DEVNULL).returncode == 0:
            return flag
    return None


def sandbox(reads):
    """The quote engine is the site's code, run here: it may read only the pricer, the reader and the parts, and may not
    write files, start programs or load addons (Node's vm alone is no sandbox)."""
    flag = permission_flag()
    if not flag:
        raise RuntimeError("Node.js 20 or newer is needed to price parts (it runs the site's pricing locked down): nodejs.org")
    return [flag, *(f"--allow-fs-read={p}" for p in sorted(map(str, reads)))]


def live_prices():
    if os.environ.get("SCOTTY_SITE_DIR"):
        return None
    try:
        return json.loads(fetch(SITE + "/api/pricing"))
    except (OSError, ValueError):
        return None                                       # the engine's own prices; the answer says so


def price(parts, tolerance="standard", lead="standard"):
    """parts: [{path, material, qty, finish?}]. The site's instant price (CAD), each part's checks, and the request."""
    js, wasm = machining.reader()
    for p in parts:
        if Path(p["path"]).suffix.lower() not in machining.READS:
            raise ValueError(f'{p["path"]}: send a STEP or IGES (a mesh has no faces or holes to price)')
    job = dict(js=str(js), wasm=str(wasm), engine=str(engine()), pricing=live_prices(), options=dict(tol=tolerance, lead=lead),
               parts=[dict(path=str(p["path"]), name=Path(p["path"]).name, material=p.get("material", ""), qty=int(p.get("qty") or 1),
                           finish=p.get("finish") or "") for p in parts])
    reads = {PRICER.parent, Path(js).parent, Path(wasm).parent, Path(job["engine"])} | {Path(p["path"]).resolve() for p in parts}
    r = subprocess.run(["node", *sandbox(reads), str(PRICER)], input=json.dumps(job), capture_output=True, text=True, timeout=900)
    if r.returncode:
        raise RuntimeError(f"not priced: {r.stderr.strip()[-500:]}")
    out = json.loads(r.stdout)
    if "error" in out:
        raise ValueError(out["error"])
    return out


def shops(near, what="CNC machine shop"):
    """What to search the web for to find shops near a place, and how to show them. Nobody is asked here: neither
    Scotty nor Highland keeps a list of shops, so the agent's own web search finds them."""
    near, what = str(near or "").strip()[:100], str(what or "").strip()[:60] or "CNC machine shop"
    if len(near) < 2:
        return dict(error="Say where: a city or an address.")
    return dict(search=f"{what} near {near}", how=(
        "Scotty keeps no list of shops. Search the web for this with your own web search and give the user each shop's "
        "name, address, website and phone, with the page it came from. With no web search, say so and give the user "
        "the search to run."))


def sign_in(email, code="", site=None):
    """Without code: the site emails one. With it: signed in. The site refuses admin accounts from Scotty (403)."""
    site = site or Site()
    try:
        if not code:
            site.call("POST", "/api/auth/start", dict(email=email))
            return dict(sent=f"A 6-digit code went to {email}. Ask the user for it, then call again with code.")
        site.call("POST", "/api/auth/verify", dict(code=str(code).strip()))
    except SiteError as e:
        if e.status == 403:
            return dict(signed_in=False, error=str(e))
        raise
    return dict(signed_in=email)


def login(email=None):
    """scotty login: sign in from a terminal, so the code is typed here and never goes through a chat."""
    email = email or input("Email for highlandmetal.ca: ").strip()
    r = sign_in(email)
    if "sent" not in r:
        return r
    print(f"A 6-digit code went to {email}.")
    return sign_in(email, input("Code: ").strip())


def session_expires(site):
    """When the saved session ends (the cookie's own expiry, UTC), or None."""
    import datetime
    ends = [c.expires for c in site.jar if c.expires and "session" in c.name]
    return datetime.datetime.fromtimestamp(max(ends), datetime.timezone.utc).isoformat(timespec="minutes") if ends else None


def signed_in_now():
    """Not signed in, and a tool needs the account: the browser sign-in (login.from_tool). (True, None) once signed in;
    else (False, what to tell the user)."""
    from . import login
    return login.from_tool()


def account(site=None, ask=True):
    """Who is signed in, the simulation credit and settings, and when the session ends: from the site's own /api/auth/me
    and /api/portal/sims. Not signed in: the browser sign-in first (ask)."""
    from . import login
    site = site or Site()
    try:
        me = site.call("GET", "/api/auth/me")
    except SiteError as e:
        if e.status != 401:
            raise
        ok, note = signed_in_now() if ask else (False, f"{SIGN_IN_NOTE}: scotty login in a terminal, or highland_sign_in")
        if not ok:
            return dict(signed_in=False, note=note)
        me = site.call("GET", "/api/auth/me")
    o = site.call("GET", "/api/portal/sims")
    st = o.get("settings", {})
    return dict(signed_in=True, email=me.get("email"), credit_cad=o.get("credit_cents", 0) / 100, currency=o.get("currency", "CAD"),
                max_local_cpu_pct=st.get("max_local_cpu_pct"), place={k["kind"]: st.get("place", {}).get(k["kind"], "auto")
                                                                     for k in o.get("kinds", [])} or st.get("place", {}),
                can_rent=o.get("rented", []), job_cap_cad=st.get("job_cap_cents", 500) / 100,
                signed_in_with="browser" if login.access(site.base) else "emailed code",
                session_expires_utc=None if login.load() else session_expires(site), settings_page=f"https://{DASHBOARD}")


# ------------------------------------------------------------------ one tool call, and runs on Highland's computers
CALL = contextvars.ContextVar("scotty_call", default=None)


@contextlib.contextmanager
def tool_call(ask=None):
    """One tool call. ask(message) is True (yes), False (no) or None (the host can't ask the user); signed_in is set
    once the site has been asked for the user's settings."""
    c = dict(ask=ask, signed_in=None)
    t = CALL.set(c)
    try:
        yield c
    finally:
        CALL.reset(t)


def noted(out, call):
    """The tool's answer, saying so when the user isn't signed in (their dashboard settings weren't used)."""
    if isinstance(out, dict) and call["signed_in"] is False:
        out.update(signed_in=False, sign_in_note=SIGN_IN_NOTE)
    return out


def saved_sign_in():
    """Whether this computer holds a sign-in to the site: a `scotty login` token or the emailed code's session cookies."""
    from . import login
    t = login.load()
    if t and t.get("site") == SITE:
        return True
    try:
        lines = (CONFIG / "highland-cookies.txt").read_text().splitlines()
    except OSError:
        return False
    return any(s.strip() and (not s.startswith("#") or s.startswith("#HttpOnly_")) for s in lines)


def sims_settings():
    """The user's /api/portal/sims, or None when not signed in or offline. Never signed in: no call at all, so a run
    here doesn't wait on the network or tell the site it happened."""
    if not saved_sign_in():
        if (c := CALL.get()) is not None:
            c["signed_in"] = False
        return None
    try:
        o = Site().call("GET", "/api/portal/sims")
    except SiteError as e:
        o = None
        signed_in = False if e.status in (None, 401) else None             # 403: signed in, without the permission
        if e.status == 403 and (c := CALL.get()) is not None:
            c["denied"] = missing_permission(e)
    except (OSError, ValueError):
        o, signed_in = None, None                                          # offline: not known
    else:
        signed_in = True
    if (c := CALL.get()) is not None:
        c["signed_in"] = signed_in
    return o


def missing_permission(e):
    """A 403: Scotty is signed in, but its connection wasn't given what this needs (an older sign-in, say)."""
    return (f"highlandmetal.ca refused: {e}. Scotty's connection is missing a permission this needs: reconnect it "
            "(scotty logout, then scotty login, and click Approve).")


def rent_message(kind, cap):
    """What the user is asked before a run on Highland's computers: the kind and the most it may cost."""
    return (f"Run this {kind} on Highland's computers? It may cost up to ${cap / 100:.2f} CAD from your simulation "
            "credit. The files go to Highland for the run.")


def may_rent(kind):
    """(None, cap_cents) when a run on Highland's computers may start, else (why not, None). A run goes there only when
    the user's setting for the kind is Highland's computers, or it is Ask me and the user says yes when Scotty asks
    them (through the host, not the model). The tool's where: rented alone never spends; This computer never sends."""
    o = sims_settings()
    if o is None and (CALL.get() or {}).get("signed_in") is False:
        ok, note = signed_in_now()
        o = sims_settings() if ok else None
        if o is None:
            return note or "Not signed in to highlandmetal.ca: sign in, then ask again.", None
    if o is None and (CALL.get() or {}).get("denied"):
        return CALL.get()["denied"], None
    if o is None:
        return "Not signed in to highlandmetal.ca: sign in (scotty login, or highland_sign_in) to run on Highland's computers.", None
    st = o.get("settings", {})
    place, cap = st.get("place", {}).get(kind, "auto"), int(st.get("job_cap_cents") or 500)
    if place == "rented":
        return None, cap
    if place != "auto":
        return f"{kind} is set to This computer: nothing goes to Highland. Set {kind} to Highland's computers on {DASHBOARD} to send it.", None
    ask = (CALL.get() or {}).get("ask")
    yes = ask(rent_message(kind, cap)) if ask else None
    if yes is None:
        return f"set {kind} to Highland's computers on {DASHBOARD}, or use a host that can ask you", None
    return (None, cap) if yes else (f"The user said no: this {kind} run was not sent to Highland's computers.", None)


def sign_out(site=None):
    """Ends the session at the site when it can, and deletes this computer's copy either way; says so when the site
    couldn't be reached, as the connection then stays on there."""
    from . import login
    site = site or Site()
    reached = login.logout()
    try:
        site.call("POST", "/api/auth/logout", {})
    except OSError:
        reached = reached and not len(site.jar)                            # no session here: nothing left on the site
    except SiteError:
        pass
    Path(site.jar.filename).unlink(missing_ok=True)
    if not reached:
        return dict(signed_out=True, note="Couldn't reach Highland: disconnect Scotty in Settings on highlandmetal.ca to end it there too.")
    return dict(signed_out=True)


def send_token(parts, tolerance="standard", lead="standard"):
    """What highland_price priced, bound to the files' bytes with a key only this computer has: highland_send_quote
    sends nothing else, so a changed file, quantity or option has to be priced (and shown) again."""
    key_f = CONFIG / "send.key"
    if not key_f.exists():
        CONFIG.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(key_f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(secrets.token_bytes(32))
    what = [[hashlib.sha256(Path(p["path"]).read_bytes()).hexdigest(), p.get("material", ""), int(p.get("qty") or 1),
             p.get("finish") or ""] for p in parts]
    return hmac.new(key_f.read_bytes(), json.dumps([what, tolerance, lead]).encode(), hashlib.sha256).hexdigest()[:32]


def send(parts, tolerance="standard", lead="standard", site=None):
    """Sends the parts to Highland for a firm price. Only after the user has seen the price and said to send it. Never
    touches a half-sent draft already on the user's dashboard."""
    site = site or Site()
    try:
        me = site.call("GET", "/api/portal/data")
    except SiteError as e:
        ok, note = signed_in_now() if e.status == 401 else (False, None)
        if not ok:
            raise SiteError(note or "Not signed in to highlandmetal.ca: sign in first.") from None
        me = site.call("GET", "/api/portal/data")
    if me.get("draft"):
        raise SiteError(f"A half-sent quote is on your dashboard ({SITE}/dashboard). Discard it there, then send again, so "
                        "it isn't overwritten.")
    priced = price(parts, tolerance, lead)
    ref = site.call("POST", "/api/portal/draft", dict(state=priced["state"], item=priced["item"]))["ref"]
    files = []
    try:
        for i, p in enumerate(parts):
            f = Path(p["path"])
            t = site.call("POST", "/api/files/start", dict(ref=ref, name=f.name, size=f.stat().st_size, type="", kind="cad", line=i))
            if not t.get("stored"):
                site.put(t["uploadUrl"], t.get("headers") or {}, f.read_bytes())
                site.call("POST", "/api/files/done", dict(id=t["id"], url=None))
            files.append(dict(id=t["id"], kind="cad", line=i, here=True))
            priced["state"]["lines"][i]["fileId"] = t["id"]
        site.call("POST", "/api/portal/draft", dict(ref=ref, state=priced["state"], item=priced["item"]))
        sent = site.call("POST", "/api/portal/quote", dict(item=priced["item"], draft=ref, files=files))
    except (OSError, SiteError) as e:
        raise SiteError(f"Not sent: {e}. What got up is a draft on your dashboard ({SITE}/dashboard). Discard it there, "
                        "then send again.") from None
    return dict(ref=sent["ref"], link=f'{SITE}/jobs/{sent["ref"]}', estimate=priced["estimate"],
                next="A machinist confirms the price within a business day. Then accept and pay by card on the link.")
