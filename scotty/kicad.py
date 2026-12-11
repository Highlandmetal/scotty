"""Read KiCad boards (from the Scout's boards): a board's connector pins as a Scotty device, with each pin's kind from its
net's name; the parts whose pin numbers are not the datasheet's; how full each side of the board is.

The kinds are read from net names ("+5V" power at 5 V, "GND", "UART1_TX"), so check them: a net named from the far
device's side ("GPS_TX" on the board's RX pin) reads backwards.
"""
from __future__ import annotations

import glob
import math
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

TOKEN = re.compile(r'\(|\)|"((?:[^"\\]|\\.)*)"|[^\s()"]+')
CONNECTOR = re.compile(r"^(J|P|CN|X)\d")
CROWDED = 70.0          # % of a side under courtyards: past this routing gets hard (the Scout's ESC at 73-78 % on 4 layers)


def parse(text):
    """An S-expression as nested lists of strings."""
    stack = [[]]
    for m in TOKEN.finditer(text):
        t = m.group(0)
        if t == "(":
            stack.append([])
        elif t == ")":
            done = stack.pop()
            stack[-1].append(done)
        elif t.startswith('"'):
            stack[-1].append(m.group(1).replace('\\"', '"').replace("\\\\", "\\"))
        else:
            stack[-1].append(t)
    return stack[0][0]


def kids(node, key):
    return [x for x in node if isinstance(x, list) and x and x[0] == key]


def kid(node, key, default=None):
    k = kids(node, key)
    return k[0] if k else default


def val(node, key, default=""):
    k = kid(node, key)
    return k[1] if k and len(k) > 1 and isinstance(k[1], str) else default


def find_cli():
    for c in [os.environ.get("SCOTTY_KICAD_CLI"), shutil.which("kicad-cli"),
              "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"] + sorted(glob.glob(r"C:\Program Files\KiCad\*\bin\kicad-cli.exe")):
        if c and Path(c).exists():
            return c
    return None


def netlist(schematic):
    """The schematic's netlist, exported by kicad-cli, parsed."""
    cli = find_cli()
    if not cli:
        raise RuntimeError("kicad-cli was not found: install KiCad (kicad.org) or set SCOTTY_KICAD_CLI")
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "board.net"
        r = subprocess.run([cli, "sch", "export", "netlist", "--format", "kicadsexpr", "-o", str(out), str(schematic)],
                           capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)
        if r.returncode or not out.exists():
            raise RuntimeError(f"kicad-cli failed: {(r.stdout + r.stderr)[-1000:]}")
        return parse(out.read_text(encoding="utf-8", errors="replace"))


def kind_of(net):
    """A pin's kind (and volts) from its net's name."""
    n = net.upper().split("/")[-1]
    tok = set(re.split(r"[_\s.]+", n.strip("+-")))
    volts = re.search(r"(?<![A-Z])(\d+)V(\d*)(?![A-Z]{2})", n)
    if re.fullmatch(r"[ADP]?GND\w*|VSS\w*|0V", n):
        return dict(kind="gnd")
    if n.startswith("+") or tok & {"VBAT", "BAT", "BATT", "VBUS", "VIN", "VSYS", "VCC", "VDD", "PWR"} or (volts and n.endswith(volts.group(0))):
        return dict(kind="power", volts=float(f"{volts.group(1)}.{volts.group(2) or 0}")) if volts else dict(kind="power")
    if tok & {"PH", "PHASE"}:
        return dict(kind="phase")
    if tok & {"MIPI", "CSI", "DSI"}:
        return dict(kind="mipi")
    if tok & {"USB", "DM", "DP", "D+", "D-"}:
        return dict(kind="usb")
    if tok & {"CANH", "CAN_H"} or n.endswith("CAN_H"):
        return dict(kind="can_h")
    if tok & {"CANL"} or n.endswith("CAN_L"):
        return dict(kind="can_l")
    if tok & {"SDA"}:
        return dict(kind="i2c_sda")
    if tok & {"SCL"}:
        return dict(kind="i2c_scl")
    if tok & {"SCK", "SCLK", "MOSI", "MISO", "CS", "NSS"}:
        return dict(kind="spi")
    if any(re.fullmatch(r"TXD?\d*", t) for t in tok):
        return dict(kind="uart_tx")
    if any(re.fullmatch(r"RXD?\d*", t) for t in tok):
        return dict(kind="uart_rx")
    if any(re.fullmatch(r"PWM\d*|S\d+|SERVO\d*|M\d+|MOTOR\d*", t) for t in tok):
        return dict(kind="pwm")
    return dict(kind="signal")


def placeholders(net):
    """Refs of parts whose description says their pin numbers are not the datasheet's."""
    out = []
    for c in kids(kid(net, "components", []), "comp"):
        texts = [val(c, "description"), val(kid(c, "libsource", []), "description")]
        if any(t.upper().startswith("PLACEHOLDER") for t in texts):
            out.append(val(c, "ref"))
    return sorted(out)


def board_device(schematic):
    """A Scotty device for the board: each connector pin "J3-2" with its kind from its net; the pins on real nets are
    its needs; the parts with made-up pin numbers listed as unverified."""
    return device_from_netlist(netlist(schematic), str(schematic))


def device_from_netlist(net, source=""):
    conns = {val(c, "ref") for c in kids(kid(net, "components", []), "comp")
             if CONNECTOR.match(val(c, "ref")) or val(kid(c, "libsource", []), "lib").startswith("Connector")}
    pins, needs = {}, []
    for n in kids(kid(net, "nets", []), "net"):
        name = val(n, "name")
        for node in kids(n, "node"):
            ref = val(node, "ref")
            if ref not in conns:
                continue
            pin = f'{ref}-{val(node, "pin")}'
            if name.startswith("unconnected-"):
                pins[pin] = dict(kind="nc")
                continue
            pins[pin] = dict(kind_of(name), net=name)
            needs.append(pin)
    return dict(pins=dict(sorted(pins.items())), needs=sorted(needs), unverified=placeholders(net), source=source)


def _pts(item):
    """The points an outline item passes through (an arc by its start, middle and end; a circle by its box)."""
    if item[0] in ("fp_circle", "gr_circle"):
        c, e = kid(item, "center"), kid(item, "end")
        cx, cy, r = float(c[1]), float(c[2]), math.dist((float(c[1]), float(c[2])), (float(e[1]), float(e[2])))
        return [(cx - r, cy - r), (cx + r, cy + r)]
    if item[0] in ("fp_poly", "gr_poly"):
        return [(float(p[1]), float(p[2])) for p in kids(kid(item, "pts", []), "xy")]
    return [(float(k[1]), float(k[2])) for k in (kid(item, n) for n in ("start", "mid", "end")) if k]


def _box(pts):
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (max(xs) - min(xs)) * (max(ys) - min(ys)) if pts else 0.0


def board_fill(pcb):
    """Courtyard area over board area, side by side, as the Scout's populate.py counts it (each courtyard's box)."""
    b = parse(Path(pcb).read_text(encoding="utf-8", errors="replace"))
    edge = [p for item in b if isinstance(item, list) and item[0].startswith("gr_") and val(item, "layer") == "Edge.Cuts"
            for p in _pts(item)]
    area = _box(edge)       # shortcut: the outline's box, not its shape; a round or notched board reads emptier than it is
    sides, bare = {"top": [0, 0.0], "bottom": [0, 0.0]}, []
    for fp in kids(b, "footprint"):
        side = "bottom" if val(fp, "layer") == "B.Cu" else "top"
        at = kid(fp, "at")
        x0, y0, rot = float(at[1]), float(at[2]), math.radians(float(at[3]) if len(at) > 3 else 0.0)
        local = [p for item in fp if isinstance(item, list) and item[0].startswith("fp_") and val(item, "layer").endswith("CrtYd")
                 for p in _pts(item)]
        sides[side][0] += 1
        if not local:
            bare.append(next((p[2] for p in kids(fp, "property") if len(p) > 2 and p[1] == "Reference"), "?"))
            continue
        c, s = math.cos(rot), math.sin(rot)
        sides[side][1] += _box([(x0 + x * c + y * s, y0 - x * s + y * c) for x, y in local])
    out = dict(board_mm2=round(area, 1), no_courtyard=bare,
               sides={k: dict(parts=n, fill_pct=round(100 * a / area, 1) if area else None) for k, (n, a) in sides.items()})
    out["findings"] = [dict(code="board_crowded", level="improve", where=f"{Path(pcb).stem} {k}",
                            msg=f'{v["fill_pct"]} % of the {k} is under courtyards: routing gets hard past {CROWDED:g} % '
                                f'(more layers, HDI, or fewer parts)')
                       for k, v in out["sides"].items() if v["fill_pct"] and v["fill_pct"] > CROWDED]
    return out
