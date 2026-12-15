"""The numbers of the user's finished runs, for Highland to train faster answers on: only when the user switched on
"Share my simulation numbers" in Settings at highlandmetal.ca, and said yes to the exact numbers once in their own app.

What goes is runlog.numbers(): run_fields.json's fields, rounded, and nothing else. Never CAD, a mesh, a picture, a name,
a path, or pressure or stress over the surface (which would give the shape away). "Keep my designs on this computer"
wins: the site refuses while it's on, and nothing is tried. Only runs that finished after the switch was turned on.
SCOTTY_SHARE_RUNS=off stops it on this computer whatever the site says.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from datetime import datetime

from . import highland, offline, runlog

SETTINGS = "highlandmetal.ca/settings"
BATCH = 50
_seen = (0.0, None)                                     # when the settings were asked, and what they said
_shown: list = []                                       # the rows the user is being asked about: their yes covers these and no others


def settings(fresh=False) -> dict | None:
    """The user's sharing settings at Highland, asked at most every 5 minutes; None when not signed in or offline."""
    global _seen
    if fresh or time.monotonic() - _seen[0] > 300 or _seen[1] is None:
        _seen = (time.monotonic(), (highland.sims_settings() or {}).get("settings"))
    return _seen[1]


def off(fresh=False) -> str | None:
    """Why nothing may be shared now, or None when it may."""
    if os.environ.get("SCOTTY_SHARE_RUNS", "").strip().lower() in ("off", "0", "no", "false"):
        return "SCOTTY_SHARE_RUNS is off on this computer"
    if offline.on():
        return "Scotty is offline (SCOTTY_OFFLINE)"
    if runlog.file() is None:
        return "the run log is off (SCOTTY_RUNLOG), and the numbers are read from it"
    if not (s := settings(fresh)):
        return "not signed in to highlandmetal.ca"
    if s.get("keep_local"):
        return f"“Keep my designs on this computer” is on at {SETTINGS}, and it always wins"
    if not s.get("share_runs"):
        return f"“Share my simulation numbers” is off at {SETTINGS} (it is off until the user turns it on)"
    return None


def waiting() -> list[tuple[int, dict]]:
    """Finished runs not shared yet, from after the switch was turned on, oldest first: [(row id, its numbers)]."""
    since = datetime.fromisoformat(str(settings()["share_runs_at"]).replace("Z", "+00:00")).timestamp()
    with runlog.db() as c:
        runlog.refresh(c)
        got = c.execute("select id, share from runs where share is not null and shared_at is null and source = 'scotty' and at >= ? "
                        "order by at limit ?", (since, BATCH)).fetchall()
    return [(r["id"], json.loads(r["share"])) for r in got]


def show() -> list[tuple[int, dict]]:
    """The rows to ask about: the same ones until the question is answered, though another run may end meanwhile."""
    global _shown
    _shown = _shown or waiting()
    return _shown


def question(runs: list[dict]) -> str:
    """What the user is asked the first time: the whole of what would go, word for word."""
    return ("Share these simulation numbers with Highland, to make Scotty faster? Exactly this is sent now, and the same "
            "fields for each run after it, without asking again, until you switch it off in Settings at highlandmetal.ca. "
            "No CAD, pictures, names or paths. Your name and email aren't stored with them. You can delete them there at "
            "any time; a model already trained and released can't unlearn them.\n\n" + json.dumps(runs, indent=1))


def send(rows, asked: str | None = None) -> dict:
    """rows ([(row id, numbers)]) to the site; asked: the question the user said yes to, the first time."""
    r = highland.Site().call("POST", "/api/learn/run", dict(runs=[n for _, n in rows], **(dict(consent=True, question=asked) if asked else {})))
    with runlog.db() as c:
        c.executemany("update runs set shared_at = ? where id = ?", [(time.time(), i) for i, _ in rows])
    return r


def finished(wait=False):
    """A run has just ended: its numbers go in the background when the user has the switch on and has seen them once.
    Never raises, never holds the run up."""
    def go():
        try:
            if off() is None and settings().get("share_ok_at") and (rows := waiting()):
                send(rows)
        except Exception:                               # the site, the network, the log: it goes with the next run
            pass
    t = threading.Thread(target=go, daemon=True, name="scotty-share")
    t.start()
    if wait:
        t.join()


def offer() -> dict | None:
    """For a finished run's answer: switched on but never shown the numbers, so nothing was sent; how to see them."""
    try:
        if off() is None and not settings().get("share_ok_at") and (rows := waiting()):
            return dict(waiting=len(rows), sent=False, next="share_runs shows the user the exact numbers and asks them; nothing goes before their yes")
    except Exception:
        pass
    return None


def ask(said: bool | None) -> dict:
    """share_runs: said is the user's answer to question(), None when their app couldn't ask."""
    global _shown
    try:
        if why := off(fresh=said is None):
            return dict(sent=False, why=why)
        rows = waiting() if settings().get("share_ok_at") else show()
        if not rows:
            return dict(sent=False, why="no finished run is waiting: only runs that end after the switch was turned on count")
        runs = [n for _, n in rows]
        if settings().get("share_ok_at"):
            return dict(send(rows), sent=runs)
        if said is None:
            return dict(sent=False, would_send=runs, note="This app can't ask the user itself, so nothing was sent. Show them would_send; "
                        "they can say yes by running `scotty share-runs` in a terminal, or from an app that asks")
        _shown = []
        if not said:
            return dict(sent=False, note=f"The user said no: nothing was sent. The switch is at {SETTINGS}.")
        out = dict(send(rows, question(runs)), sent=runs)
        settings(fresh=True)
        return out
    except (OSError, ValueError, KeyError, sqlite3.Error, highland.SiteError) as e:
        return dict(error=str(e), sent=False)


def cli() -> int:
    """scotty share-runs: the same question in the terminal, for an AI app that can't ask."""
    r = ask(None)
    if "would_send" not in r:
        print(r.get("error") or r.get("why") or f"Sent {len(r['sent'])}.")
        return 1 if "error" in r else 0
    print(question(r["would_send"]))
    r = ask(input("\nShare them? Type yes or no: ").strip().lower() in ("y", "yes"))
    print(r.get("error") or r.get("note") or f"Sent {len(r['sent'])}.")
    return 1 if "error" in r else 0
