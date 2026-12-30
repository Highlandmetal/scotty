"""The magnetic field of an outrunner's cross-section, and iron shaped by it. numpy and scipy only (this file runs under
uv, never in Scotty's own process).

solve: 2D nonlinear magnetostatics in the vector potential A on the smallest repeating sector, linear triangles, Newton
with the exact Jacobian. The mesh is a grid of rows and columns whose lines are bent to lie on the tooth flanks, magnet
edges, yoke bore and ring rim, so no edge is a staircase; rotor and stator meet on an even ring in the middle of the gap
and turn against each other by whole columns, so nothing is meshed again. Torque is Arkkio's integral over the gap.

shape: the flux through any cut of the iron is the difference of A across it, so the solution itself says how thick the
metal has to be at every angle and radius for one flux density everywhere: ring(theta) = |A| / B_ring, yoke(theta) =
|A| / B_yoke, tooth(r) = |A right - A left| / B_tooth, the most over the positions solved. It is the magnetic twin of a
fully stressed design. A few passes settle it.

Lengths in mm, A in Wb/m, currents in ampere-turns a coil (peak).
"""
from __future__ import annotations

import math

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as sl

MU0 = 4e-7 * math.pi
MU_R = 1.05                                 # NdFeB recoil permeability
K_STACK = 0.95                              # iron in the stack's height
# B (T) at H (A/m). silicon: 0.2 mm non-oriented 3 % Si (NO20 class data sheets); cobalt: 49 % Co (Hiperco 50 / Vacoflux 50
# data sheets); steel: 1010, annealed
BH = dict(
    silicon=([0, .2, .4, .6, .8, 1., 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8, 1.9, 2., 2.1],
             [0, 30, 40, 50, 62, 85, 140, 210, 380, 900, 2200, 4500, 8000, 13500, 23000, 60000]),
    cobalt=([0, .4, .8, 1.2, 1.6, 1.8, 1.9, 2., 2.1, 2.2, 2.25, 2.3, 2.35],
            [0, 40, 60, 90, 180, 330, 480, 800, 1600, 4000, 8000, 16000, 40000]),
    steel=([0, .2, .4, .6, .8, 1., 1.2, 1.4, 1.5, 1.6, 1.7, 1.8, 1.9, 2., 2.1],
           [0, 150, 215, 280, 360, 480, 690, 1150, 1700, 2700, 4600, 7800, 12800, 20000, 45000]))


class Iron:
    """Reluctivity and its slope against B^2 from a B-H table (monotone cubic, air's slope past the last point)."""
    def __init__(self, name, k=1.0):
        from scipy.interpolate import PchipInterpolator
        B, H = BH[name]
        f, self.k = PchipInterpolator(B, H), k
        self.db, n = 1e-3, 4000
        b = np.arange(n) * self.db
        h = np.where(b > B[-1], H[-1] + (b - B[-1]) / MU0, f(np.minimum(b, B[-1])))
        nu = h / np.maximum(b, 1e-12)
        nu[0] = f(1e-3) / 1e-3
        self.t = nu

    def __call__(self, b2):
        b = np.sqrt(b2) / self.k
        x = np.minimum(b / self.db, len(self.t) - 2.001)
        i = x.astype(int)
        d = self.t[i + 1] - self.t[i]
        return (self.t[i] + d * (x - i)) / self.k, d / self.db / np.maximum(2 * b, 1e-3) / self.k ** 3


def sector(slots, poles):
    """The smallest piece that repeats, with its sign: (slots in it, poles in it, +1 or -1)."""
    t = math.gcd(slots, poles)
    return slots // t, poles // t, -1 if poles // t % 2 else 1


PHASES = [(0, 1), (2, -1), (1, 1), (0, -1), (2, 1), (1, -1)]


def phases(slots, poles):
    """Phase and sign of the coil on each tooth (concentrated winding, star of slots)."""
    return [PHASES[int(((q * math.pi * poles / slots + math.pi / 6 + 1e-9) % (2 * math.pi)) // (math.pi / 3))] for q in range(slots)]


ROWS = dict(coarse=dict(bore=2, yoke=3, tooth=7, shoe=2, gap=2, magnet=4, ring=3, out=3, cols=16),
            fine=dict(bore=4, yoke=6, tooth=16, shoe=4, gap=3, magnet=8, ring=6, out=5, cols=36))


def shape0(d):
    """The first guess of the iron: the plain shapes of a textbook motor, from the flux a magnet of this size drives."""
    pole = 2 * math.pi * d["ro"] / d["poles"]
    flux = 0.85 * d["br"] / (1 + MU_R * d["gap"] / d["lm"]) * d["arc"] * pole              # T mm, one pole
    return dict(ring=np.full(33, max(d["ring_min"], flux / 2 / d["b_ring"])), yoke=np.full(33, max(d["yoke_min"], flux / 2 / d["b_yoke"] / K_STACK)),
                tooth=np.full(9, min(flux / d["b_tooth"] / K_STACK, 0.62 * 2 * math.pi * (d["ro"] - d["shoe"] - d["ht"]) / d["slots"])))


class Section:
    """d: slots, poles, ro (stator radius), gap, lm (magnet), arc (magnet arc / pole pitch), halbach (the rest of the pole
    is tangentially magnetised), shoe, open (slot opening), ht (tooth length), br (T, hot), iron, b_tooth, b_yoke, b_ring,
    ring_min, yoke_min. s: shape (ring and yoke thickness over a half pole / half slot, 33 points; tooth width from root to shoe, 9)."""
    def __init__(self, d, s, level="coarse"):
        self.d, self.s, R = d, s, ROWS[level]
        self.S, self.P, self.sign = sector(d["slots"], d["poles"])
        lcm = self.S * self.P // math.gcd(self.S, self.P)
        self.N = N = lcm * math.ceil(R["cols"] * self.S / lcm)
        self.step = 2 * math.pi * self.S / d["slots"] / N                                  # one column, rad
        self.copies = d["slots"] // self.S
        self.stator(R)
        self.rotor(R)
        self.irons = Iron(d.get("iron", "silicon"), K_STACK), Iron("steel")
        self.u = None

    # ------------------------------------------------------------------ mesh
    def stator(self, R):
        d, s, N = self.d, self.s, self.N
        m = N // self.S                                                                   # columns a slot
        pitch, even = 2 * math.pi / d["slots"], np.arange(m + 1) / m - 0.5                 # a tooth's middle at 0
        ro, ra, rb = d["ro"], d["ro"] - d["shoe"], d["ro"] - d["shoe"] - d["ht"]
        tip = 0.5 * (pitch - d["open"] / ro)                                               # half angles
        i_s = min(max(1, round(tip / pitch * m)), (m - 1) // 2)
        i_f = max(1, min(i_s - 1, round(s["tooth"].mean() / 2 / ((ra + rb) / 2) / pitch * m))) if i_s > 1 else 1
        off = m / 2 - m // 2                                                              # an odd m has no column on the middle
        self.i_f, self.i_s, self.m = i_f, i_s, m
        col = np.arange(m + 1) - m / 2

        def bend(half_f, half_s):
            """Column angles with the flank and shoe columns at these half angles."""
            x = [0, i_f + off, i_s + off, m / 2]
            return np.sign(col) * np.interp(np.abs(col), x, [0, half_f, half_s, pitch / 2])

        self.rows, mats = [], []
        half = np.abs(even) * 2                                                           # 0 on the tooth, 1 mid slot
        yoke = np.interp(half, np.linspace(0, 1, 33), s["yoke"])
        w = lambda r: float(np.interp((r - rb) / (ra - rb), np.linspace(0, 1, 9), s["tooth"]))
        body = bend(math.asin(w(rb) / 2 / rb), max(math.asin(w(rb) / 2 / rb) * 1.05, tip))
        deep = max(2.0, 0.12 * ro)
        lo = min(rb - yoke.max() - deep, 0.75 * (rb - yoke.max()))
        for k in range(R["bore"]):
            f = k / R["bore"]
            self.rows.append((lo + (rb - yoke - lo) * f, body)); mats.append("air")
        for k in range(R["yoke"]):
            self.rows.append((rb - yoke * (1 - k / R["yoke"]), body)); mats.append("yoke")
        for k in range(R["tooth"]):
            r = rb + (ra - rb) * k / R["tooth"]
            a = math.asin(w(r) / 2 / r)
            self.rows.append((np.full(m + 1, r), bend(a, max(1.05 * a, tip)))); mats.append("tooth")
        a = math.asin(w(ra) / 2 / ra)
        for k in range(R["shoe"]):
            f = k / R["shoe"]
            self.rows.append((np.full(m + 1, ra + (ro - ra) * f), bend(a * (1 - .5 * f) + .5 * f * tip * i_f / i_s, tip))); mats.append("shoe")
        for k in range(R["gap"] + 1):
            f = k / R["gap"]
            t = (1 - f) * bend(.5 * a + .5 * tip * i_f / i_s, tip) + f * even * pitch
            self.rows.append((np.full(m + 1, ro + d["gap"] / 2 * f), t))
            if k < R["gap"]: mats.append("gap")
        self.Xs = np.array([[np.concatenate([(np.broadcast_to(r, m + 1)[:-1]) for _ in range(self.S)]),
                             np.concatenate([t[:-1] + q * pitch for q in range(self.S)])] for r, t in self.rows])
        c = np.arange(m) + .5 - m / 2
        iron = dict(yoke=np.ones(m, bool), tooth=np.abs(c) < i_f + off, shoe=np.abs(c) < i_s + off)
        self.ms = np.array([np.tile(np.where(iron[k], 1, 3 if k == "tooth" else 0) if k in iron else np.full(m, 4 if k == "gap" else 0), self.S) for k in mats])
        self.side = np.tile(np.sign(c), self.S) * 1.0
        self.tooth_of = np.repeat(np.arange(self.S), m)
        self.row_s = np.array(mats)

    def rotor(self, R):
        d, s, N = self.d, self.s, self.N
        m = N // self.P
        pitch, even, col = 2 * math.pi / d["poles"], np.arange(m + 1) / m - 0.5, np.arange(m + 1) - m / 2
        off = m / 2 - m // 2
        i_m = min(max(1, round(d["arc"] / 2 * m - off)), (m - 1) // 2)
        bent = np.sign(col) * np.interp(np.abs(col), [0, i_m + off, m / 2], [0, d["arc"] * pitch / 2, pitch / 2])
        rg, rm = d["ro"] + d["gap"], d["ro"] + d["gap"] + d["lm"]
        ring = np.interp(np.abs(even) * 2, np.linspace(0, 1, 33), s["ring"])
        far = rm + ring.max() + max(3.0, 0.25 * pitch * rm)
        rows, mats = [], []
        for k in range(R["gap"]):
            f = k / R["gap"]
            rows.append((np.full(m + 1, d["ro"] + d["gap"] / 2 * (1 + f)), (1 - f) * even * pitch + f * bent)); mats.append("gap")
        for k in range(R["magnet"]):
            rows.append((np.full(m + 1, rg + d["lm"] * k / R["magnet"]), bent)); mats.append("magnet")
        for k in range(R["ring"]):
            rows.append((rm + ring * k / R["ring"], bent)); mats.append("ring")
        for k in range(R["out"] + 1):
            rows.append((rm + ring + (far - rm - ring) * (k / R["out"]) ** 1.5, bent))
            if k < R["out"]: mats.append("air")
        self.Xr = np.array([[np.concatenate([r[:-1] for _ in range(self.P)]), np.concatenate([t[:-1] + q * pitch for q in range(self.P)])] for r, t in rows])
        c = np.abs(np.arange(m) + .5 - m / 2) < i_m + off
        self.mr = np.array([np.full(N, 4) if k == "gap" else np.full(N, 2) if k == "ring" else np.zeros(N, int) if k == "air" else
                            np.tile(np.where(c, 5, 6 if d["halbach"] else 0), self.P) for k in mats])
        # magnetisation: whole blocks, each parallel to its own middle; the tangential ones close the flux behind the poles
        mid, sg = np.repeat(np.arange(self.P), m) * pitch, np.repeat(1 - 2 * (np.arange(self.P) % 2), m)
        x = np.tile(np.arange(m) + .5 - m / 2, self.P)
        near = mid + np.sign(x) * pitch / 2
        self.mag = np.where(np.tile(c, self.P), mid + np.where(sg > 0, 0, math.pi), near + np.sign(x) * sg * math.pi / 2)
        self.row_r = np.array(mats)

    def at(self, k):
        """Element arrays with the rotor turned k columns."""
        N, sg, xs, xr = self.N, self.sign, self.Xs, self.Xr
        ns, nr = len(xs), len(xr)                                                          # rows of nodes; xs[-1] and xr[0] are the same ring
        span = N * self.step

        def grid(X, first, turn):
            rows = len(X)
            j = np.arange(N + 1) + turn
            ids = first + np.arange(rows)[:, None] * N + j % N
            sig = np.broadcast_to(np.where(j // N % 2 == 0, 1, sg), ids.shape)
            r = np.concatenate([X[:, 0], X[:, 0, :1]], 1)
            t = np.concatenate([X[:, 1], X[:, 1, :1] + span], 1)
            return ids, sig, r, t
        is_, ss, rs, ts = grid(xs, 0, 0)
        ir, sr, rr, tr = grid(xr, 0, 0)
        # the rotor's first row is the stator's last ring, k columns on; its other rows have nodes of their own
        j = np.arange(N + 1) + k
        ir = ir - N + ns * N                                                              # rows 1.. follow the stator's nodes
        ir[0], sr = (ns - 1) * N + j % N, sr.copy()
        sr[0] = np.where(j // N % 2 == 0, 1, sg)
        tr = tr + k * self.step
        out = []
        for ids, sig, r, t in ((is_, ss, rs, ts), (ir, sr, rr, tr)):
            x, y = r * np.cos(t), r * np.sin(t)
            q = [(ids[a, b].ravel(), sig[a, b].ravel(), x[a, b].ravel(), y[a, b].ravel()) for a, b in
                 ((slice(0, -1), slice(0, -1)), (slice(0, -1), slice(1, None)), (slice(1, None), slice(1, None)), (slice(1, None), slice(0, -1)))]
            odd = (np.add.outer(np.arange(len(r) - 1), np.arange(N)) % 2).ravel()[:, None] == 1     # diagonals lean both ways, or the gap has a hand
            for one, two in (((0, 1, 2), (0, 1, 3)), ((0, 2, 3), (1, 2, 3))):
                out.append([np.where(odd, np.stack([q[v][w] for v in two], 1), np.stack([q[v][w] for v in one], 1)) for w in range(4)])
        T, sig, X, Y = (np.concatenate([o[w] for o in out]) for w in range(4))
        X, Y = X * 1e-3, Y * 1e-3
        b = np.stack([Y[:, 1] - Y[:, 2], Y[:, 2] - Y[:, 0], Y[:, 0] - Y[:, 1]], 1)
        c = np.stack([X[:, 2] - X[:, 1], X[:, 0] - X[:, 2], X[:, 1] - X[:, 0]], 1)
        two = b[:, 0] * c[:, 1] - b[:, 1] * c[:, 0]
        if not (two != 0).all() or (two > 0).any() and (two < 0).any():
            raise ValueError("folded mesh")
        area = np.abs(two) / 2
        ms, mr = self.ms.ravel(), self.mr.ravel()
        cols = [np.tile(np.arange(N), len(a)) for a in (self.ms, self.mr)]
        rows = [np.repeat(np.arange(len(a)), N) for a in (self.ms, self.mr)]
        cx, cy = X.mean(1), Y.mean(1)
        return dict(T=T, sig=sig, b=b / two[:, None], c=c / two[:, None], S=area, k=np.concatenate([ms, ms, mr, mr]), r=np.hypot(cx, cy), th=np.arctan2(cy, cx),
                    col=np.concatenate([cols[0], cols[0], cols[1], cols[1]]), row=np.concatenate([rows[0], rows[0], rows[1], rows[1]]),
                    rotor=np.concatenate([np.zeros(2 * len(ms), bool), np.ones(2 * len(mr), bool)]), turn=k, n=(ns + nr - 1) * N)

    # ------------------------------------------------------------------ field
    def solve(self, e, at, tol=1e-5):
        """at: each phase's ampere-turns a coil. Returns the flux linked by one turn of a coil of each phase, Wb a metre."""
        T, sig, b, c, S, k = (e[q] for q in ("T", "sig", "b", "c", "S", "k"))
        n, N = e["n"], self.N
        cu = k == 3
        q, side = self.tooth_of[e["col"]], self.side[e["col"]]
        if "cu" not in e:
            ph = phases(self.d["slots"], self.d["poles"])[:self.S]
            e["ph"] = np.zeros((3, len(S)))
            for t in range(self.S):
                for z in (1, -1):
                    w = cu & (q == t) & (side == z) & ~e["rotor"]
                    e["ph"][ph[t][0], w] = ph[t][1] * z / S[w].sum()
            e["cu"] = cu
            mag = np.isin(k, (5, 6))
            ang = self.mag[e["col"]] + e["turn"] * self.step
            e["mx"], e["my"], e["mag"] = np.where(mag, self.d["br"] * np.cos(ang), 0), np.where(mag, self.d["br"] * np.sin(ang), 0), mag
            i = np.arange(n)
            e["free"] = np.flatnonzero((i >= N) & (i < n - N))
            loc = np.full(n, -1); loc[e["free"]] = np.arange(len(e["free"]))
            I, J = loc[np.repeat(T, 3, 1).ravel()], loc[np.tile(T, 3).ravel()]
            e["keep"] = (I >= 0) & (J >= 0); e["IJ"] = I[e["keep"]], J[e["keep"]]
        free, mag, nm = e["free"], e["mag"], 1 / (MU0 * MU_R)
        J = (e["ph"] * np.asarray(at, float)[:, None]).sum(0)
        asm = lambda x: np.bincount(T.ravel(), (x * sig).ravel(), n)
        F = asm(J[:, None] * S[:, None] / 3 + nm * (e["mx"][:, None] * c - e["my"][:, None] * b) * S[:, None])
        a, i = k == 1, k == 2

        def res(u):
            v = u[T] * sig
            Bx, By = (c * v).sum(1), -(b * v).sum(1)
            B2 = Bx * Bx + By * By
            nu, dn = np.full(len(S), 1 / MU0), np.zeros(len(S))
            nu[mag] = nm
            nu[a], dn[a] = self.irons[0](B2[a])
            nu[i], dn[i] = self.irons[1](B2[i])
            g = c * Bx[:, None] - b * By[:, None]
            r = asm(nu[:, None] * g * S[:, None]) - F
            return r[free], g, nu, dn, Bx, By
        u = np.zeros(n) if self.u is None or len(self.u) != n else self.u.copy()
        r, f0 = res(u), np.linalg.norm(F[free])
        for _ in range(40):
            if np.linalg.norm(r[0]) < tol * f0: break
            _, g, nu, dn, *_ = r
            K = ((nu * S)[:, None, None] * (b[:, :, None] * b[:, None] + c[:, :, None] * c[:, None])
                 + (2 * dn * S)[:, None, None] * g[:, :, None] * g[:, None]) * sig[:, :, None] * sig[:, None]
            K = sp.csc_matrix((K.ravel()[e["keep"]], e["IJ"]), (len(free),) * 2)
            du = np.zeros(n)
            du[free] = sl.splu(K, permc_spec="MMD_AT_PLUS_A", diag_pivot_thresh=0., options=dict(SymmetricMode=True)).solve(-r[0])
            h = 1.0
            while True:
                q_ = res(u + h * du)
                if np.linalg.norm(q_[0]) < np.linalg.norm(r[0]) * (1 - .1 * h) or h < .03: break
                h /= 2
            u, r = u + h * du, q_
        self.u, self.left = u, float(np.linalg.norm(r[0]) / f0)
        e["u"], e["Bx"], e["By"] = u, r[4], r[5]
        return (e["ph"] * (S * (u[T] * sig).mean(1))).sum(1) * self.copies                 # Wb/m of stack, the phase's coils in series

    def pull(self, lam, at):
        """Mean torque from the flux linked under load, N m a metre: 3/2 p Im(lam* i). The figure the design uses: it holds on
        a coarse mesh, where the gap integral reads low."""
        z, i = (2 / 3 * (np.asarray(q) * VEC).sum() for q in (lam, at))
        return abs(1.5 * self.d["poles"] / 2 * (z.conjugate() * i).imag)

    def torque(self, e):
        """N m a metre of stack, the whole motor, now (Arkkio's integral over the gap): for the ripple, and a second opinion."""
        g = e["k"] == 4
        co, si = np.cos(e["th"][g]), np.sin(e["th"][g])
        br, bt = e["Bx"][g] * co + e["By"][g] * si, -e["Bx"][g] * si + e["By"][g] * co
        return self.copies / (MU0 * self.d["gap"] * 1e-3) * (e["r"][g] * br * bt * e["S"][g]).sum()

    # ------------------------------------------------------------------ the iron the field asks for
    def asks(self, e):
        """Thickness of ring and yoke (half pole, half slot) and tooth width this solution asks for, mm."""
        d, N, u = self.d, self.N, e["u"]
        ns = len(self.Xs)
        row = lambda k, base: u[(base + k) * N: (base + k + 1) * N] * 1e3                      # T mm
        i_ring = int(np.flatnonzero(self.row_r == "ring")[0])
        A = row(i_ring - 1, ns)
        m = N // self.P
        ring = np.abs(A.reshape(self.P, m)).max(0)
        ring = np.append(ring, ring[0])
        first = {k: int(np.flatnonzero(self.row_s == k)[0]) for k in ("tooth", "shoe")}
        A = row(first["tooth"], 0)
        ms = self.m
        yoke = np.abs(A.reshape(self.S, ms)).max(0)
        yoke = np.append(yoke, yoke[0])
        half = lambda y, k: np.interp(np.linspace(0, 1, 33), np.abs(np.arange(k + 1) * 2 / k - 1)[::-1][: k // 2 + 1][::-1],
                                      np.maximum(y, y[::-1])[k - k // 2:])
        off = ms // 2
        lo, hi = off - self.i_f, ms - off + self.i_f
        w = [np.abs(np.array([row(r, 0)[q * ms + hi] - row(r, 0)[q * ms + lo] for q in range(self.S)])).max() for r in range(first["tooth"], first["shoe"] + 1)]
        w = np.interp(np.linspace(0, 1, 9), np.linspace(0, 1, len(w)), w)
        return dict(ring=half(ring, m), yoke=half(yoke, ms) / K_STACK, tooth=w / K_STACK)


VEC = np.exp(2j * math.pi * np.arange(3) / 3)


def currents(lam0, amp, lead=0.0):
    """Phase ampere-turns in quadrature with the magnets' flux (lead: rad of phase advance)."""
    v = (np.asarray(lam0) * VEC).sum()
    return (amp * v / abs(v) * 1j * np.exp(1j * lead) * VEC.conj()).real
