"""The weekly film's motion: uv run --with mujoco python moves.py ROBOT_DIR MOVES_DIR OUT.npz

Takes moves made for people (Quaternius' Universal Animation Library 1 and 2, CC0), turns the robot's own joints to match
them inside its own ranges, keeps its feet on the floor, then lets the physics engine do the magnet and the fall. The
joint names are the spec book's, so any version can play the part. It is a film: nothing here says the robot can walk.
"""
import json
import math
import struct
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

FPS, FADE = 30, 0.6
X, Y, Z = np.eye(3)
AXES = np.array([[0, 0, 1], [1, 0, 0], [0, 1, 0]], float)         # the library is y up and faces z; the robot is z up and faces x
RIGS = [dict(hips="DEF-hips", chest="DEF-spine.003", head="DEF-head", upper="DEF-upper_arm.{S}", fore="DEF-forearm.{S}", hand="DEF-hand.{S}",
             thigh="DEF-thigh.{S}", shin="DEF-shin.{S}", foot="DEF-foot.{S}", index="DEF-f_index.0{n}.{S}", little="DEF-f_pinky.0{n}.{S}"),
        dict(hips="pelvis", chest="spine_03", head="Head", upper="upperarm_{s}", fore="lowerarm_{s}", hand="hand_{s}", thigh="thigh_{s}", shin="calf_{s}",
             foot="foot_{s}", index="index_0{n}_{s}", little="pinky_0{n}_{s}")]


def unit(v):
    return v / max(np.linalg.norm(v), 1e-9)


def quat_mat(q):                                                   # x y z w
    x, y, z, w = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)], [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def turn(axis, deg):
    a, (x, y, z) = math.radians(deg), axis
    k = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    return np.eye(3) + math.sin(a) * k + (1 - math.cos(a)) * k @ k


def ease(t):
    t = np.clip(t, 0, 1)
    return t * t * t * (10 - 15 * t + 6 * t * t)                   # starts and stops with no jerk


class Library:
    """One .glb of clips."""

    def __init__(self, path):
        b = Path(path).read_bytes()
        n = struct.unpack("<I", b[12:16])[0]
        self.g, self.bin = json.loads(b[20:20 + n]), b[28 + n:]
        self.nodes = self.g["nodes"]
        self.up = {c: i for i, x in enumerate(self.nodes) for c in x.get("children", [])}
        self.at = {x.get("name"): i for i, x in enumerate(self.nodes)}
        self.rig = next(r for r in RIGS if r["hips"] in self.at)
        self.clips = {a["name"]: self.clip(a) for a in self.g["animations"]}
        self.rest = self.pose(next(c for c in self.clips if "TPose" in c), 0)

    def data(self, i):
        a = self.g["accessors"][i]
        v, k = self.g["bufferViews"][a["bufferView"]], {"SCALAR": 1, "VEC3": 3, "VEC4": 4}[a["type"]]
        if a["componentType"] != 5126 or v.get("byteStride", 4 * k) != 4 * k:
            raise SystemExit("this library packs its numbers in a way not read here")
        return np.frombuffer(self.bin, "<f4", a["count"] * k, v.get("byteOffset", 0) + a.get("byteOffset", 0)).reshape(-1, k).astype(float)

    def clip(self, a):
        tracks = {}
        for c in a["channels"]:
            s = a["samplers"][c["sampler"]]
            if "node" in c["target"] and s.get("interpolation", "LINEAR") != "CUBICSPLINE":
                tracks[c["target"]["node"], c["target"]["path"]] = (self.data(s["input"])[:, 0], self.data(s["output"]))
        return tracks, max(t[-1] for t, _ in tracks.values())

    def pose(self, name, t):
        """Every node's rotation and place in the robot's axes, at a time in a clip."""
        tracks = self.clips[name][0]
        done = {}

        def get(i, path, default):
            if (i, path) not in tracks:
                return np.array(self.nodes[i].get(path, default), float)
            ts, v = tracks[i, path]
            k = int(np.clip(np.searchsorted(ts, t, "right") - 1, 0, max(len(ts) - 2, 0)))
            if len(ts) == 1:
                return v[0]
            f, a, b = np.clip((t - ts[k]) / max(ts[k + 1] - ts[k], 1e-9), 0, 1), v[k], v[k + 1]
            return unit(a * (1 - f) + (b if path != "rotation" or a @ b > 0 else -b) * f) if path == "rotation" else a * (1 - f) + b * f

        def world(i):
            if i not in done:
                R, p, s = quat_mat(get(i, "rotation", (0, 0, 0, 1))), get(i, "translation", (0, 0, 0)), get(i, "scale", (1, 1, 1))
                if i in self.up:
                    RR, pp = world(self.up[i])
                    R, p = RR @ (R * s), RR @ p + pp
                else:
                    R = R * s
                done[i] = R, p
            return done[i]

        out = {}
        for name_, i in self.at.items():
            R, p = world(i)
            out[name_] = AXES @ (R / np.linalg.norm(R, axis=0)), AXES @ p
        return out

    def aims(self, name, t, loop=True):
        """What the robot is asked to match: which way each limb, and the front and top of each solid piece, points."""
        long = self.clips[name][1]
        now, rest = self.pose(name, t % long if loop else min(t, long)), self.rest
        moved = lambda n: now[n][0] @ rest[n][0].T
        r, out = self.rig, {}
        for k in ("hips", "chest", "head"):
            out[k] = moved(r[k])
        for s in "lr":
            n = {k: v.format(s=s, S=s.upper(), n="{n}") for k, v in r.items()}
            at = lambda k, i=1: now[n[k].format(n=i)][1]
            out |= {f"upper_{s}": unit(at("fore") - at("upper")), f"fore_{s}": unit(at("hand") - at("fore")), f"across_{s}": unit(at("index") - at("little")),
                    f"thigh_{s}": unit(at("shin") - at("thigh")), f"shin_{s}": unit(at("foot") - at("shin")), f"foot_{s}": moved(n["foot"])}
            a, b = unit(at("index") - at("hand")), unit(at("index", 3) - at("index", 2))
            out[f"curl_{s}"] = math.degrees(math.acos(np.clip(a @ b, -1, 1))) * 0.7
        return out


# what stands for each aim on the robot: (from body, to body) or a body whose own front and top count; and how much it matters
LIMBS = dict(upper=("shoulder_roll", "elbow", 1.0), fore=("elbow", "wrist_roll", 1.0), across=("little", "index", 0.35), thigh=("hip_pitch", "knee", 1.0),
             shin=("knee", "ankle_pitch", 1.0))
SOLID = dict(chest=("waist_yaw", 0.6), head=("neck_pitch", 0.7))


class Robot:
    def __init__(self, xml):
        import mujoco
        self.mj, self.m = mujoco, mujoco.MjModel.from_xml_path(str(xml))
        self.d = mujoco.MjData(self.m)
        self.j = {self.m.joint(i).name: i for i in range(self.m.njnt) if self.m.jnt_type[i] == mujoco.mjtJoint.mjJNT_HINGE}
        self.q = {n: self.m.jnt_qposadr[i] for n, i in self.j.items()}
        self.v = {n: self.m.jnt_dofadr[i] for n, i in self.j.items()}
        self.body = {n: self.m.jnt_bodyid[i] for n, i in self.j.items()}
        self.names = list(self.j)
        self.lo, self.hi = (np.array([self.m.jnt_range[self.j[n]][k] for n in self.names]) for k in (0, 1))
        self.soles = []                                            # the corners of both feet, in their own body
        for s in "lr":
            g = self.m.geom(f"frame_{s}_foot")
            R = np.zeros(9)
            mujoco.mju_quat2Mat(R, g.quat)
            self.soles += [(self.body[f"{s}_ankle_roll"], g.pos + R.reshape(3, 3) @ (g.size * (a, b, -1))) for a in (1, -1) for b in (1, -1)]

    def fk(self, hinge, root=None, at=(0, 0, 0)):
        q = np.zeros(self.m.nq)
        self.mj.mju_mat2Quat(q[3:7], (np.eye(3) if root is None else root).ravel())
        q[:3] = at
        for n, v in zip(self.names, hinge):
            q[self.q[n]] = v
        self.d.qpos[:] = q
        self.mj.mj_kinematics(self.m, self.d)
        self.mj.mj_comPos(self.m, self.d)
        return q

    def sole(self):
        return np.array([self.d.xpos[b] + self.d.xmat[b].reshape(3, 3) @ p for b, p in self.soles])

    def toe(self, s):
        return self.sole()["lr".index(s) * 4:][:2].mean(0)

    def match(self, aims, start):
        """The joint angles inside their ranges whose limbs point nearest the way the aims do; the last frame's break ties."""
        h, root, dofs = start.copy(), aims["hips"], [self.v[n] for n in self.names]
        sink, plant = aims.get("sink", 0.0), {}
        if sink > 1e-4:                                           # bending its knees: both feet stay exactly where they are when it stands
            self.fk(self.match({k: v for k, v in aims.items() if k != "sink"} | aims["legs"] | {"hips": aims["level"]}, start), aims["level"])
            plant = {s: self.toe(s) + np.array([0.3 * sink, 0, sink]) for s in "lr"}           # held by the toes: a heel may lift
        J = np.zeros((2, 3, self.m.nv))
        home = np.array([0.02 if any(k in n for k in ("shoulder", "elbow", "wrist")) else 0.0 for n in self.names])     # or an arm winds up against its stops and stays there
        for _ in range(25):
            self.fk(h, root)
            rows, errs = [], []
            for s in "lr":
                for k, (a, b, w) in LIMBS.items():
                    a, b, w = self.body[f"{s}_{a}"], self.body[f"{s}_{b}"], 0.1 if plant and k in ("thigh", "shin") else w
                    d = self.d.xpos[b] - self.d.xpos[a]
                    n = np.linalg.norm(d)
                    for i, x in enumerate((a, b)):
                        self.mj.mj_jac(self.m, self.d, J[i], None, self.d.xpos[x], x)
                    rows.append(w * (J[1] - J[0])[:, dofs] / n)
                    errs.append(w * (aims[f"{k}_{s}"] - d / n))
                if plant:
                    b = self.body[f"{s}_ankle_roll"]
                    self.mj.mj_jac(self.m, self.d, J[0], None, self.toe(s), b)
                    rows.append(15 * J[0][:, dofs])
                    errs.append(15 * (plant[s] - self.toe(s)))
            for k, (b, w) in (SOLID | {f"foot_{s}": (f"{s}_ankle_roll", 0.15 if plant else 0.6) for s in "lr"}).items():
                R = self.d.xmat[self.body[b]].reshape(3, 3)
                self.mj.mj_jac(self.m, self.d, None, J[0], self.d.xpos[self.body[b]], self.body[b])
                for c in (0, 2):
                    v = R[:, c]
                    rows.append(w * -np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]]) @ J[0][:, dofs])
                    errs.append(w * (aims[k][:, c] - v))
            A, e = np.vstack(rows), np.concatenate(errs)
            hold = 0.04
            step = np.linalg.solve(A.T @ A + (hold + 0.01) * np.eye(len(h)) + np.diag(home), A.T @ e + hold * (start - h) * 0.3 - home * h)
            new = np.clip(h + np.clip(step, -0.3, 0.3), self.lo, self.hi)
            if np.abs(new - h).max() < 1e-3:
                break
            h = new
        for s in "lr":
            for f in ("index", "middle", "ring", "little", "thumb", "thumb_turn"):
                i, c = self.names.index(f"{s}_{f}"), aims[f"curl_{s}"] * (0.45 if f == "thumb" else 1)
                h[i] = np.clip(math.radians(35 if f == "thumb_turn" else c), self.lo[i], self.hi[i])
        return h


def look(yaw=0, pitch=0):
    return turn(Z, yaw) @ turn(Y, pitch)                           # + pitch looks down


def keys(t, *marks):
    """Eased values between (time, value) marks."""
    for (a, u), (b, v) in zip(marks, marks[1:]):
        if t < b:
            return np.asarray(u, float) + (np.asarray(v, float) - u) * ease((t - a) / (b - a))
    return np.asarray(marks[-1][1], float)


# --- what it does ------------------------------------------------------------------------------------------------------
DOWN = np.array([0.03, 0, -1.0])


def limp(t, a):                                                    # standing straight, switched off
    for s, y in (("l", 1), ("r", -1)):
        a |= {f"upper_{s}": unit(np.array([0, 0.06 * y, -1])), f"fore_{s}": unit(np.array([0.10, 0.02 * y, -1])), f"across_{s}": X, f"thigh_{s}": unit(np.array([0.03, 0.02 * y, -1])),
              f"shin_{s}": unit(np.array([-0.05, 0, -1])), f"foot_{s}": np.eye(3), f"curl_{s}": 25}
    return a | dict(hips=np.eye(3), chest=np.eye(3), head=look(0, 28))


def stand(a, lean=0.0):                                            # the library's easy stance, its legs left alone so that no foot slides from beat to beat
    tilt = turn(Y, lean)
    a["hips"], a["chest"] = tilt @ a["hips"], tilt @ a["chest"]
    return a


def swoop(t, *marks):
    """A path through (time, value, speed) marks."""
    for (a, u, p), (b, v, q) in zip(marks, marks[1:]):
        if t < b:
            x, h = max(0.0, (t - a) / (b - a)), b - a
            return (1 + 2 * x) * (1 - x) ** 2 * u + x * (1 - x) ** 2 * h * p + x * x * (3 - 2 * x) * v + x * x * (x - 1) * h * q
    return marks[-1][1]


def arm(a, s, f, upper, fore, across=None, curl=18):
    """Carries one arm a fraction f of the way to a pose."""
    for k, v in (("upper", upper), ("fore", fore), ("across", across)):
        if v is not None:
            a[f"{k}_{s}"] = unit(a[f"{k}_{s}"] * (1 - f) + f * unit(np.array(v, float)))
    a[f"curl_{s}"] = a[f"curl_{s}"] * (1 - f) + f * curl


def rest_arms(a):
    for s, y in (("l", 1), ("r", -1)):
        arm(a, s, 1, (0.02, 0.13 * y, -1), (0.22, 0.02 * y, -1), (1, 0, 0), 28)


LEG = [0.42, 0.42]                                                 # m, thigh and shin; main sets the robot's own
BEND = np.linspace(0, 78, 79)


def crouch(a, drop):                                               # lowers the hips this many metres, the feet where they were
    down = LEG[0] * (1 - np.cos(np.radians(BEND))) + LEG[1] * (1 - np.cos(np.radians(0.40 * BEND)))
    b = float(np.interp(drop, down, BEND))
    a["sink"], a["level"], a["legs"] = float(drop), a["hips"], {f"{k}_{s}": a[f"{k}_{s}"] for k in ("thigh", "shin") for s in "lr"}
    for s in "lr":
        a[f"thigh_{s}"], a[f"shin_{s}"] = turn(Y, -b) @ a[f"thigh_{s}"], turn(Y, 0.40 * b) @ a[f"shin_{s}"]
    return stand(a, 0.5 * b)


AIR, DROP = 0.9, 0.55                                              # m up it is put together; s it hangs there awake before it falls
HIT = DROP + math.sqrt(2 * AIR / 9.81)
HOPS, HOP = (0.80, 1.55), 0.4                                      # s its two hops for joy start, and how long each is off the floor


def land(t, a):                                                    # its lights come on, it looks down, falls, sinks deep into its knees and comes up slowly
    hung, f = limp(t, dict(a)), ease((t - 0.1) / 0.7)
    rest_arms(a)
    for k, v in hung.items():                                      # its feet find their stance in the air
        a[k] = v * (1 - f) + a[k] * f
    v = 9.81 * (HIT - DROP)
    crouch(a, 0.05 * ease((t - DROP) / 0.35) if t < HIT else swoop(t, (HIT, 0.05, v), (HIT + 0.19, 0.30, 0), (HIT + 0.42, 0.285, -0.05), (HIT + 1.35, 0.0, 0)))
    f, g = ease((t - DROP + 0.15) / 0.45) * (1 - ease((t - HIT + 0.05) / 0.4)), ease((t - HIT + 0.1) / 0.4) * (1 - ease((t - HIT - 0.5) / 0.9))
    for s, y in (("l", 1), ("r", -1)):
        arm(a, s, f, (0.15, 0.85 * y, 0.30), (0.35, 0.60 * y, 0.60), None, 5)
        arm(a, s, g, (0.55, 0.28 * y, -0.75), (0.85, 0.0, -0.45), None, 30)
    a["head"] = look(*keys(t, (0, (0, 28)), (0.25, (0, 0)), (0.6, (0, 26)), (HIT, (0, 16)), (HIT + 0.3, (0, 34)), (HIT + 0.7, (0, 34)), (HIT + 1.5, (0, 8))))
    return a


def shake(t, a):                                                   # like a wet dog, from the head down
    stand(a)
    rest_arms(a)
    e = ease((t - 0.15) / 0.45) * (1 - ease((t - 1.15) / 0.7))
    w = [e * math.sin(2 * math.pi * 2.3 * t - lag) for lag in (0, 0.8, 1.5)]
    a["head"], a["chest"] = look(26 * w[0], 8 * e) @ turn(X, 8 * w[1]), turn(Y, 6 * e) @ turn(Z, 11 * w[1]) @ a["chest"]
    for s, y in (("l", 1), ("r", -1)):
        arm(a, s, e, (0.05 + 0.16 * y * w[1], 0.36 * y, -0.9), (0.2 + 0.3 * y * w[2], 0.30 * y, -0.8), None, 6)
    return a


def see(t, a):                                                     # where is it? one way, the other, and then: you
    stand(a)
    rest_arms(a)
    yaw, pitch = keys(t, (0, (0, 8)), (0.8, (38, -2)), (0.95, (38, -2)), (1.75, (-36, -5)), (1.9, (-36, -5)), (2.5, (5, 0)), (4, (5, 0)))
    a["chest"] = turn(Z, 0.3 * yaw) @ a["chest"]
    a["head"] = look(yaw, pitch) @ turn(X, 13 * ease((t - 2.4) / 0.5))
    return a


def joy(t, a):                                                     # two hops, both arms up
    stand(a)
    rest_arms(a)
    (a0, a1), up, v = HOPS, ease((t - 0.2) / 0.6) * (1 - ease((t - 2.0) / 0.7)), 4.905 * HOP
    crouch(a, swoop(t, (0.1, 0, 0), (a0 - 0.22, 0.15, 0), (a0, 0, -v), (a0 + 0.1, 0.03, 0), (a0 + HOP - 0.02, 0.03, 0), (a0 + HOP, 0.03, v), (a0 + HOP + 0.15, 0.16, 0), (a1, 0, -v), (a1 + 0.1, 0.03, 0),
                    (a1 + HOP - 0.02, 0.03, 0), (a1 + HOP, 0.03, v), (a1 + HOP + 0.17, 0.17, 0), (a1 + HOP + 0.85, 0, 0)))
    for s, y in (("l", 1), ("r", -1)):
        arm(a, s, up, (0.30, 0.70 * y, 0.45 + 0.12 * math.sin(7 * t)), (0.15, 0.10 * y, 1), None, 40)
    a["head"] = look(4, -6 * up) @ turn(X, 6 * math.sin(7 * t) * up)
    return a


def walk(t, a):
    a["head"] = look(3 * math.sin(1.5 * t), 2)
    return a


def wave(t, a):                                                    # a big one, with the head to one side
    f, w = ease(t / 0.5) * (1 - ease((t - 2.3) / 0.5)), math.sin(2 * math.pi * 1.7 * t)
    arm(a, "r", f, (0.12, -0.95, 0.25), (0.1, -0.1 - 0.45 * w, 1), (0, 1, 0.1), 4)
    a["head"] = look(-4, 2) @ turn(X, 9 * f * math.sin(2 * math.pi * 0.85 * t))
    return a


def proud(t, a):                                                   # hands on hips, chin up, a look to each side
    f = ease(t / 0.6) * (1 - ease((t - 2.5) / 0.6))
    for s, y in (("l", 1), ("r", -1)):
        arm(a, s, f, (-0.35, 0.75 * y, -0.75), (0.45, -0.8 * y, -0.55), None, 55)
    a["head"] = look(*keys(t, (0, (0, 0)), (0.7, (16, -8)), (1.2, (16, -8)), (1.8, (-16, -8)), (2.3, (-16, -8)), (2.9, (0, 0))))
    return a


def waltz(t, a):                                                   # one slow turn on one leg, the arms opening and closing round it
    stand(a)
    rest_arms(a)
    f = ease(t / 1.0) * (1 - ease((t - 5.0) / 1.0))
    up = keys(t, (0, 0), (0.9, 0), (2.4, 1), (3.6, 1), (4.8, 0))
    for s, y in (("l", 1), ("r", -1)):
        low_u, low_f = np.array([0.55, 0.55 * y, -0.62]), np.array([0.75, -0.50 * y, -0.12])          # a ring in front
        high_u, high_f = ((0.15, 0.55, 0.82), (0.12, -0.62, 0.78)) if s == "l" else ((0.10, -0.98, -0.02), (0.42, -0.90, 0.12))
        arm(a, s, f, low_u * (1 - up) + np.array(high_u) * up, low_f * (1 - up) + np.array(high_f) * up, (0.3, 0, 1) if s == "l" else (0.9, 0.3, 0.2), 14)
    leg = ease((t - 1.2) / 0.9) * (1 - ease((t - 4.1) / 0.8))
    back = turn(Y, 9 * leg)
    a["hips"], a["chest"] = back @ a["hips"], back @ a["chest"] @ turn(Z, 16 * math.sin(math.pi * (t - 0.6) / 2.6) * f)
    a["thigh_l"], a["shin_l"] = unit(a["thigh_l"] * (1 - leg) + leg * np.array([0.05, 0.03, -1])), unit(a["shin_l"] * (1 - leg) + leg * np.array([-0.05, 0, -1]))
    a["thigh_r"] = unit(a["thigh_r"] * (1 - leg) + leg * np.array([-0.52, -0.16, -0.84]))
    a["shin_r"] = unit(a["shin_r"] * (1 - leg) + leg * np.array([-0.80, -0.06, -0.58]))
    a["foot_r"] = turn(Y, 62 * leg) @ a["foot_r"]
    a["yaw"] = 360 * keys(t, (0, 0), (0.9, 0), (4.7, 1))
    a["head"] = look(*keys(t, (0, (0, 2)), (1.0, (0, 10)), (2.5, (26, -14)), (3.6, (20, -14)), (5.2, (0, 2)))) @ turn(X, 6 * f)
    return a


def heart(t, a):                                                   # a hand to its chest, and a small bow
    f, bow = ease(t / 0.9) * (1 - ease((t - 2.3) / 0.9)), ease((t - 0.5) / 0.8) * (1 - ease((t - 1.6) / 0.8))
    stand(a, 15 * bow)
    rest_arms(a)
    arm(a, "r", f, (0.16, -0.42, -0.9), (0.50, 0.80, 0.34), (0, 0.1, 1), 10)
    a["head"] = turn(Y, 15 * bow) @ look(0, 12 * bow) @ turn(X, -5 * f)
    return a


def doom(t, a):                                                   # something is over it; it looks up, then at you, and bends to run
    stand(a)
    rest_arms(a)
    crouch(a, float(keys(t, (0, 0), (0.6, 0), (1.3, 0.03), (1.8, 0.03), (2.4, 0.12))))
    f = ease((t - 0.6) / 0.8)
    for s, y in (("l", 1), ("r", -1)):
        arm(a, s, f, (0.10, 0.45 * y, -0.85), (0.80, 0.25 * y, -0.30), None, 8)
    a["head"] = look(*keys(t, (0, (0, 0)), (0.3, (0, 0)), (1.0, (-6, -38)), (1.5, (-6, -38)), (2.0, (4, 2)), (3, (4, 2))))
    return a


AWAY = 32                                                          # deg to its left of straight at the camera, the way it runs


def flee(t, a):                                                    # one quick step, looking back up; it is already over it
    a["yaw"] = AWAY * ease(t / 0.9)
    a["head"] = a["hips"] @ look(*keys(t, (0, (-4, 2)), (0.35, (-4, 2)), (1.0, (30, -30)), (9, (30, -30))))
    return a


def kick(t, a):                                                    # what its motors try for once it is off the floor: still running, then a hand held out
    calm = limp(t, dict(a))
    f = ease((t - 1.4) / 1.4)
    a = {k: v if k in ("hips", "yaw") else v * (1 - f) + calm[k] * f for k, v in a.items()} | {"yaw": AWAY}
    arm(a, "r", ease((t - 1.3) / 0.8), (0.75, -0.45, -0.35), (0.9, -0.2, -0.3), (0, -1, 0), 8)
    a["head"] = look(-25 * f, 24 * f)
    return a


def lift(name, t):
    """How far a beat has its lowest foot off the floor."""
    if name == "build":
        return AIR
    if name == "land":
        return max(0.0, AIR - 4.905 * max(0.0, t - DROP) ** 2)
    return max([0.0] + [4.905 * (t - a) * (a + HOP - t) for a in HOPS]) if name == "joy" else 0.0


def two_steps(t):                                                  # the walk's time 1.2 s is the easy stance's feet: from there round to there again, so it starts and stops standing
    x = min(t / 2.0, 1.0)
    return 1.2 + 1.333 * x * x * (3 - 2 * x)


def quick_step(t):
    return 1.2 + 1.7 * (t - 0.3 * (1 - math.exp(-t / 0.3)))


ACT = [  # (beat, seconds, clip, its speed or its time at a time, what is changed)
    ("build", 3.4, "Idle_Loop", 0, limp), ("land", 2.6, "Idle_Loop", 0.8, land), ("shake", 1.7, "Idle_Loop", 0.8, shake), ("see", 3.0, "Idle_Loop", 0.8, see),
    ("joy", 2.6, "Idle_Loop", 0.8, joy), ("walk", 1.9, "Walk_Loop", two_steps, walk), ("wave", 3.0, "Idle_Loop", 0.8, wave), ("heart", 3.0, "Idle_Loop", 0.8, heart),
    ("waltz", 6.0, "Idle_Loop", 0.8, waltz), ("proud", 3.1, "Idle_Loop", 0.8, proud), ("doom", 2.4, "Idle_Loop", 0.8, doom), ("flee", 1.0, "Walk_Loop", quick_step, flee),
    ("kick", 5.0, "Jog_Fwd_Loop", 0.8, kick)]                       # the last is not seen: it is what the motors aim at on the magnet


def act(bot, libs):
    """The whole performance as joint angles and the body's place, frame by frame."""
    fade = round(FADE * FPS)
    track, marks, high, h = [], {}, [], np.clip(np.zeros(len(bot.names)), bot.lo, bot.hi)
    for name, secs, clip, speed, change in ACT:
        lib = next(x for x in libs if clip in x.clips)
        loop, n = "Loop" in clip, round(secs * FPS)
        beat = []
        for i in range(n + fade):
            t = i / FPS
            a = lib.aims(clip, speed(t) if callable(speed) else t * speed, loop)
            a = change(t, a)
            h = bot.match(a, h)
            beat.append((h, a["hips"], a.get("yaw", 0.0)))
        over = len(track) - marks.get("_", 0)
        for i in range(min(fade, over)):                           # the last beat's tail runs under the next one's start
            f = ease((i + 1) / (fade + 1))
            (h0, R0, y0), (h1, R1, y1) = track[marks["_"] + i], beat[i]
            u, _, v = np.linalg.svd(R0 * (1 - f) + R1 * f)
            beat[i] = h0 * (1 - f) + h1 * f, u @ v, y0 % 360 * (1 - f) + y1 * f if y0 % 360 else y1
        track = track[:marks.get("_", 0)] + beat
        high += [lift(name, i / FPS) for i in range(n)]
        marks[name], marks["_"] = marks.get("_", 0), marks.get("_", 0) + n
    end = marks.pop("_")
    marks["end"] = end
    hinge = np.array([t[0] for t in track])
    for i, n in enumerate(bot.names):                              # an arm near straight can flip its twist from one frame to the next
        w = np.exp(-0.5 * (np.arange(-9, 10) / (FPS * (0.025 if any(k in n for k in ("hip", "knee", "ankle")) else 0.04 if "neck" in n or "waist" in n else 0.08))) ** 2)
        hinge[:, i] = np.convolve(np.pad(hinge[:, i], 9, mode="edge"), w / w.sum(), "valid")
    track = [(h, *t[1:]) for h, t in zip(hinge, track)]
    at, last, out = np.zeros(2), None, []
    for i, (h, R, yaw) in enumerate(track[:end]):
        q = bot.fk(h, turn(Z, yaw) @ R)
        s = bot.sole()
        low = s[:, 2].min()
        w = np.exp(-(s[:, 2] - low) / 0.006)
        w /= w.sum()
        if last is not None and not high[i]:
            at = at - w @ (s[:, :2] - last)                        # what carries it stays where it stood
        last = s[:, :2]
        q[:3] = *at, high[i] - low
        out.append(q)
    out, a = np.array(out), marks["flee"] - 24                      # hurrying, the weight jumps from foot to foot: even out the way
    w = np.exp(-0.5 * (np.arange(-24, 25) / 4) ** 2)
    for i in (0, 1):
        out[a:, i] = np.convolve(np.pad(out[a:, i], 24, mode="reflect", reflect_type="odd"), w / w.sum(), "valid")
    return out, marks


# --- the magnet and the yard: real physics ------------------------------------------------------------------------------
DISC, THICK, HIGH, MOUND = 1.4, 0.32, 2.35, [2.4, 2.4, 0.7]                                # m: the magnet's radius and half thickness; its face above the floor when it takes hold


def stl_box(path):
    b = Path(path).read_bytes()
    n = struct.unpack("<I", b[80:84])[0]
    v = np.frombuffer(b, np.dtype([("f", "<f4", 12), ("a", "<u2")]), n, 84)["f"][:, 3:].reshape(-1, 3) / 1000
    return (v.min(0) + v.max(0)) / 2, (v.max(0) - v.min(0)) / 2


def world(bot, root, heap=0, seed=1, torn=()):
    """The robot with every part solid to the world, a magnet, and a heap of loose parts if asked; torn joints have let go."""
    mj, x = bot.mj, ET.parse(root / "robot.xml").getroot()
    for j in torn:
        link = bot.m.body(bot.body[j]).name
        above = next(b for b in x.iter("body") if any(c.get("name") == link for c in b.findall("body")))
        piece = next(c for c in above.findall("body") if c.get("name") == link)
        above.remove(piece)
        for old in piece.findall("joint"):
            piece.remove(old)
        piece.insert(0, ET.Element("freejoint", name=f"torn {link}"))
        x.find("worldbody").append(piece)
        motors = x.find("actuator")
        for old in [k for k in motors if k.get("joint") == j]:
            motors.remove(old)
    s = mj.MjSpec.from_string(ET.tostring(x, encoding="unicode"))
    for g in s.geoms:
        if g.type == mj.mjtGeom.mjGEOM_PLANE:
            g.contype, g.conaffinity, g.friction = 2, 1, [0.8, 0.01, 0.001]
        else:
            g.contype, g.conaffinity, g.friction = 1, 2, [0.6, 0.01, 0.001]
    b = s.worldbody.add_body(name="magnet", mocap=True, pos=[0, 0, 9])
    b.add_geom(type=mj.mjtGeom.mjGEOM_CYLINDER, size=[DISC, THICK, 0], contype=2, conaffinity=1, priority=1, friction=[0.05, 0.01, 0.001])   # slippery: the engine takes a carried body for a still one, so its friction would drag; run() holds instead
    rng, scrap = np.random.default_rng(seed), []
    if heap:
        s.worldbody.add_geom(type=mj.mjtGeom.mjGEOM_ELLIPSOID, size=MOUND, contype=2, conaffinity=1, friction=[1.2, 0.02, 0.001])
        parts = []
        for p in json.loads((root / "design.json").read_bytes())["parts"]:
            m = [p["mesh"]] if isinstance(p.get("mesh"), str) else p.get("mesh") or []
            if m and not p.get("fastener"):
                boxes = [stl_box(root / f) for f in m]
                lo, hi = np.min([c - h for c, h in boxes], 0), np.max([c + h for c, h in boxes], 0)
                if max(hi - lo) > 0.07:
                    parts.append((p["id"], (lo + hi) / 2, (hi - lo) / 2))
        for i in range(heap):
            name, c, h = parts[rng.integers(len(parts))]
            r = 1.6 * math.sqrt(rng.random())
            a = rng.random() * 2 * math.pi
            b = s.worldbody.add_body(name=f"scrap{i}", pos=[r * math.cos(a), r * math.sin(a), 0.9 + 0.03 * i])
            b.add_freejoint(name=f"scrap{i}")
            b.quat = unit(rng.normal(size=4))
            b.add_geom(type=mj.mjtGeom.mjGEOM_BOX, size=np.maximum(h * 0.92, 0.004), contype=3, conaffinity=3, density=900, friction=[0.8, 0.01, 0.001])
            scrap.append((name, c.tolist()))
    s.option.timestep, s.option.cone = 0.002 if heap else 0.0005, mj.mjtCone.mjCONE_PYRAMIDAL
    m = s.compile()
    return m, mj.MjData(m), scrap


GRIP = ("neck", "shoulder")                                        # what goes to the magnet first
PULL = 30.0                                                        # times its weight, and up to three times that close to the face: it is slammed flat
AWAY, TRAVEL, FAR, UP = 2.0, 4.2, 8.5, 5.0                         # s it is held before it is hauled off; s and m sideways to the heap; m the face is up there


def run(bot, m, d, secs, magnet, pull=0.0, hold=0.0, until=None, aim=None, speed=1.0, since=0.0, stuck=None):
    """Steps the world for secs of film, at speed times real time; the magnet goes where magnet(t) says (place, turn) and pulls each part pull times its
    weight, what is in GRIP harder, so that it goes up head first; the motors go that firmly for the pose they start in, or for aim's, a row a frame. stuck keeps where on the face each part was caught: there it stays."""
    mj, frames = bot.mj, []
    have = [n for n in bot.names if mj.mj_name2id(m, mj.mjtObj.mjOBJ_JOINT, n) >= 0]
    body = [m.body(bot.m.body(i).name).id for i in range(1, bot.m.nbody)]
    out = [0, *body, m.body("magnet").id, *(m.body(f"scrap{i}").id for i in range(m.nbody - bot.m.nbody - 1))]
    qa, va = (np.array([getattr(m.joint(n), k)[0] for n in have]) for k in ("qposadr", "dofadr"))
    want, gain = d.qpos[qa].copy(), np.array([min(60.0, 0.35 * m.actuator(n).forcerange[1]) for n in have])
    sub, held = round(speed / FPS / m.opt.timestep), [2.2 if any(k in m.body(b).name for k in GRIP) else 0.9 for b in body]
    for f in range(round(secs * FPS)):
        if aim is not None:
            want = aim[min(f, len(aim) - 1)]
        for k in range(sub):
            t = speed * (f / FPS + k / sub / FPS)
            p, R = magnet(t)
            d.mocap_pos[0] = p
            mj.mju_mat2Quat(d.mocap_quat[0], R.ravel())
            d.xfrc_applied[:] = 0
            if pull:
                face, going = np.array(p) - THICK * R[:, 2], (np.array(p) - magnet(t - 0.01)[0]) / 0.01
                for i, (b, much) in enumerate(zip(body, held)):
                    spot = stuck.get(i)
                    if spot is None:                               # to the nearest place on the magnet's face
                        spot = R.T @ (d.xipos[b] - face) * (1, 1, 0)
                        spot = spot * min(1.0, 0.7 * DISC / max(np.linalg.norm(spot), 1e-6))
                    v = face + R @ spot - d.xipos[b]
                    far = np.linalg.norm(v)
                    if far < 0.16:
                        stuck[i] = spot
                    d.xfrc_applied[b, :3] = m.body_mass[b] * (9.81 * pull * min(1.0, 0.25 + (t + since) / 0.5) * v / max(far, 0.12) * min(3.0, (0.9 / (far + 0.35)) ** 2)
                                                              - (40.0 if far < 0.2 else 4.0) * (d.cvel[b, 3:] - going)) * much
            d.qfrc_applied[va] = hold * (gain * (want - d.qpos[qa]) - 0.08 * gain * d.qvel[va])
            mj.mj_step(m, d)
        frames.append((d.xpos[out].copy(), d.xquat[out].copy()))
        if until and until(d):
            break
    return frames


def carry_over(bot, m0, d0, m1, d1, fling, seed):
    """The same moment in a world where some joints have let go; the pieces keep their speed and are flung a little."""
    mj, rng = bot.mj, np.random.default_rng(seed)
    for i in range(m1.njnt):
        n, qa, va = m1.joint(i).name, m1.jnt_qposadr[i], m1.jnt_dofadr[i]
        free = m1.jnt_type[i] == mj.mjtJoint.mjJNT_FREE
        if n.startswith("torn "):
            b, v = m0.body(n[5:]).id, np.zeros(6)
            mj.mj_objectVelocity(m0, d0, mj.mjtObj.mjOBJ_XBODY, b, v, 0)
            d1.qpos[qa:qa + 7] = *d0.xpos[b], *d0.xquat[b]
            d1.qvel[va:va + 3] = 0.45 * v[3:] + fling * np.array([*rng.normal(size=2), abs(rng.normal()) + 0.6])
            d1.qvel[va + 3:va + 6] = rng.normal(size=3) * 5
        else:
            j = m0.joint(n)
            a, b = j.qposadr[0], j.dofadr[0]
            d1.qpos[qa:qa + (7 if free else 1)] = d0.qpos[a:a + (7 if free else 1)]
            d1.qvel[va:va + (6 if free else 1)] = d0.qvel[b:b + (6 if free else 1)]
    mj.mj_forward(m1, d1)


TORN = ("neck_yaw", "r_shoulder_yaw", "l_elbow", "l_knee")         # what breaks off when it lands


def ending(bot, root, q, marks):
    """It runs, the magnet has it, its legs still going; it is carried off, hung over the heap, dropped, and comes apart."""
    mj, taken, side = bot.mj, marks["kick"], lambda deg: turn(X, deg)
    way, now, before = q[:taken, :2], q[taken - 1], q[taken - 2]
    going = (way[-1] - way[-17]) / 16 * FPS
    print("running at m/s", np.round(np.linalg.norm(going), 2))
    # on the stage it comes down behind, waits, then runs it down
    chase, w = [], np.exp(-0.5 * (np.arange(-12, 13) / 5) ** 2)
    path = np.column_stack([np.convolve(np.pad(way[:, i], 12, mode="reflect", reflect_type="odd"), w / w.sum(), "valid") for i in (0, 1)])
    for f in range(taken):
        t = (f - marks["doom"]) / FPS
        run_ = ease((f - marks["flee"]) / (taken - marks["flee"]))
        z = float(keys(t, (-1.4, 14), (1.1, 4.5), ((marks["flee"] - marks["doom"]) / FPS - 0.2, 4.35), ((taken - marks["doom"]) / FPS, HIGH + THICK)))
        chase.append(np.array([*(path[f] + np.array([-1.0, -0.4]) * (1 - run_)), z, 1, 0, 0, 0]))
    m, d, _ = world(bot, root)
    names = [m.joint(n).qposadr[0] for n in bot.names]
    mj.mj_differentiatePos(bot.m, v := np.zeros(bot.m.nv), 1 / FPS, before, now)
    d.qpos[:7], d.qpos[names] = now[:7], now[[bot.q[n] for n in bot.names]]
    d.qvel[:3] = *going, 0
    d.qvel[[m.joint(n).dofadr[0] for n in bot.names]] = np.clip(v[[bot.v[n] for n in bot.names]], -8, 8)
    mj.mj_forward(m, d)
    # one move, from the stage to over the heap, as a load on a cable goes: s after it takes hold
    start, yard_at = chase[-1][:2], np.array([*(chase[-1][:2] + going * 0.7), 0]) + [0, FAR, 0]

    def path(t):
        x = (t - AWAY) / TRAVEL
        pulled = 5.77 * FAR / TRAVEL ** 2 * math.sin(2 * math.pi * min(max(x, 0.0), 1.0))         # about how hard it is hauled sideways, m/s2
        after = max(0.0, t - AWAY - TRAVEL)
        swing = math.sin(2.6 * after) * math.exp(-0.9 * after)
        at = *(start + going * 0.7 * (1 - math.exp(-t / 0.7)) + [0, FAR * ease(x) + 0.16 * swing]), THICK + HIGH + (UP - HIGH) * ease((t - 1.2) / 3.4)
        return at, side(4 * math.sin(3 * t) * math.exp(-t / 2) - 3.2 * pulled - 5 * swing)

    kick = q[taken:][:, [bot.q[n] for n in bot.names]]
    stuck = {}
    up = run(bot, m, d, AWAY, path, PULL, 0.35, aim=kick, stuck=stuck)
    had, going_on = d.qpos.copy(), d.qvel.copy()

    m, d, scrap = world(bot, root, heap=260)
    own, spun = bot.m.nq, bot.m.nv
    for _ in range(2500):                                          # the heap settles with the robot held out of the way
        d.qpos[:3], d.qvel[:spun] = (0, 0, 30), 0
        mj.mj_step(m, d)
    d.qpos[:own], d.qvel[:spun] = had, going_on                    # the very same moment, measured from the heap
    d.qpos[:3] -= yard_at
    mj.mj_forward(m, d)

    def swing(t):
        at, R = path(t + AWAY)
        return tuple(np.array(at) - yard_at), R

    let_go = TRAVEL + 1.2
    yard = run(bot, m, d, let_go, swing, PULL, 0.25, aim=kick[round(AWAY * FPS):], since=AWAY, stuck=stuck)
    robot = {m.body(bot.m.body(i).name).id for i in range(1, bot.m.nbody)}

    def hit(d):
        return any((m.geom_bodyid[c.geom1] in robot) != (m.geom_bodyid[c.geom2] in robot) and d.xpos[m.geom_bodyid[c.geom1]][2] < 2 for c in d.contact)

    yard += run(bot, m, d, 2.0, lambda t: swing(t + let_go), 0.0, 0.1, hit)
    broke = len(yard)
    best, head = None, 1 + bot.m.body(bot.body["neck_pitch"]).id - 1
    for seed in range(32):                                         # of these ways it can break, the one whose face ends up showing, to the camera's side
        m1, _, _ = world(bot, root, heap=260, torn=TORN)
        d1 = mj.MjData(m1)
        carry_over(bot, m, d, m1, d1, 1.6, seed)
        rest = run(bot, m1, d1, 1.7, lambda t: swing(t + 6), 0.0, 0.004, speed=0.35)      # the blow is slowed
        rest += run(bot, m1, d1, 6.3, lambda t: swing(t + 7), 0.0, 0.004)
        R = np.zeros(9)
        mj.mju_quat2Mat(R, rest[-1][1][head])
        face, p = R.reshape(3, 3)[:, 0], rest[-1][0][head]
        score = -1.5 * abs(face[2] - 0.2) + 0.6 * unit(face[:2]) @ unit(p[:2]) - 0.25 * np.linalg.norm(p[:2]) + 0.8 * face[0] + 0.4 * unit(p[:2])[0]
        flat = unit(np.array([*face[:2], 0.0]))                    # film.py's last camera place; how much of the face it sees past the scrap
        eye, hits = p + 0.95 * flat + np.array([0, 0, 0.32]), 0
        for y in (-0.05, 0, 0.05):
            for z in (0, 0.06, 0.12):
                to = p + R.reshape(3, 3) @ np.array([0.06, y, z]) - eye
                g = np.zeros(1, np.int32)
                mj.mj_ray(m1, d1, eye, unit(to), None, 1, -1, g)
                hits += g[0] >= 0 and m1.body(m1.geom_bodyid[g[0]]).name == bot.m.body(head).name
        score += 2.0 * hits / 9 + 0.4 * R[8]                           # and the right way up, for choice
        score -= 3.0 * (p[2] < 0.3 or np.linalg.norm(p[:2]) > 1.7)  # off the heap
        if best is None or score > best[0]:
            best = score, rest, seed, hits
    print("breaks on frame", broke, "of the yard; way", best[2], "score", round(best[0], 2), "face seen", f"{best[3]}/9")
    return chase, up, yard + best[1], scrap, broke, yard_at


def main():
    root, moves, to = map(Path, sys.argv[1:4])
    libs = [Library(p) for p in sorted(moves.rglob("*.glb")) if b'"animations"' in p.read_bytes()[:4_000_000]]
    bot = Robot(root / "robot.xml")
    hip, knee, ankle = (bot.m.body(bot.body[f"l_{k}"]).id for k in ("hip_pitch", "knee", "ankle_pitch"))
    bot.fk(np.zeros(len(bot.names)))
    LEG[:] = [float(np.linalg.norm(bot.d.xpos[b] - bot.d.xpos[a])) for a, b in ((hip, knee), (knee, ankle))]
    q, marks = act(bot, libs)
    pos, rot = [], []
    for x in q[:marks["kick"]]:
        bot.d.qpos[:] = x
        bot.mj.mj_kinematics(bot.m, bot.d)
        pos.append(bot.d.xpos.copy())
        rot.append(bot.d.xquat.copy())
    chase, up, yard, scrap, broke, yard_at = ending(bot, root, q, marks)
    q = q[:marks.pop("kick")]
    bot.d.qpos[:] = bot.m.qpos0                                    # as drawn: where every body is in the design's own places
    bot.mj.mj_kinematics(bot.m, bot.d)
    n = bot.m.nbody
    marks |= {"hit": marks["land"] + round(HIT * FPS), "taken": len(q), "yard": len(q) + len(up), "there": len(q) + len(up) + round(TRAVEL * FPS), "broke": len(q) + len(up) + broke, "end": len(q) + len(up) + len(yard)}
    head = [p[bot.body["neck_pitch"]][2] for p, _ in up]
    marks["clamp"] = len(q) + next(i for i, z in enumerate(head) if z > 0.97 * max(head[:FPS]))   # it meets the magnet
    pos += [p[:n] for p, _ in up + yard]
    rot += [r[:n] for _, r in up + yard]
    hinge = np.array([[x[bot.q[n]] for n in bot.names] for x in q])
    fast = np.abs(np.diff(hinge, axis=0)).max(0) * FPS
    print("frames", len(q), marks)
    print("fastest joints, rad/s:", sorted(((round(float(v), 1), n) for v, n in zip(fast, bot.names)), reverse=True)[:8])
    print("walked", q[marks["wave"]][:2] - q[marks["walk"]][:2])
    np.savez(to, qpos=q, pos=np.array(pos), rot=np.array(rot), bodies=[bot.m.body(i).name for i in range(n)], marks=json.dumps(marks), fps=FPS,
             magnet=np.array(chase + [np.concatenate((p[n], r[n])) for p, r in up + yard]), scrap=json.dumps(scrap), scrap_pos=np.array([p[n + 1:] for p, _ in yard]),
             scrap_rot=np.array([r[n + 1:] for _, r in yard]), drawn=bot.d.xpos.copy(), air=AIR, yard_at=yard_at, torn=[int(bot.body[j]) for j in TORN], disc=(DISC, THICK), mound=MOUND,
             owner=json.dumps({bot.m.geom(i).name: int(bot.m.geom_bodyid[i]) for i in range(bot.m.ngeom)}),
             joint=json.dumps({n: [int(bot.body[n]), int(bot.m.body_parentid[bot.body[n]])] for n in bot.names}))


if __name__ == "__main__":
    main()
