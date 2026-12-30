"""Design checks that need no geometry: wiring, circuits and links, motors that can be run, fastening, parts list, requirements.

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
SPAN_MM = 100.0         # longest run of a lead between ties: the speed jet's clip rule (a tie mount at least every 100 mm)
BEND_K = 3.0            # a lead's least bend radius, in its own radii, unless it gives bend_r (its wire's data sheet)
MARGIN = 0.95           # a part worked past this share of a rating has no margin left (the speed quad's props: 99.85 %)
STALE_DAYS = 90
EARTH_UT = 50.0         # the Earth's field, roughly, in microtesla
COMPASS_UT = 0.3 * EARTH_UT   # ArduPilot's compassmot: interference under 30 % of the Earth's field is acceptable
OFFSET_UT = 180.0       # ArduPilot's COMPASS_OFFS_MAX (1800 mGauss): a calibration with a bigger offset is refused
# steel in the Earth's field as a sphere: m = 3 V B / mu0, per gram at 7.85 g/cm3 (A m2)
STEEL_AM2_G = 3 * (1 / 7.85e6) * EARTH_UT * 1e-6 / (4e-7 * math.pi)


def load(path):
    d = json.loads(Path(path).read_bytes())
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


def passes(dev):
    """A connector (it has a mate) or a junction (its pins are joined inside) carries circuits through itself."""
    return "mate" in dev or "joins" in dev


def mismatch(fa, a, fb, b):
    """Why pin fa (spec a) may not be joined to pin fb (spec b): (code, level, msg), or None."""
    ka, kb = kinds(a), kinds(b)
    name = lambda ks: "/".join(sorted(ks))
    crossed = ka & CROSSED.keys()
    if {"power", "gnd"} <= (ka | kb) and not ka & kb:
        return "short", "safety", f"{fa} is {name(ka)} and {fb} is {name(kb)}: a short circuit"
    if crossed:
        want = {CROSSED[k] for k in crossed}
        if not want & kb:
            return "uart_not_crossed", "function", f"{fa} ({name(crossed)}) must go to the other side's {name(want)}, not {name(kb)}"
    elif not ka & kb:
        return "pin_mismatch", "function", f"{fa} is {name(ka)} but {fb} is {name(kb)}"
    elif "volts" in a and "volts" in b and a["volts"] != b["volts"]:
        return "pin_mismatch", "safety", f'{fa} is {a["volts"]} V but {fb} is {b["volts"]} V'
    return None


def _along(pts, q):
    """How far along the route (mm, straight runs) the point nearest q lies."""
    best, run = (math.inf, 0.0), 0.0
    for a, b in zip(pts, pts[1:]):
        ab = [b[i] - a[i] for i in range(3)]
        n2 = sum(x * x for x in ab)
        t = 0.0 if n2 == 0 else max(0.0, min(1.0, sum((q[i] - a[i]) * ab[i] for i in range(3)) / n2))
        gap = math.dist([a[i] + t * ab[i] for i in range(3)], q)
        if gap < best[0]:
            best = (gap, run + t * math.sqrt(n2))
        run += math.sqrt(n2)
    return best[1]


def free_span(pts, ties):
    """The longest run of the lead (mm) between its ends and its ties."""
    at = sorted([0.0, _along(pts, pts[-1])] + [_along(pts, t) for t in ties])
    return max(b - a for a, b in zip(at, at[1:]))


def _inner(pts, step=0.5, end=3.0):
    """Points every step mm along a route, but for its first and last end mm (where it meets a pad, a plug or a splice)."""
    total, run, out = sum(math.dist(a, b) for a, b in zip(pts, pts[1:])), 0.0, []
    for a, b in zip(pts, pts[1:]):
        L = math.dist(a, b)
        n = max(1, math.ceil(L / step))
        out += [[a[i] + (b[i] - a[i]) * k / n for i in range(3)] for k in range(n) if end < run + L * k / n < total - end]
        run += L
    return out


def crossings(d):
    """Leads may lie side by side, not run through each other: a centreline inside the other lead is a fault (the speed
    jet's audit lists such pairs). A lead in a sleeve or conduit names it in `through`. Only leads with a radius `r`."""
    leads = [l for l in d.get("leads", []) if l.get("r") and len(l.get("pts") or []) > 1]
    cell = 2 * max((l["r"] for l in leads), default=1.0)
    grid = {}
    for k, l in enumerate(leads):
        for p in _inner(l["pts"]):
            grid.setdefault(tuple(math.floor(c / cell) for c in p), []).append((k, p))
    hit = {}
    for (x, y, z), items in grid.items():
        near = [q for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1) for q in grid.get((x + dx, y + dy, z + dz), [])]
        for i, p in items:
            for j, q in near:
                a, b = leads[i], leads[j]
                if j > i and (i, j) not in hit and b["id"] not in a.get("through", []) and a["id"] not in b.get("through", []) \
                        and math.dist(p, q) < max(a["r"], b["r"]):
                    hit[i, j] = p
    return [finding("leads_cross", "function", f'{leads[i]["id"]}+{leads[j]["id"]}',
                    f'{leads[i]["id"]} and {leads[j]["id"]} run through each other at ({", ".join(f"{c:.0f}" for c in p)}); '
                    "route one round the other, or list it in the other's through if it is sleeved in it")
            for (i, j), p in sorted(hit.items())]


def wiring(d):
    """Every lead pin by pin, then every route. A clash check alone passes a GPS with no power."""
    out, devices, used = [], d.get("devices", {}), {}
    span = d.get("requirements", {}).get("max_free_span_mm", SPAN_MM)
    ids = {f'lead:{l["id"]}' for l in d.get("leads", []) if l.get("id")}
    for lead in d.get("leads", []):
        lid = lead.get("id") or f'{lead["from"]}>{lead["to"]}'
        ends = [_pin(devices, lead["from"]), _pin(devices, lead["to"])]
        for name, e in zip((lead["from"], lead["to"]), ends):
            if e is not None:
                used.setdefault(name, []).append(lid)
            elif name not in ids:                      # "lead:<id>": spliced onto that lead, a branch off a bundle
                out.append(finding("pin_unknown", "function", lid, f"{name} is not a pin on any device"))
        if None not in ends and not any(passes(devices[e[0]]) for e in ends):   # through a plug: circuits() judges
            bad = mismatch(lead["from"], ends[0][2], lead["to"], ends[1][2])
            if bad:
                out.append(finding(bad[0], bad[1], lid, bad[2]))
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
        bend = lead.get("bend_r", BEND_K * lead["r"] if "r" in lead else 0)
        short = tight_straights(pts, bend) if bend else 0
        if short:
            out.append(finding("bend_too_tight", "function", lid,
                               f"{short} of {len(pts) - 1} straights are too short to turn their corners at a {bend:.1f} mm bend"))
        if lead.get("exposed_mm", 0) > 0:
            out.append(finding("lead_exposed", "improve", lid, f'{lead["exposed_mm"]:.0f} mm runs outside the body'))
        if lead.get("splices", 0) > 0:
            out.append(finding("lead_spliced", "improve", lid, f'{lead["splices"]} splice(s) in the lead'))
        hang = free_span(pts, lead.get("ties", []))
        if hang > span:
            out.append(finding("lead_unsupported", "function", lid,
                               f"{hang:.0f} mm of it hangs between ties ({span:.0f} mm allowed): add a tie point"))
        for name, e, pt in zip((lead["from"], lead["to"]), ends, (pts[0], pts[-1])):
            if e and "at" in e[2] and math.dist(e[2]["at"], pt) > 1.0:
                out.append(finding("lead_off_pin", "function", lid, f"the route does not end on {name}"))
    for name, lids in used.items():
        spec = _pin(devices, name)[2]
        if len(lids) > spec.get("max_leads", 1):
            out.append(finding("pin_shared", "function", name, f"{len(lids)} leads on one pin: {', '.join(lids)}"))
    for dev, v in devices.items():
        need = v.get("needs", [] if passes(v) else v.get("pins", {}))   # every pin unless "needs" says; a plug's are spare
        for pin in need:
            if f"{dev}.{pin}" not in used:
                kind = _pin(devices, f"{dev}.{pin}")
                power = kind and kinds(kind[2]) & {"power", "gnd"}
                out.append(finding("pin_unconnected", "function", f"{dev}.{pin}",
                                   f"{dev} has no {'power or ground' if power else 'lead'} on {pin}"))
        if v.get("unverified"):                        # from the board's schematic (kicad.board_device)
            out.append(finding("pins_unverified", "function", dev, f'{len(v["unverified"])} part(s) whose pin numbers are '
                               f'not the datasheet\'s: {", ".join(v["unverified"])}; redraw them before layout'))
    return out


def nets(d):
    """Circuits as sets of pins: joined by leads, a connector's pin to the same pin on its mate, and a junction's
    joined pins (a bus block, a harness board's traces)."""
    devices, up = d.get("devices", {}), {}

    def top(x):
        while up[x] != x:
            x = up[x]
        return x

    def join(a, b):
        for x in (a, b):
            up.setdefault(x, x)
        up[top(a)] = top(b)

    for dev, v in devices.items():
        for pin in v.get("pins", {}):
            up.setdefault(f"{dev}.{pin}", f"{dev}.{pin}")
            if pin in devices.get(v.get("mate"), {}).get("pins", {}):
                join(f"{dev}.{pin}", f'{v["mate"]}.{pin}')
        for group in v.get("joins", []):
            for pin in group[1:]:
                join(f"{dev}.{group[0]}", f"{dev}.{pin}")
    spliced = {e for l in d.get("leads", []) for e in (l["from"], l["to"]) if e.startswith("lead:")}
    for lead in d.get("leads", []):
        join(lead["from"], lead["to"])
        if f'lead:{lead.get("id")}' in spliced:        # a branch spliced onto this lead joins its circuit
            join(lead["from"], f'lead:{lead["id"]}')
    groups = {}
    for x in up:
        groups.setdefault(top(x), set()).add(x)
    return list(groups.values())


def circuits(d):
    """Through plugs and junctions: each circuit's end pins must suit each other as one lead's would (a plug wired
    pin 1 to pin 2 on one side crosses the polarity), and every link the design names must be carried by a circuit."""
    out, devices = [], d.get("devices", {})
    dev_of = lambda x: x.partition(".")[0]
    groups = nets(d)
    for g in groups:
        via = sorted(x for x in g if x.startswith("lead:") or passes(devices.get(dev_of(x), {})))
        ends = [(x, _pin(devices, x)) for x in sorted(g) if x not in via]
        ends = [(x, e[2]) for x, e in ends if e]
        if not via or len(ends) < 2:
            continue
        for fb, b in ends[1:]:
            bad = mismatch(ends[0][0], ends[0][1], fb, b)
            if bad:
                out.append(finding(bad[0], bad[1], f"{ends[0][0]}~{fb}", f'{bad[2]} (through {", ".join(via)})'))

    def pins_of(x):                                    # a device stands for its pins other than ground
        if "." in x:
            return {x}
        return {f"{x}.{p}" for p in devices.get(x, {}).get("pins", {}) if kinds(_pin(devices, f"{x}.{p}")[2]) != {"gnd"}}

    for ln in d.get("links", []):
        a, b = ([x] if isinstance(x, str) else x for x in (ln["from"], ln["to"]))
        lost = [x for x in a + b if dev_of(x) not in devices]
        if lost:
            out.append(finding("link_part_missing", "function", ln["id"], f'{", ".join(lost)} is not in the design'))
            continue
        src, dst = set().union(*map(pins_of, a)), set().union(*map(pins_of, b))
        reach = set().union(*(g for g in groups if g & src)) - src
        if reach & dst:
            continue
        far = sorted({dev_of(x) for x in reach if dev_of(x) in devices and not passes(devices[dev_of(x)])})
        wrong = sorted(x for x in reach if dev_of(x) in set(b))          # the right part, the wrong pin
        what = f'{ln["what"]}: ' if ln.get("what") else ""
        out.append(finding("link_missing", "function", ln["id"], what + (
            f"it lands on {', '.join(wrong)} instead" if wrong else
            f"its leads reach only {', '.join(far)}" if far else
            f"its leads end at {', '.join(sorted({dev_of(x) for x in reach}))}" if reach else "nothing is wired to it")))
    return out


MOTOR = {"motor", "motors", "servo", "winding", "outrunner", "bldc", "gearmotor", "actuator"}
NOT_MOTOR = {"mount", "mounts", "screw", "screws", "bolt", "bolts", "nut", "plate", "housing", "bracket", "cover", "lid", "cap", "lead", "leads", "wire", "wires", "shaft", "bell", "magnet",
             "magnets", "ring", "stator", "controller", "driver", "drive", "board", "esc", "tape", "pad", "clip", "arm", "adapter", "spacer", "bearing", "horn", "fan", "base", "tie", "guard"}


def drives(d):
    """Every motor can be powered and controlled: it is on the wiring list, its phases reach one controller, and that has a
    supply and something that tells it what to do. A whole motor was once designed, drawn and shown with no way to run it."""
    out, devices = [], d.get("devices", {})
    pins = {dev: {p: _pin(devices, f"{dev}.{p}")[2] for p in v.get("pins", {})} for dev, v in devices.items() if not passes(v)}
    having = lambda dev, kind: [p for p, spec in pins[dev].items() if kind in kinds(spec)]
    # -- parts that are motors and no device stands for
    wired = {v.get("part", k) for k, v in devices.items()} | set(devices)
    words = lambda p: set(f'{p["id"]} {p.get("name", "")}'.lower().replace("_", " ").replace("-", " ").replace(",", " ").split())
    for p in d.get("parts", []):
        w = {x.rstrip("0123456789") for x in words(p)}
        if (p.get("role") == "motor" or w & MOTOR and not w & NOT_MOTOR) and not p.get("fastener") and p["id"] not in wired:
            out.append(finding("motor_not_wired", "function", p["id"], "nothing powers or controls this motor: give it a device with its pins, a controller that carries its volts and amps, "
                               "a supply, and a command from the board that runs the machine"))
    # -- brushless motors: phases to one controller, and that to a supply and a command
    net = {}
    for g in nets(d):
        real = {x for x in g if x.partition(".")[0] in pins}
        for x in real: net[x] = real
    others = lambda dev, p: {x.partition(".")[0] for x in net.get(f"{dev}.{p}", ())} - {dev}
    motors = [k for k in pins if len(having(k, "phase")) > 1 and not having(k, "power")]
    runs = {k for k in pins if having(k, "phase") and having(k, "power")}
    for m in motors:
        reach = [others(m, p) & runs for p in having(m, "phase")]
        if not set.intersection(*reach):
            out.append(finding("motor_no_controller", "function", m, "its phases do not all reach one controller (a device with phase and power pins), so nothing can turn it"))
    for c in sorted(runs):
        need = devices[c].get("needs", pins[c])
        said = lambda ps: any(p in need and f"{c}.{p}" in net and not others(c, p) for p in ps)          # wiring() reports an empty pin it needs
        power, rest = having(c, "power"), [p for p, spec in pins[c].items() if not kinds(spec) & {"phase", "power", "gnd"}]
        if not any(others(c, p) for p in power) and not said(power):
            out.append(finding("motor_no_supply", "function", c, "no supply reaches this controller's power pins"))
        if not any(others(c, p) for p in rest) and not said(rest):
            out.append(finding("motor_no_command", "function", c, "nothing tells this controller what to do: wire its command pins (PWM, CAN, UART...) to the board that runs the machine"))
    return out


def stacks(d):
    """Tolerance stacks (the Scout's latch): each gap from its dimensions, as drawn, at root-sum-square and worst case."""
    out = []
    for s in d.get("stacks", []):
        nom = sum(x.get("sign", 1) * x["nom"] for x in s["dims"])
        rss = math.sqrt(sum(x["tol"] ** 2 for x in s["dims"]))
        worst = sum(x["tol"] for x in s["dims"])
        what = f'{s["what"]}: ' if s.get("what") else ""
        for key, sign in (("min", -1), ("max", 1)):
            if key not in s:
                continue
            past = lambda v: v < s[key] if sign < 0 else v > s[key]
            say = f'{"under" if sign < 0 else "over"} {s[key]:g}'
            if past(nom):
                out.append(finding("stack_fails", "function", s["id"], f"{what}{nom:.3f} as drawn, {say}"))
            elif past(nom + sign * rss):
                out.append(finding("stack_fails", "function", s["id"],
                                   f"{what}{nom:.3f} ± {rss:.3f} (root-sum-square) goes {say}: expect rejects"))
            elif past(nom + sign * worst):
                out.append(finding("stack_worst_case", "improve", s["id"],
                                   f"{what}only the worst case ({nom + sign * worst:.3f}) goes {say}"))
    return out


def _segment_ut(a, b, p, amps):
    """The field (microtesla, a vector) at p from a straight current from a to b (mm): Biot-Savart for a segment."""
    r1 = [a[i] - p[i] for i in range(3)]
    r2 = [b[i] - p[i] for i in range(3)]
    n1, n2 = math.dist(a, p), math.dist(b, p)
    dot = sum(r1[i] * r2[i] for i in range(3))
    den = n1 * n2 * (n1 * n2 + dot)
    if den < 1e-9:
        return [0.0, 0.0, 0.0]
    cross = [r1[1] * r2[2] - r1[2] * r2[1], r1[2] * r2[0] - r1[0] * r2[2], r1[0] * r2[1] - r1[1] * r2[0]]
    k = 100.0 * amps * (n1 + n2) / den               # mu0/4pi = 1e-7 T m/A, lengths in mm, out in uT
    return [k * c for c in cross]


def compass(d):
    """What swings the field at each compass in flight (the Scout's S6): the leads' currents at full load (a lead's
    `amps` flow from its `from` to its `to`, so a pair laid side by side cancels), magnets that move, and steel that
    moves (folding arms' pins and plates). Magnets fixed to the frame are calibrated out, up to ArduPilot's offset limit.
    Magnets and steel are taken on their worst axis."""
    out, limit = [], d.get("requirements", {}).get("compass_limit_ut", COMPASS_UT)
    # shortcut: steel as a sphere; a pin or plate long along the field magnetises several times more: model it then
    moment = lambda p: p.get("magnet_am2") or (STEEL_AM2_G * p.get("mass_g", 0) * p.get("qty", 1) if p.get("steel") else 0)
    for dev, v in d.get("devices", {}).items():
        if not v.get("compass") or "at" not in v:
            continue
        total, each = [0.0, 0.0, 0.0], []
        for lead in d.get("leads", []):
            pts = lead.get("pts") or []
            if not lead.get("amps") or len(pts) < 2:
                continue
            b = [0.0, 0.0, 0.0]
            for p, q in zip(pts, pts[1:]):
                b = [x + y for x, y in zip(b, _segment_ut(p, q, v["at"], lead["amps"]))]
            total = [x + y for x, y in zip(total, b)]
            each.append((math.hypot(*b), lead.get("id", "?")))
        moving, fixed = [], []
        for p in d.get("parts", []):
            gap = math.dist(p["at"], v["at"]) if "at" in p else 0.0
            if gap and moment(p) and (p.get("magnet_am2") or p.get("moves")):        # fixed steel calibrates out
                b = 2e8 * moment(p) / gap ** 3                # on its axis: 2 (mu0/4pi) m / r^3, mm in, uT out
                (moving if p.get("moves") else fixed).append((b, p["id"]))
        field = math.hypot(*total) + sum(b for b, _ in moving)
        if field > limit:
            worst = ", ".join(f"{i} {x:.1f}" for x, i in sorted(each + moving, reverse=True)[:3])
            out.append(finding("compass_interference", "function", dev,
                               f"{field:.1f} uT swings at full current and as parts move ({limit:g} allowed; the Earth's "
                               f"is about {EARTH_UT:g}); most from {worst}: lay each lead beside its return, twist them, "
                               f"move the magnets and steel, or move the compass"))
        if sum(b for b, _ in fixed) > OFFSET_UT:
            out.append(finding("compass_offset", "function", dev,
                               f'{sum(b for b, _ in fixed):.0f} uT from fixed magnets ({", ".join(i for _, i in fixed)}): '
                               f"calibration refuses an offset over {OFFSET_UT:g} uT"))
    return out


def fastening(d):
    """A 'held by' table: every part is joined, through its joints, back to the root part. A joint holds both its parts,
    whichever one lists it; a screw joins what it goes into. Touching is not held."""
    out, parts = [], {p["id"]: p for p in d.get("parts", [])}
    if not parts:
        return out
    root = next((i for i, p in parts.items() if p.get("root")), next(iter(parts)))
    joined = {i: set() for i in parts}
    for i, p in parts.items():
        for h in p.get("held_by", []):
            if h["to"] not in parts:
                out.append(finding("held_by_unknown", "function", i, f'held by {h["to"]}, which is not a part'))
        for t in [h["to"] for h in p.get("held_by", [])] + (p.get("into", []) if p.get("fastener") else []):
            if t in parts:
                joined[i].add(t)
                joined[t].add(i)
    anchored, todo = {root}, [root]
    while todo:
        for t in joined[todo.pop()] - anchored:
            anchored.add(t)
            todo.append(t)
    for i, p in parts.items():
        if i in anchored or p.get("fastener"):
            continue
        if not joined[i]:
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
            if p.get("radio") and not p.get("cert"):
                out.append(finding("radio_uncertified", "function", i, "a radio with no certification on the list (FCC ID, "
                                   "ISED number): a product needs a certified module with an antenna on its grant"))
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


def tight_straights(pts, r):
    """How many straights of a route are too short for the bends at their two ends: a corner turning by t needs
    r * tan(t / 2) of straight on each side of it (the speed quad's phase wires, 4 or 5 of 9 a run)."""
    seg = [[b[i] - a[i] for i in range(3)] for a, b in zip(pts, pts[1:])]
    ln = [math.sqrt(sum(x * x for x in v)) for v in seg]
    need = [0.0] * (len(pts))
    for k in range(1, len(pts) - 1):
        if ln[k - 1] and ln[k]:
            c = sum(x * y for x, y in zip(seg[k - 1], seg[k])) / (ln[k - 1] * ln[k])
            turn = math.acos(max(-1.0, min(1.0, c)))
            if turn > math.radians(1):                 # (a sampled curve's small steps add up the same way)
                need[k] = r * math.tan(min(turn, math.radians(179)) / 2)
    return sum(1 for k in range(len(seg)) if need[k] + need[k + 1] > ln[k] + 1e-6)


def ratings(d):
    """Every rating against the worst the part sees: a part's `ratings` (volts, amps, rpm, temp_c...: a number, or
    {max, peak, source, verified}) and its `worst` (a number, or {value, source}). Worst at full charge, in a dive,
    accelerating: not the nominal."""
    out = []
    for p in list(d.get("parts", [])) + [dict(v, id=k) for k, v in d.get("devices", {}).items() if "ratings" in v or "worst" in v]:
        r, w = p.get("ratings", {}), p.get("worst", {})
        spec = {q: v if isinstance(v, dict) else dict(max=v) for q, v in r.items()}
        for q, v in spec.items():
            if v.get("verified") is False:
                out.append(finding("rating_unverified", "function", p["id"],
                                   f'its {q} rating of {v["max"]:g} is not confirmed' + (f': {v["note"]}' if v.get("note") else "")))
        for q, val in w.items():
            x = val["value"] if isinstance(val, dict) else val
            src = f' ({val["source"]})' if isinstance(val, dict) and val.get("source") else ""
            if q not in spec:
                out.append(finding("rating_missing", "function", p["id"], f"it sees {x:g} {q}{src} but has no {q} rating"))
                continue
            mx = spec[q]["max"]
            peak = f', {spec[q]["peak"]:g} peak' if spec[q].get("peak") else ""
            if x > mx * (1 + 1e-9):                       # (12 x 4.2 is 50.400000000000006)
                out.append(finding("rating_exceeded", "function", p["id"],
                                   f"{x:g} {q}{src} against its {mx:g} rating{peak}: {100 * x / mx:.0f} %"))
            elif x >= MARGIN * mx:
                out.append(finding("rating_no_margin", "function", p["id"],
                                   f"{x:g} {q}{src} is {100 * x / mx:.2f} % of its {mx:g} rating"))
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
        materials=len({p["material"] for p in parts if p.get("material")}),
        processes=len({p["process"] for p in parts if p.get("process")}),
        joints=joints, leads=len(leads), leads_drawn=sum(1 for l in leads if len(l.get("pts") or []) >= 2),
        routes=[dict(id=l.get("id") or f'{l["from"]}>{l["to"]}', route_mm=round(route_mm(l["pts"]) + STRIP_MM, 1),
                     straight_mm=round(math.dist(l["pts"][0], l["pts"][-1]), 1), bought_mm=l.get("bought_mm"))
                for l in leads if len(l.get("pts") or []) >= 2])


def check(d, today=None):
    f = wiring(d) + crossings(d) + circuits(d) + drives(d) + compass(d) + stacks(d) + ratings(d) + fastening(d) + parts_list(d, today) + requirements(d)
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
