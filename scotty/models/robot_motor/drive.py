"""What makes the motor one that can be run: a drive board that fits it, the position sensor's magnet on the shaft, the three
phase leads, and how the coils are wound and joined. A motor with none of these is a paperweight, so a spec has to say
drive = none to get one, and check_design then asks for them.

The boards are drives.json's: real ones, by their maker's figures. Phase currents are amplitudes, as the maker's controller
counts them.
"""
from __future__ import annotations

import json
import math
from itertools import permutations
from pathlib import Path

DATA = json.loads((Path(__file__).parent / "drives.json").read_text())
BOARDS = DATA["boards"]
AIR = 2.0                                               # mm, magnet to sensor (the maker's)
MAGNET_D, MAGNET_H, STUB = 6.35, 2.5, 0.4               # the 1/4 in magnet that comes with the board (its height est); the shaft's end clear of the bearing
BOSS_R, ARM = 2.5, 5.0                                  # mm: M2.5 tapped stand-offs and the arms that carry them
LEADS = [(24, 0.205, 1.6), (22, 0.326, 1.7), (20, 0.518, 1.8), (18, 0.823, 2.3), (16, 1.31, 3.0), (14, 2.08, 3.5)]     # AWG, copper mm2, silicone lead's outside mm (typical)
J_LEAD, J_LEAD_PEAK = 8.0, 30.0                         # A/mm2 RMS in a short lead, held and for a moment (est)
D_LEAD = 3500                                           # kg/m3, copper and silicone over the whole lead (est)


def watts(board, volts):
    (v0, p0), (v1, p1) = board["watts"]
    return p0 if volts <= v0 else p1 if volts >= v1 else p0 + (p1 - p0) * (volts - v0) / (v1 - v0)


def short_of(board, need) -> list[str]:
    """Why this board can't run this motor (nothing when it can)."""
    lo, hi = board["volts"]
    out = []
    if not lo <= need["volts"] <= hi: out.append(f"takes {lo:g} to {hi:g} V, not {need['volts']:g}")
    if need["amps"] > board["amps_cooled"]: out.append(f"holds {board['amps_cooled']:g} A a phase with a heat sink, {need['amps']:.1f} needed")
    if need["amps_peak"] > board["amps_peak"]: out.append(f"peaks at {board['amps_peak']:g} A, {need['amps_peak']:.1f} needed")
    if need["watts"] > watts(board, need["volts"]): out.append(f"passes {watts(board, need['volts']):.0f} W at {need['volts']:g} V, {need['watts']:.0f} needed")
    if board["electrical_hz"] and need["electrical_hz"] > board["electrical_hz"]: out.append(f"turns the field at {board['electrical_hz']:g} Hz, {need['electrical_hz']:.0f} needed")
    return out


def pick(need) -> tuple[dict | None, list[str]]:
    why = []
    for b in BOARDS:
        bad = short_of(b, need)
        if not bad: return b, why
        why.append(f"{b['id']} {', '.join(bad)}")
    return None, why


def lead_for(amps, amps_peak):
    a = max(amps / math.sqrt(2) / J_LEAD, amps_peak / math.sqrt(2) / J_LEAD_PEAK)
    return next((x for x in LEADS if x[1] >= a), LEADS[-1])


def coils(slots, poles, phases) -> dict:
    """How to wind it: each tooth's phase and direction, and how the ends join."""
    n = slots // math.gcd(slots, poles)
    if poles // math.gcd(slots, poles) % 2: n *= 2                        # the pattern comes back with its sign turned after half of this
    names = "ABC"
    return dict(teeth=" ".join(names[p] + ("+" if s > 0 else "-") for p, s in phases[:n]), repeats=slots // n,
                join="each phase's coils in series, the end of one to the start of its next, + wound one way and - the other; the three last ends "
                     "joined together (star), the three first ends to the leads")


def layout(board, g, d, L, phases, lead, ribs=False) -> dict:
    """Where the board, its stand-offs, the sensor magnet and the leads go (mm), for build.py and for the design's wiring."""
    under = g["zb"] - g["plate"]                                          # the base's lower face
    magnet = under - STUB - MAGNET_H
    pcb = magnet - AIR - board["chip"]                                    # the board's face towards the motor
    h = board["holes"] / 2
    r, n = (g["ra"] + g["rb"]) / 2, d["slots"]
    pads = [(-10.16, board["row"]), (0.0, board["row"]), (10.16, board["row"])]
    spots = {p: [(r * math.cos(a), r * math.sin(a)) for t in range(n) if phases[t][0] == p for a in [2 * math.pi * t / n] if math.sin(a) > 0.3] for p in range(3)}
    best = min(((sum(min(math.dist(q, s) for s in spots[p]) for p, q in zip(o, pads)), o) for o in permutations(range(3)) if all(spots.values())), default=(0, (0, 1, 2)))[1]
    turn, top = max(3.2, 1.6 * lead[2] + 0.2), -(L / 2 + g["end"])
    runs = {}
    for p, q in zip(best, pads):
        s = min(spots[p], key=lambda s: math.dist(q, s))
        runs["ABC"[p]] = [[round(x, 3) for x in v] for v in ((*s, top), (*s, pcb + turn), (*q, pcb + turn), (*q, pcb))]
    return dict(board=board["id"], size=board["size"], pcb=board["pcb"], behind=board["behind"], z_pcb=round(pcb, 3), z_magnet=round(magnet, 3), magnet=[MAGNET_D, MAGNET_H], stub=STUB,
                hole=h, boss=BOSS_R, arm=2.5 if ribs else ARM, arm_h=round(min(3.0, g["plate"]) if ribs else g["plate"], 4), under=round(under, 4), lead_od=lead[2], leads=runs)


def extra_g(lay, g) -> dict:
    """Grams the drive adds: its own, and the stand-offs and arms on the base."""
    b = next(x for x in BOARDS if x["id"] == lay["board"])
    tall = lay["under"] - lay["z_pcb"]
    out = max(0.0, lay["hole"] * math.sqrt(2) - g["ri"])
    mount = 4 * (math.pi * (BOSS_R ** 2 - 1.025 ** 2) * tall + (max(0.0, lay["hole"] * math.sqrt(2) - g["tube"]) if lay["arm"] != ARM else out) * lay["arm"] * lay["arm_h"]) * 2700e-6
    lead = sum(math.dist(a, c) for run in lay["leads"].values() for a, c in zip(run, run[1:])) * math.pi / 4 * lay["lead_od"] ** 2 * D_LEAD * 1e-6
    return dict(board=b["mass_g"], magnet=math.pi / 4 * MAGNET_D ** 2 * MAGNET_H * 7550e-6, mount=mount, leads=lead, screws=4 * 0.35)


def wiring(lay, amps, dz=0.0) -> dict:
    """The design's devices and leads. The supply and the bus are the robot's: check_design asks for them until they are wired."""
    b = next(x for x in BOARDS if x["id"] == lay["board"])
    lay = dict(lay, leads={k: [[x, y, round(z + dz, 3)] for x, y, z in v] for k, v in lay["leads"].items()})
    return dict(devices={"motor": dict(part="winding", pins={k: dict(kind="phase", at=v[0]) for k, v in lay["leads"].items()}),
                         "drive": dict(part="drive", position_sensor="on the board, reads sense_magnet",
                                       pins={k: dict(kind="phase", at=v[-1]) for k, v in lay["leads"].items()} | {"V+": dict(kind="power"), "GND": "gnd", "CAN_H": "can_h", "CAN_L": "can_l"},
                                       ratings=dict(volts=b["volts"][1]))},
                leads=[dict(id=f"phase_{k.lower()}", **{"from": f"motor.{k}", "to": f"drive.{k}"}, pts=v, r=lay["lead_od"] / 2, amps=round(amps, 2)) for k, v in lay["leads"].items()])
