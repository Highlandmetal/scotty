"""Design checks that need no geometry: wiring, fastening, parts list, requirements.

Each check returns findings: dicts with code, level (safety | function | improve), where, msg.
Run: python -m scotty.checks design.json
"""
from __future__ import annotations

import json
import math
import sys
from datetime import date
from pathlib import Path

LEVELS = ("safety", "function", "improve")
CROSSED = {"uart_tx": "uart_rx", "uart_rx": "uart_tx"}   # every other pin kind joins like for like
STRIP_MM = 3.0          # wire stripped at the joint
CURVE = 1.05            # a real lead is about 5 % longer than the straight runs between its points
WANDER = 1.8            # route length over the straight line
STALE_DAYS = 90


def load(path):
    d = json.loads(Path(path).read_text())
    ids = [p["id"] for p in d.get("parts", [])]
    dup = {i for i in ids if ids.count(i) > 1}
    if dup:
        raise ValueError(f"part ids used twice: {sorted(dup)}")
    return d


def finding(code, level, where, msg):
    return dict(code=code, level=level, where=where, msg=msg)


def _pin(devices, end):
    """'gps.TX' -> (device id, pin name, pin spec as a dict) or None."""
    dev, _, pin = end.partition(".")
    spec = devices.get(dev, {}).get("pins", {}).get(pin)
    if spec is None:
        return None
    return dev, pin, ({"kind": spec} if isinstance(spec, str) else spec)


def kinds(spec):
    """A pin's kinds as a set: a pad that can be set to more than one job lists them all."""
    k = spec["kind"]
    return {k} if isinstance(k, str) else set(k)


def route_mm(pts):
    return sum(math.dist(a, b) for a, b in zip(pts, pts[1:])) * CURVE


def wiring(d):
    """Every lead pin by pin, then every route. A clash check alone passes a GPS with no power."""
    out, devices, used = [], d.get("devices", {}), {}
    for lead in d.get("leads", []):
        lid = lead.get("id") or f'{lead["from"]}>{lead["to"]}'
        ends = [_pin(devices, lead["from"]), _pin(devices, lead["to"])]
        for name, e in zip((lead["from"], lead["to"]), ends):
            if e is None:
                out.append(finding("pin_unknown", "function", lid, f"{name} is not a pin on any device"))
            else:
                used.setdefault(name, []).append(lid)
        if None not in ends:
            (_, _, a), (_, _, b) = ends
            ka, kb = kinds(a), kinds(b)
            crossed = ka & CROSSED.keys()
            name = lambda ks: "/".join(sorted(ks))
            if crossed:
                want = {CROSSED[k] for k in crossed}
                if not want & kb:
                    out.append(finding("uart_not_crossed", "function", lid,
                                       f'{lead["from"]} ({name(crossed)}) must go to the other side\'s {name(want)}, not {name(kb)}'))
            elif not ka & kb:
                out.append(finding("pin_mismatch", "function", lid,
                                   f'{lead["from"]} is {name(ka)} but {lead["to"]} is {name(kb)}'))
            elif "volts" in a and "volts" in b and a["volts"] != b["volts"]:
                out.append(finding("pin_mismatch", "safety", lid,
                                   f'{lead["from"]} is {a["volts"]} V but {lead["to"]} is {b["volts"]} V'))
        pts = lead.get("pts") or []
        if len(pts) < 2:
            out.append(finding("lead_not_drawn", "function", lid, "the lead is listed but has no route"))
            continue
        need = route_mm(pts) + STRIP_MM
        have = lead.get("bought_mm")
        if have is not None and need > have:
            out.append(finding("lead_short", "function", lid,
                               f"the route needs {need:.0f} mm; the lead comes {have:.0f} mm long"))
        straight = math.dist(pts[0], pts[-1])
        if straight > 10 and route_mm(pts) / straight > WANDER:
            out.append(finding("lead_wanders", "improve", lid,
                               f"the route is {route_mm(pts) / straight:.1f} times the straight line"))
        if lead.get("exposed_mm", 0) > 0:
            out.append(finding("lead_exposed", "improve", lid, f'{lead["exposed_mm"]:.0f} mm runs outside the body'))
        if lead.get("splices", 0) > 0:
            out.append(finding("lead_spliced", "improve", lid, f'{lead["splices"]} splice(s) in the lead'))
        for name, e, pt in zip((lead["from"], lead["to"]), ends, (pts[0], pts[-1])):
            if e and "at" in e[2] and math.dist(e[2]["at"], pt) > 1.0:
                out.append(finding("lead_off_pin", "function", lid, f"the route does not end on {name}"))
    for name, lids in used.items():
        spec = _pin(devices, name)[2]
        if len(lids) > spec.get("max_leads", 1):
            out.append(finding("pin_shared", "function", name, f"{len(lids)} leads on one pin: {', '.join(lids)}"))
    for dev, v in devices.items():
        for pin in v.get("needs", v.get("pins", {})):          # every pin is needed unless "needs" says otherwise
            if f"{dev}.{pin}" not in used:
                kind = _pin(devices, f"{dev}.{pin}")
                power = kind and kinds(kind[2]) & {"power", "gnd"}
                out.append(finding("pin_unconnected", "function", f"{dev}.{pin}",
                                   f"{dev} has no {'power or ground' if power else 'lead'} on {pin}"))
    return out


def fastening(d):
    """A 'held by' table: every part is held by something that leads back to the root part. Touching is not held."""
    out, parts = [], {p["id"]: p for p in d.get("parts", [])}
    if not parts:
        return out
    root = next((i for i, p in parts.items() if p.get("root")), next(iter(parts)))
    anchored, grew = {root}, True
    for i, p in parts.items():
        for h in p.get("held_by", []):
            if h["to"] not in parts:
                out.append(finding("held_by_unknown", "function", i, f'held by {h["to"]}, which is not a part'))
    while grew:
        grew = False
        for i, p in parts.items():
            if i not in anchored and any(h["to"] in anchored for h in p.get("held_by", [])):
                anchored.add(i)
                grew = True
    for i, p in parts.items():
        if i in anchored or p.get("fastener"):
            continue
        if not p.get("held_by"):
            out.append(finding("not_held", "function", i, "nothing holds this part (no screw, bond, press fit, clip or strap)"))
        else:
            out.append(finding("not_anchored", "function", i, f"its fastening never reaches {root}"))
    return out


def parts_list(d, today=None):
    """Real parts first: a bought part has a maker, a link, a price and the date it was checked; a made part has a
    material and a process; a placeholder is counted until it is replaced."""
    out, today = [], today or date.today()
    limit = d.get("requirements", {}).get("mass_limit_g")
    for p in d.get("parts", []):
        i = p["id"]
        if p.get("placeholder"):
            out.append(finding("placeholder", "function", i, "still a stand-in shape, not the real part"))
        if "mass_g" not in p:
            out.append(finding("no_mass", "function" if limit else "improve", i, "no mass given"))
        if p.get("kind") == "bought":
            miss = [k for k in ("maker", "url", "price", "checked") if k not in p]
            if miss:
                out.append(finding("no_source", "improve", i, f"bought part without {', '.join(miss)}"))
            elif (today - date.fromisoformat(p["checked"])).days > STALE_DAYS:
                out.append(finding("price_stale", "improve", i, f'price and stock last checked {p["checked"]}'))
        elif not p.get("fastener"):
            miss = [k for k in ("material", "process") if k not in p]
            if miss:
                out.append(finding("no_process", "improve", i, f"made part without {', '.join(miss)}"))
    return out


def requirements(d):
    """The sheet written before the design: who it is for, what must stay, the limits. A feature is never dropped to
    make a number."""
    out, r = [], d.get("requirements", {})
    if not r.get("for"):
        out.append(finding("no_requirements", "improve", "requirements", "nothing says who or what the design is for"))
    have = {f for p in d.get("parts", []) for f in p.get("features", [])}
    for f in r.get("must_keep", []):
        if f not in have:
            out.append(finding("feature_dropped", "function", f, f"no part provides the required feature '{f}'"))
    s = scorecard(d)
    if r.get("mass_limit_g") is not None and s["mass_g"] > r["mass_limit_g"]:
        out.append(finding("over_mass", "function", "mass", f'{s["mass_g"]:.1f} g against a limit of {r["mass_limit_g"]} g'))
    if r.get("cost_limit") is not None and s["cost"] > r["cost_limit"]:
        out.append(finding("over_cost", "function", "cost", f'{s["cost"]:.2f} against a limit of {r["cost_limit"]}'))
    return out


def scorecard(d):
    """The numbers to report after every revision, so nobody has to ask."""
    parts, leads = d.get("parts", []), d.get("leads", [])
    q = lambda p: p.get("qty", 1)
    joints = {}
    for p in parts:
        for h in p.get("held_by", []):
            joints[h.get("how", "?")] = joints.get(h.get("how", "?"), 0) + h.get("count", 1) * q(p)
    return dict(
        parts=sum(q(p) for p in parts), distinct_parts=len(parts),
        bought=sum(q(p) for p in parts if p.get("kind") == "bought"),
        made=sum(q(p) for p in parts if p.get("kind") != "bought"),
        placeholders=sum(1 for p in parts if p.get("placeholder")),
        mass_g=round(sum(p.get("mass_g", 0) * q(p) for p in parts), 2),
        cost=round(sum(p.get("price", 0) * q(p) for p in parts), 2),
        joints=joints, leads=len(leads), leads_drawn=sum(1 for l in leads if len(l.get("pts") or []) >= 2),
        routes=[dict(id=l.get("id") or f'{l["from"]}>{l["to"]}', route_mm=round(route_mm(l["pts"]) + STRIP_MM, 1),
                     straight_mm=round(math.dist(l["pts"][0], l["pts"][-1]), 1), bought_mm=l.get("bought_mm"))
                for l in leads if len(l.get("pts") or []) >= 2])


def check(d, today=None):
    f = wiring(d) + fastening(d) + parts_list(d, today) + requirements(d)
    return sorted(f, key=lambda x: LEVELS.index(x["level"]))


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print(__doc__)
        return 2
    d = load(argv[0])
    found = check(d)
    for level in LEVELS:
        rows = [f for f in found if f["level"] == level]
        if rows:
            print(f"\n{level.upper()}")
            for f in rows:
                print(f'  {f["code"]:<16} {f["where"]}: {f["msg"]}')
    print("\n" + json.dumps(scorecard(d), indent=1))
    return 1 if any(f["level"] != "improve" for f in found) else 0


if __name__ == "__main__":
    sys.exit(main())
