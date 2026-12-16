"""Make or buy, for every part that could be either: what it has to do against what each way of getting it does.

A bought part that meets every need wins unless making it is shown to be cheaper: it exists, and someone has run it. A part
is made when nothing on sale meets its needs, or when it is frame: that has to be made anyway, so it may as well be
computed from its loads (compute_frame). No price is guessed: an option without one says so, and can't win on price.
"""
from __future__ import annotations

import json
from pathlib import Path

from .checks import finding

FRAME = ("frame", "bracket", "link", "mount")
CLOSE = 0.10            # prices this near each other: the lighter one


def meets(needs, has):
    """(what it fails, what nobody has said) of the needs {name: [least, most]}, either end null."""
    fails, unknown = [], []
    for k, (lo, hi) in needs.items():
        x = has.get(k)
        if x is None:
            unknown.append(k)
        elif lo is not None and x < lo or hi is not None and x > hi:
            fails.append(f"{k} {x:g}, needs " + " to ".join(f"{b:g}" if b is not None else w for b, w in ((lo, "anything"), (hi, "any more"))))
    return fails, unknown


def decide(part):
    pid, needs, ask, f = part["id"], part.get("needs") or {}, [], []
    rows = []
    for o in part.get("options") or []:
        fails, unknown = meets(needs, o.get("has") or {})
        rows.append(dict(id=o["id"], how=o["how"], fails=fails, unknown=unknown, price=o.get("price"), currency=o.get("currency"), mass_g=(o.get("has") or {}).get("mass_g")))
        if o["how"] == "buy" and (gone := [k for k in ("url", "checked") if not o.get(k)]):
            f.append(finding("option_source", "improve", pid, f"{o['id']} has no {' or '.join(gone)}: where it is sold and the day you looked"))
    buy, make = ([r for r in rows if r["how"] == h] for h in ("buy", "make"))
    good = lambda rs: [r for r in rs if not r["fails"] and not r["unknown"]]
    cheap = lambda rs: min(rs, key=lambda r: (r["price"] is None, r["price"] or 0, r["mass_g"] or 9e9))
    res = lambda way, why, pick=None: (dict(id=pid, decision=way, pick=pick["id"] if pick else None, why=why, ask=ask, options=rows), f)
    if part.get("role") in FRAME and not good(buy):
        return res("make", "frame: it has to be made for this machine anyway, so compute it from its loads (compute_frame)", good(make) and cheap(good(make)))
    if not needs:
        return res("open", "no needs written: {name: [least, most]} says what a bought part would have to do")
    if not buy:
        return res("open", "no part on sale was looked at: list the nearest three, even if none will do")
    if b := good(buy):
        b, m = cheap(b), good(make) and cheap(good(make))
        if not m:
            return res("buy", f"{b['id']} meets every need" + ("; nothing made is shown to" if make else ""), b)
        if None in (b["price"], m["price"]) or b["currency"] != m["currency"]:
            ask += [f"a price for {r['id']}, in one currency with the other" for r in (b, m) if r["price"] is None] or ["both prices in one currency"]
            return res("buy", f"both do; {b['id']} exists already, and there aren't two prices to say making it is cheaper", b)
        if abs(b["price"] - m["price"]) <= CLOSE * b["price"] and m["mass_g"] and b["mass_g"]:
            w = min(b, m, key=lambda r: r["mass_g"])
            return res(w["how"], f"both do at about the same price; {w['id']} is lighter", w)
        w = min(b, m, key=lambda r: r["price"])
        return res(w["how"], f"both do; {w['id']} is cheaper, {w['price']:g} against {max(b['price'], m['price']):g} {w['currency']}", w)
    near = [r for r in buy if not r["fails"]]
    if near:
        ask += [f"{r['id']}: {', '.join(r['unknown'])}" for r in near]
        return res("open", "something on sale may do: its maker hasn't said everything that is needed")
    m = good(make)
    why = "nothing on sale does: " + "; ".join(f"{r['id']} ({r['fails'][0]})" for r in buy)
    if not m:
        f.append(finding("make_unproven", "function", pid, "made because nothing on sale does, and nothing made is shown to do it either: " + ("; ".join(f"{r['id']} ({', '.join(r['fails'] + r['unknown'])})" for r in make) or "no made option listed")))
    return res("make", why, m and cheap(m))


def run(design_path):
    try:
        d = json.loads(Path(design_path).expanduser().read_text())
        parts = [p for p in d["parts"] if p.get("options") or p.get("needs") or p.get("role")]
        got = [decide(p) for p in parts]
    except (OSError, ValueError, KeyError, TypeError) as e:
        return dict(error=f"{type(e).__name__}: {e}. Each part: needs {{name: [least, most]}}, options [{{id, how: buy or make, has: {{name: value}}, price, currency, url, checked}}], role")
    seen = {p["id"] for p in parts}
    rows, findings = [r for r, _ in got], [x for _, f in got for x in f]
    findings += [finding("make_or_buy_open", "function", r["id"], r["why"] + (f". Ask: {'; '.join(r['ask'])}" if r["ask"] else "")) for r in rows if r["decision"] == "open"]
    return dict(parts=rows, count={k: sum(r["decision"] == k for r in rows) for k in ("make", "buy", "open")}, findings=findings,
                not_asked=[p["id"] for p in d["parts"] if p["id"] not in seen],
                notes=["the needs and what each option has are as design.json gives them: a maker's figure is the maker's claim", "no price here is Scotty's: a missing one is left missing"])
