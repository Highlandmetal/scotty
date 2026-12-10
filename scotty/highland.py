"""Machined parts priced and sent to Highland (highlandmetal.ca) from here, through the site's own steps.

price(): each STEP or IGES is read on this computer and priced with the site's own pricing (its quote-engine.js and
price list, fetched from the site each time; no customer data goes out). Nothing is sent.
sign_in(): the site emails a 6-digit code; the user gives it back. The session is kept in Scotty's config folder,
readable only by this user, for the site's 30 days.
send(): what the site's dashboard does: a draft, each model uploaded to it, then the request. A machinist confirms the
price within a business day; the customer pays from the quote's page, never here.
"""
from __future__ import annotations

import functools
import hashlib
import hmac
import http.cookiejar
import json
import os
import re
import secrets
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from importlib import metadata
from pathlib import Path

from . import machining

SITE = os.environ.get("SCOTTY_HIGHLAND", "https://highlandmetal.ca").rstrip("/")
CONFIG = Path(os.environ.get("SCOTTY_CONFIG") or Path.home() / ".config" / "scotty")
PRICER = Path(__file__).with_name("dfm") / "price.mjs"
try:
    AGENT = f"scotty/{metadata.version('scotty')}"     # the site tells Scotty from a browser by this (admins can't sign in)
except metadata.PackageNotFoundError:
    AGENT = "scotty/0+unknown"


def allowed(base):
    """Sign-in, uploads and rented runs go only to Highland; SCOTTY_DEV=1 adds a site on this computer, for testing."""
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
        # The site's origin check guards browsers against other sites' forms; this client is the user's own.
        req = urllib.request.Request(self.base + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                     headers={"Origin": self.base, "Content-Type": "application/json", "User-Agent": AGENT})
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
    f.write_bytes(fetch(SITE + "/quote-engine.js"))
    return f


@functools.cache
def permission_flag():
    """Node's permission model: --permission from Node 23.5, --experimental-permission before; None before Node 20."""
    for flag in ("--permission", "--experimental-permission"):
        if subprocess.run(["node", flag, "-e", "0"], capture_output=True).returncode == 0:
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


def shops(near, what="CNC machine shop", site=None):
    """Machine shops near a place, from Google Maps through Highland's server: name, address, website, phone, rating."""
    site = site or Site()
    return site.call("GET", "/api/site/shops?" + urllib.parse.urlencode(dict(near=near, what=what)))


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


def sign_out(site=None):
    """Ends the session at the site when it can, and deletes this computer's copy either way."""
    site = site or Site()
    try:
        site.call("POST", "/api/auth/logout", {})
    except (OSError, SiteError):
        pass
    Path(site.jar.filename).unlink(missing_ok=True)
    return dict(signed_out=True)


def send_token(parts, tolerance="standard", lead="standard"):
    """What highland_price priced, bound to the files' bytes with a key only this computer has: highland_send_quote
    sends nothing else, so a changed file, quantity or option has to be priced (and shown) again."""
    key_f = CONFIG / "send.key"
    if not key_f.exists():
        CONFIG.mkdir(parents=True, exist_ok=True)
        fd = os.open(key_f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(secrets.token_bytes(32))
    what = [[hashlib.sha256(Path(p["path"]).read_bytes()).hexdigest(), p.get("material", ""), int(p.get("qty") or 1),
             p.get("finish") or ""] for p in parts]
    return hmac.new(key_f.read_bytes(), json.dumps([what, tolerance, lead]).encode(), hashlib.sha256).hexdigest()[:32]


def send(parts, tolerance="standard", lead="standard", site=None):
    """Sends the parts to Highland for a firm price, as the dashboard does. Only after the user has seen the price and
    said to send it. Never touches a draft the user already has on the site."""
    site = site or Site()
    try:
        me = site.call("GET", "/api/portal/data")
    except SiteError:
        raise SiteError("Not signed in to highlandmetal.ca: sign in first.") from None
    if me.get("draft"):
        raise SiteError(f"There is an unsent quote on {SITE}/quote already. Send or discard it there first, so it isn't overwritten.")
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
        raise SiteError(f"Not sent: {e}. What got up is on {SITE}/quote as a draft; finish it there or discard it.") from None
    return dict(ref=sent["ref"], link=f'{SITE}/jobs/{sent["ref"]}', estimate=priced["estimate"],
                next="A machinist confirms the price within a business day; the email has the link to pay.")
