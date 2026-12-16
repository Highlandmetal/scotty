"""The grader's MuJoCo half: does the robot stand for ten seconds and squat, with each joint held by a servo that gives
no more than its motor's peak torque? And stay up when shoved, its weight well inside its feet? JSON in on stdin {model,
peak {joint: N m}, payload_kg, stand_s, knee_deg, push {N, s}}, JSON out. Run by grade.py
under uv with the MuJoCo robot_check uses.

Not modelled: backlash, gearbox friction, rotor inertia, sensor noise, or any balance control beyond holding the joints.
"""
import json
import math
import sys

SQUAT_S, SHOVE_S = 6.0, 3.0


def main(job):
    import mujoco
    import numpy as np
    spec = mujoco.MjSpec.from_file(job["model"])
    m = spec.compile()
    O = mujoco.mjtObj
    out = dict(mass_kg=float(m.body_subtreemass[0]), joints=[m.joint(j).name for j in range(m.njnt)],
               range_deg={m.joint(j).name: [math.degrees(x) for x in m.jnt_range[j]] if m.jnt_limited[j] else [-180, 180] for j in range(m.njnt)
                          if m.jnt_type[j] == mujoco.mjtJoint.mjJNT_HINGE})
    free = [j for j in range(m.njnt) if m.jnt_type[j] == mujoco.mjtJoint.mjJNT_FREE]
    pelvis = mujoco.mj_name2id(m, O.mjOBJ_BODY, "pelvis")
    if not free or pelvis < 0:
        return dict(out, error="no free joint, or no body called pelvis")
    for a in list(spec.actuators):                       # the grader's own servos, not the file's
        spec.delete(a)
    if not any(g.type == mujoco.mjtGeom.mjGEOM_PLANE for g in spec.worldbody.geoms):
        spec.worldbody.add_geom(type=mujoco.mjtGeom.mjGEOM_PLANE, size=[5, 5, 0.1])
    hung = 0
    for s in list(spec.sites):
        if s.name in ("l_hand", "r_hand"):
            b = s.parent.add_body(name=f"payload_{s.name}", pos=s.pos)
            b.mass, b.inertia, b.explicitinertial, b.ipos = job["payload_kg"], [job["payload_kg"] * 1e-3] * 3, True, [0, 0, 0]
            hung += 1
    out["payload_hands"] = hung
    spec.option.integrator = mujoco.mjtIntegrator.mjINT_IMPLICITFAST
    spec.option.timestep = 0.001
    spec.option.gravity = [0, 0, -9.81]                  # the file's own can't make it light, or hold it up
    spec.option.disableflags = 0
    for b in spec.bodies:
        b.gravcomp = 0
    for j in spec.joints:
        j.stiffness = np.zeros_like(j.stiffness)          # no springs or brakes the motors don't have
        j.damping = np.zeros_like(j.damping)
        j.frictionloss = 0
    for e in list(spec.equalities):
        spec.delete(e)
    LAG = 0.1                                            # s: damping over stiffness, for a joint with the whole body on it
    for n, top in job["peak"].items():                   # a servo holding its angle: full torque at 0.05 rad off, never more
        if n in out["joints"]:
            kp = top / 0.05
            a = spec.add_actuator(name=n, target=n, trntype=mujoco.mjtTrn.mjTRN_JOINT)
            a.gaintype, a.biastype = mujoco.mjtGain.mjGAIN_FIXED, mujoco.mjtBias.mjBIAS_AFFINE
            a.gainprm[0], a.biasprm[1], a.biasprm[2] = kp, -kp, -kp * LAG
            a.forcelimited, a.forcerange = True, [-top, top]
    m = spec.compile()
    d = mujoco.MjData(m)
    mujoco.mj_forward(m, d)
    J = {m.joint(j).name: (int(m.jnt_qposadr[j]), int(m.jnt_dofadr[j])) for j in range(m.njnt) if j not in free}
    names = [n for n in J if n in job["peak"]]
    da = [J[n][1] for n in names]
    if not names:
        return dict(out, error="no joint has a motor")
    act = [m.actuator(n).id for n in names]
    peak = np.array([job["peak"][n] for n in names])
    mg = float(m.body_subtreemass[pelvis]) * 9.81

    KNEE = math.radians(job["knee_deg"])
    torso = int(m.jnt_bodyid[m.joint("waist_yaw").id]) if "waist_yaw" in J else pelvis

    def play(target, seconds, push=None):
        mujoco.mj_resetData(m, d)
        mujoco.mj_forward(m, d)
        z0, up_s, used, low = float(d.xpos[pelvis][2]), 0.0, np.zeros(len(names)), float(d.xpos[pelvis][2])
        bent, sq, work, n, feet, com = 0.0, np.zeros(len(names)), 0.0, 0, [], []
        for k in range(int(seconds / m.opt.timestep)):
            t = k * m.opt.timestep
            d.ctrl[act] = target(t) + LAG * (target(t + 1e-3) - target(t)) / 1e-3      # where to be, and how fast it moves
            d.xfrc_applied[torso, :3] = push if push is not None and 1 <= t < 1 + job["push"]["s"] else 0
            mujoco.mj_step(m, d)
            tau = d.actuator_force[act]
            used = np.maximum(used, np.abs(tau) / peak) if t > 0.2 else used      # settling onto its feet is not judged
            sq, work, n = sq + tau ** 2, work + float(np.abs(tau * d.qvel[da]).sum()), n + 1
            if not np.isfinite(d.qpos).all():
                break
            z, tilt = float(d.xpos[pelvis][2]), float(d.xmat[pelvis][8])
            low = min(low, z)
            if "l_knee" in J:
                bent = max(bent, float(d.qpos[J["l_knee"][0]]))
            floor = 0.8 if target is still else 0.5
            if z < floor * z0 or tilt < math.cos(math.radians(30)):
                break
            up_s = t + m.opt.timestep
            if t > seconds - 1 and k % 20 == 0:          # its last second, as a foot can lift for an instant
                feet += [c.pos[:2].copy() for c in d.contact[:d.ncon]]
                com.append(d.subtree_com[pelvis][:2].copy())
        inside = None                                    # how far its centre of mass stands inside the box round its feet
        if feet:
            f, c = np.array(feet), np.mean(com, axis=0)
            inside = round(1000 * float(min((c - f.min(0)).min(), (f.max(0) - c).min())), 1)
        return dict(seconds=round(up_s, 2), of=seconds, pelvis_m=round(z0, 3), lowest_m=round(low, 3), com_inside_mm=inside, knee_deg=round(math.degrees(bent), 1), shaft_W=round(work / max(n, 1), 1),
                    rms_Nm={a: round(float(x), 3) for a, x in zip(names, np.sqrt(sq / max(n, 1)))},
                    used={n: round(float(u), 3) for n, u in zip(names, used)})

    zero = np.zeros(len(names))

    def still(t):
        return zero

    gain = np.array([1.0 if n.endswith("knee") else 0.5 if n.endswith(("hip_pitch", "ankle_pitch")) else 0.0 for n in names])

    def squat(t):                                        # still 1 s, down 2 s, up 2 s, still 1 s
        s = min(max((t - 1) / 2, 0), 1) if t < 3 else 1 - min((t - 3) / 2, 1)
        return gain * KNEE * s * s * (3 - 2 * s)

    out["weight_N"] = round(mg, 1)
    push = lambda x, y: np.array([x, y, 0]) * job["push"]["N"]
    return dict(out, stand=play(still, job["stand_s"]), squat=play(squat, SQUAT_S), shoved=play(still, SHOVE_S, push(1, 0)), shoved_side=play(still, SHOVE_S, push(0, 1)))


if __name__ == "__main__":
    try:
        print(json.dumps(main(json.loads(sys.stdin.read()))))
    except Exception as e:  # noqa: BLE001  (a robot file that can't be read is a zero, not a crash)
        print(json.dumps({"error": f"{type(e).__name__}: {e}"[:600]}))
