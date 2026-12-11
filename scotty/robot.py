"""Robot arm check in MuJoCo (Google DeepMind, Apache-2.0): the torque each joint needs to hold the arm against gravity
at its worst pose, the torque and speed a move asks of it (inverse dynamics), the reach, and what the move hits.

The design's `robot` block (or the tool's `robot` argument):
- model: the robot's MJCF (.xml) or URDF (.urdf) file, relative to the design file. MuJoCo reads both; Menagerie's
  models work as they are. A free-floating base (a humanoid's) is held where the model puts it: legs aren't loaded
  by standing here.
- end_effector: a site or body name (the last body if not given): where the payload hangs and the reach is measured
- payload_kg: a point mass at the end effector
- motors: {joint: {continuous_Nm, peak_Nm, max_speed_rad_s}}, at the joint (after any gearbox); N and m/s for a
  slide joint. A joint with no peak_Nm takes its actuator's forcerange x gear from the model, or the joint's own force
  limit (a URDF's effort), if it has one.
- trajectory: {times_s: [t0, t1, ...], waypoints: [[q, ...], ...], joints: [names] (every hinge and slide joint in
  the model's order if not given)}, angles in degrees, slides in mm; a clamped cubic spline through them (still at
  the first and last waypoint)
- samples: poses tried for the holding torque and the reach (2000)

run() checks the input in Scotty and starts this file under uv with MuJoCo; JSON in on stdin, JSON out.
"""
from __future__ import annotations

import json
import math
import shutil
import subprocess
import sys
from pathlib import Path

PKGS = ["mujoco==4.1.0", "numpy"]                # drop_sim's set: one MuJoCo in uv's cache
TIGHT = 0.2                                      # under 20 % margin is flagged to improve (est)


def run(spec: dict) -> dict:
    design = Path(spec["design"])
    if not design.is_file():
        return {"error": f"no design at {design}"}
    d = json.loads(design.read_bytes())
    rob = spec.get("robot") or d.get("robot")
    if not rob or not rob.get("model"):
        return {"error": "no robot block: robot {model (an MJCF .xml or URDF file next to the design), end_effector, "
                         "payload_kg, motors {joint: {continuous_Nm, peak_Nm, max_speed_rad_s}}, trajectory "
                         "{times_s, waypoints (deg; mm for slides), joints}}"}
    model = (design.parent / rob["model"]).resolve()
    if not model.is_file() or model.suffix.lower() not in (".xml", ".urdf", ".mjcf"):
        return {"error": f"robot.model: no MJCF or URDF file at {model}"}
    tr = rob.get("trajectory")
    if tr:
        t, w = tr.get("times_s") or [], tr.get("waypoints") or []
        if len(t) < 2 or len(t) != len(w) or any(b <= a for a, b in zip(t, t[1:])):
            return {"error": "trajectory: times_s rising, one waypoint per time, at least two"}
        if len({len(x) for x in w}) != 1:
            return {"error": "trajectory: every waypoint needs a value for each of its joints"}
    for j, r in (rob.get("motors") or {}).items():
        bad = [k for k, v in r.items() if k in ("continuous_Nm", "peak_Nm", "max_speed_rad_s") and not float(v) > 0]
        if bad:
            return {"error": f"motors.{j}: {', '.join(bad)} must be above zero"}
    if float(rob.get("payload_kg") or 0) < 0:
        return {"error": "payload_kg can't be negative"}
    uv = shutil.which("uv")
    if not uv:
        return {"error": "uv is not installed: see https://docs.astral.sh/uv/ (it fetches MuJoCo)"}
    job = dict(model=str(model), ee=rob.get("end_effector"), payload=float(rob.get("payload_kg") or 0),
               samples=int(rob.get("samples") or 2000), traj=tr)
    cmd = [uv, "run", "--no-project", "--quiet"] + [a for p in PKGS for a in ("--with", p)] + ["python", "-I", __file__]
    r = subprocess.run(cmd, input=json.dumps(job), capture_output=True, text=True, timeout=900)
    line = next((x for x in reversed(r.stdout.strip().splitlines()) if x.startswith("{")), None)
    if r.returncode or not line:
        return {"error": (r.stderr or r.stdout).strip()[-2000:]}
    res = json.loads(line)
    if "error" in res:
        return res
    return report(res, rob.get("motors") or {})


def margin(need, have):
    return None if not have else round((have - need) / have, 3)


def report(res, motors):
    """Each joint against its ratings: pass/fail lines and findings."""
    unknown = sorted(set(motors) - {j["name"] for j in res["joints"]})
    findings, lines = [], []

    def judge(j, what, need, have, unit, sev, est=False):
        if have is None:
            return
        m = margin(need, have)
        tag = " (est)" if est else ""
        if m < 0:
            lines.append(f"FAIL {j}: {what} {need:g} {unit} over its {have:g}{tag}")
            findings.append(dict(severity=sev, id=f"{j}_{what.replace(' ', '_')}",
                                 what=f"{j}: {what} {need:g} {unit} is over its rating {have:g} {unit}{tag}"))
        else:
            lines.append(f"PASS {j}: {what} {need:g} {unit} of {have:g} ({m:.0%} margin){tag}")
            if m < TIGHT:
                findings.append(dict(severity="improve", id=f"{j}_{what.replace(' ', '_')}_margin",
                                     what=f"{j}: {what} {need:g} {unit} leaves {m:.0%} of its {have:g} (under {TIGHT:.0%}){tag}"))

    for jt in res["joints"]:
        n, rate = jt["name"], dict(motors.get(jt["name"]) or {})
        unit = "N" if jt["slide"] else "N m"
        if "peak_Nm" not in rate and jt.get("model_peak"):
            rate["peak_Nm"] = jt["model_peak"]
            jt["peak_from_model"] = True
        jt["rating"] = rate or None
        judge(n, "holding torque", jt["hold"], rate.get("continuous_Nm"), unit, "function", est=True)
        judge(n, "holding torque against peak", jt["hold"], rate.get("peak_Nm"), unit, "safety", est=True)
        if "move_peak" in jt:
            judge(n, "move peak torque", jt["move_peak"], rate.get("peak_Nm"), unit, "safety")
            judge(n, "move RMS torque", jt["move_rms"], rate.get("continuous_Nm"), unit, "function")
            judge(n, "move peak speed", jt["move_speed"], rate.get("max_speed_rad_s"), "m/s" if jt["slide"] else "rad/s", "function")
    mv = res.get("move")
    if mv:
        for c in mv["self_collisions"]:
            findings.append(dict(severity="safety", id=f"hits_{c['a']}_{c['b']}",
                                 what=f"the move drives {c['a']} into {c['b']} at {c['t_s']} s ({c['depth_mm']} mm deep)"))
        for c in mv["world_contacts"]:
            findings.append(dict(severity="function", id=f"touches_{c['a']}_{c['b']}",
                                 what=f"the move touches {c['b']} with {c['a']} at {c['t_s']} s ({c['depth_mm']} mm deep)"))
        for o in mv["out_of_range"]:
            findings.append(dict(severity="function", id=f"{o['joint']}_out_of_range",
                                 what=f"{o['joint']}: waypoint {o['value']:g} is outside its range {o['range']}"))
        lines.append("PASS the move hits nothing" if not mv["self_collisions"] and not mv["world_contacts"]
                     else f"FAIL the move hits something: {len(mv['self_collisions'])} self, {len(mv['world_contacts'])} world")
    if unknown:
        findings.append(dict(severity="function", id="motors_unknown", what=f"motors names no joint in the model: {', '.join(unknown)}"))
    unrated = [j["name"] for j in res["joints"] if not j["rating"]]
    if unrated:
        res["notes"].append(f"no ratings for {', '.join(unrated)}: their torques are reported, not judged")
    return dict(res, checks=lines, findings=findings)


# ------------------------------------------------------------------------------------------------ under uv, MuJoCo
def spline(t, w, n):
    """A clamped cubic through waypoints w (rows) at times t, still at both ends: q, qd, qdd at n times."""
    import numpy as np
    t, w = np.asarray(t, float), np.asarray(w, float)
    h, k = np.diff(t), len(t)
    v = np.zeros_like(w)
    if k > 2:                                    # acceleration continuous at the inner waypoints
        A, b = np.zeros((k - 2, k - 2)), np.zeros((k - 2, w.shape[1]))
        for i in range(1, k - 1):
            r = i - 1
            A[r, r] = 4 / h[i - 1] + 4 / h[i]
            if r > 0:
                A[r, r - 1] = 2 / h[i - 1]
            if r < k - 3:
                A[r, r + 1] = 2 / h[i]
            b[r] = 6 * (w[i] - w[i - 1]) / h[i - 1] ** 2 + 6 * (w[i + 1] - w[i]) / h[i] ** 2
        v[1:-1] = np.linalg.solve(A, b)
    ts = np.linspace(t[0], t[-1], n)
    i = np.clip(np.searchsorted(t, ts, side="right") - 1, 0, k - 2)
    hh, s = h[i][:, None], ((ts - t[i]) / h[i])[:, None]
    p0, p1, v0, v1 = w[i], w[i + 1], v[i], v[i + 1]
    q = (2 * s**3 - 3 * s**2 + 1) * p0 + (s**3 - 2 * s**2 + s) * hh * v0 + (-2 * s**3 + 3 * s**2) * p1 + (s**3 - s**2) * hh * v1
    qd = ((6 * s**2 - 6 * s) * p0 + (3 * s**2 - 4 * s + 1) * hh * v0 + (-6 * s**2 + 6 * s) * p1 + (3 * s**2 - 2 * s) * hh * v1) / hh
    qdd = ((12 * s - 6) * p0 + (6 * s - 4) * hh * v0 + (-12 * s + 6) * p1 + (6 * s - 2) * hh * v1) / hh**2
    return ts, q, qd, qdd


def solve(job):
    import mujoco
    import numpy as np
    O = mujoco.mjtObj
    spec = mujoco.MjSpec.from_file(job["model"])
    m0 = spec.compile()
    notes = []
    ee = job.get("ee")
    if ee and mujoco.mj_name2id(m0, O.mjOBJ_SITE, ee) >= 0:
        sid = mujoco.mj_name2id(m0, O.mjOBJ_SITE, ee)
        body, local = int(m0.site_bodyid[sid]), m0.site_pos[sid].tolist()
    elif ee and mujoco.mj_name2id(m0, O.mjOBJ_BODY, ee) >= 0:
        body, local = mujoco.mj_name2id(m0, O.mjOBJ_BODY, ee), [0.0, 0.0, 0.0]
    elif ee:
        return {"error": f"end_effector {ee}: no site or body by that name in the model"}
    else:
        body, local = m0.nbody - 1, [0.0, 0.0, 0.0]
        notes.append(f"end effector: the last body, {m0.body(body).name or body}, at its origin (name a site to choose)")
    bname = m0.body(body).name
    if job["payload"] > 0:
        if not bname:
            return {"error": "the end-effector body has no name: give end_effector a named site or body"}
        p = spec.body(bname).add_body(name="scotty_payload", pos=local)
        p.mass, p.inertia, p.explicitinertial = job["payload"], [job["payload"] * 1e-6] * 3, True
        p.ipos = [0, 0, 0]                                                  # else MjSpec puts the mass at pos again
        notes.append(f"payload: {job['payload']:g} kg as a point mass at the end effector")
    m = spec.compile()
    d = mujoco.MjData(m)
    ee_body = mujoco.mj_name2id(m, O.mjOBJ_BODY, bname) if bname else body
    ee_pos = lambda: d.xpos[ee_body] + d.xmat[ee_body].reshape(3, 3) @ np.array(local)

    HINGE, SLIDE, FREE = (int(x) for x in (mujoco.mjtJoint.mjJNT_HINGE, mujoco.mjtJoint.mjJNT_SLIDE, mujoco.mjtJoint.mjJNT_FREE))
    J = [j for j in range(m.njnt) if int(m.jnt_type[j]) in (HINGE, SLIDE)]
    if not J:
        return {"error": "the model has no hinge or slide joints"}
    if FREE in m.jnt_type.tolist():
        notes.append("a free-floating base is held where the model puts it (standing loads on the legs aren't modelled)")
    slide = [int(m.jnt_type[j]) == SLIDE for j in J]
    lo, hi = np.empty(len(J)), np.empty(len(J))
    for i, j in enumerate(J):
        if m.jnt_limited[j]:
            lo[i], hi[i] = m.jnt_range[j]
        elif slide[i]:
            lo[i] = hi[i] = m.qpos0[m.jnt_qposadr[j]]
            notes.append(f"{m.joint(j).name}: a slide with no range is held at its rest place")
        else:
            lo[i], hi[i] = -math.pi, math.pi
    qa, da = m.jnt_qposadr[J], m.jnt_dofadr[J]
    names = [m.joint(j).name or f"joint {j}" for j in J]
    flags = m.opt.disableflags
    m.opt.disableflags = flags | mujoco.mjtDisableBit.mjDSBL_CONTACT | mujoco.mjtDisableBit.mjDSBL_CONSTRAINT
    anchor = None

    def at(q, qd=None, qdd=None):
        d.qpos[:] = m.qpos0
        d.qvel[:] = 0
        d.qacc[:] = 0
        d.qpos[qa] = q
        if qd is not None:
            d.qvel[da], d.qacc[da] = qd, qdd
        mujoco.mj_inverse(m, d)
        return d.qfrc_inverse[da].copy()

    def reach(q):
        at(q)
        return float(np.linalg.norm(ee_pos() - anchor))

    def refine(f, q, passes=2, n=41):
        """Joint by joint, the best of n values across each range, twice: the sampled worst made worse."""
        q, best = q.copy(), f(q)
        for _ in range(passes):
            for i in range(len(q)):
                for x in np.linspace(lo[i], hi[i], n):
                    c = q.copy()
                    c[i] = x
                    v = f(c)
                    if v > best:
                        q, best = c, v
        return q, best

    at(m.qpos0[qa])
    anchor = d.xanchor[J[0]].copy()
    rng = np.random.default_rng(0)
    poses = [m.qpos0[qa].copy(), np.clip(np.zeros(len(J)), lo, hi)] + list(lo + (hi - lo) * rng.random((job["samples"], len(J))))
    traj = job.get("traj")
    tj = None
    if traj:
        tnames = traj.get("joints") or names
        miss = [n for n in tnames if n not in names]
        if miss:
            return {"error": f"trajectory.joints: no hinge or slide joint named {', '.join(miss)}"}
        tj = [names.index(n) for n in tnames]
        w = np.asarray(traj["waypoints"], float)
        if w.shape[1] != len(tj):
            return {"error": f"trajectory: each waypoint needs {len(tj)} values ({', '.join(tnames)})"}
        w = w * np.array([1e-3 if slide[i] else math.pi / 180 for i in tj])
        ts, q, qd, qdd = spline(traj["times_s"], w, int(min(20000, max(500, (traj["times_s"][-1] - traj["times_s"][0]) / 0.002))))
        for k in range(0, len(ts), max(1, len(ts) // 200)):
            p = m.qpos0[qa].copy()
            p[tj] = q[k]
            poses.append(p)
    P = np.array(poses)
    T = np.array([at(p) for p in P])
    E = []
    for p in P:
        at(p)
        E.append(ee_pos() - anchor)
    E = np.array(E)

    out = []
    for i, n in enumerate(names):
        qw, tau = refine(lambda c: abs(at(c)[i]), P[int(np.abs(T[:, i]).argmax())])
        pose = {names[k]: round(float(qw[k] * 1000 if slide[k] else math.degrees(qw[k])), 1) for k in range(len(J))}
        out.append(dict(name=n, slide=bool(slide[i]), hold=round(tau, 3), hold_pose=pose,
                        range=[round(float(lo[i] * 1000 if slide[i] else math.degrees(lo[i])), 1),
                               round(float(hi[i] * 1000 if slide[i] else math.degrees(hi[i])), 1)]))
    for a in range(m.nu):                                                   # an actuator's force limit as a peak
        if int(m.actuator_trntype[a]) == int(mujoco.mjtTrn.mjTRN_JOINT) and m.actuator_forcelimited[a] and m.actuator_trnid[a, 0] in J:
            i = J.index(int(m.actuator_trnid[a, 0]))
            out[i]["model_peak"] = round(float(np.abs(m.actuator_forcerange[a]).max() * abs(m.actuator_gear[a, 0])), 3)
    for i, j in enumerate(J):                                               # a URDF's effort limit, or actuatorfrcrange
        if m.jnt_actfrclimited[j] and "model_peak" not in out[i]:
            out[i]["model_peak"] = round(float(np.abs(m.jnt_actfrcrange[j]).max()), 3)
    q_r, r = refine(reach, P[int(np.linalg.norm(E, axis=1).argmax())])
    res = dict(joints=out, notes=notes, samples=len(P),
               reach=dict(max_mm=round(r * 1000, 1), from_joint=names[0],
                          pose={names[k]: round(float(q_r[k] * 1000 if slide[k] else math.degrees(q_r[k])), 1) for k in range(len(J))},
                          box_mm=dict(min=[round(float(x) * 1000, 1) for x in E.min(0)], max=[round(float(x) * 1000, 1) for x in E.max(0)])))
    notes.append(f"holding torques: the worst of {len(P)} poses, then joint by joint across each range (est: a worse "
                 "pose may exist); no friction or gearbox losses, motor rotor inertia only if the model has armature")

    if traj:
        tau = np.array([at(_fill(m.qpos0[qa], tj, q[k]), _fill(np.zeros(len(J)), tj, qd[k]), _fill(np.zeros(len(J)), tj, qdd[k]))
                        for k in range(len(ts))])
        for c, i in enumerate(tj):
            out[i].update(move_peak=round(float(np.abs(tau[:, i]).max()), 3), move_rms=round(float(np.sqrt((tau[:, i] ** 2).mean())), 3),
                          move_speed=round(float(np.abs(qd[:, c]).max()), 4),
                          move_peak_at_s=round(float(ts[int(np.abs(tau[:, i]).argmax())]), 3))
        m.opt.disableflags = flags                                          # contacts back on for what the move hits
        hits, seen = dict(self_collisions=[], world_contacts=[]), set()
        for k in range(0, len(ts), max(1, len(ts) // 1000)):
            d.qpos[:] = m.qpos0
            d.qpos[qa] = _fill(m.qpos0[qa], tj, q[k])
            mujoco.mj_fwdPosition(m, d)
            for c in d.contact[:d.ncon]:
                if c.dist >= 0:
                    continue
                b1, b2 = int(m.geom_bodyid[c.geom1]), int(m.geom_bodyid[c.geom2])
                world = b1 == 0 or b2 == 0
                if world:
                    a, b = m.body(b1 or b2).name or str(b1 or b2), "the world"
                else:
                    a, b = sorted((m.body(b1).name or str(b1), m.body(b2).name or str(b2)))
                if (a, b) not in seen:
                    seen.add((a, b))
                    hits["world_contacts" if world else "self_collisions"].append(
                        dict(a=a, b=b, t_s=round(float(ts[k]), 3), depth_mm=round(-float(c.dist) * 1000, 1)))
        hits["out_of_range"] = [dict(joint=names[i], value=float(v), range=out[i]["range"])
                                for c, i in enumerate(tj) for v in np.asarray(traj["waypoints"], float)[:, c]
                                if not out[i]["range"][0] - 1e-6 <= v <= out[i]["range"][1] + 1e-6]
        res["move"] = dict(hits, duration_s=round(float(ts[-1] - ts[0]), 3), steps=len(ts))
    return res


def _fill(base, idx, vals):
    import numpy as np
    out = np.array(base, float)
    out[idx] = vals
    return out


if __name__ == "__main__":
    import warnings
    warnings.filterwarnings("ignore")
    try:
        print(json.dumps(solve(json.loads(sys.stdin.read()))))
    except ValueError as e:                                                   # MuJoCo's own words on a bad model
        print(json.dumps({"error": f"MuJoCo couldn't read the model: {e}"}))
