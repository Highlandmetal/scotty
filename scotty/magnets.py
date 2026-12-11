"""Compass field: what the design's magnets, currents and steel do at each compass, as vectors, with Magpylib (BSD-2,
exact fields of finite magnets and wires). Highland's Scout study (scripts/scout/sims11/systems/s6_magnetics.py) by
hand, here from the design file. check_design's compass check is the quick, worst-axis version of this.

Sources, at each part's `at` (mm, design axes):
- a magnet with `magnet` {shape disc [diameter, height] | block [x, y, z] | ring [outer, inner, height] (dim_mm),
  Br_T (1.4: N52; N42 1.3, ferrite 0.4), axis (its north, design axes; [0, 0, 1])}, or only `magnet_am2` (a dipole
  along `magnet_axis`, else pointed at the compass: the worst)
- steel (`steel`: true) as a sphere magnetised by the Earth's field: m = 3 V B / mu0 along it (a long pin, several times
  more: shortcut)
- each lead's `amps` along its `pts`, from its `from` to its `to`
Fixed magnets and steel are a constant offset that calibration takes out, up to ArduPilot's COMPASS_OFFS_MAX (180 uT);
currents and parts that `moves` swing the field in flight, judged against 30 % of the Earth's field (ArduPilot's
compassmot) and as the heading error they cause.
run() starts this file under uv with Magpylib; JSON in on stdin, JSON out on the last line of stdout.
"""
from __future__ import annotations

import json
import math
import shutil
import subprocess
import sys
from pathlib import Path

PKGS = ["magpylib==6.3.0", "numpy"]
MU0 = 4e-7 * math.pi
OFFSET_UT, SWING_SHARE = 180.0, 0.3


def run(spec: dict) -> dict:
    design = Path(spec["design"])
    if not design.is_file():
        return {"error": f"no design at {design}"}
    d = json.loads(design.read_bytes())
    if not any(v.get("compass") and "at" in v for v in (d.get("devices") or {}).values()):
        return {"error": "no compass: give the device with the compass `compass`: true and its `at` (mm)"}
    uv = shutil.which("uv")
    if not uv:
        return {"error": "uv is not installed: see https://docs.astral.sh/uv/ (it fetches Magpylib)"}
    cmd = [uv, "run", "--no-project", "--quiet"] + [a for p in PKGS for a in ("--with", p)] + ["python", "-I", __file__]
    r = subprocess.run(cmd, input=json.dumps(dict(spec, design=d)), capture_output=True, text=True, timeout=600)
    out = r.stdout.strip().splitlines()
    if r.returncode or not out or not out[-1].startswith("{"):
        return {"error": (r.stderr or r.stdout).strip()[-2000:]}
    return json.loads(out[-1])


# ---------------------------------------------------------------------------------------- below: run under uv only
def earth(d, field_ut, inc_deg):
    """The Earth's field in design axes, the drone facing north: field_ut at inc_deg below the horizon."""
    import numpy as np
    fl = d.get("flight") or {}
    f = np.array(fl.get("forward") or [1, 0, 0], float)
    u = np.array(fl.get("up") or [0, 0, 1], float)
    f, u = f / np.linalg.norm(f), u / np.linalg.norm(u)
    i = math.radians(inc_deg)
    return field_ut * (math.cos(i) * f - math.sin(i) * u), u


def sources(d, B_e):
    """Each part's or lead's Magpylib source (metres), its name, and whether it swings in flight."""
    import magpylib as mp
    import numpy as np
    out, skipped = [], []
    for p in d.get("parts", []):
        mg = p.get("magnet")
        if not (mg or p.get("magnet_am2") or p.get("steel")):
            continue
        if "at" not in p:
            skipped.append(p["id"])
            continue
        at = np.array(p["at"], float) / 1000
        qty = int(p.get("qty", 1))
        swings = bool(p.get("moves"))
        if mg:
            ax = np.array(mg.get("axis") or [0, 0, 1], float)
            pol = float(mg.get("Br_T", 1.4)) * ax / np.linalg.norm(ax)
            dim = np.array(mg["dim_mm"], float) / 1000
            shape = mg.get("shape", "disc")
            # each magnet is built along z and turned so its z is the axis
            z = np.array([0, 0, 1.0])
            a = ax / np.linalg.norm(ax)
            rot = None
            if not np.allclose(a, z):
                from scipy.spatial.transform import Rotation as Rot
                c = np.cross(z, a)
                rot = Rot.from_rotvec(c / np.linalg.norm(c) * math.acos(np.clip(a[2], -1, 1))) if np.linalg.norm(c) > 1e-9 else Rot.from_rotvec([math.pi, 0, 0])
            if shape == "disc":
                src = mp.magnet.Cylinder(polarization=(0, 0, np.linalg.norm(pol)), dimension=dim[:2])
            elif shape == "block":
                src = mp.magnet.Cuboid(polarization=(0, 0, np.linalg.norm(pol)), dimension=dim[:3])
            elif shape == "ring":
                src = mp.magnet.CylinderSegment(polarization=(0, 0, np.linalg.norm(pol)),
                                                dimension=(dim[1] / 2, dim[0] / 2, dim[2], 0, 360))
            else:
                raise ValueError(f"{p['id']}: magnet.shape is disc, block or ring")
            if rot is not None:
                src.rotate(rot, anchor=0)
            src.move(at)
            out += [(src, p["id"], swings)] * qty
        elif p.get("magnet_am2"):
            out.append((("dipole", at, float(p["magnet_am2"]) * qty, p.get("magnet_axis")), p["id"], swings))
        else:
            vol = float(p.get("mass_g", 0)) * qty / 7.85e6                   # m3 at 7.85 g/cm3
            m = 3 * vol * np.array(B_e) * 1e-6 / MU0
            out.append((mp.misc.Dipole(moment=m, position=at), p["id"], swings))
    for lead in d.get("leads", []):
        pts = lead.get("pts") or []
        if lead.get("amps") and len(pts) >= 2:
            out.append((mp.current.Polyline(current=float(lead["amps"]), vertices=np.array(pts, float) / 1000),
                        f"lead {lead.get('id', '?')}", True))
    return out, skipped


def field_at(src, p):
    """uT at p (m)."""
    import magpylib as mp
    import numpy as np
    if isinstance(src, tuple):                                           # a dipole given only by its moment
        _, at, m, axis = src
        r = p - at
        ax = np.array(axis, float) / np.linalg.norm(axis) if axis else r / np.linalg.norm(r)   # worst: pointed at it
        return np.array(mp.misc.Dipole(moment=m * ax, position=at).getB(p)) * 1e6
    return np.array(src.getB(p)) * 1e6


def study(spec):
    import numpy as np
    d = spec["design"]
    B, inc = float(spec.get("earth_ut") or 50.0), float(spec.get("inclination_deg") or 67.0)
    B_e, up = earth(d, B, inc)
    srcs, skipped = sources(d, B_e)
    limit = d.get("requirements", {}).get("compass_limit_ut", SWING_SHARE * B)
    h_e = B * math.cos(math.radians(inc))
    res, find = [], []
    for dev, v in (d.get("devices") or {}).items():
        if not v.get("compass") or "at" not in v:
            continue
        p = np.array(v["at"], float) / 1000
        each = {}
        for src, name, swings in srcs:
            b = field_at(src, p)
            k = (name, swings)
            each[k] = each.get(k, np.zeros(3)) + b
        off = sum((b for (n, s), b in each.items() if not s), np.zeros(3))
        sw = sum((b for (n, s), b in each.items() if s), np.zeros(3))
        sw_h = sw - (sw @ up) * up
        err = math.degrees(math.asin(min(1.0, np.linalg.norm(sw_h) / h_e)))
        top = sorted(((round(float(np.linalg.norm(b)), 2), n, "swings" if s else "fixed") for (n, s), b in each.items()), reverse=True)
        res.append(dict(compass=dev, offset_ut=round(float(np.linalg.norm(off)), 1), swing_ut=round(float(np.linalg.norm(sw)), 2),
                        heading_error_deg=round(err, 1), sources=[dict(source=n, ut=u, kind=k) for u, n, k in top[:8]]))
        if np.linalg.norm(off) > OFFSET_UT:
            find.append(dict(code="compass_offset", level="function", where=dev, msg=(
                f"{np.linalg.norm(off):.0f} uT of fixed field at the compass: calibration refuses over {OFFSET_UT:g} uT; most from "
                + ", ".join(f"{n} {u}" for u, n, k in top if k == "fixed")[:200])))
        if np.linalg.norm(sw) > limit:
            find.append(dict(code="compass_interference", level="function", where=dev, msg=(
                f"{np.linalg.norm(sw):.1f} uT swings at the compass in flight ({limit:g} allowed), about {err:.0f} deg of heading; most from "
                + ", ".join(f"{n} {u}" for u, n, k in top if k == "swings")[:200]
                + ": lay each lead beside its return or twist them, move the magnets and steel, or move the compass")))
        elif err > 3:
            find.append(dict(code="compass_heading", level="improve", where=dev, msg=(
                f"{np.linalg.norm(sw):.1f} uT swings in flight: about {err:.1f} deg of heading error at {inc:g} deg inclination")))
    notes = [f"the Earth's field {B:g} uT at {inc:g} deg inclination (pass earth_ut and inclination_deg for where it flies), "
             "the drone facing north; currents at their given amps (full load)",
             "est: steel as a sphere in the Earth's field (a long pin magnetises several times more); magnets at their nominal "
             "Br; a motor's own rotor ring left out (its alternating poles mostly cancel past a few diameters)"]
    if skipped:
        notes.append(f"no `at` for {', '.join(skipped)}: left out")
    return dict(compasses=res, findings=find, notes=notes)


if __name__ == "__main__":
    print(json.dumps(study(json.loads(sys.stdin.read()))))
