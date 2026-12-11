"""Drop study: the design as one rigid body (MuJoCo, Apache-2.0) dropped from its 26 faces, edges and corners onto
concrete, turf or a rigid floor, with each part's contact worked out step by step. Highland's method for the Scout and
the whoop, cut to what holds for any design.

Each part that reaches the ground is one contact: its stiffness (part.drop.k_n_mm, from stress_and_modes with a unit
load where it hits, or a bench crush; 1000 N/mm if not given, est) in series with the ground's under the patch it
presses (concrete: Boussinesq, 2 E* sqrt(A / pi); turf: a Winkler bed that yields at 0.5 MPa), damped and with
friction, pushing at the middle of the patch. MuJoCo integrates the body; the contacts are this file's (MuJoCo's own
are scaled to mass, not to a stiffness). Edges and corners land under the centre of mass (the hardest way for them),
faces flat (an upper bound: two degrees off flat already takes most of it off).

A part the body carries (held_by with strength_n) loads its holds with its mass times the shock response (SRS) at its
mount's own frequency (held_by k_n_mm, or 500 Hz, est): what a mount feels, not the spike at the ground.

run() starts this file under uv with MuJoCo; JSON in on stdin, JSON out on the last line of stdout.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path

PKGS = ["mujoco==4.1.0", "numpy"]
G = 9.81
K_DEFAULT = 1000.0         # N/mm: a part's contact stiffness when it gives none (Highland's drone parts: 140-900, est)
MOUNT_HZ = 500.0           # a carried part's mount when it gives no stiffness (est)
GROUNDS = dict(concrete=dict(E_star=3.1e10, mu=0.3), turf=dict(winkler=5e7, yield_pa=5e5, mu=0.5),
               rigid=dict(mu=0.3))
SOFT = ("tpu", "rubber", "foam", "silicone", "eva")     # damped harder: zeta 0.2 against 0.1


def run(spec: dict) -> dict:
    design = Path(spec["design"])
    if not design.is_file():
        return {"error": f"no design at {design}"}
    asm = Path(spec.get("assembly_dir") or design.parent / "assembly") / "assembly.json"
    if not asm.is_file():
        return {"error": f"no {asm}: run assemble_in_blender first (it places the parts)"}
    if bad := [g for g in spec.get("grounds") or [] if g not in GROUNDS]:
        return {"error": f"no ground {bad}: one of {', '.join(GROUNDS)}"}
    uv = shutil.which("uv")
    if not uv:
        return {"error": "uv is not installed: see https://docs.astral.sh/uv/ (it fetches MuJoCo)"}
    cmd = [uv, "run", "--no-project", "--quiet"] + [a for p in PKGS for a in ("--with", p)] + ["python", "-I", __file__]
    r = subprocess.run(cmd, input=json.dumps(dict(spec, design=str(design.resolve()), assembly=str(asm.resolve()))),
                       capture_output=True, text=True, timeout=3600)
    out = r.stdout.strip().splitlines()
    if r.returncode or not out or not out[-1].startswith("{"):
        return {"error": (r.stderr or r.stdout).strip()[-2000:]}
    return json.loads(out[-1])


def srs(acc, dt, hz, zeta=0.05):
    """The peak absolute acceleration of an oscillator at hz (isotropic, damping zeta) shaken by acc ([n, 3], its base's
    acceleration): Newmark's average acceleration, unconditionally stable. The record is followed by a period of rest,
    so a mount still ringing when the record ends is counted."""
    import numpy as np
    acc = np.vstack([acc, np.zeros((int(1 / (hz * dt)) + 1, 3))])
    w = 2 * math.pi * hz
    c, k = 2 * zeta * w, w * w
    z, zd = np.zeros(3), np.zeros(3)
    zdd = -np.asarray(acc[0], float)
    a0 = 4 / dt ** 2 + 2 * c / dt + k
    peak = 0.0
    for a in acc[1:]:
        rhs = -np.asarray(a, float) + (4 / dt ** 2) * z + (4 / dt) * zd + zdd + c * ((2 / dt) * z + zd)
        zn = rhs / a0
        zdn = 2 / dt * (zn - z) - zd
        zdd = 4 / dt ** 2 * (zn - z) - 4 / dt * zd - zdd
        z, zd = zn, zdn
        peak = max(peak, float(np.linalg.norm(c * zd + k * z)))
    return peak


def directions():
    """The 26 ways down: 6 faces, 12 edges, 8 corners, as unit vectors in the design's axes."""
    import itertools
    out = []
    for v in itertools.product((-1, 0, 1), repeat=3):
        n = sum(map(abs, v))
        if n:
            out.append((" ".join(f'{"+" if x > 0 else "-"}{a}' for x, a in zip(v, "xyz") if x),
                        {1: "face", 2: "edge", 3: "corner"}[n], [x / math.sqrt(n) for x in v]))
    return out


# ---------------------------------------------------------------------------------------- below: run under uv only
def done(out):
    print(json.dumps(out))
    sys.exit(0)


def read_stl(path):
    """Triangles [n, 3, 3] in mm from a binary or text STL."""
    import numpy as np
    b = Path(path).read_bytes()
    if b[:5] == b"solid" and b"facet" in b[:1000]:
        v = [float(x) for line in b.decode(errors="ignore").splitlines() if line.strip().startswith("vertex")
             for x in line.split()[1:4]]
        return np.array(v).reshape(-1, 3, 3)
    n = int.from_bytes(b[80:84], "little")
    rec = np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    return np.frombuffer(b, dtype=rec, count=n, offset=84)["v"].astype(float)


def skin(tris, cell):
    """Points on a part's surface, one a cell (the one farthest out, so corners stay), each with the outward area it
    stands for in 6 bins by the way it faces ([n, 6, 3]): the two sides of a thin plate in one cell don't cancel, and
    only area facing the ground bears on it (a part sunk into turf doesn't stand on its walls)."""
    import numpy as np
    v = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]) / 2
    if (v * tris.mean(1)).sum() < 0:                                     # wound inside out: STL says outward
        v = -v
    ax = np.abs(v).argmax(1)
    b = ax * 2 + (v[np.arange(len(v)), ax] < 0)
    p, w, b = tris.reshape(-1, 3), np.repeat(v / 3, 3, axis=0), np.repeat(b, 3)
    far = np.argsort(-np.linalg.norm(p - p.mean(0), axis=1))
    p, w, b = p[far], w[far], b[far]
    _, first, inv = np.unique(np.floor(p / cell).astype(np.int64), axis=0, return_index=True, return_inverse=True)
    area = np.zeros((len(first), 6, 3))
    np.add.at(area, (inv.ravel(), b), w)
    return p[first], area


def box_tris(lo, hi):
    import numpy as np
    c = np.array([[(lo, hi)[(k >> i) & 1][i] for i in range(3)] for k in range(8)], float)
    quads = [(0, 2, 6, 4), (1, 5, 7, 3), (0, 4, 5, 1), (2, 3, 7, 6), (0, 1, 3, 2), (4, 6, 7, 5)]
    return np.array([[c[q[0]], c[q[i]], c[q[i + 1]]] for q in quads for i in (1, 2)])


def subdivide(tris, size):
    """Split triangles until no edge is longer than size, so a flat face has points across it, not just its corners."""
    import numpy as np
    while True:
        e = np.max([np.linalg.norm(tris[:, i] - tris[:, (i + 1) % 3], axis=1) for i in range(3)], axis=0)
        big = e > size
        if not big.any():
            return tris
        t = tris[big]
        m = [(t[:, i] + t[:, (i + 1) % 3]) / 2 for i in range(3)]
        new = np.concatenate([np.stack(x, 1) for x in ((t[:, 0], m[0], m[2]), (m[0], t[:, 1], m[1]),
                                                        (m[2], m[1], t[:, 2]), (m[0], m[1], m[2]))])
        tris = np.concatenate([tris[~big], new])


def turn(a, b):
    """The smallest rotation taking unit vector a onto b."""
    import numpy as np
    a, b = np.asarray(a, float), np.asarray(b, float)
    v, c = np.cross(a, b), float(a @ b)
    if c < -1 + 1e-12:                                                   # opposite: half a turn about any perpendicular
        p = np.cross(a, [1, 0, 0] if abs(a[0]) < 0.9 else [0, 1, 0])
        p /= np.linalg.norm(p)
        return 2 * np.outer(p, p) - np.eye(3)
    vx = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + vx + vx @ vx / (1 + c)


def mat2quat(R):
    import numpy as np
    w = math.sqrt(max(0.0, 1 + R[0, 0] + R[1, 1] + R[2, 2])) / 2
    if w > 1e-6:
        return np.array([w, (R[2, 1] - R[1, 2]) / (4 * w), (R[0, 2] - R[2, 0]) / (4 * w), (R[1, 0] - R[0, 1]) / (4 * w)])
    i = int(np.argmax(np.diag(R)))
    j, k = (i + 1) % 3, (i + 2) % 3
    s = math.sqrt(max(0.0, 1 + R[i, i] - R[j, j] - R[k, k])) * 2
    q = np.zeros(4)
    q[0], q[i + 1] = (R[k, j] - R[j, k]) / s, s / 4
    q[j + 1], q[k + 1] = (R[j, i] + R[i, j]) / s, (R[k, i] + R[i, k]) / s
    return q


def quat2mat(q):
    import numpy as np
    w, x, y, z = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def drop(ctx, R0, v0, ground, kscale=1.0, t_end=0.06):
    """One drop: the body from attitude R0 at v0 m/s onto ground, every part's contact a spring-damper with friction
    (all parts at once). Ends once the body has left the ground and no point would reach it again before t_end."""
    import mujoco
    import numpy as np
    pts, area, own, centre, radius = (ctx[k] for k in ("pts", "area", "own", "centre", "radius"))
    m, I_inv, inertia, at, cg, zeta = (ctx[k] for k in ("m", "I_inv", "inertia", "at", "cg", "zeta"))
    gd = GROUNDS[ground]
    kp = ctx["k_part"] * kscale
    dt = float(np.clip(0.1 / math.sqrt(4 * float(kp.max()) / m), 5e-8, 2e-5))   # omega dt 0.05 or less: peak within 0.2 %
    every = max(1, int(round(1e-5 / dt)))
    xml = (f'<mujoco><option timestep="{dt:.9g}" gravity="0 0 {-G}"><flag contact="disable"/></option><worldbody>'
           f'<body name="b"><freejoint/><inertial pos="0 0 0" quat="{" ".join(f"{x:.12g}" for x in ctx["q_in"])}" mass="{m:.12g}" '
           f'diaginertia="{" ".join(f"{x:.12g}" for x in ctx["w"])}"/></body></worldbody></mujoco>')
    mdl = mujoco.MjModel.from_xml_string(xml)
    dat = mujoco.MjData(mdl)
    dat.qpos[2] = 0.0005 - float((pts @ R0.T)[:, 2].min())              # the lowest point half a millimetre up
    dat.qpos[3:7] = mat2quat(R0)
    dat.qvel[2] = -v0
    mujoco.mj_forward(mdl, dat)
    nparts = len(centre)
    log_a, peak_part, peak_ground, touched, free_since = [], np.zeros(nparts), 0.0, False, None
    ez = np.array([0.0, 0.0, 1.0])
    for step in range(int(t_end / dt)):
        p, R = dat.qpos[:3].copy(), quat2mat(dat.qpos[3:7])              # from qpos: xpos lags a step (Highland's lesson)
        v, wb = dat.qvel[:3].copy(), dat.qvel[3:6].copy()
        ww = R @ wb
        Iw_inv = R @ I_inv @ R.T
        F, tau, fpart = np.zeros(3), np.zeros(3), np.zeros(nparts)
        cand = p[2] + (centre @ R.T)[:, 2] - radius < 0
        sel = cand[own]
        x = pts[sel] @ R.T + p
        pen = x[:, 2] < 0
        if pen.any():
            o, xi, dz = own[sel][pen], x[pen], -x[pen, 2]
            A = np.clip(-(area[sel][pen] @ R[2]), 0, None).sum(1)       # each point's area facing down, projected
            wgt = dz * A + 1e-30
            hit = np.unique(o)
            c = np.stack([np.bincount(o, wgt * xi[:, k], nparts) for k in range(3)], 1)[hit] / np.bincount(o, wgt, nparts)[hit, None]
            Ap = np.maximum(np.bincount(o, A, nparts)[hit], 1e-8)
            depth = np.zeros(nparts)
            np.maximum.at(depth, o, dz)
            r = c - p
            vc = v + np.cross(ww, r)
            kg = (2 * gd["E_star"] * np.sqrt(Ap / math.pi) if ground == "concrete" else
                  gd["winkler"] * Ap if ground == "turf" else np.full(len(hit), np.inf))
            K = 1 / (1 / kp[hit] + 1 / kg)
            rn = np.cross(r, ez)
            m_eff = 1 / (1 / m + np.einsum("ni,ij,nj->n", rn, Iw_inv, rn))   # the body's mass as the contact point feels it
            fn = np.maximum(0.0, K * depth[hit] - 2 * zeta[hit] * np.sqrt(K * m_eff) * vc[:, 2])
            if ground == "turf":
                fn = np.minimum(fn, gd["yield_pa"] * Ap)
            rx = np.zeros((len(hit), 3, 3))                                # friction: slide at mu fn, or stop the slip in one
            rx[:, 0, 1], rx[:, 0, 2], rx[:, 1, 2] = -r[:, 2], r[:, 1], -r[:, 0]   # step if that takes less (explicit
            rx -= rx.transpose(0, 2, 1)                                    # regularised friction blew up)
            wt = (np.eye(3) / m - rx @ Iw_inv @ rx)[:, :2, :2]
            vt = vc[:, :2]
            ft = -np.linalg.solve(wt, vt[:, :, None])[:, :, 0] / dt / max(int(cand.sum()), 1)
            over = (ft ** 2).sum(1) > (gd["mu"] * fn) ** 2
            ft[over] = -(gd["mu"] * fn / np.sqrt((vt ** 2).sum(1) + 1e-12))[over, None] * vt[over]
            f = np.column_stack([ft, fn])
            F, tau = f.sum(0), np.cross(r, f).sum(0)
            fpart[hit] = np.hypot(fn, np.hypot(ft[:, 0], ft[:, 1]))
        dat.xfrc_applied[1, :3], dat.xfrc_applied[1, 3:] = F, tau
        if step % every == 0:                                            # specific force at each part (what it feels)
            alpha = R @ (I_inv @ (R.T @ tau - np.cross(wb, inertia @ wb)))
            rr = (at - cg) @ R.T
            log_a.append(F / m + np.cross(alpha, rr) + np.cross(ww, np.cross(ww, rr)))
        peak_part = np.maximum(peak_part, fpart)
        peak_ground = max(peak_ground, float(np.linalg.norm(F)))
        touched |= bool(F.any())
        if touched and not F.any():                                      # off the ground: stop once no point heads back
            free_since = step * dt if free_since is None else free_since # before t_end (and 1 ms clear)
            if step * dt - free_since > 1e-3:
                xw = pts @ R.T + p
                vz = v[2] + (np.cross(ww, xw - p))[:, 2]
                down = vz < 0
                if not down.any() or (xw[down, 2] / -vz[down]).min() > t_end - step * dt:
                    break
        else:
            free_since = None
        mujoco.mj_step(mdl, dat)
    return dict(peak_part=peak_part, peak_ground=peak_ground, acc=np.array(log_a), dt=every * dt)   # acc: [time, part, xyz] m/s2


def main():
    from concurrent.futures import ProcessPoolExecutor
    import numpy as np

    s = json.load(sys.stdin)
    design = json.loads(Path(s["design"]).read_bytes())
    where = json.loads(Path(s["assembly"]).read_bytes())["parts"]
    base = Path(s["design"]).parent
    req = design.get("requirements", {}).get("drop", {})
    heights = s.get("heights_m") or req.get("height_m") or 2.0
    heights = heights if isinstance(heights, list) else [heights]
    grounds = s.get("grounds") or req.get("grounds") or ["concrete"]
    parts = {p["id"]: p for p in design.get("parts", [])}
    ids = [i for i in where if parts.get(i, {}).get("mass_g")]
    if not ids:
        done({"error": "no placed part has a mass_g"})
    mass = np.array([parts[i]["mass_g"] * parts[i].get("qty", 1) / 1000 for i in ids])
    at = np.array([where[i]["at"] for i in ids], float) / 1000
    lo, hi = (np.array([where[i][k] for i in ids], float) / 1000 for k in ("lo", "hi"))
    m = float(mass.sum())
    cg = (mass[:, None] * at).sum(0) / m
    inertia = np.zeros((3, 3))
    for mi, a, l, h in zip(mass, at, lo, hi):                            # each part a box of its size at its centroid
        r, sz = a - cg, h - l
        inertia += mi * ((r @ r) * np.eye(3) - np.outer(r, r)) + np.diag([sz[1] ** 2 + sz[2] ** 2, sz[0] ** 2 + sz[2] ** 2,
                                                                          sz[0] ** 2 + sz[1] ** 2]) * mi / 12
    size = float(np.linalg.norm(hi.max(0) - lo.min(0))) * 1000
    cell = max(0.5, size / 150)                                          # mm between skin points
    pts, area, own, k_part, zeta = [], [], [], [], []
    assumed = []
    for n, i in enumerate(ids):
        p = parts[i]
        if p.get("mesh"):
            tris = np.concatenate([read_stl(base / f) for f in ([p["mesh"]] if isinstance(p["mesh"], str) else p["mesh"])])
            tris = tris + np.array(p.get("pos", (0, 0, 0)), float)       # placed as Blender places it
        else:
            tris = box_tris(where[i]["lo"], where[i]["hi"])
        q, a = skin(subdivide(tris, cell), cell)
        pts.append(q / 1000 - cg)
        area.append(a / 1e6)
        own.append(np.full(len(q), n))
        dp = p.get("drop", {})
        k_part.append(dp.get("k_n_mm", K_DEFAULT) * 1000)
        if "k_n_mm" not in dp:
            assumed.append(i)
        zeta.append(dp.get("zeta", 0.2 if any(x in str(p.get("material", "")).lower() for x in SOFT) else 0.1))
    pts, area, own = np.vstack(pts), np.concatenate(area), np.concatenate(own)
    k_part, zeta = np.array(k_part), np.array(zeta)
    centre = np.array([pts[own == n].mean(0) for n in range(len(ids))])  # each part's points: a sphere round them
    radius = np.array([np.linalg.norm(pts[own == n] - centre[n], axis=1).max() for n in range(len(ids))])
    holds = []                                                           # (part index, [held_by with strength_n], hz)
    for n, i in enumerate(ids):
        hb = [h for h in parts[i].get("held_by", []) if h.get("strength_n")]
        if hb:
            k = sum(h.get("k_n_mm", 0) for h in hb) * 1000
            holds.append((n, hb, math.sqrt(k / mass[n]) / (2 * math.pi) if k else MOUNT_HZ, bool(k)))
    w, V = np.linalg.eigh(inertia)                                       # MuJoCo wants principal axes
    if np.linalg.det(V) < 0:
        V[:, 2] *= -1
    q_in = mat2quat(V)
    I_inv = np.linalg.inv(inertia)
    cd_area = req.get("cd_area_m2")

    def impact_speed(h):
        v = math.sqrt(2 * G * h)
        if cd_area:                                                      # with drag: its terminal speed and the approach
            vt = math.sqrt(2 * m * G / (1.225 * cd_area))
            v = vt * math.sqrt(1 - math.exp(-2 * G * h / vt ** 2))
        return v

    def attitudes():
        if isinstance(s.get("attitudes"), list):
            return [(f"down {a['down']}", "given", turn(np.array(a["down"], float) / np.linalg.norm(a["down"]), [0, 0, -1]))
                    for a in s["attitudes"]]
        out = []
        for name, kind, d in directions():
            if s.get("attitudes") == "faces" and kind != "face":
                continue
            d = np.array(d)
            if kind != "face":                                           # the point farthest that way, under the centre of mass
                d = pts[int(np.argmax(pts @ d))]
                d = d / np.linalg.norm(d)
            out.append((name, kind, turn(d, [0, 0, -1])))
        return out

    ctx = dict(pts=pts, area=area, own=own, k_part=k_part, zeta=zeta, centre=centre, radius=radius, m=m, w=w, q_in=q_in,
               I_inv=I_inv, inertia=inertia, at=at, cg=cg)
    cases = [(h, g, name, kind, R0) for h in heights for g in grounds for name, kind, R0 in attitudes()]
    with ProcessPoolExecutor(min(len(cases), os.cpu_count() or 1)) as ex:   # each case on its own core, as flight_sim's
        rs = list(ex.map(drop, *zip(*[(ctx, R0, impact_speed(h), g) for h, g, _, _, R0 in cases])))
        runs = []
        for (h, g, name, kind, R0), r in zip(cases, rs):
            g_peak = np.linalg.norm(r["acc"], axis=2).max(0) / G
            dem = {n: mass[n] * srs(r["acc"][:, n], r["dt"], hz) / len(hb) for n, hb, hz, _ in holds}
            runs.append(dict(height_m=h, ground=g, way=name, kind=kind, R0=R0, r=r, g=g_peak, hold=dem))
        worst = sorted(runs, key=lambda run: -run["r"]["peak_ground"])[:3]   # the worst three again at half and twice the
        again = [(run, ks) for run in worst for ks in (0.5, 2.0)]            # stiffness: how much the answer rests on it
        r2 = list(ex.map(drop, *zip(*[(ctx, run["R0"], impact_speed(run["height_m"]), run["ground"], ks) for run, ks in again])))
    spread = dict(ground_force=[x["peak_ground"] / max(run["r"]["peak_ground"], 1e-9) for (run, _), x in zip(again, r2)])

    def table(pick):
        best = {}
        for run in runs:
            for n, val in pick(run):
                if val > best.get(n, (-1,))[0]:
                    best[n] = (val, run)
        return best

    contact = table(lambda run: enumerate(run["r"]["peak_part"]))
    feel = table(lambda run: enumerate(run["g"]))
    hold = table(lambda run: run["hold"].items())
    label = lambda run: f'{run["way"]} ({run["kind"]}), {run["height_m"]:g} m on {run["ground"]}'
    out_parts, found = [], []
    for n, i in enumerate(ids):
        row = dict(part=i, mass_g=round(mass[n] * 1000, 1), peak_g=round(float(feel[n][0])), peak_g_run=label(feel[n][1]))
        if contact.get(n, (0,))[0] > 0:
            f, run = contact[n]
            row.update(contact_n=round(float(f)), contact_run=label(run))
            cap = parts[i].get("drop", {}).get("capacity_n")
            if cap:
                row["safety_factor"] = round(cap / f, 2)
                if cap < f:
                    found.append(dict(code="part_breaks", level="function", where=i,
                                      msg=f"{i} takes {f:.0f} N at the ground ({label(run)}) against {cap:.0f} N: safety factor {cap / f:.2f}"))
        out_parts.append(row)
    joints = []
    for n, hb, hz, given in holds:
        if n not in hold:
            continue
        load, run = hold[n]
        for h in hb:
            sf = h["strength_n"] / load
            joints.append(dict(part=ids[n], to=h["to"], load_n=round(load, 1), strength_n=h["strength_n"], sf=round(sf, 2),
                               mount_hz=round(hz), run=label(run)))
            if sf < 1:
                found.append(dict(code="joint_breaks", level="function", where=f"{ids[n]}>{h['to']}",
                                  msg=f"{ids[n]} on {h['to']}: {load:.0f} N ({label(run)}) against {h['strength_n']:.0f} N: "
                                      f"safety factor {sf:.2f}"))
    hit = [i for n, i in enumerate(ids) if contact.get(n, (0,))[0] > 0]
    if guessed := [i for i in assumed if i in hit]:
        found.append(dict(code="drop_stiffness_assumed", level="improve", where=", ".join(guessed),
                          msg=f"no drop.k_n_mm for {', '.join(guessed)}, which reach the ground: {K_DEFAULT:g} N/mm was used "
                              "(est). The peak goes as its square root: give it from stress_and_modes (a unit load where "
                              "it hits, held where it mounts) or a bench crush"))
    if unsure := [ids[n] for n, _, _, given in holds if not given]:
        found.append(dict(code="mount_frequency_assumed", level="improve", where=", ".join(unsure),
                          msg=f"no k_n_mm on the holds of {', '.join(unsure)}: their loads use the {MOUNT_HZ:g} Hz shock "
                              "response (est). A tap test on the mounted part gives its real frequency"))
    total = sum(p.get("mass_g", 0) * p.get("qty", 1) for p in parts.values())
    done(dict(mass_g=round(m * 1000, 1), left_out_g=round(total - m * 1000, 1), cg_mm=np.round(cg * 1000, 2).tolist(),
              heights_m=heights, grounds=grounds, impact_ms=[round(impact_speed(h), 2) for h in heights],
              runs=[dict(way=r["way"], kind=r["kind"], height_m=r["height_m"], ground=r["ground"],
                         ground_n=round(r["r"]["peak_ground"]), worst_g=round(float(r["g"].max())))
                    for r in sorted(runs, key=lambda r: -r["r"]["peak_ground"])],
              parts=sorted(out_parts, key=lambda x: -x.get("contact_n", 0)), joints=sorted(joints, key=lambda j: j["sf"]),
              stiffness_spread=dict(runs=[label(r) for r in worst],
                                    ground_force_x=[round(min(spread["ground_force"]), 2), round(max(spread["ground_force"]), 2)]),
              findings=found,
              notes=["est: one rigid body; the parts' own flex, folding arms and anything coming loose are left out. Faces "
                     "land flat, the hardest way. A prediction until a drop on a bench with an accelerometer agrees",
                     "stiffness_spread: the worst runs at half and twice every contact stiffness, the ground force's ratio "
                     "to the nominal: the answer rests on stiffnesses no one has measured unless drop.k_n_mm came from a test"]))


if __name__ == "__main__":
    main()
