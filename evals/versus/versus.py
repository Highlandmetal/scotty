"""BENCH.md, run: uv run --with mujoco --with trimesh --with python-fcl --with manifold3d --with scipy python versus.py ROBOT_DIR OUT.json

Reads design.json, robot.xml and the drawn solids. What the design says about its own performance is never read.
"""
import json
import math
import re
import sys
from pathlib import Path

import fcl
import mujoco
import numpy as np
import trimesh

sys.path.insert(0, str(Path(__file__).parent))
import walk  # noqa: E402

SPEC = json.loads((Path(__file__).parents[1] / "weekly/spec.json").read_text())
JOINTS, FINGERS = list(SPEC["joints"]), ("thumb", "index", "middle", "ring", "little")
HANDS = [j for j in JOINTS if any(f in j for f in FINGERS)]
BODY = [j for j in JOINTS if j not in HANDS]
G9, RHO_HOT = 9.81, 1.724e-8 * (1 + 0.00393 * 110)                # copper at 130 C
out = []


def G(subject, what, value, detail=""):
    out.append(dict(subject=subject, what=what, value=round(float(np.clip(value, 0, 1)), 4), detail=str(detail)[:600]))
    print(f"{subject:12} {out[-1]['value']:.2f}  {what}: {str(detail)[:230]}", flush=True)


def words(p):
    return json.dumps({k: v for k, v in p.items() if k not in ("mesh", "cad", "held_by")}).lower()


class Robot:
    def __init__(self, root):
        self.root = Path(root)
        self.d = json.loads((self.root / "design.json").read_text())
        self.parts = {p["id"]: p for p in self.d["parts"]}
        self.m = mujoco.MjModel.from_xml_path(str(self.root / "robot.xml"))
        self.data = mujoco.MjData(self.m)
        self.J = {self.m.joint(j).name: j for j in range(self.m.njnt)}
        mujoco.mj_forward(self.m, self.data)
        self.R0, self.p0 = self.data.xmat.reshape(-1, 3, 3).copy(), self.data.xpos.copy()
        self.body, self.mesh = {}, {}
        xml = (self.root / "robot.xml").read_text()
        for g in range(self.m.ngeom):
            n = self.m.geom(g).name
            if n in self.parts:
                self.body[n] = int(self.m.geom_bodyid[g])
            k = self.m.geom_dataid[g]
            if k >= 0 and self.m.mesh(k).name in self.parts:
                self.body[self.m.mesh(k).name] = int(self.m.geom_bodyid[g])
        self.unplaced = [p for p in self.parts if p not in self.body]
        for p in self.body:
            f = self.parts[p].get("mesh") or []
            f = [self.root / x for x in (f if isinstance(f, list) else [f]) if (self.root / x).is_file()]
            if f:
                self.mesh[p] = trimesh.util.concatenate([trimesh.load(x, process=True) for x in f])
        assert "<joint" in xml
        self.act = {}
        for size, a in self.d["actuators"].items():
            for j in a["joints"]:
                self.act[j] = size

    def pose(self, q):
        self.data.qpos[:] = self.m.qpos0
        for n, v in q.items():
            self.data.qpos[self.m.jnt_qposadr[self.J[n]]] = v
        mujoco.mj_kinematics(self.m, self.data)
        mujoco.mj_comPos(self.m, self.data)

    def move(self, b):
        """(R, t in mm) that carry a point drawn in the standing robot to where body b has gone."""
        R = self.data.xmat[b].reshape(3, 3) @ self.R0[b].T
        return R, 1000 * (self.data.xpos[b] - R @ self.p0[b])

    def below(self, j):
        """Bodies that joint j carries."""
        b, s = int(self.m.jnt_bodyid[self.J[j]]), set()
        for k in range(self.m.nbody):
            i = k
            while i and i != b:
                i = int(self.m.body_parentid[i])
            if i == b:
                s.add(k)
        return s


class Clash:
    """Do any two drawn parts run into each other? Pairs that touch standing still are left out: they are joined or run on each other."""

    def __init__(self, r, only=None):
        self.r, self.o = r, {}
        for p, m in r.mesh.items():
            if p.startswith(("harness", "screws")) or (only and not only(p)):
                continue
            b = fcl.BVHModel()
            b.beginModel(len(m.vertices), len(m.faces))
            b.addSubModel(m.vertices, m.faces)
            b.endModel()
            self.o[p] = fcl.CollisionObject(b, fcl.Transform())
        self.box = {p: trimesh.bounds.corners(r.mesh[p].bounds) for p in self.o}
        self.touch = set()
        ids = list(self.o)
        for i, a in enumerate(ids):
            A = r.mesh[a].bounds
            for b in ids[i + 1:]:
                B = r.mesh[b].bounds
                if r.body[a] != r.body[b] and (A[0] <= B[1] + 0.3).all() and (B[0] <= A[1] + 0.3).all() and fcl.distance(self.o[a], self.o[b], fcl.DistanceRequest(), fcl.DistanceResult()) <= 0.3:
                    self.touch.add((min(a, b), max(a, b)))

    def hits(self, q):
        self.r.pose(q)
        T = {b: self.r.move(b) for b in set(self.r.body.values())}
        ids, lo, hi = list(self.o), [], []
        for p in ids:
            R, t = T[self.r.body[p]]
            self.o[p].setTransform(fcl.Transform(R, t))
            c = self.box[p] @ R.T + t
            lo.append(c.min(0))
            hi.append(c.max(0))
        lo, hi = np.array(lo), np.array(hi)
        near = np.argwhere(np.triu((lo[:, None] <= hi[None]).all(-1) & (lo[None] <= hi[:, None]).all(-1), 1))
        found = set()
        for i, j in near:
            a, b = ids[i], ids[j]
            k = (min(a, b), max(a, b))
            if self.r.body[a] != self.r.body[b] and k not in self.touch and fcl.collide(self.o[a], self.o[b], fcl.CollisionRequest(), fcl.CollisionResult()):
                found.add(k)
        return found


# ------------------------------------------------------------------------------------------------- the motors, as drawn
def motors(r):
    """{size: continuous and peak N m at the joint, motor constant, ...} off the solids in each actuator's own design."""
    R = {}
    for size, a in r.d["actuators"].items():
        f = r.root / a["design"]
        D = json.loads(f.read_text())
        S = {p["id"]: (p, trimesh.load(f.parent / p["mesh"], process=True)) for p in D["parts"] if p.get("mesh")}
        role = lambda p, w: w in (p["role"] if isinstance(p["role"], list) else [p["role"]])
        rad = lambda m: np.hypot(m.vertices[:, 0], m.vertices[:, 1])
        mag = next(m for p, m in S.values() if "magnet" in p["id"] and "enc" not in p["id"])
        wind = next((p, m) for p, m in S.values() if "wind" in p["id"])
        core = next((p, m) for p, m in S.values() if role(p, "stator") and "wind" not in p["id"])
        grade = float(re.search(r"n(\d\d)", next(str(p["material"]) for p, m in S.values() if m is mag).lower())[1])
        r_in, r_out, r_st = rad(mag).min(), rad(mag).max(), rad(core[1]).max()
        gap, hm, rg = r_in - r_st, r_out - r_in, (r_in + r_st) / 2
        stack = min(np.ptp(core[1].vertices[:, 2]), np.ptp(mag.vertices[:, 2]))
        Br = 0.195 * math.sqrt(grade) * (1 - 0.0011 * 80) * (0.95 if hm > 1.5 else 0.93)    # remanence at 100 C, less a coating and glue
        Bg = Br * hm / (hm + 1.1 * max(gap, 0.2))
        B1 = 4 / math.pi * Bg * math.sin(0.88 * math.pi / 2)
        slots = int((D.get("motor_drawn") or {}).get("slots") or (D.get("motor_design") or {}).get("Ns") or 24)
        pitch = 2 * math.pi * r_st / slots
        half = stack + 1.2 * pitch                                # mean length of half a turn: the stack and one end
        z = core[1].vertices[:, 2]
        cut = core[1].section(plane_origin=[0, 0, (z.min() + z.max()) / 2], plane_normal=[0, 0, 1]).to_2D()[0]
        r_root = rad(core[1]).min()
        slot = math.pi * (r_st ** 2 - r_root ** 2) - cut.area     # mm2 of room between the teeth
        vcu = 0.40 * slot * half                                  # concentrated round wire, 40 % of it copper
        Km = 0.933 * B1 * rg * stack * math.sqrt(vcu) / (half * math.sqrt(2 * RHO_HOT)) * 1e-6 * math.sqrt(1e-9) / 1e-3
        iron = abs(core[1].volume) * 7.65e-6
        ratio = math.prod(1 + g["ring"] / g["sun"] for g in D["gears"])
        eta = {1: 0.97, 2: 0.94, 3: 0.90}[len(D["gears"])]
        drawn = r.mesh[f"act_{a['joints'][0]}"]
        area = drawn.convex_hull.area * 1e-6
        want = SPEC["joints"][a["joints"][0]]
        poles = int((D.get("motor_drawn") or {}).get("poles") or (D.get("motor_design") or {}).get("p2") or 28)
        hz = want["speed_rad_s"] * 0.5 * ratio / (2 * math.pi) * poles / 2
        Pfe = 1.5 * iron * 12 * (hz / 400) ** 1.45
        h = 11.0                                                  # W/m2K, still air and radiation, 60 to 80 C over the room
        P = h * area * (130 - 35) / 1.3                           # 1.3: the winding runs hotter than the case
        cont = Km * math.sqrt(max(P - Pfe, 0)) * ratio * eta
        shear = 2 * math.pi * rg ** 2 * stack * 1e-9 * 60e3 * ratio * eta
        sf, hertz = teeth(D["gears"], 1.0)
        peak = min(shear, sf)                                     # at 1 N m a tooth root is sf times from yield, so sf is the torque at yield
        mass = sum(abs(m.volume) * rho(p) for p, m in S.values())
        R[size] = dict(Km=Km, cont=cont, peak=peak, shear=shear, tooth=sf, hertz=hertz, P=P, Pfe=Pfe, ratio=ratio, eta=eta, mass_g=mass, gap=gap, rg=rg, stack=stack, vcu=vcu, B1=B1,
                       design=D, solids=S, rad_s=want["speed_rad_s"], dia=max(np.ptp(drawn.vertices, axis=0)[i] for i in range(2)))
    return R


def rho(p):
    """g/mm3"""
    s = (str(p.get("material")) + p["id"]).lower()
    for k, v in (("wind", 4.6), ("copper", 4.6), ("ndfeb", 7.5), ("magnet", 7.5), ("7075", 2.81), ("6061", 2.7), ("ti-6al", 4.43), ("17-4", 7.78), ("silicon", 7.65), ("electrical", 7.65), ("bronze", 8.8),
                 ("bearing", 5.0), ("430", 7.7), ("1018", 7.87), ("fr", 2.4), ("pa12", 1.0)):
        if k in s:
            return v / 1000
    return 7.8e-3


def teeth(gears, T):
    """(root safety factor, worst Hertz pressure MPa) at T N m at the output; 17-4PH H900 is what both are cut from."""
    sf, worst = 1e9, 0.0
    for g in reversed(gears):
        zs, zp, zr, n, mod, b = (float(g[k]) for k in ("sun", "planet", "ring", "planets", "module_mm", "face_mm"))
        T = T / (1 + zr / zs)
        Ft = 2000 * T / (mod * zs) / n * 1.2
        y = 0.484 - 2.87 / min(zs, zp)
        sf = min(sf, 1170 * b * mod * y / Ft)
        u = zp / zs
        worst = max(worst, 189.8 * math.sqrt(Ft / (b * mod * zs) * (u + 1) / u * 2.5))      # ZE steel on steel, ZH2 = 1 / (cos2 sin 20) -> 2.5^2 below
    return sf, worst * math.sqrt(2.5)


# ------------------------------------------------------------------------------------------------- the hand
def rot(a, t):
    a = a / np.linalg.norm(a)
    K = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    return np.eye(3) + math.sin(t) * K + (1 - math.cos(t)) * K @ K


class Hand:
    """The left hand, its middle and end joints turning with the knuckle. The hinges are the holes or pins the phalanges share."""

    def __init__(self, r):
        self.r, self.f = r, {}
        for n in FINGERS:
            j = r.J[f"l_{n}"]
            k0, ax = 1000 * r.data.xanchor[j].copy(), r.data.xaxis[j].copy()
            segs = [p for p in (f"l_{n}_proximal", f"l_{n}_middle", f"l_{n}_distal") if p in r.mesh]
            hinge = [k0]
            for a, b in zip(segs, segs[1:]):                      # the next hinge: the round hub at the top of the next phalanx
                v = r.mesh[b].vertices
                pin = [r.mesh[p].bounds.mean(0) for p in (f"l_{n}_pin{len(hinge)}", f"l_{n}_pin") if p in r.mesh]
                if pin:
                    c = pin[0]
                else:
                    hub = v[v[:, 2] > v[:, 2].max() - 9]
                    c = np.r_[v[:, 0].mean(), hub[:, 1].mean(), self._hub(r.mesh[b])]
                hinge.append(c)
            self.f[n] = dict(segs=segs, hinge=hinge, axis=ax, tip=self._tip(r.mesh[segs[-1]]))

    @staticmethod
    def _hub(m):
        """Height of the hinge hole at the top of a phalanx: the middle of the topmost hub."""
        z = m.vertices[:, 2]
        e = m.vertices[z > z.max() - 0.5]
        w = np.ptp(m.vertices[z > z.max() - 12][:, 1]) / 2
        return z.max() - min(w, 5.0) if len(e) else z.max()

    @staticmethod
    def _tip(m):
        z = m.vertices[:, 2]
        v = m.vertices[z < z.min() + 4]
        return np.r_[v[:, :2].mean(0), z.min() + 4]

    def at(self, n, bend, turn=0.0, points=None):
        """Carry points (per segment) of finger n to knuckle angle `bend`, the others following it. For the thumb, turn is thumb_turn."""
        f = self.f[n]
        T, res = [], []
        R, t = np.eye(3), np.zeros(3)
        if n == "thumb":
            j = self.r.J["l_thumb_turn"]
            a, c = self.r.data.xaxis[j], 1000 * self.r.data.xanchor[j]
            R = rot(a, turn)
            t = c - R @ c
        for k, h in enumerate(f["hinge"]):
            A = rot(f["axis"], bend)
            R, t = R @ A, R @ (h - A @ h) + t
            T.append((R.copy(), t.copy()))
        for k, P in enumerate(points if points is not None else []):
            res.append(None if P is None else P @ T[k][0].T + T[k][1])
        return T, res


def hands(r, M):
    S = "hands"
    r.pose({})
    H = Hand(r)
    names = set(r.parts)
    moving = {}
    for n in FINGERS:
        seg = H.f[n]["segs"]
        linked = [p for p in names if p.startswith(f"l_{n}_") and re.search(r"link|rod\d|tendon|cable", p)]
        moving[n] = 1 + min(len(linked), len(seg) - 1) + (n == "thumb")
    G(S, "movements a drawn mechanism makes, of 22", sum(moving.values()) / 22, f"{sum(moving.values())}: {moving}")

    I, Lx = H.f["index"], H.f["little"]
    r.pose({})
    side = np.sign(H.f["thumb"]["hinge"][0][0] - I["hinge"][0][0]) or 1.0
    half = np.ptp(r.mesh["l_index_middle"].vertices[:, 0]) / 2
    palm = -np.sign((H.at("index", 0.6, points=[None, None, I["tip"][None]])[1][2][0] - I["tip"])[1]) * -1   # the way the fingers close

    def place(n, k, bend, off):
        T, _ = H.at(n, bend)
        f = H.f[n]
        if k == "tip":
            p = f["tip"]
        elif isinstance(k, tuple):                                # middle of a phalanx
            a = k[0]
            b = f["hinge"][a + 1] if a + 1 < len(f["hinge"]) else f["tip"]
            p, k = (f["hinge"][a] + b) / 2, (a,)
        else:
            p = f["hinge"][k]
        i = k[0] if isinstance(k, tuple) else (len(f["segs"]) - 1 if k == "tip" else k)
        return (p + off) @ T[i][0].T + T[i][1]
    skin = np.array([0, palm * 5.0, 0])
    ways = [("side of the index's first bone", "index", (0,), np.array([side * half, 0, 0])), ("side of its middle bone", "index", (1,), np.array([side * half, 0, 0])),
            ("index tip", "index", "tip", skin), ("middle tip", "middle", "tip", skin), ("ring tip", "ring", "tip", skin), ("little tip", "little", "tip", skin),
            ("little's end joint", "little", 2, skin), ("little's middle joint", "little", 1, skin), ("little's knuckle", "little", 0, skin), ("the crease below it", "little", 0, skin + [0, 0, 12])]
    angles = np.radians(np.arange(0, 91, 2.5))
    tip = np.array([H.at("thumb", b, t, [None] * (len(H.f["thumb"]["segs"]) - 1) + [H.f["thumb"]["tip"][None]])[1][-1][0] for t in angles for b in angles])
    score, miss = 0, []
    for k, (what, n, at, off) in enumerate(ways, 1):
        far = min(np.linalg.norm(tip - place(n, at, b, off), axis=1).min() for b in angles)
        miss.append(f"{what} {far:.0f} mm")
        score += far <= 15
    G(S, "thumb opposition (Kapandji), of 10", score / 10, f"{score}; nearest: " + ", ".join(miss))

    curl, why = [], []
    for n in FINGERS[1:]:
        f = H.f[n]
        others = [(p, trimesh.collision.CollisionManager()) for p in ("frame_l_palm",)]
        objs = {p: r.mesh[p] for p in r.mesh if r.body[p] == r.body["frame_l_palm"] and not p.startswith(("harness", "screws")) and not re.search(rf"{n}|knuckle_pin", p)}
        man = trimesh.collision.CollisionManager()
        for p, m in objs.items():
            man.add_object(p, m)
        still = set()
        best = 0
        for deg in range(0, 91, 5):
            T, _ = H.at(n, math.radians(deg))
            hit = None
            for k, p in enumerate(f["segs"]):
                X = np.eye(4)
                X[:3, :3], X[:3, 3] = T[k]
                yes, who = man.in_collision_single(r.mesh[p], X, return_names=True)
                who = {(p, w) for w in who}
                if deg == 0:
                    still |= who
                elif who - still:
                    hit = sorted(who - still)[0]
            if hit:
                why.append(f"{n} at {deg}: {hit[0]} on {hit[1]}")
                break
            best = deg
        mob = [1] + [1 if k < moving[n] else 0 for k in range(1, len(f["segs"]))]
        curl.append(best * len(f["segs"]))
    G(S, "finger curl, of 260 degrees", np.mean(curl) / 260, f"{[int(c) for c in curl]} degrees; " + "; ".join(why))

    m = M[r.act["l_index"]]
    lever = [np.linalg.norm(H.f[n]["hinge"][1] - H.f[n]["hinge"][0]) / 1000 for n in FINGERS[1:]]
    hook = sum(m["cont"] / x for x in lever) / G9
    G(S, "hook grip of one hand, of 20 kg", hook / 20, f"{hook:.1f} kg held, each finger {m['cont']:.2f} N m continuous, {m['peak']:.1f} peak")
    r.grip, r.grip_peak = hook, sum(m["peak"] / x for x in lever) / G9

    v = np.vstack([r.mesh[p].vertices for n in FINGERS[1:] for p in H.f[n]["segs"]] + [r.mesh["frame_l_palm"].vertices])
    top, end = r.mesh["frame_l_palm"].vertices[:, 2].max(), v[:, 2].min()
    kn = np.vstack([r.mesh[f"l_{n}_proximal"].vertices for n in FINGERS[1:]])
    L, W = top - end, np.ptp(kn[:, 0])
    ok = lambda a, b: np.clip(1 - (abs(a / b - 1) - 0.1) / 0.4, 0, 1)
    G(S, "the size of a man's hand, 188 x 86 mm", (ok(L, 188) + ok(W, 86)) / 2, f"{L:.0f} x {W:.0f} mm")
    G(S, "touch sensors", any(re.search(r"tactile|touch|force sens|fsr|pressure sens", words(p)) for p in r.parts.values()))
    soft = [i for i, p in r.parts.items() if re.search(r"distal|pad|tip|palm", i) and re.search(r"tpu|silicone|rubber|urethane|elastomer", words(p))]
    G(S, "soft grip surface", bool(soft), soft[:4] or "fingertips are hard plastic or metal")


# ------------------------------------------------------------------------------------------------- strength
def hold(r, M, kg, what, per_hand=0.5):
    """Worst joint's share of `what` torque, elbows bent square, kg in the hands."""
    r.pose({"l_elbow": math.pi / 2, "r_elbow": math.pi / 2})
    r.data.qvel[:] = 0
    mujoco.mj_forward(r.m, r.data)
    tau = r.data.qfrc_bias.copy()
    for s in ("l_hand", "r_hand"):
        i = r.m.site(s).id
        Jp = np.zeros((3, r.m.nv))
        mujoco.mj_jacSite(r.m, r.data, Jp, None, i)
        tau += Jp[2] * kg * per_hand * G9
    use = {j: abs(tau[r.m.jnt_dofadr[r.J[j]]]) / M[r.act[j]][what] for j in BODY if any(k in j for k in ("shoulder", "elbow", "wrist"))}
    w = max(use, key=use.get)
    return use[w], w


def strength(r, M):
    S = "strength"

    def most(what):
        lo, hi = 0.0, 200.0
        if hold(r, M, 0, what)[0] > 1:
            return 0.0, hold(r, M, 0, what)[1]
        for _ in range(30):
            x = (lo + hi) / 2
            lo, hi = (x, hi) if hold(r, M, x, what)[0] <= 1 else (lo, x)
        return lo, hold(r, M, lo, what)[1]
    a, ja = most("cont")
    b, jb = most("peak")
    G(S, "sustained load in both hands, of 30 kg", min(a, 2 * r.grip) / 30, f"arms {a:.1f} kg (limit {ja}), grip {2 * r.grip:.1f} kg")
    G(S, "instant load, of 50 kg", min(b, 2 * r.grip_peak) / 50, f"arms {b:.1f} kg (limit {jb}), grip {2 * r.grip_peak:.1f} kg")
    k, s = M[r.act["l_knee"]], M[r.act["l_shoulder_pitch"]]
    G(S, "peak knee torque, of 360 N m", k["peak"] / 360, f"{k['peak']:.0f} N m peak, {k['cont']:.0f} continuous")
    G(S, "peak arm torque, of 120 N m", s["peak"] / 120, f"{s['peak']:.0f} N m peak, {s['cont']:.0f} continuous")
    G(S, "knee peak torque for its weight, of 189 N m/kg", k["peak"] / k["mass_g"] * 1000 / 189, f"{k['peak'] / k['mass_g'] * 1000:.0f} N m/kg, {k['mass_g']:.0f} g as drawn")


# ------------------------------------------------------------------------------------------------- body
def body(r, C):
    S = "body"
    n = sum(j in r.J for j in JOINTS)
    G(S, "driven movements, of 56", n / 56, n)
    rng = np.random.default_rng(1)
    lim = {j: np.radians(SPEC["joints"][j]["range_deg"]) for j in BODY}
    top = 0.0
    tips = [p for p in r.mesh if re.fullmatch(r"l_middle_distal", p)]
    for pitch in np.radians(range(120, 171, 10)):
        for roll in np.radians(range(-10, 121, 10)):
            for yaw in (0, -1.5, 1.5):
                r.pose({"l_shoulder_pitch": pitch, "l_shoulder_roll": roll, "l_shoulder_yaw": yaw})
                R, t = r.move(r.body[tips[0]])
                top = max(top, (r.mesh[tips[0]].vertices[::7] @ R.T + t)[:, 2].max())
    floor = min(r.mesh[p].vertices[:, 2].min() for p in r.mesh if "foot" in p)
    G(S, "reach overhead, of 2.3 m", (top - floor) / 2300, f"{(top - floor) / 1000:.2f} m")
    got, why = [], []
    for j in BODY:
        lo, hi = lim[j]
        good = 0.0
        for end in (lo, hi):
            far = 0.0
            for s in np.linspace(0, 1, max(2, int(abs(math.degrees(end)) // 5) + 1))[1:]:
                h = C.hits({j: end * s})
                if h:
                    if not j.startswith("r_"):
                        why.append(f"{j} {math.degrees(end * s):.0f}: {' on '.join(sorted(h)[0])}")
                    break
                far = end * s
            good += abs(far)
        got.append(good / (hi - lo))
    G(S, "each joint's range before parts run into each other", np.mean(got), f"{sum(g > .99 for g in got)} of {len(got)} clear; " + "; ".join(why))
    bad, first, N = 0, {}, 400
    for _ in range(N):
        h = C.hits({j: rng.uniform(0.7 * a, 0.7 * b) for j, (a, b) in lim.items()})
        bad += bool(h)
        for p in h:
            first[p] = first.get(p, 0) + 1
    G(S, "400 random poses with no clash", 1 - bad / N, f"{N - bad} clear; most often " + ", ".join(f"{a}/{b} {c}" for (a, b), c in sorted(first.items(), key=lambda x: -x[1])[:4]))
    cover = [i for i, p in r.parts.items() if re.search(r"cover|shell|skin|shroud|fairing|garment|foam", i + str(p.get("name"))) and not re.search("head", i)]
    G(S, "covers over motors and wires", min(len(cover) / 10, 1), cover[:5] or "none but the head")
    sole = [i for i, p in r.parts.items() if re.search("sole|foot|pad", i) and re.search(r"tpu|rubber|vibram|urethane|silicone|neoprene|\beva\b", words(p))]
    G(S, "rubber or soft soles", bool(sole), sole or "bare metal feet")


# ------------------------------------------------------------------------------------------------- motors and gears
def actuators(r, M):
    S, n = "motors", len(JOINTS)
    want = lambda j: SPEC["joints"][j]["peak_Nm"]
    sf = {j: M[r.act[j]]["tooth"] / want(j) for j in JOINTS}
    G(S, "tooth root safety factor 1.5 at the ordered peak", np.mean([min(x / 1.5, 1) for x in sf.values()]), f"lowest {min(sf.values()):.2f} {min(sf, key=sf.get)}")
    hz = {j: teeth(M[r.act[j]]["design"]["gears"], want(j))[1] for j in JOINTS}
    G(S, "tooth surface pressure under 1744 MPa at that peak", np.mean([min((1744 / x) ** 2, 1) for x in hz.values()]), f"worst {max(hz.values()):.0f} MPa {max(hz, key=hz.get)}; " + ", ".join(f"{s} {teeth(M[s]['design']['gears'], max(want(j) for j in JOINTS if r.act[j] == s))[1]:.0f}" for s in M))
    clean, dirt = 0, []
    for s, m in M.items():
        it, worst = list(m["solids"].items()), []
        for i, (a, (pa, ma)) in enumerate(it):
            for b, (pb, mb) in it[i + 1:]:
                if (ma.bounds[0] > mb.bounds[1]).any() or (mb.bounds[0] > ma.bounds[1]).any():
                    continue
                try:
                    v = trimesh.boolean.intersection([ma, mb], engine="manifold", check_volume=False).volume
                except Exception:  # noqa: BLE001  a solid that isn't closed can't be cut; say so
                    v = 0.0
                    worst.append((0, f"{a}/{b} not closed"))
                if v > 2:
                    worst.append((v, f"{a}/{b} {v:.0f} mm3"))
        if not [w for w in worst if w[0] > 2]:
            clean += 1
        if worst:
            dirt.append(f"{s}: {max(worst)[1]} ({len(worst)})")
    G(S, "sizes with no parts overlapping inside", clean / len(M), f"{clean} of {len(M)}; " + "; ".join(dirt))
    two = {s: sum("bearing" in p["id"] and re.search("out", p["id"]) is not None for p, _ in m["solids"].values()) for s, m in M.items()}
    G(S, "output held at two places", np.mean([two[r.act[j]] >= 2 for j in JOINTS]), two)
    enc = {s: any(re.search("encoder|position sens|angle sens", words(p)) and re.search("output", words(p)) for p, _ in m["solids"].values()) for s, m in M.items()}
    G(S, "angle sensor on the output", np.mean([enc[r.act[j]] for j in JOINTS]), "motor side only, if any" if not any(enc.values()) else enc)
    B = [f for f in r.root.glob("boards/*.kicad_pcb") if not f.name.startswith("_")]
    from_pcb = []
    for f in B:
        xy = [tuple(map(float, q)) for k in re.findall(r"\(gr_(?:line|arc|circle|rect|poly)(?:(?!\(gr_).)*?Edge\.Cuts", f.read_text(), re.S) for q in re.findall(r"\((?:start|mid|end|center|xy) ([-\d.]+) ([-\d.]+)\)", k)]
        from_pcb.append((f.stem,  max(np.ptp([p[0] for p in xy]), np.ptp([p[1] for p in xy])) if xy else 1e9))
    fits, amps = [], {}
    for j in JOINTS:
        m = M[r.act[j]]
        kt = 1.5 * (0.9 * 44.4 / math.sqrt(3)) / (SPEC["joints"][j]["speed_rad_s"] * m["ratio"])           # the most turns that still reach the ordered speed
        amps[j] = want(j) / m["ratio"] / m["eta"] / kt / math.sqrt(2)
        fits.append(any(d <= m["dia"] for _, d in from_pcb) * min(60 / amps[j], 1))
    G(S, "a driver board that fits and carries the peak", np.mean(fits), f"{[(a, round(b)) for a, b in from_pcb]} mm; {sum(x > 0 for x in fits)} of 37 joints have room; knee needs {amps['l_knee']:.0f} A rms of 60")


# ------------------------------------------------------------------------------------------------- wiring
def wiring(r):
    S, ok, cross, short, spans, drag = "wiring", 0, 0, [], [], []
    acts = {f"act_{j}": j for j in JOINTS}
    r.pose({})
    anchor = {j: (1000 * r.data.xanchor[r.J[j]].copy(), r.data.xaxis[r.J[j]].copy()) for j in JOINTS}
    for w in r.d["leads"]:
        a, b = (str(w[k]).split(".")[0] for k in ("from", "to"))
        P = np.array(w["pts"], float)
        L = max(np.linalg.norm(np.diff(P, axis=0), axis=1).sum(), float(w.get("bought_mm") or 0))
        ties = [np.array(t, float) for t in w.get("ties") or []]
        Q = np.vstack([np.linspace(p, q, max(2, int(np.linalg.norm(q - p) // 2) + 1)) for p, q in zip(P, P[1:])])
        s = np.r_[0, np.linalg.norm(np.diff(Q, axis=0), axis=1).cumsum()]
        at = sorted([0, s[-1]] + [s[np.linalg.norm(Q - t, axis=1).argmin()] for t in ties])
        spans.append(max(np.diff(at)) <= 150)
        if a not in r.body or b not in r.body or r.body[a] == r.body[b]:
            continue
        between = [j for j in JOINTS if (r.body[a] in r.below(j)) != (r.body[b] in r.below(j))]
        cross += 1
        worst = 0.0
        ends = [np.radians([*np.linspace(*SPEC["joints"][j]["range_deg"], 5)]) for j in between[:3]]
        for q in np.array(np.meshgrid(*ends)).reshape(len(ends), -1).T:
            r.pose(dict(zip(between, q)))
            (Ra, ta), (Rb, tb) = r.move(r.body[a]), r.move(r.body[b])
            worst = max(worst, np.linalg.norm(Ra @ P[0] + ta - Rb @ P[-1] - tb))
        if worst <= L:
            ok += 1
        else:
            short.append((worst - L, w["id"]))
        for j in between:
            c, ax = anchor[j]
            d = Q - c
            drag.append(np.linalg.norm(d - np.outer(d @ ax, ax), axis=1).min() <= 5)
    G(S, "leads long enough over the whole joint", ok / cross if cross else 0, f"{ok} of {cross} that cross a joint; shortest by " + ", ".join(f"{n} {x:.0f} mm" for x, n in sorted(short)[::-1][:3]))
    G(S, "fastened at least every 150 mm", np.mean(spans), f"{sum(spans)} of {len(spans)}")
    G(S, "run through the joint's middle, or covered", np.mean(drag) if drag else 0, f"{sum(drag)} of {len(drag)} crossings")


def senses(r):
    S = "senses"
    every = " | ".join(f"{i} {words(p)}" for i, p in r.parts.items())
    inside = " | ".join(words(p) for m in r.M.values() for p, _ in m["solids"].values())
    for what, rx, where in (("camera", r"camera|realsense|stereo", every), ("depth", r"depth|lidar|stereo|time.of.flight", every), ("view all round", r"360|lidar|rear camera|surround", every),
                            ("motion sensor", r"\bimu\b|d435i|phidgetspatial|inertial|gyro", every), ("foot force", r"load cell|force.torque|foot.*(force|pressure)", every), ("touch", r"tactile|touch sens|fsr", every),
                            ("output angle", r"output.{0,40}encoder|encoder.{0,40}output", every + inside), ("microphone and speaker", r"microphone|speaker", every), ("emergency stop", r"e-?stop|emergency stop", every),
                            ("charging inlet or swappable pack", r"charg\w+ (port|inlet|socket|connector)|quick.release|swappable|hot.swap|charge (port|inlet|socket)", every), ("fuses", r"fuse", every), ("seal or water rating", r"ip6\d|ip5\d|gasket|o-ring|\bseal", every + inside)):
        hit = re.search(rx, where)
        G(S, what, bool(hit), hit[0] if hit else "not in the parts list")


def endurance(r, M, w):
    S, pk = "endurance", r.d["flight"]["pack"]
    wh = pk["series"] * pk["parallel"] * pk["capacity_mah"] / 1000 * 3.6 * 0.9
    idle = 37 * 1.0 + float(r.d["computer"]["power_w"]) + 5          # a driver's own draw, the computer, a camera and radio
    for what, x in (("standing with 5 kg in each hand", w["stand"]), ("walking at 0.4 m/s", w["walk04"])):
        if not x:
            G(S, f"{what}, of 4 h", 0, "doesn't")
            continue
        cu = sum((t / M[r.act[j]]["ratio"] / M[r.act[j]]["eta"] / M[r.act[j]]["Km"]) ** 2 for j, t in x["rms_Nm"].items())
        W = idle + cu + x["shaft_W"] / 0.9
        G(S, f"{what}, of 4 h", wh / W / 4, f"{wh / W:.1f} h at {W:.0f} W ({wh:.0f} Wh)")


def buildable(r, cad):
    S = "buildable"
    bad, ids = [], [p for p in r.mesh if not p.startswith(("harness", "screws"))]
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            A, B = r.mesh[a], r.mesh[b]
            if (A.bounds[0] > B.bounds[1] - .2).any() or (B.bounds[0] > A.bounds[1] - .2).any():
                continue
            try:
                v = trimesh.boolean.intersection([A, B], engine="manifold", check_volume=False).volume
            except Exception:  # noqa: BLE001
                v = 0
            if v > 20:
                bad.append((v, a, b))
    hurt = {x for _, a, b in bad for x in (a, b)}
    G(S, "parts in nobody else's space, standing", 1 - len(hurt) / len(ids), f"{len(bad)} overlaps; " + ", ".join(f"{a}/{b} {v:.0f} mm3" for v, a, b in sorted(bad)[::-1][:4]))
    if cad:
        G(S, "screwed joints whose holes line up", cad["lined"] / max(cad["screwed"], 1), f"{cad['lined']} of {cad['screwed']}; not: " + ", ".join(cad["not"][:8]))
        G(S, "made parts with no wall under 0.8 mm", cad["thick"] / max(cad["walls"], 1), f"{cad['thick']} of {cad['walls']}; thin: " + ", ".join(cad["thin"][:8]))
    up = {}
    for i, p in r.parts.items():
        for h in p.get("held_by") or []:
            up.setdefault(i, set()).add(h["to"])
            up.setdefault(h["to"], set()).add(i)
    seen, todo = set(), ["frame_pelvis"]
    while todo:
        x = todo.pop()
        if x not in seen:
            seen.add(x)
            todo += up.get(x, ())
    loose = [p for p in r.parts if p not in seen]
    G(S, "every part held, back to the pelvis", 1 - len(loose) / len(r.parts), f"{len(loose)} loose {loose[:6]}")


def real_motors():
    """The cooling rule above against CubeMars's own data sheets: (motor constant, ratio, size mm, rated N m)."""
    for n, km, g, d, l, rated in (("AK60-6", .15, 6, 79, 43, 3), ("AK70-10", .24, 10, 89, 50.25, 8.3), ("AK80-9", .2387, 9, 98, 38.5, 9), ("AK80-64", .29, 64, 98, 61.9, 48), ("AK10-9", .32, 9, 98, 61.7, 18),
                                  ("AK45-10", .0858, 10, 53, 45.2, 2.5), ("AK45-36", .15, 36, 55, 56.5, 8), ("AK70-9", .23, 9, 89, 49, 8.5)):
        P = 11.0 * (math.pi * d * l + math.pi * d * d / 2) * 1e-6 * (130 - 35) / 1.3
        yield n, km * math.sqrt(P) * g * (0.97 if g <= 10 else 0.94), rated


def main():
    print("cooling rule against real motors, worked out / data sheet N m:", ", ".join(f"{n} {a:.1f}/{b:g}" for n, a, b in real_motors()))
    r = Robot(sys.argv[1])
    print(len(r.parts), "parts,", len(r.mesh), "solids placed; not placed:", r.unplaced[:8], flush=True)
    M = r.M = motors(r)
    for s, m in M.items():
        print(f"  {s:9} Km {m['Km']:.3f}  continuous {m['cont']:.1f}  peak {m['peak']:.1f} (gap {m['shear']:.0f}, tooth {m['tooth']:.0f})  r {m['rg']:.1f} stack {m['stack']:.1f} gap {m['gap']:.2f} Cu {m['vcu'] * 8.96e-3:.0f} g  P {m['P']:.0f} Pfe {m['Pfe']:.0f} W  {m['mass_g']:.0f} g", flush=True)
    hands(r, M)
    strength(r, M)
    w = walk.test(str(r.root / "robot.xml"), {j: M[r.act[j]]["peak"] for j in JOINTS}, {j: SPEC["joints"][j]["speed_rad_s"] for j in JOINTS})
    G("walking", "fastest walk over 10 steps, of 1.2 m/s", w["speed"] / 1.2, w["how"])
    for k, v in w["shove"].items():
        G("walking", f"shove from the {k}, of 0.4 m/s", v / 0.4, f"{v:.2f} m/s, {v * w['mass']:.0f} N s")
    G("walking", "squat to 90 degrees and back with 10 kg", w["squat"], w["squat_how"])
    C = Clash(r, lambda p: not any(f"_{f}" in p for f in FINGERS if f != "middle" or "act" in p))
    body(r, C)
    actuators(r, M)
    wiring(r)
    senses(r)
    endurance(r, M, w)
    cad = Path(sys.argv[2]).with_suffix(".cad.json")
    buildable(r, json.loads(cad.read_text()) if cad.is_file() else None)
    subj = {s: round(100 * np.mean([x["value"] for x in out if x["subject"] == s]), 1) for s in dict.fromkeys(x["subject"] for x in out)}
    total = round(float(np.mean(list(subj.values()))), 1)
    motors_ = {s: {k: round(float(v), 4) for k, v in m.items() if isinstance(v, (int, float, np.floating))} for s, m in M.items()}
    Path(sys.argv[2]).write_text(json.dumps(dict(total=total, subjects=subj, checks=out, motors=motors_, walk=w), indent=1, default=str))
    print(total, subj)


if __name__ == "__main__":
    main()
