"""Rotor dynamics: a shaft on its bearings with its discs, in ROSS (Petrobras, Apache-2.0; JOSS 2020): Timoshenko beam
elements with gyroscopics. Critical speeds (forward and backward whirl) with their mode shapes in words, the Campbell
diagram, the log decrement (stability), each critical's separation margin from the operating range as API 684 and API
617 set it, and the response to an ISO 1940 G2.5 unbalance.

The design's `rotor` block (or the tool's `rotor` argument), lengths in mm along the shaft from its first end:
- shaft: [{L_mm, od_mm, id_mm (0), material}] end to end; material a name (steel, 6061-T6, Ti-6Al-4V...) or
  {E_GPa, density, nu}
- discs: [{at_mm, mass_kg, Ip, Id}] (kg m2: Ip about the spin axis, Id about a diameter, both through its centre), or
  [{part, at_mm?}]: a design part's mass_g (x qty), its inertia from its mesh (uniform density) or else its box, at its
  centre's place along axis from origin_mm (axis [1, 0, 0] and origin [0, 0, 0] in the design's mm)
- bearings: [{at_mm, kxx, kyy (= kxx), cxx, cyy, kxy, kyx}] (N/m, N s/m; kxy, kyx a fluid film's or seal's
  cross-coupling), or [{at_mm, type: ball | roller | rigid, k (N/m)?}]
- speeds_rpm: [idle, max], the operating range

run() does the input in Scotty and starts this file under uv with ROSS; JSON in on stdin, JSON out on the last line
that is JSON (CoolProp, under ROSS, prints a REFPROP notice to stdout).
"""
from __future__ import annotations

import json
import math
import shutil
import subprocess
import sys
from pathlib import Path

PKGS = ["ross-rotordynamics==3.0.0"]              # 3.1+ needs Python 3.13
PY = "3.12"
# Rolling bearings (est): radial stiffness N/m; damping c = 0.25e-5 s x k, the low end of Kramer's (0.25-2.5)e-5 s
# (Friswell et al., Dynamics of Rotating Machines, 2010, 5.5). Rigid is a check, not a real bearing.
BEARINGS = {"ball": 2e7, "roller": 1e8, "rigid": 1e12}
C_PER_K = 0.25e-5
G_MM_S = 2.5                                      # ISO 1940-1 balance grade G2.5 (turbines, spindles, small motors)
LOG_DEC_LOW = 0.1                                 # API 617's floor for a stable mode: under it, lightly damped


def materials():
    from .fea import MATERIALS
    out = {k: dict(E=v[0] * 1e9, nu=v[1], rho=v[2]) for k, v in MATERIALS.items()}
    out["steel"] = dict(E=205e9, nu=0.29, rho=7850)
    return out


def inertia(part, axis, origin, base):
    """A part as a disc: mass kg, Ip and Id (kg m2 about its centre), and where its centre sits along the axis (mm)."""
    import numpy as np
    m = float(part.get("mass_g") or 0) * float(part.get("qty", 1)) / 1000
    if m <= 0:
        raise ValueError(f"part {part['id']}: needs its mass_g to be a disc")
    mesh = part.get("mesh")
    if isinstance(mesh, str) and (base / mesh).is_file():
        from .drop_sim import read_stl
        t = read_stl(base / mesh) / 1000
        a, b, c = t[:, 0], t[:, 1], t[:, 2]
        v = np.einsum("ij,ij->i", a, np.cross(b, c)) / 6                # signed tetrahedra to the origin
        s = a + b + c
        V = v.sum()
        cen = (v[:, None] * s).sum(0) / 4 / V
        S = (np.einsum("n,nki,nkj->ij", v, t, t) + np.einsum("n,ni,nj->ij", v, s, s)) / 20 - V * np.outer(cen, cen)
        S *= m / V                                                        # mass-weighted second moments about the centre
        cen_mm = cen * 1000
    elif part.get("box"):
        S = m / 12 * np.diag((np.array(part["box"], float) / 1000) ** 2)
        cen_mm = np.array(part.get("pos", [0, 0, 0]), float)
    else:
        raise ValueError(f"part {part['id']}: needs a mesh or a box for its inertia (or give the disc mass_kg, Ip, Id)")
    n = axis / np.linalg.norm(axis)
    tr, nn = np.trace(S), n @ S @ n
    return m, float(tr - nn), float((tr + nn) / 2), float((cen_mm - origin) @ n)


def prepare(d, rot, base):
    """The rotor block in SI, checked, for the solver: materials, discs from parts, bearing estimates."""
    import numpy as np
    mats, notes = materials(), []
    shaft = []
    for s in rot.get("shaft") or []:
        m = s.get("material", "steel")
        if isinstance(m, str):
            if m not in mats:
                raise ValueError(f"no material called {m!r}: name one of {', '.join(mats)}, or give {{E_GPa, density, nu}}")
            m = mats[m]
        else:
            if not {"E_GPa", "density"} <= set(m):
                raise ValueError("a shaft material needs E_GPa and density (and nu, 0.3)")
            m = dict(E=float(m["E_GPa"]) * 1e9, rho=float(m["density"]), nu=float(m.get("nu", 0.3)))
        if not float(s.get("L_mm", 0)) > 0 or not float(s.get("od_mm", 0)) > float(s.get("id_mm", 0)) >= 0:
            raise ValueError(f"shaft section {s}: L_mm > 0 and od_mm > id_mm >= 0")
        shaft.append(dict(L=float(s["L_mm"]) / 1000, od=float(s["od_mm"]) / 1000, id=float(s.get("id_mm", 0)) / 1000, **m))
    if not shaft:
        raise ValueError("rotor.shaft: [{L_mm, od_mm, id_mm, material}] end to end")
    length = sum(s["L"] for s in shaft) * 1000
    parts = {p["id"]: p for p in d.get("parts", [])}
    axis = np.array(rot.get("axis") or [1, 0, 0], float)
    origin = np.array(rot.get("origin_mm") or [0, 0, 0], float)
    discs = []
    for k, x in enumerate(rot.get("discs") or []):
        if "part" in x:
            if x["part"] not in parts:
                raise ValueError(f"disc {k}: no part {x['part']!r} in the design")
            m, ip, i_d, at = inertia(parts[x["part"]], axis, origin, base)
            src = "mesh" if isinstance(parts[x["part"]].get("mesh"), str) and (base / parts[x["part"]]["mesh"]).is_file() else "box"
            notes.append(f"disc {x['part']}: {m:.3g} kg, Ip {ip:.3g} and Id {i_d:.3g} kg m2 from its {src}"
                         + (" (a solid box: give Ip and Id for a real disc)" if src == "box" else ""))
            discs.append(dict(name=x["part"], at=float(x.get("at_mm", at)), m=m, Ip=float(x.get("Ip", ip)), Id=float(x.get("Id", i_d))))
        elif {"at_mm", "mass_kg"} <= set(x):
            discs.append(dict(name=x.get("name") or f"disc {k + 1}", at=float(x["at_mm"]), m=float(x["mass_kg"]),
                              Ip=float(x.get("Ip", 0)), Id=float(x.get("Id", 0))))
        else:
            raise ValueError(f"disc {k}: {{at_mm, mass_kg, Ip, Id}} or {{part}}")
    bearings, est = [], []
    for k, b in enumerate(rot.get("bearings") or []):
        if "at_mm" not in b or not ("kxx" in b or b.get("type") in BEARINGS):
            raise ValueError(f"bearing {k}: at_mm and kxx (N/m), or a type: {', '.join(BEARINGS)}")
        kx = float(b.get("kxx") or b.get("k") or BEARINGS[b["type"]])
        ky = float(b.get("kyy", kx))
        c0 = 0.0 if b.get("type") == "rigid" else C_PER_K
        if "kxx" not in b and "k" not in b and b["type"] != "rigid":
            est.append(f"{b.get('name') or 'bearing ' + str(k + 1)} ({b['type']}: {kx:.0e} N/m)")
        cx = float(b.get("cxx", c0 * kx))
        bearings.append(dict(name=b.get("name") or f"bearing {k + 1}", at=float(b["at_mm"]), kxx=kx, kyy=ky, cxx=cx,
                             cyy=float(b.get("cyy", b.get("cxx", c0 * ky))), kxy=float(b.get("kxy", 0)), kyx=float(b.get("kyx", 0))))
    if not bearings:
        raise ValueError("rotor.bearings: [{at_mm, kxx, kyy, cxx, cyy}] or [{at_mm, type: ball|roller|rigid}]")
    for x in discs + bearings:
        if not -1e-6 <= x["at"] <= length + 1e-6:
            raise ValueError(f"{x['name']} at {x['at']:.1f} mm is off the shaft (0-{length:.1f} mm)")
    if est:
        notes.append("est: bearing stiffness from its type, " + ", ".join(est) + "; a small ball bearing runs 1e7-1e8 N/m "
                     "with its preload: rerun at both ends, or give kxx from the maker's data")
    if any("cxx" not in b and b.get("type") != "rigid" for b in rot.get("bearings") or []):
        notes.append(f"est: bearing damping c = {C_PER_K:g} s x k (the low end of Kramer's range for rolling bearings, "
                     "Friswell et al. 2010): the log decrements and peak responses hang on it")
    return dict(shaft=shaft, discs=discs, bearings=bearings, length_mm=length), notes


def margin_needed(af, below):
    """API 617 (7th ed.) 2.6.2.10 / API 684: no margin under an amplification factor of 2.5; else 17 (1 - 1/(AF - 1.5)) %
    up to 16 % below the operating range, 10 % more up to 26 % above it."""
    if af < 2.5:
        return 0.0
    sm = 17 * (1 - 1 / (af - 1.5))
    return min(sm, 16.0) if below else min(10 + sm, 26.0)


def run(spec: dict) -> dict:
    design = Path(spec["design"])
    if not design.is_file():
        return {"error": f"no design at {design}"}
    d = json.loads(design.read_bytes())
    rot = spec.get("rotor") or d.get("rotor")
    if not rot:
        return {"error": "no rotor block: rotor {shaft [{L_mm, od_mm, id_mm, material}], discs [{at_mm, mass_kg, Ip, Id} or "
                         "{part}], bearings [{at_mm, kxx, cxx} or {at_mm, type: ball}], speeds_rpm [idle, max]}"}
    rpm = spec.get("speeds_rpm") or rot.get("speeds_rpm")
    if not rpm or len(rpm) != 2 or not 0 <= float(rpm[0]) <= float(rpm[1]) or not float(rpm[1]) > 0:
        return {"error": "speeds_rpm: [idle, max], the operating range"}
    lo, hi = float(rpm[0]), float(rpm[1])
    try:
        model, notes = prepare(d, rot, design.parent)
    except ValueError as e:
        return {"error": str(e)}
    uv = shutil.which("uv")
    if not uv:
        return {"error": "uv is not installed: see https://docs.astral.sh/uv/ (it fetches ROSS)"}
    cmd = [uv, "run", "--no-project", "--quiet", "--python", PY] + [a for p in PKGS for a in ("--with", p)] + ["python", "-I", __file__]
    r = subprocess.run(cmd, input=json.dumps(dict(model, hi=hi)), capture_output=True, text=True, timeout=1800)
    line = next((x for x in reversed(r.stdout.strip().splitlines()) if x.startswith("{")), None)
    if r.returncode or not line:
        return {"error": (r.stderr or r.stdout).strip()[-2000:]}
    res = json.loads(line)
    return report(res, model, lo, hi, notes, spec.get("plot"))


def report(res, model, lo, hi, notes, plot=None):
    """Margins, findings and the plot from the solver's numbers."""
    import numpy as np
    findings = []
    for c in res["criticals"]:
        n, af = c["rpm"], math.pi / c["log_dec"] if c["log_dec"] > 0 else math.inf
        c["amplification"] = round(af, 1) if af < math.inf else None
        inside = lo <= n <= hi
        below = n < lo
        c["margin_pct"] = 0.0 if inside else round(100 * ((lo - n) / lo if below else (n - hi) / hi), 1)
        c["margin_needed_pct"] = round(margin_needed(af, below), 1)
        if c["whirl"] != "forward":
            continue
        name = f"the forward critical at {n:.0f} rpm"
        if inside:
            sev = "improve" if af < 2.5 else ("safety" if c["log_dec"] < LOG_DEC_LOW else "function")
            findings.append(dict(severity=sev, id=f"critical_{n:.0f}_in_range", what=(
                f"{name} is inside the operating range {lo:.0f}-{hi:.0f} rpm, log dec {c['log_dec']:.2f} (amplification "
                f"{c['amplification'] or 'unbounded'})" + (": well damped, API 684 accepts it" if af < 2.5 else
                                                           ": it will shake hard if it dwells there") + f". Its shape: {c['shape']}"),
                fix="move it: stiffer or softer bearings (or their spacing), a shorter or thicker shaft, the discs nearer the "
                    "bearings; or damp it (a squeeze-film or elastomer mount) and pass it quickly"))
        elif c["margin_pct"] < c["margin_needed_pct"]:
            findings.append(dict(severity="improve", id=f"critical_{n:.0f}_margin", what=(
                f"{name} is {c['margin_pct']} % from the operating range; API 684 asks {c['margin_needed_pct']} % at "
                f"amplification {c['amplification'] or 'unbounded'}. Its shape: {c['shape']}"),
                fix="move it further (stiffness, spacing, disc mass) or add damping, which shrinks the margin needed"))
    if res["min_log_dec"] < 0:
        findings.append(dict(severity="safety", id="unstable", what=(
            f"a whirl mode is unstable (log dec {res['min_log_dec']:.3f} at {res['min_log_dec_rpm']:.0f} rpm): it grows by "
            "itself, with no unbalance needed"),
            fix="more damping at the bearings, less cross-coupling (fluid-film bearings, seals), or a lower top speed"))
    notes += [f"Operating range {lo:.0f}-{hi:.0f} rpm. Separation margins and amplification factors as API 684 / API 617 "
              "(7th ed.) 2.6.2.10, the amplification taken as pi / log dec (the standard reads it from the measured "
              "response's half-power band).",
              "Backward whirl criticals are listed; unbalance on round bearings (kxx = kyy) hardly excites them.",
              "Timoshenko beams with gyroscopics; discs rigid, on the axis; bearings as springs and dampers, no "
              "foundation; shaft damping none."]
    out = dict(criticals=res["criticals"], at_rest_hz=res["at_rest_hz"], min_log_dec=res["min_log_dec"],
               unbalance=res.get("unbalance"), findings=findings, notes=notes, speeds_rpm=[lo, hi])
    if plot:
        from .fea import campbell_svg
        rpms, F = np.array(res["campbell"]["rpm"]), np.array(res["campbell"]["hz"])
        cross = [dict(rpm=c["rpm"], hz=c["rpm"] / 60, band="operating" if lo <= c["rpm"] <= hi else None) for c in res["criticals"]]
        p = campbell_svg(plot, rpms, F, {1: "1x (unbalance)"}, {"operating": (lo, hi)}, hi, cross)
        Path(p).write_text(Path(p).read_text().replace("red line: hover", "red line: top speed")
                           .replace("against the rotors' orders", "against shaft speed"))
        out["plot"] = p
    return out


# ---------------------------------------------------------------------------------------- below: run under uv only
def describe(vec, pos, discs, bearings):
    """A mode's shape in words: from its x and y motion at each node (6 DOF a node in ROSS)."""
    import numpy as np
    x, y = vec[0::6], vec[1::6]
    amp = np.sqrt(abs(x) ** 2 + abs(y) ** 2)
    k = int(amp.argmax())
    ref = x[k] if abs(x[k]) >= abs(y[k]) else y[k]
    s = ((x if abs(x[k]) >= abs(y[k]) else y) * np.conj(ref)).real / abs(ref) ** 2   # signed, 1 at the peak
    big = s[abs(s) > 0.05]
    nodes = int((np.sign(big[1:]) != np.sign(big[:-1])).sum())
    bpos = [b["at"] for b in bearings]
    at_b = max(abs(np.interp(p, pos, s)) for p in bpos)
    if at_b > 0.6 and nodes == 0:
        kind = "the whole shaft bounces on its bearings (cylindrical: the bearings set it)"
    elif at_b > 0.6 and nodes == 1:
        kind = "the shaft rocks end to end on its bearings (conical: the bearings set it)"
    else:
        kind = (f"{['first', 'second', 'third'][nodes] if nodes < 3 else str(nodes + 1) + 'th'} bending: the shaft bows, "
                f"{nodes or 'no'} still point{'s' if nodes != 1 else ''} between its ends")
    where = pos[k]
    near = min(discs, key=lambda d: abs(d["at"] - where), default=None)
    if near and abs(near["at"] - where) < 0.1 * pos[-1]:
        place = f"most motion at {near['name']}"
    elif bpos and not min(bpos) <= where <= max(bpos):
        place = f"most motion at the overhung end ({where:.0f} mm)"
    else:
        place = f"most motion at {where:.0f} mm"
    return f"{kind}; {place}; the bearings move {100 * at_b:.0f} % of that"


def solve(spec):
    import numpy as np
    import ross as rs
    sec = spec["shaft"]
    ends = np.concatenate([[0], np.cumsum([s["L"] * 1000 for s in sec])])
    marks = sorted(set(np.round(np.concatenate([ends, [x["at"] for x in spec["discs"] + spec["bearings"]]]), 6)))
    step = ends[-1] / 40                                                   # about 40 elements on the shaft
    pos = [marks[0]]
    for a, b in zip(marks[:-1], marks[1:]):
        n = max(1, math.ceil((b - a) / step - 1e-9))
        pos += list(np.linspace(a, b, n + 1)[1:])
    pos = np.array(pos)
    mats, shaft = {}, []
    for i, (a, b) in enumerate(zip(pos[:-1], pos[1:])):
        s = sec[min(int(np.searchsorted(ends, (a + b) / 2)) - 1, len(sec) - 1)]
        key = (s["E"], s["nu"], s["rho"])
        if key not in mats:
            mats[key] = rs.Material(name=f"m{len(mats)}", rho=s["rho"], E=s["E"], Poisson=s["nu"])
        shaft.append(rs.ShaftElement(L=(b - a) / 1000, idl=s["id"], odl=s["od"], material=mats[key], n=i))
    node = lambda at: int(np.abs(pos - at).argmin())
    discs = [rs.DiskElement(n=node(x["at"]), m=x["m"], Id=x["Id"], Ip=x["Ip"]) for x in spec["discs"]]
    brgs = [rs.BearingElement(n=node(b["at"]), kxx=b["kxx"], kyy=b["kyy"], cxx=b["cxx"], cyy=b["cyy"],
                             kxy=b["kxy"], kyx=b["kyx"]) for b in spec["bearings"]]
    rotor = rs.Rotor(shaft, discs, brgs)
    w_hi = spec["hi"] * math.pi / 30
    top = 1.5 * w_hi                                                       # criticals looked for up to 1.5 x top speed

    def lateral(w, n=16):
        """The lateral modes at speed w (rad/s), lowest first: damped frequency, log dec, whirl, shape. Dense: ROSS's
        sparse solver stalls on a near-massless shaft."""
        m = rotor.run_modal(float(w), num_modes=2 * n + 12, sparse=False)
        wh = m.whirl_direction()
        ks = sorted((k for k, s in enumerate(m.shapes) if s.mode_type == "Lateral"), key=lambda k: m.wd[k])[:n]
        return [(float(m.wd[k]), float(m.log_dec[k]), str(wh[k]).lower(), m.shapes[k].vector, float(m.wn[k])) for k in ks]

    rest = [x[4] for x in lateral(0.0)]
    rest_hz = [round(w / (2 * math.pi), 2) for w in rest[::2]]          # at rest forward and backward are one pair

    # ROSS's run_critical_speed and run_campbell take minutes on 40 elements: a Campbell diagram from run_modal, its
    # 1x crossings settled by fixed point (w = the mode's damped frequency at speed w)
    nf = min(16, 2 * sum(w < 2 * top for w in rest[::2]) + 2)
    speeds = np.linspace(0, top, 31)
    modes = [lateral(w, nf) for w in speeds]
    nf = min(len(x) for x in modes)
    wd = np.array([[x[0] for x in ms[:nf]] for ms in modes])
    ld = np.array([[x[1] for x in ms[:nf]] for ms in modes])
    crit = []
    for i in range(nf):
        g = wd[:, i] - speeds
        for j in np.nonzero((g[:-1] > 0) & (g[1:] <= 0) | (g[:-1] < 0) & (g[1:] >= 0))[0]:
            w = float(speeds[j] - g[j] * (speeds[j + 1] - speeds[j]) / (g[j + 1] - g[j]))
            wh = modes[j if abs(speeds[j] - w) < abs(speeds[j + 1] - w) else j + 1][i][2]
            for _ in range(5):
                ms = lateral(w, nf)
                x = min([x for x in ms if x[2] == wh] or ms, key=lambda x: abs(x[0] - w))
                w = x[0]
            crit.append(dict(rpm=round(w * 30 / math.pi), hz=round(w / (2 * math.pi), 2), whirl=wh,
                             log_dec=round(x[1], 4) + 0.0, shape=describe(x[3], pos, spec["discs"], spec["bearings"])))
    crit.sort(key=lambda c: c["rpm"])
    inr = speeds <= w_hi * (1 + 1e-9)
    j = np.unravel_index(np.argmin(ld[inr]), ld[inr].shape)
    out = dict(criticals=crit, at_rest_hz=rest_hz, min_log_dec=round(float(ld[inr][j]), 4),
               min_log_dec_rpm=round(float(speeds[inr][j[0]]) * 30 / math.pi),
               campbell=dict(rpm=list(speeds * 30 / math.pi), hz=(wd / (2 * math.pi)).tolist()))

    # ISO 1940 G2.5 at top speed: U = G M / w over the whole rotor, on each disc by its mass, all in phase (worst)
    mass = float(rotor.m)
    e = G_MM_S / 1000 / w_hi
    put = spec["discs"] or [dict(name="mid-shaft", at=pos[-1] / 2, m=mass)]
    tot = sum(x["m"] for x in put)
    sp = np.linspace(w_hi / 100, 1.1 * w_hi, 200)
    u = rotor.run_unbalance_response(node=[node(x["at"]) for x in put], unbalance_magnitude=[mass * e * x["m"] / tot for x in put],
                                     unbalance_phase=[0.0] * len(put), speed_range=sp)
    fr = np.asarray(u.forced_resp)
    rows = []
    for x in put + spec["bearings"]:
        n = node(x["at"])
        a = np.maximum(abs(fr[6 * n]), abs(fr[6 * n + 1])) * 1e6
        k = int(a.argmax())
        rows.append(dict(at=x["name"], peak_um=round(float(a[k]), 2), peak_rpm=round(float(sp[k]) * 30 / math.pi),
                         at_top_speed_um=round(float(np.interp(w_hi, sp, a)), 2)))
    out["unbalance"] = dict(grade=f"G{G_MM_S:g}", total_g_mm=round(mass * e * 1e6, 2), rotor_kg=round(mass, 3),
                            to=f"0-{1.1 * spec['hi']:.0f} rpm", where=rows)
    return out


if __name__ == "__main__":
    import warnings
    warnings.filterwarnings("ignore")
    print(json.dumps(solve(json.loads(sys.stdin.read()))))
