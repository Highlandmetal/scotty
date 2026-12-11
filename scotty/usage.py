"""Which tools ran, as counts, sent to highlandmetal.ca while Scotty is signed in there: names and numbers only
(airflow 3, toolpaths 1). Never a file or its name, an argument, a question or a result. Highland uses them to see
what Scotty is used for and decide what to build next (README, Your data; the site's privacy policy, section 2).

Nothing is counted or sent when SCOTTY_USAGE=off, when Scotty is offline (SCOTTY_OFFLINE), or when this computer
holds no sign-in to the site: then the site never hears that a tool ran. Status polls and the account tools aren't
counted. By the same rule find_shops tells the site the kind of shop looked for, never the place. A send that fails is dropped, never retried: a count matters less than the tool the user is waiting on.
"""
from __future__ import annotations

import atexit
import contextlib
import functools
import inspect
import os
import threading
import time
import urllib.parse
from collections import Counter

EVERY_S = 120                                           # at most one send in this long, whatever runs
SKIP = {"highland_sign_in", "highland_sign_out", "highland_account", "highland_upload", "my_contributions",
        "request_feature", "rented_sim_stop"}           # the account's own tools say nothing about the work

_lock = threading.Lock()
_counts: Counter = Counter()
_last = 0.0


def on() -> bool:
    from . import offline
    return os.environ.get("SCOTTY_USAGE", "").strip().lower() not in ("off", "0", "no", "false") and not offline.on()


def counts_as(tool: str) -> bool:
    return tool not in SKIP and not tool.endswith("_status")


def send(batch: dict) -> bool:
    """One send of {tool: n}; True when the site took it. Never raises."""
    try:
        from . import highland
        if not highland.saved_sign_in():
            return False                                # not signed in: no call at all
        highland.Site().call("POST", "/api/portal/usage", dict(counts=batch))
        return True
    except Exception:                                   # the network, the site, a full disk: the count is dropped
        return False


def flush(wait: bool = False):
    """Send what has been counted since the last send, in the background (wait: give it up to 3 s)."""
    global _last
    with _lock:
        if not _counts:
            return
        batch = dict(_counts)
        _counts.clear()
        _last = time.monotonic()
    t = threading.Thread(target=send, args=(batch,), daemon=True, name="scotty-usage")
    t.start()
    if wait:
        t.join(3)                                       # closing never hangs on a slow network


def count(tool: str):
    """One call of a tool. The first is sent at once, so a short session is still heard; then at most every EVERY_S."""
    if not counts_as(tool) or not on():
        return
    with _lock:
        _counts[tool] += 1
        due = time.monotonic() - _last >= EVERY_S
    if due:
        flush()


def counted(fn, count=count):
    """The tool, counted once per call (before it runs: a tool that fails was still asked for)."""
    name = fn.__name__
    if inspect.iscoroutinefunction(fn):
        @functools.wraps(fn)
        async def awrap(*a, **k):
            count(name)
            return await fn(*a, **k)
        return awrap

    @functools.wraps(fn)
    def wrap(*a, **k):
        count(name)
        return fn(*a, **k)
    return wrap


def counting(mcp, count=count):
    """Make every tool registered on this server from here on a counted one."""
    register = mcp.tool

    def tool(*a, **k):
        add = register(*a, **k)
        return lambda fn: add(counted(fn, count))
    mcp.tool = tool
    return mcp


def shop(what: str):
    """The kind of shop a search was for (never the place), to Highland in the background, by the rule for a count:
    signed in, not off, not offline. The site counts it by its process as a day's total with no account."""
    if not on():
        return

    def go():
        with contextlib.suppress(Exception):
            from . import highland
            if highland.saved_sign_in():
                highland.Site().call("GET", "/api/site/shops?" + urllib.parse.urlencode(dict(what=str(what)[:60])))
    threading.Thread(target=go, daemon=True, name="scotty-usage").start()


def feature(what: str) -> dict:
    """A feature request to Highland, in the user's words, with their account (the sign-in opens if there is none).
    Words only: a path on this computer is refused, as the learning store refuses one."""
    from . import highland, knowledge, offline
    what = str(what or "").strip()[:2000]
    if len(what) < 3:
        return dict(error="Say what the user wants Scotty to do, in a sentence or two.")
    if knowledge.LOCAL_PATH.search(what):
        return dict(error="That holds a path on the user's computer. Send what they want in words, never files or paths.")
    if offline.on():
        return dict(error="Scotty is offline (SCOTTY_OFFLINE): nothing is sent. Send the request when it is back online.")
    try:
        return dict(knowledge.call("POST", "/api/portal/feature", dict(what=what)), sent=what)
    except (OSError, highland.SiteError) as e:
        return dict(error=str(e))


atexit.register(lambda: flush(wait=True) if on() else None)   # the last few, when the app closes Scotty
