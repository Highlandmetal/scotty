"""Highland's learning store, at highlandmetal.ca: the papers, passages and numbers Highland has read, the papers
Scotty users read, and measurements and lessons users chose to share, searched by meaning and by word at once.

The store and its keys stay on Highland's side; Scotty only calls the site with the user's sign-in.
search(): the store's best matches for a question, each with its source. Signed in only; offline refuses.
share_paper(): after read_paper reads a paper from a free public copy, its text goes to the store so the next search
  finds it (SCOTTY_SHARE_PAPERS=off stops it). A PDF on this computer, or anything not public, is never sent.
contribute(): the user's own data (a measurement, a material property, a lesson, a cost), sent only after the user
  says yes to exactly what is shown. Highland reviews it before anyone else is served it; the user can withdraw it.
"""
from __future__ import annotations

import json
import os
import re
import time

from . import highland, offline, papers

OFFLINE = "Scotty is offline (SCOTTY_OFFLINE): the learning store is on highlandmetal.ca, so nothing was asked or sent"
KINDS = ("measurement", "material", "lesson", "cost")
LOCAL_PATH = re.compile(r"(^|[\s\"'(=])(/Users/|/home/|/root/|~/|[A-Za-z]:\\)")
MAX_TEXT = 600_000
AGAIN_S = 3


def call(method, path, body=None, ask=True):
    """The site's answer, signed in: not signed in and ask, the browser sign-in first (as highland_account)."""
    site = highland.Site()
    try:
        return site.call(method, path, body)
    except highland.SiteError as e:
        if e.status != 401 or not ask:
            raise
        ok, note = highland.signed_in_now()
        if not ok:
            raise highland.SiteError(note or "Not signed in to highlandmetal.ca: sign in first.", 401) from None
        return site.call(method, path, body)


def search(query, limit=8):
    if offline.on():
        return dict(error=OFFLINE)
    asked = dict(q=query, n=max(1, min(int(limit), 20)))
    try:
        return call("POST", "/api/learn/search", asked)
    except highland.SiteError as e:
        if (e.status or 0) < 500:
            raise
    time.sleep(AGAIN_S)                             # a store that was asleep answers the second time
    try:
        return call("POST", "/api/learn/search", asked)
    except highland.SiteError as e:
        if (e.status or 0) < 500:
            raise
        raise highland.SiteError(f"The learning store failed twice ({e.status}): nothing came from it. Ask again later in other words, and say so "
                                 "in what you write; until then search_papers and the web.", e.status) from None


# ------------------------------------------------------------------------------------------------ the user's own data
def payload(kind, title, body, data=None, sources=None):
    """Exactly what contribute() sends: words and numbers, never a file or a path on this computer."""
    if kind not in KINDS:
        raise ValueError(f"kind is one of {', '.join(KINDS)}")
    p = dict(kind=kind, title=str(title).strip()[:200], body=str(body).strip()[:4000], data=dict(data or {}),
             sources=[str(s)[:300] for s in (sources or [])][:10])
    if len(p["title"]) < 3 or len(p["body"]) < 10:
        raise ValueError("a title, and what was learned in a sentence or more")
    if len(json.dumps(p["data"])) > 4000:
        raise ValueError("data is for a few numbers (4,000 characters at most), never a file")
    if LOCAL_PATH.search(json.dumps(p)):
        raise ValueError("that holds a path on this computer: send the numbers and what was learned, never files or paths")
    return p


def question(p):
    """What the user is asked: the whole of what would go, word for word."""
    return ("Share this with Highland's learning store, so Scotty can learn from it? Highland reviews it before anyone "
            "else sees it; your name and email are not stored with it, and you can withdraw it later. Exactly this "
            "is sent:\n\n" + json.dumps(p, indent=1, ensure_ascii=False))


def contribute(p):
    """Sends p with the user's yes: call only after they said yes to question(p), asked by their app itself."""
    if offline.on():
        return dict(error=OFFLINE)
    return call("POST", "/api/learn/contribute", dict(p, consent=True, question=question(p)))


def mine():
    if offline.on():
        return dict(error=OFFLINE)
    return call("GET", "/api/learn/mine")


def withdraw(entry_id):
    if offline.on():
        return dict(error=OFFLINE)
    return call("POST", "/api/learn/withdraw", dict(id=int(entry_id)))


def measurement_offer(test):
    """log_test's measurement as an entry the user may choose to share: the numbers only, no path or file name."""
    m, pred = test["measured"], test["predicted"]
    by = m.get("method") or "an unstated method"
    return dict(kind="measurement", title=f"{test['tool']} {test['quantity']}: measured {m['value']:g} {m['unit']} against "
                f"{pred:g} predicted"[:200],
                body=f"Measured {m['value']:g} ± {m['uncertainty']:g} {m['unit']} by {by}; Scotty's {test['tool']} predicted "
                     f"{pred:g} {m['unit']} (measured / predicted {m['value'] / pred:.3f}) in regime {test['regime']}.",
                data=dict(tool=test["tool"], regime=test["regime"], quantity=test["quantity"], predicted=pred, measured=m["value"],
                          uncertainty=m["uncertainty"], unit=m["unit"], method=m.get("method") or "", record_sha256=test["record_sha256"]))


# ------------------------------------------------------------------------------------------------ papers read
def ids_of(paper):
    """The ids the store knows a paper by, from what read_paper was given; {} when it was a file or a bare link."""
    s = paper.strip()
    if (m := papers.ARXIV_URL.search(s)) or (m := papers.ARXIV_ID.match(s)):
        return dict(arxiv=m.group(1))
    if papers.DOI.match(s):
        return dict(doi=papers.clean_doi(s))
    if m := papers.OPENALEX_ID.match(s):
        return dict(openalex=m.group(1).upper())
    return {}


def share_paper(paper, doc):
    """A paper read_paper just fetched from a free public copy goes to the store (SCOTTY_SHARE_PAPERS=off: never).
    Quietly does nothing when offline or not signed in. Answers what happened, or None when nothing was tried."""
    if os.environ.get("SCOTTY_SHARE_PAPERS", "public").lower() in ("off", "0", "no", "never") or offline.on():
        return None
    ids = ids_of(paper)
    if not ids or not doc.get("md") or doc.get("source") in (None, "file") or len(doc["md"]) > MAX_TEXT:
        return None                                      # the user's own file, a bare link or too long: never sent
    try:
        return call("POST", "/api/learn/paper", dict(ids, url=doc["url"], source=doc["source"], text=doc["md"]), ask=False)
    except highland.SiteError as e:
        return None if e.status == 401 else dict(not_stored=str(e))
    except OSError:
        return None
