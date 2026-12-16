"""Stand, squat, shove and walk a robot.xml in MuJoCo: the same controller, gains and grid for every robot.

The walk is the textbook one: feet planned ahead, the body's path from preview control of the balance point (Kajita 2003),
legs by inverse kinematics, the ankles and hips pushing back against tilt, and the next foot moved toward where the body is
falling. No learning and no tuning to a robot, so a better controller would walk both faster: it compares bodies, not best speeds.
Parts running into each other are not simulated here. Torque is cut at each joint's own peak, and falls to nothing at 1.3 x its ordered speed.
"""
import itertools
import math
from concurrent.futures import ProcessPoolExecutor

import mujoco
import numpy as np

G, DT = 9.81, 0.001
LEG = ("hip_yaw", "hip_roll", "hip_pitch", "knee", "ankle_pitch", "ankle_roll")


class Bot:
    def __init__(self, xml, peak, speed, payload=0.0):
        s = mujoco.MjSpec.from_file(xml)
        for a in list(s.actuators):
            s.delete(a)
        for e in list(s.equalities):
            s.delete(e)
        if not any(g.type == mujoco.mjtGeom.mjGEOM_PLANE for g in s.worldbody.geoms):
            s.worldbody.add_geom(type=mujoco.mjtGeom.mjGEOM_PLANE, size=[50, 50, 0.1])
        for j in s.joints:
            j.damping, j.stiffness, j.frictionloss = np.zeros_like(j.damping), np.zeros_like(j.stiffness), 0
            j.actfrclimited = mujoco.mjtLimited.mjLIMITED_FALSE
        for x in list(s.sites):
            if payload and x.name in ("l_hand", "r_hand"):
                b = x.parent.add_body(name="load_" + x.name, pos=x.pos)
                b.mass, b.inertia, b.explicitinertial = payload, [payload * 1e-3] * 3, True
        s.option.timestep, s.option.gravity, s.option.integrator = DT, [0, 0, -G], mujoco.mjtIntegrator.mjINT_IMPLICITFAST
        self.m = m = s.compile()
        self.d, self.k = mujoco.MjData(m), mujoco.MjData(m)
        self.names = list(peak)
        self.qa = np.array([m.joint(n).qposadr[0] for n in self.names])
        self.va = np.array([m.joint(n).dofadr[0] for n in self.names])
        self.top, self.fast = np.array([peak[n] for n in self.names]), 1.3 * np.array([speed[n] for n in self.names])
        self.lo, self.hi = m.jnt_range[[m.joint(n).id for n in self.names]].T
        self.ix = {n: i for i, n in enumerate(self.names)}
        self.pelvis = m.body("pelvis").id
        self.torso = int(m.jnt_bodyid[m.joint("waist_yaw").id])
        self.foot = {s: int(m.jnt_bodyid[m.joint(f"{s}_ankle_roll").id]) for s in "lr"}
        self.leg = {s: [self.ix[f"{s}_{n}"] for n in LEG] for s in "lr"}
        mujoco.mj_forward(m, self.k)
        self.mass = float(m.body_subtreemass[self.pelvis])
        self.f0 = {s: (self.k.xpos[b].copy(), self.k.xmat[b].reshape(3, 3).copy()) for s, b in self.foot.items()}
        # the sole's middle, from the contact shapes under each foot
        self.sole = {}
        for s, b in self.foot.items():
            g = [i for i in range(m.ngeom) if m.geom_bodyid[i] == b and m.geom_contype[i]]
            c = np.array([self.k.geom_xpos[i][:2] for i in g])
            e = np.array([m.geom_size[i][:2] for i in g])
            lo, hi = (c - e).min(0), (c + e).max(0)
            self.sole[s] = (np.r_[(lo + hi) / 2, 0.0], (hi - lo) / 2)

    def reset(self, q, z):
        mujoco.mj_resetData(self.m, self.d)
        self.d.qpos[2] = z
        self.d.qpos[self.qa] = q
        mujoco.mj_forward(self.m, self.d)

    def drive(self, q, dq, soft):
        e = q - self.d.qpos[self.qa]
        v = self.d.qvel[self.va]
        kp = self.top / soft
        room = np.clip(1 - np.abs(v) / self.fast, 0, 1) * 1.3
        lim = self.top * np.minimum(np.where(v * e > 0, room, 1), 1)
        tau = np.clip(kp * e + 0.06 * kp * (dq - v), -lim, lim)
        self.d.qfrc_applied[self.va] = tau
        return tau

    def tilt(self, b):
        """(rotation vector off upright, its rate), world axes, yaw left out"""
        R = self.d.xmat[b].reshape(3, 3)
        up = R[:, 2]
        v = np.zeros(6)
        mujoco.mj_objectVelocity(self.m, self.d, mujoco.mjtObj.mjOBJ_BODY, b, v, 0)
        return np.array([-up[1], up[0], 0]), np.r_[v[:2], 0]

    def lean(self, q, stance, kp=0.6, kd=0.08, meant=0.0):
        """The stance ankles and hips turned against the body's tilt."""
        e, w = self.tilt(self.pelvis)
        e = e - [0, math.sin(meant), 0]                            # a planned lean forward is no tilt
        q = q.copy()
        for s in stance:
            for n, g in (("ankle_pitch", 1.0), ("ankle_roll", 1.0), ("hip_pitch", 0.5), ("hip_roll", 0.5)):
                i = self.ix[f"{s}_{n}"]
                q[i] += g * (kp * e + kd * w) @ self.d.xaxis[self.m.joint(f"{s}_{n}").id]
        return np.clip(q, self.lo, self.hi)

    def ik(self, q, pel, feet):
        """Legs that put each foot flat at feet[s] (its frame's world position) with the pelvis upright at pel."""
        k, m = self.k, self.m
        k.qpos[:3], k.qpos[3:7] = pel, [1, 0, 0, 0]
        q = q.copy()
        err = 0
        for _ in range(6):
            k.qpos[self.qa] = q
            mujoco.mj_kinematics(m, k)
            mujoco.mj_comPos(m, k)
            err = 0
            for s, b in self.foot.items():
                J = np.zeros((6, m.nv))
                mujoco.mj_jacBody(m, k, J[:3], J[3:], b)
                R = self.f0[s][1] @ k.xmat[b].reshape(3, 3).T
                e = np.r_[feet[s] - k.xpos[b], 0.5 * np.array([R[2, 1] - R[1, 2], R[0, 2] - R[2, 0], R[1, 0] - R[0, 1]])]
                i = self.leg[s]
                A = J[:, self.va[i]]
                q[i] += np.clip(A.T @ np.linalg.solve(A @ A.T + 1e-5 * np.eye(6), e), -0.3, 0.3)
                q[i] = np.clip(q[i], self.lo[i], self.hi[i])
                err = max(err, np.linalg.norm(e[:3]))
            if err < 1e-4:
                break
        return q, err


def preview(zc, ref, dt, n=320):
    """Kajita's preview control: the body's path (position, speed) that keeps its balance point on ref."""
    A = np.array([[1, dt, dt * dt / 2], [0, 1, dt], [0, 0, 1]])
    B = np.array([[dt ** 3 / 6], [dt * dt / 2], [dt]])
    C = np.array([[1, 0, -zc / G]])
    At = np.block([[np.eye(1), C @ A], [np.zeros((3, 1)), A]])
    Bt = np.vstack([C @ B, B])
    Q, P = np.zeros((4, 4)), None
    Q[0, 0], Rr = 1.0, 1e-6
    P = Q.copy()
    for _ in range(3000):
        K = np.linalg.solve(Bt.T @ P @ Bt + Rr, Bt.T @ P @ At)
        N = At.T @ P @ (At - Bt @ K) + Q
        if np.abs(N - P).max() < 1e-9:
            break
        P = N
    Ac, X, g = At - Bt @ K, -At.T @ P @ np.array([[1.0], [0], [0], [0]]), []
    X = -(Ac.T @ P @ np.array([[1.0], [0], [0], [0]]))
    for i in range(n):
        g.append(float((np.linalg.solve(Bt.T @ P @ Bt + Rr, Bt.T) @ (P[:, :1] * -1 if i == 0 else X)).item()))
        if i:
            X = Ac.T @ X
    g, x, s = np.array(g), np.array([[ref[0]], [0.0], [0.0]]), 0.0
    r, xs = np.r_[ref, np.full(n, ref[-1])], []
    for i in range(len(ref)):
        s += (C @ x).item() - r[i]
        u = -K[0, 0] * s - (K[:, 1:] @ x).item() - g @ r[i + 1:i + 1 + n]
        x = A @ x + B * u
        xs.append((x[0, 0], x[1, 0]))
    return np.array(xs)


def walk(bot, v, Ts, soft, step_k, n=10, low=0.95, lift=0.05):
    """(metres a second kept up over the last n - 3 steps, or 0 if it fell; torques) for one setting."""
    dt, L = 0.005, v * Ts
    hipz = bot.f0["l"][0][2]
    P0 = bot.m.qpos0[2] if bot.m.nq else 1
    z0 = bot.k.xpos[bot.pelvis][2] if False else P0
    legl = z0 - hipz
    z = hipz + legl * low
    side = {s: bot.sole[s][0] for s in "lr"}
    start, t_end = 1.0, 1.0 + (n + 1) * Ts + 1.0
    N = int(t_end / dt)
    order = ["l" if i % 2 == 0 else "r" for i in range(n + 1)]                   # which foot swings in step i
    land = {"l": [0.0], "r": [0.0]}
    plan = []
    for i, s in enumerate(order):
        a = land[s][-1]
        b = L * (i + 0.5 if i == 0 else i) if i < n else land["r" if s == "l" else "l"][-1]
        b = L * (i + 1) if i < n else b
        plan.append((s, a, b))
        land[s].append(b)
    ref = np.zeros((N, 2))
    foot = {"l": np.zeros(N), "r": np.zeros(N)}
    up = {"l": np.zeros(N), "r": np.zeros(N)}
    mid = (side["l"] + side["r"]) / 2
    pos = {"l": 0.0, "r": 0.0}
    for i in range(N):
        t = i * dt - start
        k = int(t // Ts) if t >= 0 else -1
        for s in "lr":
            foot[s][i] = pos[s]
        if 0 <= k <= n:
            s, a, b = plan[k]
            o = "r" if s == "l" else "l"
            ph = (t - k * Ts) / Ts
            u = np.clip((ph - 0.1) / 0.8, 0, 1)
            foot[s][i] = a + (b - a) * (u - math.sin(2 * math.pi * u) / (2 * math.pi))
            up[s][i] = lift * (1 - math.cos(2 * math.pi * u)) / 2
            ref[i] = side[o][:2] + [pos[o], 0]
            if ph + dt / Ts >= 1:
                pos[s] = b
        else:
            ref[i] = mid[:2] + [(pos["l"] + pos["r"]) / 2, 0]
    bot.k.qpos[:] = bot.m.qpos0
    q = np.zeros(len(bot.names))
    pel = np.r_[0, 0, z]
    for _ in range(4):
        q, err = bot.ik(q, pel, {s: bot.f0[s][0] for s in "lr"})
        mujoco.mj_comPos(bot.m, bot.k)
        c = bot.k.subtree_com[bot.pelvis].copy()
        pel[:2] += mid[:2] - c[:2]
    if err > 2e-3:
        return 0.0, "legs can't reach the stance"
    off = pel - c
    X = preview(c[2], ref[:, 0], dt)
    Y = preview(c[2], ref[:, 1], dt)
    bot.reset(q, z + 0.001)
    bot.d.qpos[:2] = pel[:2]
    mujoco.mj_forward(bot.m, bot.d)
    w0 = math.sqrt(G / c[2])
    qs, sq, work, cnt, mark = q, np.zeros(len(q)), 0.0, 0, {}
    shift = {"l": np.zeros(2), "r": np.zeros(2)}
    for i in range(N):
        t = i * dt - start
        k = int(t // Ts) if t >= 0 else -1
        if 0 <= k <= n:
            s = plan[k][0]
            u = (t - k * Ts) / Ts
            com, vel = bot.d.subtree_com[bot.pelvis], bot.d.subtree_linvel[bot.pelvis] if False else None
            v6 = bot.d.qvel[:2]
            miss = (com[:2] + v6 / w0) - (np.array([X[i, 0], Y[i, 0]]) + np.array([X[i, 1], Y[i, 1]]) / w0)
            goal = np.clip(step_k * miss, -0.12, 0.12)
            if 0.1 < u < 0.85:
                shift[s] += (goal - shift[s]) * 0.05
            stance = ["r" if s == "l" else "l"] if 0.1 < u < 0.9 else ["l", "r"]
        else:
            stance = ["l", "r"]
        feet = {s: bot.f0[s][0] + np.r_[foot[s][i] + shift[s][0], shift[s][1], up[s][i]] for s in "lr"}
        q, _ = bot.ik(q, np.r_[X[i, 0] + off[0], Y[i, 0] + off[1], z], feet)
        dq = np.clip((q - qs) / dt, -20, 20)
        for _ in range(int(dt / DT)):
            tau = bot.drive(bot.lean(q, stance), dq, soft)
            mujoco.mj_step(bot.m, bot.d)
        qs = q
        if t > 2 * Ts and t < n * Ts:
            sq += tau ** 2
            work += np.abs(tau * bot.d.qvel[bot.va]).sum()
            cnt += 1
        for a in (3, n):
            if a not in mark and t >= a * Ts:
                mark[a] = float(bot.d.qpos[0]), t
        if bot.d.qpos[2] < 0.75 * z or bot.d.xmat[bot.pelvis][8] < 0.75 or not np.isfinite(bot.d.qpos).all():
            return 0.0, f"fell at step {max(k, 0)}"
    (xa, ta), (xb, tb) = mark[3], mark[n]
    return (xb - xa) / (tb - ta), dict(rms_Nm=dict(zip(bot.names, map(float, np.sqrt(sq / cnt)))), shaft_W=work / cnt)


def still(bot, q, z, seconds, push=None, path=None, trunk=None):
    """Seconds it stays up holding q (or path(t)), pushed or not; torques of its last second."""
    bot.reset(q, z)
    sq, work, n, lowest = np.zeros(len(q)), 0.0, 0, 0.0
    for i in range(int(seconds / DT)):
        t = i * DT
        want = path(t) if path else q
        dq = (path(t + 1e-3) - want) / 1e-3 if path else 0 * q
        bot.d.xfrc_applied[bot.torso, :3] = push if push is not None and 1 <= t < 1.1 else 0
        tau = bot.drive(bot.lean(want, "lr", meant=trunk(t) if trunk else 0.0), dq, 0.05)
        mujoco.mj_step(bot.m, bot.d)
        if bot.d.xmat[bot.pelvis][8] < 0.7 or bot.d.qpos[2] < 0.45 * z or not np.isfinite(bot.d.qpos).all():
            return t, None
        if t > seconds - 1:
            sq, work, n = sq + tau ** 2, work + np.abs(tau * bot.d.qvel[bot.va]).sum(), n + 1
        lowest = max(lowest, float(bot.d.qpos[bot.qa[bot.ix["l_knee"]]]))
    return seconds, dict(rms_Nm=dict(zip(bot.names, map(float, np.sqrt(sq / n)))), shaft_W=work / n, knee=math.degrees(lowest))


def one(a):
    xml, peak, speed, v, Ts, soft, k = a
    try:
        got, how = walk(Bot(xml, peak, speed), v, Ts, soft, k)
    except (np.linalg.LinAlgError, mujoco.FatalError) as e:
        got, how = 0.0, str(e)
    return v, (Ts, soft, k), got, how


def test(xml, peak, speed):
    out, b = {}, Bot(xml, peak, speed)
    z = float(b.m.qpos0[2])
    zero = np.zeros(len(b.names))
    out["mass"] = b.mass
    out["shove"] = {}
    for d, name in (((1, 0), "back"), ((-1, 0), "front"), ((0, -1), "left"), ((0, 1), "right")):
        lo, hi = 0.0, 1.0
        for _ in range(7):
            x = (lo + hi) / 2
            ok = still(b, zero, z, 5, push=np.r_[np.array(d) * b.mass * x / 0.1, 0])[0] == 5
            lo, hi = (x, hi) if ok else (lo, x)
        out["shove"][name] = lo
    p = Bot(xml, peak, speed, payload=5.0)
    s, out["stand"] = still(p, zero, z, 10)
    # the squat: shins as far forward as the ankles allow, the trunk leant so the weight stays over the middle of the feet
    mid = (p.sole["l"][0] + p.sole["r"][0])[0] / 2
    table, leans = [], []
    for deg in np.arange(0, 91, 5):
        kn, best = math.radians(deg), None
        an = min(kn / 2, math.radians(28))
        for le in np.radians(np.arange(-20, 70, 1)):
            q = zero.copy()
            for sd in "lr":
                q[p.ix[sd + "_shoulder_pitch"]] = math.radians(70) * deg / 90          # arms forward, as a person does
                q[p.ix[sd + "_knee"]], q[p.ix[sd + "_ankle_pitch"]], q[p.ix[sd + "_hip_pitch"]] = kn, an, kn - an + le
            if (q > p.hi + 1e-6).any():
                continue
            p.k.qpos[:] = p.m.qpos0
            p.k.qpos[3:7] = [math.cos(le / 2), 0, math.sin(le / 2), 0]
            p.k.qpos[p.qa] = q
            mujoco.mj_kinematics(p.m, p.k)
            mujoco.mj_comPos(p.m, p.k)
            f = np.mean([p.k.xpos[p.foot[sd]] - p.f0[sd][0] for sd in "lr"], axis=0)
            off = max(abs(p.k.subtree_com[p.pelvis][0] - f[0] - mid), 0.04) + 1e-3 * abs(le)       # within 40 mm of the feet's middle, then as upright as it can
            if best is None or off < best[0]:
                best = off, q, le
        table.append(best[1] if best else table[-1])
        leans.append(best[2] if best else leans[-1])
    table, leans = np.array(table), np.array(leans)
    table[0], leans[0] = 0, 0

    def along(table, t):
        u = np.clip((t - 1) / 2.5, 0, 1) if t < 4 else 1 - np.clip((t - 4) / 2.5, 0, 1)
        u = u * u * (3 - 2 * u) * (len(table) - 1)
        i = min(int(u), len(table) - 2)
        return table[i] + (table[i + 1] - table[i]) * (u - i)
    s, how = still(p, zero, z, 8, path=lambda t: along(table, t), trunk=lambda t: along(leans, t))
    out["squat"] = 1.0 if how and how["knee"] > 85 else 0.5 * s / 8
    out["squat_how"] = f"up for {s:.1f} of 8 s, knee to {how['knee']:.0f} degrees" if how else f"fell after {s:.1f} s"
    best, out["walk04"], tried = (0.0, "never finished 10 steps"), None, []
    with ProcessPoolExecutor(5) as pool:
        miss = 0
        for v in np.arange(0.2, 1.65, 0.1):
            jobs = [(xml, peak, speed, round(float(v), 2), *g) for g in itertools.product((0.4, 0.5, 0.6, 0.75), (0.05, 0.1), (0.0, 0.6, 1.0))]
            good = [(got, g, how) for _, g, got, how in pool.map(one, jobs) if got > 0.7 * v]
            tried.append(f"{v:.1f}: {len(good)} of {len(jobs)}")
            if good:
                g = max(good, key=lambda x: x[0])
                if g[0] > best[0]:
                    best = g[0], f"{g[0]:.2f} m/s with steps of {g[1][0]} s"
                if abs(v - 0.4) < 0.01:
                    out["walk04"] = min((x[2] for x in good), key=lambda h: h["shaft_W"])
                miss = 0
            else:
                miss += 1
                if miss == 3:
                    break
    out["speed"], out["how"] = best[0], best[1] + "; settings that stayed up: " + ", ".join(tried)
    return out
