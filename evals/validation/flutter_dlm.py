"""An experiment, not a tool: flutter_check's beam modes (EI and GJ fitted to each model's measured natural frequencies,
as the tool does) under a doublet lattice instead of the strips, on the six AGARD 445.6 points of flutter.py. It asks
whether the flutter frequency reading 15-25 % low is the strips' fault or the beam's.

The doublet lattice is Albano & Rodden's (AIAA J. 7(2), 1969), planar, the root on a mirror plane: the steady part is
the vortex lattice's horseshoes (flutter.lifting_surface's), the oscillatory increment the kernel's numerator fitted by a
parabola across each box's doublet line and integrated in closed form; the kernel's I1 integral by Laschka's 11-term
series (as in Rodden, Taylor & McIntosh, J. Aircraft 35(5), 1998). Checked here against Theodorsen: a rectangular wing
of semispan 200 chords at its root reads Theodorsen's lift and moment within 2.5 % at k 0.1-0.3 (0.3 % steady). The beam's
bending and twist are carried onto the boxes by each point's station along the elastic axis and its distance aft of
it; the root triangle of the swept planform (ahead of the axis's root normal) stays still, as the clamped root holds it.
Settled to 0.1 % in boxes (20 x 6 to 45 x 12), k samples (40 to 80) and modes (6 to 8 of each).

Run: uv run python evals/validation/flutter_dlm.py (about 40 s). Result in results/flutter_dlm.json.
"""
import math
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import flutter as case  # noqa: E402  (this folder's flutter.py: the AGARD inputs)
from common import err_pct, save  # noqa: E402

from scotty import flutter as F  # noqa: E402

LA = np.array([0.24186198, -2.7918027, 24.991079, -111.59196, 271.43549, -305.75288, -41.18363, 545.98537,
               -644.78155, 328.72755, -64.279511])                    # Laschka: 1 - u/sqrt(1 + u^2) ~ sum a_n exp(-0.372 n u)
NC = 0.372 * np.arange(1, 12)


def i1(u, k):
    """int_u^inf exp(-i k t) (1 + t^2)^-1.5 dt for u >= 0."""
    s = np.sqrt(1 + u * u)
    p = NC + 1j * k[..., None]
    return np.exp(-1j * k * u) / (s * (s + u)) - 1j * k * np.sum(LA * np.exp(-p * u[..., None]) / p, -1)


def increment(x0, y0, mach, om):
    """The planar kernel's numerator K1 exp(-i om x0) less its steady value 1 + x0/R (om = omega / U)."""
    b2 = 1 - mach ** 2
    r1 = np.maximum(np.abs(y0), 1e-9)
    R = np.sqrt(x0 ** 2 + b2 * r1 ** 2)
    k1, u1 = om * r1, (mach * R - x0) / (b2 * r1)
    I = i1(np.abs(u1), k1)
    I = np.where(u1 >= 0, I, 2 * i1(0 * u1, k1).real - I.real + 1j * I.imag)
    return (I + mach * r1 / R * np.exp(-1j * k1 * u1) / np.sqrt(1 + u1 * u1)) * np.exp(-1j * om * x0) - (1 + x0 / R)


def horseshoe(X, Y, x1, y1, x2, y2):
    """Upwash at X, Y per unit circulation of a horseshoe bound x1,y1 -> x2,y2, trailing to +x (flutter.lifting_surface's)."""
    X, Y = X[:, None], Y[:, None]
    r1, r2 = np.hypot(X - x1, Y - y1), np.hypot(X - x2, Y - y2)
    den = (X - x1) * (Y - y2) - (X - x2) * (Y - y1)
    ok = np.abs(den) > 1e-12
    bound = np.where(ok, ((x2 - x1) * (X - x1) + (y2 - y1) * (Y - y1)) / r1 - ((x2 - x1) * (X - x2) + (y2 - y1) * (Y - y2)) / r2, 0)
    return (bound / np.where(ok, den, 1) + (1 + (X - x1) / r1) / (y1 - Y) - (1 + (X - x2) / r2) / (y2 - Y)) / (4 * math.pi)


def boxes(y, xle, c, n=20, m=6):
    ye = y[-1] * (1 - np.cos(np.linspace(0, math.pi / 2, n + 1)))
    yc = (ye[:-1] + ye[1:]) / 2
    le, ch, f = (lambda v: np.interp(v, y, xle)), (lambda v: np.interp(v, y, c)), np.arange(m)[:, None] / m
    g = dict(xa=le(ye[:-1]) + (f + 0.25 / m) * ch(ye[:-1]), xb=le(ye[1:]) + (f + 0.25 / m) * ch(ye[1:]),
             xc=le(yc) + (f + 0.75 / m) * ch(yc), xq=le(yc) + (f + 0.25 / m) * ch(yc), ya=np.broadcast_to(ye[:-1], (m, n)),
             yb=np.broadcast_to(ye[1:], (m, n)), yc=np.broadcast_to(yc, (m, n)), dx=np.broadcast_to(ch(yc) / m, (m, n)))
    g = {k: np.ascontiguousarray(v).ravel() for k, v in g.items()}
    g["area"] = g["dx"] * (g["yb"] - g["ya"])
    return g


def dmat(g, mach, om):
    """Normalwash / U at the collocation points per unit pressure jump / q on each box and its mirror image."""
    beta, D = math.sqrt(1 - mach ** 2), 0
    for x1, y1, x2, y2 in ((g["xa"], g["ya"], g["xb"], g["yb"]), (g["xb"], -g["yb"], g["xa"], -g["ya"])):
        D = D + horseshoe(g["xc"] / beta, g["yc"], x1 / beta, y1, x2 / beta, y2) * g["dx"] / 2
        e, tl = np.abs(y2 - y1) / 2, (x2 - x1) / (y2 - y1)
        yr, xr = g["yc"][:, None] - (y1 + y2) / 2, g["xc"][:, None] - (x1 + x2) / 2
        P = [increment(xr - t * tl, yr - t, mach, om) for t in (-e, 0 * e, e)]
        A, B, C = (P[0] - 2 * P[1] + P[2]) / (2 * e * e), (P[2] - P[0]) / (2 * e), P[1]
        D = D + g["dx"] / (8 * math.pi) * ((yr ** 2 * A + yr * B + C) * 2 * e / (yr ** 2 - e ** 2)
                                           + (B / 2 + yr * A) * np.log((yr - e) ** 2 / (yr + e) ** 2) + 2 * e * A)
    return D


def modal(g, ax, t, px, py, nb, nt):
    """Each mode's upward deflection at planform points (x aft, y out) and its streamwise slope."""
    rel = np.stack([px, py], 1)[:, None] - ax[None]
    along = np.einsum("pnk,nk->pn", rel, t)
    i = np.argmin(np.abs(along), 1)
    s0 = g["s"][i] + along[np.arange(len(px)), i]
    nrm = np.stack([t[:, 1], -t[:, 0]], 1)[i]
    d = np.einsum("pk,pk->p", rel[np.arange(len(px)), i], nrm)
    L = g["s"][-1]
    sc = np.clip(s0, 0, L)
    ph, ph1, _, ps, ps1 = (v[:, :-1] for v in F.shapes(np.append(sc, L), nb, nt))
    z = np.vstack([-(ph + ph1 * (s0 - sc)), -d * ps])
    dz = np.vstack([-ph1 * t[i, 0], -(nrm[:, 0] * ps + d * ps1 * t[i, 0] * (s0 == sc))])
    return z, dz


def flutter_dlm(c, nb=6, nt=6):
    cg, rg = case.section()
    k = c["span"] / 2.5
    cr, ct, span = 1.833 * k * case.FT, 1.208 * k * case.FT, c["span"] * case.FT
    le_tip = span + 0.25 * (cr - ct)
    st = dict(f_bend_Hz=c["f_h"], f_tors_Hz=c["f_t"], mass_kg=c["mass"] * case.SLUG, ea_frac=0.50, cg_frac=cg, r_cg_frac=rg)
    g = F.strips([[0, 0, 0, cr * 1000, 0], [-le_tip * 1000, span * 1000, 0, ct * 1000, 0]], st)
    for _ in range(12):                                         # the tool's fit: coupled modes on the given frequencies
        _, _, fb, ft = F.flutter(g["s"], g["b"], g["a"], g["m"], g["s_a"], g["i_a"], g["ei"], g["gj"], 1.0, sw=g["sw"], modes_only=True)
        g["ei"], g["gj"] = g["ei"] * (c["f_h"] / fb) ** 2, g["gj"] * (c["f_t"] / ft) ** 2
    w = F.weights(g["s"])
    ph, _, ph2, ps, ps1 = F.shapes(g["s"], nb, nt)
    H = np.vstack([ph, 0 * ps])
    Al = np.vstack([0 * ph, ps])
    M = (H * g["m"] * w) @ H.T + (H * g["s_a"] * w) @ Al.T + (Al * g["s_a"] * w) @ H.T + (Al * g["i_a"] * w) @ Al.T
    K = np.zeros_like(M)
    K[:nb, :nb], K[nb:, nb:] = (ph2 * g["ei"] * w) @ ph2.T, (ps1 * g["gj"] * w) @ ps1.T
    a3 = g["le"] + (g["ea"] * g["c"])[:, None] * [-1, 0, 0]       # the elastic axis; the tool's x is forward
    ax = np.stack([-a3[:, 0], a3[:, 1]], 1)
    t = np.gradient(ax, g["s"], axis=0)
    t /= np.linalg.norm(t, axis=1)[:, None]
    bx = boxes(np.array([0, span]), np.array([0, le_tip]), np.array([cr, ct]))
    zc, dz = modal(g, ax, t, bx["xc"], bx["yc"], nb, nt)
    zq, _ = modal(g, ax, t, bx["xq"], bx["yc"], nb, nt)
    bref, rho, sound = g["b"][45], c["rho"] * case.SLUG_FT3, c["v"] * case.FT / c["mach"]
    kq, ks = np.geomspace(0.005, 3.0, 40), np.geomspace(3.0, 0.005, 600)

    def gaf(mach):
        Q = np.array([(zq * bx["area"]) @ np.linalg.solve(dmat(bx, mach, kk / bref), (dz + 1j * kk / bref * zc).T) for kk in kq])
        lk, lks = np.log(kq), np.log(ks)
        return np.apply_along_axis(lambda q: np.interp(lks, lk, q.real) + 1j * np.interp(lks, lk, q.imag), 0, Q)

    v = sound * c["mach"]
    for _ in range(8):                                          # matched point: the Mach number at the flutter speed
        Q = gaf(min(v / sound, 0.95))
        As = 0.5 * rho * (bref / ks)[:, None, None] ** 2 * Q
        lam = np.array([np.linalg.eigvals(np.linalg.solve(K, M + A)) for A in As])
        for i in range(1, len(ks)):                             # follow each root (nearest eigenvalue, as flutter.vg)
            d, order, free = np.abs(lam[i - 1][:, None] - lam[i][None]), [], set(range(len(M)))
            for j in range(len(M)):
                order.append(min(free, key=lambda c: d[j, c]))
                free.discard(order[-1])
            lam[i] = lam[i][order]
        ok = lam.real > 0
        om = np.where(ok, 1 / np.sqrt(np.abs(lam.real)), np.nan)
        gg = np.where(ok, lam.imag / np.where(ok, lam.real, 1), np.nan)
        V = om * bref / ks[:, None]
        lin = lambda a, i, j: a[i - 1, j] + (a[i, j] - a[i - 1, j]) * -gg[i - 1, j] / (gg[i, j] - gg[i - 1, j])
        hits = [(lin(V, i, j), lin(om, i, j) / (2 * math.pi))
                for j in range(len(M)) for i in range(1, len(ks)) if gg[i - 1, j] <= 0 < gg[i, j]]
        v0, (v, f) = v, min(hits)
        if abs(v / v0 - 1) < 1e-3:
            break
    return float(v), float(f)


def theodorsen_check():
    """A rectangular wing of semispan 200 chords: its root strip's lift and moment in plunge and in pitch about mid-chord
    against Theodorsen's (b 0.5, U 1, q 0.5), as the largest relative difference."""
    g = boxes(np.array([0, 200.0]), np.zeros(2), np.ones(2), 60, 10)
    root, worst = g["yc"] == g["yc"][0], 0.0
    for k in (0.1, 0.3):
        om, C = 2 * k, complex(F.theodorsen(np.array(k)))
        D = dmat(g, 0.0, om)
        want = [(2 * math.pi * (-om ** 2 / 4 + 1j * om * C), math.pi * C * 1j * om / 2),
                (2 * math.pi * (1j * om / 4 + C * (1 + 1j * om / 4)), 2 * math.pi * (-1j * om / 16 + om ** 2 / 64 + C * (1 + 1j * om / 4) / 4))]
        for (z, dz), (lw, mw) in zip(((-np.ones_like(g["xc"]), 0 * g["xc"]), (0.5 - g["xc"], -np.ones_like(g["xc"]))), want):
            cp = np.linalg.solve(D, dz + 1j * om * z) * g["dx"]
            lift, moment = cp[root].sum(), -(cp * (g["xq"] - 0.5))[root].sum()
            worst = max(worst, abs(lift / lw - 1), abs(moment / mw - 1))
    return worst


def main():
    t0 = time.time()
    th = theodorsen_check()
    assert th < 0.03, th
    rows = [dict(quantity="Theodorsen check: largest relative difference, root strip, k 0.1-0.3", published=0.0,
                 scotty=round(th, 4), error_pct=None)]
    for c in case.AGARD:
        v, f = flutter_dlm(c)
        vm, fm = c["v"] * case.FT, c["w"] / (2 * math.pi)
        rows.append(dict(quantity=f"AGARD 445.6 {c['model']}, Mach {c['mach']}, doublet lattice: flutter speed (m/s)",
                         published=round(vm, 1), scotty=round(v, 1), error_pct=err_pct(v, vm)))
        rows.append(dict(quantity=f"AGARD 445.6 {c['model']}, Mach {c['mach']}, doublet lattice: flutter frequency (Hz)",
                         published=round(fm, 2), scotty=round(f, 2), error_pct=err_pct(f, fm)))
    save("flutter_dlm", rows, t0)


if __name__ == "__main__":
    main()
