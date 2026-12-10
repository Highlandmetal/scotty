"""G-code out (posts for Grbl, LinuxCNC and a Fanuc-style control a Haas runs) and G-code in (a reader that turns a
program back into moves, canned drill cycles expanded, for the verification). Pure Python; millimetres.

A program here is a dict: name, header (comment lines), clear (the rapid plane, mm above Z0), tools [{n, kind, d,
flutes, lcf, stick, desc, s, f, ...}], ops [{name, tool (its n), s, coolant (flood, mist or off), and moves [[0 or 1,
x, y, z, feed]] or cycle {g: 81, 83 or 73, pts [[x, y]], r, z, q, f}}].
"""
from __future__ import annotations

import math
import re

POSTS = ("grbl", "linuxcnc", "fanuc")
ALIASES = {"haas": "fanuc", "fanuc": "fanuc", "grbl": "grbl", "linuxcnc": "linuxcnc"}
EXT = {"grbl": ".nc", "linuxcnc": ".ngc", "fanuc": ".nc"}
COOLANT = {"flood": "M8", "mist": "M7", "off": None}
PECK_BACK = 0.5          # G83 comes back down to this far above the last peck; G73 backs off this far (Fanuc 5114/5115)


def num(v, fanuc=False):
    """A word's value to 0.001 mm; a Fanuc reads a value with no point as thousandths, so it always gets one."""
    s = f"{v:.3f}".rstrip("0").rstrip(".")
    s = "0" if s in ("-0", "") else s
    return s + "." if fanuc and "." not in s else s


def emit(prog: dict, post: str) -> str:
    post = ALIASES.get(post)
    if not post:
        raise ValueError(f"post: one of {', '.join(POSTS)} (haas is fanuc)")
    fan, grbl = post == "fanuc", post == "grbl"
    n = lambda v: num(v, fan)
    cmt = (lambda t: f"({re.sub(r'[()]', '', t).upper()})") if fan else (lambda t: f"({re.sub(r'[()]', '', t)})")
    tools = {t["n"]: t for t in prog["tools"]}
    clear = prog["clear"]
    out = []
    if not grbl:
        out.append("%")
    if fan:
        out.append(f"O{prog.get('number', 1000):05d} {cmt(prog['name'][:40])}")
    else:
        out.append(cmt(prog["name"]))
    out += [cmt(h) for h in prog.get("header", [])]
    for t in prog["tools"]:
        fl = "" if re.search(r"flute|insert", t["desc"], re.I) else f", {t['flutes']} FL"
        out.append(cmt(f"T{t['n']} {t['desc']}{fl}, FLUTE LEN {t['lcf']:g}, STICK-OUT {t['stick']:g}, S{t['s']} F{t['f']:g}"))
    if fan:
        out += ["G21", "G17 G40 G49 G80 G90 G94", "G91 G28 Z0.", "G90"]
    elif grbl:
        out += ["G21 G90 G94 G17", "G54"]
    else:
        out += ["G21 G17 G40 G49 G80 G90 G94 G64 P0.01", "G54"]

    def home():
        return ["G91 G28 Z0.", "G90"] if fan else ["G53 G0 Z0"] if post == "linuxcnc" else [f"G0 Z{n(clear)}"]

    cur = None
    for op in prog["ops"]:
        t = tools[op["tool"]]
        first = op["moves"][0][1:3] if op.get("moves") else op["cycle"]["pts"][0]
        out.append(cmt(op["name"]))
        if op["tool"] != cur:
            if cur is not None:
                out += ["M5", "M9"] + home()
            if fan:
                out += [f"T{t['n']} M06", f"G00 G90 G54 X{n(first[0])} Y{n(first[1])} S{t['s'] if op.get('s') is None else op['s']} M03",
                        f"G43 H{t['n']:02d} Z{n(clear)}" + (f" M0{COOLANT[op['coolant']][1:]}" if COOLANT[op["coolant"]] else "")]
            elif grbl:
                # Grbl has no tool changer: it stops for the operator, who loads the tool and sets Z0 again
                out += [f"T{t['n']}", f"M0 (load T{t['n']} {re.sub(r'[()]', '', t['desc'])}, stick-out {t['stick']:g}, then set Z0 on the stock top)" if cur is not None
                        else f"(T{t['n']} in the spindle, Z0 on the stock top)",
                        f"S{op.get('s') or t['s']} M3", "G4 P2", f"G0 Z{n(clear)}", f"G0 X{n(first[0])} Y{n(first[1])}"]
                if COOLANT[op["coolant"]]:
                    out.append(COOLANT[op["coolant"]])
            else:
                out += [f"T{t['n']} M6", f"G43 H{t['n']}", f"S{op.get('s') or t['s']} M3", f"G0 Z{n(clear)}",
                        f"G0 X{n(first[0])} Y{n(first[1])}"]
                if COOLANT[op["coolant"]]:
                    out.append(COOLANT[op["coolant"]])
            cur = op["tool"]
        elif op.get("s") and op["s"] != t["s"]:
            out.append(f"S{op['s']} M3")
        if op.get("moves"):
            out += moves(op["moves"], n, fan)
        else:
            out += cycle(op["cycle"], n, post, clear)
    out += ["M5", "M9"] + home()
    if fan:
        out += ["G91 G28 Y0.", "G90", "M30", "%"]
    else:
        out += ["M30" if grbl else "M2"] + ([] if grbl else ["%"])
    return "\n".join(out) + "\n"


def moves(ms, n, fan):
    out, g, f, at = [], None, None, [None, None, None]
    for k, x, y, z, feed in ms:
        words = [w + n(v) for w, v, a in zip("XYZ", (x, y, z), at) if a is None or abs(v - a) > 5e-4]
        if not words:
            continue
        at = [x, y, z]
        head = ("G00" if fan else "G0") if k == 0 else ("G01" if fan else "G1")
        line = (head + " " if k != g else "") + " ".join(words)
        if k == 1 and feed != f:
            line += f" F{n(round(feed))}"
            f = feed
        g = k
        out.append(line)
    return out


def cycle(c, n, post, clear):
    """Drilling: G81 straight, G83 peck out to R, G73 chip-break; Grbl has no canned cycles, so they are written out."""
    out = []
    if post == "grbl":
        for x, y in c["pts"]:
            out += [f"G0 X{n(x)} Y{n(y)}", f"G0 Z{n(c['r'])}"]
            for d in pecks(c):
                out.append(f"G1 Z{n(d)} F{n(round(c['f']))}")
                if c["g"] == 83 or d == c["z"]:
                    out.append(f"G0 Z{n(c['r'])}")
            out.append(f"G0 Z{n(clear)}")
        return out
    fan = post == "fanuc"
    for i, (x, y) in enumerate(c["pts"]):
        if i == 0:
            q = f" Q{n(c['q'])}" if c["g"] in (73, 83) else ""
            out.append(f"G98 G{c['g']} X{n(x)} Y{n(y)} Z{n(c['z'])} R{n(c['r'])}{q} F{n(round(c['f']))}")
        else:
            out.append(f"X{n(x)} Y{n(y)}")
    out += ["G80", f"G0{'0' if fan else ''} Z{n(clear)}"]
    return out


def pecks(c):
    """The depths a peck cycle feeds to, from R down to Z, Q at a time."""
    if c["g"] == 81 or not c.get("q"):
        return [c["z"]]
    k = max(1, math.ceil((c["r"] - c["z"]) / c["q"] - 1e-9))
    return [max(c["z"], c["r"] - c["q"] * (i + 1)) for i in range(k)]


# ---------------------------------------------------------------------------------------------------------- reading
WORD = re.compile(r"([A-Z])\s*([-+]?(?:\d+\.?\d*|\.\d+))")


def parse(text: str, home_z: float = 50.0) -> list[dict]:
    """The moves a program makes, as the control would run them: [{k: rapid, feed, tool, dwell or stop, frm, to, f, s,
    tool, line}]. Canned cycles (G81, G83, G73) are expanded; G28 and G53 Z go to home_z. Inch programs (G20) come back
    in mm. Arcs are not read (none of Scotty's posts writes one)."""
    pos, mode, absolute, scale = [0.0, 0.0, home_z], 0, True, 1.0
    f, s, spin, tool, cyc, ret98 = 0.0, 0, False, 0, None, True
    out = []

    def go(k, to, line, **extra):
        out.append(dict(k=k, frm=list(pos), to=list(to), f=f, s=s, spin=spin, tool=tool, line=line, **extra))
        pos[:] = to

    for ln, raw in enumerate(text.splitlines(), 1):
        line = re.sub(r"\(.*?\)", "", raw.split(";")[0]).strip().upper()
        if not line or line.startswith(("%", "O")):
            continue
        words = [(w, float(v)) for w, v in WORD.findall(line) if w != "N"]
        gs = [v for w, v in words if w == "G"]
        ms = [int(v) for w, v in words if w == "M"]
        val = {w: v for w, v in words if w not in "GM"}
        if 20 in gs:
            scale = 25.4
        if 21 in gs:
            scale = 1.0
        if 90 in gs:
            absolute = True
        if 91 in gs:
            absolute = False
        if 98 in gs:
            ret98 = True
        if 99 in gs:
            ret98 = False
        if "F" in val:
            f = val["F"] * scale
        if "S" in val:
            s = int(val["S"])
        if "T" in val:
            tool = int(val["T"])
        if 6 in ms:
            go("tool", pos, ln)
        if 3 in ms or 4 in ms:
            spin = True
        if 5 in ms:
            spin = False
        if any(g in (2, 3) for g in gs):
            raise ValueError(f"line {ln}: arcs (G2/G3) are not read")
        if 4 in gs:                                      # Grbl and LinuxCNC: P in seconds; a Fanuc's P is ms, X seconds
            out.append(dict(k="dwell", sec=val.get("X", val.get("P", 0)), tool=tool, line=ln))
            continue
        if 28 in gs or 53 in gs:
            if "Z" in val:
                go("rapid", [pos[0], pos[1], home_z], ln)
            continue                                     # G28 Y0: the table moves, the tool stays up
        if 80 in gs:
            cyc = None
        for g in gs:
            if g in (0, 1):
                mode, cyc = int(g), None
            elif g in (81, 83, 73):
                cyc = dict(g=int(g), z=val.get("Z"), r=val.get("R"), q=val.get("Q"), z0=pos[2], ret98=ret98)
        if 0 in ms or 1 in ms:
            out.append(dict(k="stop", tool=tool, line=ln))
        tgt = list(pos)
        for i, a in enumerate("XYZ"):
            if a in val:
                tgt[i] = val[a] * scale if absolute else pos[i] + val[a] * scale
        if cyc is not None and ({"X", "Y"} & set(val) or any(g in (81, 83, 73) for g in gs)):
            for k in ("Z", "R", "Q"):
                if k in val:
                    cyc[k.lower()] = val[k] * scale
            z0 = cyc["z0"]
            go("rapid", [tgt[0], tgt[1], pos[2]], ln)
            go("rapid", [tgt[0], tgt[1], cyc["r"]], ln)
            last = cyc["r"]
            for d in pecks(cyc):
                if cyc["g"] == 83 and last < cyc["r"]:
                    go("rapid", [tgt[0], tgt[1], last + PECK_BACK], ln)
                go("feed", [tgt[0], tgt[1], d], ln)
                last = d
                if cyc["g"] == 83 and d > cyc["z"]:
                    go("rapid", [tgt[0], tgt[1], cyc["r"]], ln)
                elif cyc["g"] == 73 and d > cyc["z"]:
                    go("rapid", [tgt[0], tgt[1], d + PECK_BACK], ln)
            go("rapid", [tgt[0], tgt[1], z0 if cyc["ret98"] else cyc["r"]], ln)
            continue
        if tgt != pos and cyc is None:
            go("rapid" if mode == 0 else "feed", tgt, ln)
    return out
