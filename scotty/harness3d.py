"""What a routed harness is made of, from one description for Blender and for CAD: each lead's conductors packed as they
really pack, twisted at the lay a harness is made at and fanned out into their plug's pins; the plugs at their makers'
sizes; the ties on their feet. Plain numpy: imported by harness.py (under uv) and by blender_harness.py (in Blender)."""
from __future__ import annotations

import math
from functools import lru_cache

LAY = 12.0               # a bundle's lay, in its own diameters (NASA-STD-8739.4: 8 to 16)
SLEEVED = 4              # a lead of this many conductors or more wears a braided sleeve (see sleeved)
SLEEVE = 0.35            # mm: an expandable braid's wall (est)
COLOURS = ("red", "black", "yellow", "white", "blue", "green", "orange", "grey", "brown", "violet")


def sleeved(l, cs):
    """Whether it wears a braid: as it says, else a lead of four conductors and up that no conduit or slot holds."""
    return bool(l["sleeve"]) if "sleeve" in l else len(cs) >= SLEEVED and not l.get("held_along")


def unit(v):
    import numpy as np
    n = float(np.linalg.norm(v))
    return np.asarray(v, float) / n if n > 1e-9 else np.zeros(3)


def cores(l, wires):
    """A lead's conductors, one by one: wire, diameter, colour. A lead that only names its `wire` is one of them."""
    out = []
    for c in l.get("cores") or ([dict(wire=l["wire"], colour=l.get("colour"))] if l.get("wire") else []):
        w = wires.get(c.get("wire"), {})
        od = float(c.get("od_mm") or w.get("od_mm") or 2 * l.get("r", 0.4))
        col = c.get("colour")
        col = [col] if isinstance(col, str) else col or []
        for k in range(int(c.get("n", 1))):
            out.append(dict(wire=c.get("wire"), od=od, colour=col[k % len(col)] if col else None, insulation=c.get("insulation") or w.get("insulation") or "pvc",
                            kind=c.get("kind") or w.get("kind", "signal")))
    for k, c in enumerate(out):                                  # no colour given: the pair red and black, then the rest
        c["colour"] = c["colour"] or ("black" if c["kind"] == "coax" else COLOURS[k % len(COLOURS)])
    return out


def pack(ods):
    """Where round wires sit in a bundle pulled tight: their centres (mm) and the circle round them all."""
    p, d = _pack(tuple(round(float(v), 3) for v in ods))
    return p.copy(), d


@lru_cache(maxsize=None)
def _pack(ods):
    """The smallest circle found from 24 starts: wires held in a ring that closes 1 % at a time, pushed off one another."""
    import numpy as np
    r = np.array(ods) / 2
    n = len(r)
    if n == 1:
        return np.zeros((1, 2)), 2 * r[0]
    rng, best = np.random.default_rng(1), (None, math.inf)
    still = 1 - np.eye(n)
    for k in range(24 if n < 12 else 6):
        p = rng.normal(size=(n, 2)) * r.sum() / n ** 0.5
        R = min(1.35 * float((r ** 2).sum()) ** 0.5 + r.max() * 0.5, best[1])
        while True:
            q = p
            for _ in range(400):
                v = q[:, None] - q[None]
                d = np.linalg.norm(v, axis=2) + np.eye(n)
                over = np.maximum(r[:, None] + r[None] - d, 0) * still
                far = np.linalg.norm(q, axis=1)
                out = np.maximum(far + r - R, 0)
                if over.max() < 2e-3 * r.min() and out.max() < 2e-3 * r.min():
                    break
                q = q + (v / d[..., None] * over[..., None] * 0.5).sum(1) - q / np.maximum(far, 1e-9)[:, None] * out[:, None]
            else:
                break
            p, best = q, min(best, (q, R), key=lambda t: t[1])
            R *= 0.99
    return best[0], 2 * float((np.linalg.norm(best[0], axis=1) + r).max())


def frames(p):
    """Two directions square to the curve at each point, carried along it without twisting."""
    import numpy as np
    t = np.gradient(p, axis=0)
    t /= np.maximum(np.linalg.norm(t, axis=1), 1e-9)[:, None]
    u = np.zeros_like(p)
    k = np.eye(3)[np.abs(t[0]).argmin()]
    u[0] = unit(k - t[0] * (k @ t[0]))
    for i in range(1, len(p)):
        u[i] = unit(u[i - 1] - t[i] * (u[i - 1] @ t[i]))
    return t, u, np.cross(t, u)


def resample(pts, step):
    import numpy as np
    p = np.asarray(pts, float)
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    n = max(2, int(math.ceil(s[-1] / step)) + 1)
    return np.stack([np.interp(np.linspace(0, s[-1], n), s, p[:, k]) for k in range(3)], 1)


def width(c, n):
    b = c["plug"]["W_mm"]
    return b["base"] + b["per_pin"] * n


def out_by(c):
    """How far a mated plug stands out of its device: past the header its board carries, else its whole length."""
    mate = c.get("mate") or c.get("header")
    if c.get("mated_L_mm") and mate:
        return max(1.5, c["mated_L_mm"] - mate["L_mm"])
    return float(c["plug"]["L_mm"])


def plug_tris(q):
    """A plug's body as a closed box (for clearances): its faces as triangles."""
    import numpy as np
    z, w = np.array(q["dir"], float), np.array(q["wide"], float)
    h = np.cross(z, w)
    L, W, H = q["size"]
    c = np.array(q["face"], float)
    v = np.array([c + z * (L if k & 1 else 0) + w * W * (0.5 if k & 2 else -0.5) + h * H * (0.5 if k & 4 else -0.5) for k in range(8)])
    f = [(0, 2, 6, 4), (1, 5, 7, 3), (0, 4, 5, 1), (2, 3, 7, 6), (0, 1, 3, 2), (4, 6, 7, 5)]
    return np.array([[v[a], v[b], v[c]] for q4 in f for a, b, c in (q4[:3], (q4[0], q4[2], q4[3]))])


def describe(d, wires):
    """The harness as things to draw: {leads: [{id, conductors: [{pts, od, ...}], sleeve}], plugs, ties}."""
    import numpy as np
    out = dict(leads=[], plugs=d.get("harness", {}).get("plugs", []), ties=[])
    at = {(q["lead"], q["end"], q["pin"]): q for q in _pins(out["plugs"])}
    for l in d.get("leads", []):
        if len(l.get("pts") or []) < 2:
            continue
        i, cs, r = l.get("id") or f'{l["from"]}>{l["to"]}', cores(l, wires), float(l.get("r", 0.4))
        p = resample(l["pts"], max(0.4, min(1.0, r)))
        s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
        if not cs:                                               # nothing says what is in it: one plain tube, as drawn
            out["leads"].append(dict(id=i, r=r, pts=p.round(3).tolist(), conductors=[], sleeve=None, unknown=True))
            continue
        xy, od = pack([c["od"] for c in cs])
        sleeve = l.get("sleeve") if isinstance(l.get("sleeve"), str) else "braid" if sleeved(l, cs) else None
        room = r - (SLEEVE if sleeve == "braid" else 0)
        xy = xy * min(1.0, 2 * room / od)                        # (a lead drawn thinner than its wires is a fault: harness.py says so)
        _, u, v = frames(p)
        turn = 2 * math.pi * s / (LAY * max(od, 1.0)) if len(cs) > 1 else np.zeros(len(p))
        cut = {"from": 0.0, "to": 0.0}
        lines = []
        for k, c in enumerate(cs):
            a = turn + (math.atan2(xy[k][1], xy[k][0]) if len(cs) > 1 else 0)
            q = p + float(np.hypot(*xy[k])) * (np.cos(a)[:, None] * u + np.sin(a)[:, None] * v)
            for end, way in (("from", s), ("to", s[-1] - s)):
                pin = at.get((i, end, k))
                if pin is None:
                    continue
                fan = min(max(6.0, 2.5 * pin["spread"]), 0.4 * s[-1])
                cut[end] = max(cut[end], fan if len(cs) > 1 else 0.0)
                w = np.clip(1 - way / fan, 0, 1)
                w = (w * w * (3 - 2 * w))[:, None]
                q = q * (1 - w) + (p + np.array(pin["off"])) * w
            lines.append(dict(pts=q.round(3).tolist(), od=c["od"], colour=c["colour"], insulation=c["insulation"], kind=c["kind"], wire=c["wire"]))
        e = dict(id=i, r=r, pts=p.round(3).tolist(), conductors=lines, sleeve=sleeve)
        g = [wires.get(c["wire"], {}).get("g_per_m") for c in cs]
        if all(g):
            e["mass_g"] = round(sum(g) * s[-1] / 1000, 2)
        if sleeve:
            on = (s >= cut["from"] * 0.9) & (s <= s[-1] - cut["to"] * 0.9)
            e["sleeve_pts"] = p[on].round(3).tolist()
        out["leads"].append(e)
        for t in l.get("tied", []):
            out["ties"].append(dict(t, lead=i, r=r))
    both = {}
    for t in out["ties"]:                                        # a shared tie goes round both leads
        if t.get("shared_with"):
            both.setdefault(t["shared_with"], []).append(t)
    for t in out["ties"]:
        t["round"] = [dict(at=t["at"], r=t["r"])] + [dict(at=q["at"], r=q["r"]) for q in both.get(t["id"], [])]
    out["ties"] = [t for t in out["ties"] if not t.get("shared_with")]
    return out


def _pins(plugs):
    import numpy as np
    for q in plugs:
        n = len(q["pins"])
        for k, (lead, end, core) in enumerate(q["pins"]):
            x = (k - (n - 1) / 2) * (q["pitch"] or 0)
            yield dict(lead=lead, end=end, pin=core, spread=abs(q["pitch"] or 0) * (n - 1) / 2,
                       off=(np.array(q["wide"]) * x + np.array(q["back"]) - np.array(q["ends"][f"{lead}.{end}"])).tolist())
