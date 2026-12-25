"""Flutter of each lifting surface: a wing, tailplane or fin panel as a beam clamped at its root (or on its joint's
springs), polynomial bending and torsion modes, Theodorsen strip theory (the exact C(k)) and the V-g method.
Highland's method for the speed jet (its scripts/turbojet/airframe.py flutter and goland), cut to what holds for any
plane. Checked against the Goland wing's published 137 m/s and the AGARD 445.6 wing's measured flutter.

Each surface in the flight block (fixed_wing's sections) carries a `structure` block: the beam's EI and GJ (N m2, one
number or [root, tip]), or the panel's first bending and torsion frequencies (Hz: from stress_and_modes, or a tap test
with a phone on the tip), which scale an EI and GJ shaped as chord cubed; its mass (mass_kg spread as the chord, or
mass_kg_m); where its elastic axis and centre of mass sit (fractions of the chord from the leading edge, 0.35 and 0.40)
and its radius of gyration about the centre of mass (0.25 chords); root {k_flap_Nm_rad, k_pitch_Nm_rad} for a panel
on a joint.

Strips normal to the elastic axis at V cos(sweep), the bending slope's angle of attack included (Barmby, Cunningham &
Garrick, NACA Rep. 1014). By default Yates's modified strip analysis (J. Aircraft 3(1), 1966): each strip's lift-curve
slope and aerodynamic centre from a steady vortex lattice on the panel's planform at the flutter point's Mach number, so
the tip carries the little lift a finite wing's tip does (AGARD 445.6's six subsonic points 1-14 % low, 2D strips 15-23 %
low); the bending slope's and the twist rate's terms on swept strips as Yates's eqs. 5b-7 (RM L57L10);
aero "strip" gives 2D strips with Prandtl-Glauert (Goland's own method). No structural damping. Each V-g root is
followed over k and its g = 0 crossing read between samples.

free: the whole plane free in the air (mass, centre of mass and inertia from the assembly): the structured surfaces bend
and twist on a rigid body that heaves and pitches (symmetric) or rolls (antisymmetric), surfaces without a structure
block ride it. The time-domain form (Jones's C as two lag states a strip) gives every root at a speed in one eigenvalue
solve, rigid modes included, where V-g has none for modes without stiffness.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

RHO = 1.225
MARGIN = 1.2            # flutter-free to 1.2 x the dive speed (14 CFR 23.629)
DIVE = 1.4              # the dive speed as top speed x 1.4 when not given (est)
SOUND = 340.3           # m/s, sea level: sound_ms 0 for incompressible


def theodorsen(k):
    """Theodorsen's C(k) = H1(k) / (H1(k) + i H0(k)), Hankel functions of the second kind, exact (to 1e-15 against
    scipy.special.hankel2): Bessel's J and Y from their integral forms by Gauss-Legendre, so no scipy is needed."""
    import numpy as np
    t, w = np.polynomial.legendre.leggauss(64)
    k = np.maximum(np.asarray(k, float), 1e-6)
    x = k[..., None]
    tau, wt = (t + 1) * math.pi / 2, w * math.pi / 2
    top = np.arcsinh(60 / k)[..., None]                  # exp(-x sinh t) is under 1e-26 past here
    tails = [0, 0]                                       # exp(-x sinh u), the costly part, once for both orders
    for p in range(8):
        u = top * (p + (t + 1) / 2) / 8
        sh = np.sinh(u)
        e = w / 8 * top * np.exp(-x * sh)
        tails = [tails[0] + np.sum(e, -1), tails[1] + np.sum(sh * e, -1)]
    s, c = np.sin(x * np.sin(tau)), np.cos(x * np.sin(tau))
    H = []
    for n in (0, 1):
        cn, sn = np.cos(n * tau), np.sin(n * tau)
        J = (c @ (wt * cn) + s @ (wt * sn)) / math.pi
        Y = (s @ (wt * cn) - c @ (wt * sn) - tails[n]) / math.pi
        H.append(J - 1j * Y)
    return H[1] / (H[1] + 1j * H[0])


def weights(s):
    """Trapezoid weights along s."""
    import numpy as np
    w = np.gradient(s)
    w[0] *= 0.5
    w[-1] *= 0.5
    return w


def shapes(s, nb, nt, k_flap=None, k_pitch=None):
    """Bending (its slope and curvature) and torsion (its twist rate) shapes of a beam clamped at s=0: eta^2 and eta
    times Legendre polynomials on [0, 1] (the same space as eta^p, better conditioned), or on root springs a rigid flap
    and a rigid pitch shape added."""
    import numpy as np
    from numpy.polynomial import Legendre, Polynomial
    L = s[-1]
    eta = s / L
    leg = lambda j: Legendre.basis(j, domain=[0, 1]).convert(kind=Polynomial, domain=[-1, 1], window=[-1, 1])
    bp = ([Polynomial([0, 1])] if k_flap is not None else []) + [Polynomial([0, 0, 1]) * leg(j) for j in range(nb)]
    tp = ([Polynomial([1])] if k_pitch is not None else []) + [Polynomial([0, 1]) * leg(j) for j in range(nt)]
    return (np.array([f(eta) for f in bp]), np.array([f.deriv()(eta) / L for f in bp]),
            np.array([f.deriv(2)(eta) / L ** 2 for f in bp]), np.array([f(eta) for f in tp]),
            np.array([f.deriv()(eta) / L for f in tp]))


def loads(b, a, k, bref, rho, sw=0.0, mach=0.0, C=None, aero=None):
    """Theodorsen's lift and moment per unit length on strips of semichord b and axis a, divided by omega squared, for
    plunge h (down), pitch alpha (nose up) and bending slope h' (along the axis), at reduced frequency k on the
    reference semichord bref and the free stream. Swept strips (Barmby, Cunningham & Garrick, NACA Rep. 1014): normal to
    the elastic axis at the normal speed V cos(sweep); the stream along the axis turns the bending slope into an angle of
    attack tan(sweep) h'. aero (f, ac): Yates's modified strip analysis (J. Aircraft 3(1), 1966, eqs. 4-6), each strip's
    lift-curve slope as f x 2 pi and its aerodynamic centre at ac semichords aft of mid-chord, from steady lifting-surface
    theory at the Mach number, on the circulatory terms and the downwash point; the non-circulatory (pumping) terms stay
    2D and incompressible, as Yates says, including the pitch rate's moment arm (1/2 - a), which his eq. 5 groups with
    the downwash point: there, at the tip, where f -> 0 and the point moves ahead of the axis, it drives spurious
    high-frequency torsion roots (AGARD 445.6's solid wing fluttered at 181 Hz and 57 m/s). Without aero, 2D strips with
    Prandtl-Glauert's 1/beta (normal Mach) on the circulation."""
    import numpy as np
    pr = math.pi * rho
    cos = np.sqrt(1 - np.asarray(sw) ** 2)
    B = bref / k * cos                                   # V cos(sweep) / omega
    f, ac = aero if aero is not None else (1 / np.sqrt(1 - np.minimum(mach * cos, 0.9) ** 2), -0.5)
    C = (theodorsen(k * b / (bref * cos)) if C is None else C) * f
    d, r = f + ac - a, a - ac                            # the downwash point and the lift's arm, aft of the axis (0.5 - a, a + 0.5 in 2D)
    tan = sw / cos
    lh = -pr * b ** 2 + 2 * pr * b * C * 1j * B
    la = pr * b ** 2 * (1j * B + b * a) + 2 * pr * b * C * (B ** 2 + 1j * B * b * d)
    mh = -pr * b ** 3 * a + 2 * pr * b ** 2 * r * C * 1j * B
    ma = (pr * b ** 3 * (-1j * B * (0.5 - a) + b * (0.125 + a * a))
          + 2 * pr * b ** 2 * r * C * (B ** 2 + 1j * B * b * d))
    lp = tan * (pr * b ** 2 * 1j * B + 2 * pr * b * C * B ** 2)
    mp = tan * (pr * b ** 3 * a * 1j * B + 2 * pr * b ** 2 * r * C * B ** 2)
    # the twist rate alpha': the spanwise flow V sin(sweep) over a twisting strip acts as a pitch rate (Yates, RM L57L10, eqs. 5b-7)
    lt = tan * (-pr * b ** 3 * a * 1j * B + 2 * pr * b ** 2 * C * d * B ** 2)
    mt = tan * (-pr * b ** 3 * (b * (0.125 + a * a) * 1j * B + B ** 2 / 2) + 2 * pr * b ** 3 * r * C * d * B ** 2)
    return lh, la, mh, ma, lp, mp, lt, mt


def lifting_surface(y, xle, c, mach=0.0, n=40, m=8):
    """Steady lift-curve slope (per rad, on the streamwise chord) and aerodynamic centre (fraction of the chord from the
    leading edge) along a flat panel's span, its root on a mirror plane: a vortex lattice (horseshoes at the quarter
    panel, Katz & Plotkin, Low-Speed Aerodynamics, 2001, sec. 12.3), compressible by Prandtl-Glauert's stretch of x by
    1/beta (Goethert's rule). y, xle, c: span station, leading edge (aft) and chord, root to tip, m. Returns (y, cl_a, x_ac)."""
    import numpy as np
    beta = math.sqrt(1 - min(mach, 0.95) ** 2)
    ye = y[-1] * (1 - np.cos(np.linspace(0, math.pi / 2, n + 1)))        # finer to the tip, where the load falls
    yc = (ye[:-1] + ye[1:]) / 2
    le = lambda yy: np.interp(yy, y, xle) / beta
    ch = lambda yy: np.interp(yy, y, c) / beta
    f = np.arange(m)[:, None] / m
    xa, xb = le(ye[:-1]) + (f + 0.25 / m) * ch(ye[:-1]), le(ye[1:]) + (f + 0.25 / m) * ch(ye[1:])   # bound vortex ends
    xc = le(yc) + (f + 0.75 / m) * ch(yc)                                     # control points
    ya, yb = np.broadcast_to(ye[:-1], xa.shape).ravel(), np.broadcast_to(ye[1:], xb.shape).ravel()
    xa, xb, xc = xa.ravel(), xb.ravel(), xc.ravel()
    ycp = np.broadcast_to(yc, (m, n)).ravel()

    def w(x1, y1, x2, y2):
        """Downwash at the control points from unit horseshoes bound x1,y1 -> x2,y2, trailing to +x (Bertin & Cummings eq. 7.40)."""
        X, Y = xc[:, None], ycp[:, None]
        r1, r2 = np.hypot(X - x1, Y - y1), np.hypot(X - x2, Y - y2)
        den = (X - x1) * (Y - y2) - (X - x2) * (Y - y1)
        bound = np.where(np.abs(den) > 1e-12, ((x2 - x1) * (X - x1) + (y2 - y1) * (Y - y1)) / r1
                         - ((x2 - x1) * (X - x2) + (y2 - y1) * (Y - y2)) / r2, 0) / np.where(np.abs(den) > 1e-12, den, 1)
        return (bound + (1 + (X - x1) / r1) / (y1 - Y) - (1 + (X - x2) / r2) / (y2 - Y)) / (4 * math.pi)

    A = w(xa, ya, xb, yb) + w(xb, -yb, xa, -ya)                               # the panel and its mirror image
    g = np.linalg.solve(A, -np.ones(len(xc))).reshape(m, n)                    # unit free stream, unit angle
    cl = 2 * g.sum(0) / (ch(yc) * beta)                                       # Kutta-Joukowski on the true chord: the 1/beta is in the stretch
    xac = ((g * (xa.reshape(m, n) + xb.reshape(m, n)) / 2).sum(0) / g.sum(0) - le(yc)) / ch(yc)
    return yc, cl, xac


def vg(M, Kinv, nb, sh, b, a, sw, w, bref, rho, mach, aero=None):
    """The V-g branches over k, each root followed from one k to the next (nearest eigenvalue), and the lowest speed at
    which one's damping g crosses zero, read between the two k samples it crosses at: (speed, Hz), or (inf, 0)."""
    import numpy as np
    ph, ph1, ps, ps1 = sh
    n = len(M)
    ks = np.geomspace(3.0, 0.005, 600)
    lam = np.zeros((len(ks), n), complex)
    Cs = theodorsen(ks[:, None] * b / (bref * np.sqrt(1 - sw ** 2)))
    fa = aero(mach) if aero else None
    for i, k in enumerate(ks):
        lh, la, mh, ma, lp, mp, lt, mt = loads(b, a, k, bref, rho, sw, mach, Cs[i], fa)
        A = np.zeros((n, n), complex)
        A[:nb, :nb] = -(ph * lh * w) @ ph.T - (ph * lp * w) @ ph1.T
        A[:nb, nb:] = -(ph * la * w) @ ps.T - (ph * lt * w) @ ps1.T
        A[nb:, :nb] = (ps * mh * w) @ ph.T + (ps * mp * w) @ ph1.T
        A[nb:, nb:] = (ps * ma * w) @ ps.T + (ps * mt * w) @ ps1.T
        e = np.linalg.eigvals(Kinv @ (M + A))
        if i:
            d, order, free = np.abs(lam[i - 1][:, None] - e[None, :]), [], set(range(n))
            for j in range(n):                           # shortcut: greedy matching, fine while k steps are fine (600 here)
                c = min(free, key=lambda c: d[j, c])
                order.append(c)
                free.discard(c)
            e = e[order]
        lam[i] = e
    ok = lam.real > 0
    om = np.where(ok, 1 / np.sqrt(np.abs(lam.real)), np.nan)
    g = np.where(ok, lam.imag / np.where(ok, lam.real, 1), np.nan)
    V = om * bref / ks[:, None]
    best = (math.inf, 0.0)
    for j in range(n):
        for i in range(len(ks)):
            if not g[i, j] > 0:
                continue
            if i and g[i - 1, j] <= 0:
                t = -g[i - 1, j] / (g[i, j] - g[i - 1, j])
                v, f = V[i - 1, j] + t * (V[i, j] - V[i - 1, j]), om[i - 1, j] + t * (om[i, j] - om[i - 1, j])
            else:
                v, f = V[i, j], om[i, j]
            best = min(best, (float(v), float(f / (2 * math.pi))))
            break
    return best


def flutter(s, b, a, m, s_a, i_a, ei, gj, rho, nb=6, nt=6, k_flap=None, k_pitch=None, sw=0.0, sound=None, aero=None, modes_only=False):
    """V-g flutter of a cantilever. Arrays along the elastic axis from the root (s from 0): semichord b, elastic axis a
    (semichords aft of mid-chord), mass m per length, static moment s_a (m times the centre of mass's distance aft of
    the elastic axis), inertia i_a about the elastic axis, EI, GJ, sine of the axis's sweep (+ back). Given k_flap and k_pitch (N
    m/rad) the root turns on them; given the speed of sound (m/s), the Mach number at the flutter speed is matched; aero(mach)
    gives each strip's lift-curve slope / 2 pi and aerodynamic centre (strips()'s, the modified strip analysis), else 2D strips.
    Returns the flutter speed (m/s, inf if none; not sought if modes_only), its frequency and the first bending and torsion
    frequencies (Hz)."""
    import numpy as np
    L = s[-1]
    w = weights(s)
    ph, ph1, ph2, ps, ps1 = shapes(s, nb, nt, k_flap, k_pitch)
    nb, nt = len(ph), len(ps)
    n = nb + nt
    M, K = np.zeros((n, n)), np.zeros((n, n))
    M[:nb, :nb] = (ph * m * w) @ ph.T
    M[:nb, nb:] = (ph * s_a * w) @ ps.T
    M[nb:, :nb] = M[:nb, nb:].T
    M[nb:, nb:] = (ps * i_a * w) @ ps.T
    K[:nb, :nb] = (ph2 * ei * w) @ ph2.T
    K[nb:, nb:] = (ps1 * gj * w) @ ps1.T
    if k_flap is not None:
        K[0, 0] += k_flap / L ** 2                       # the flap mode's slope at the root is 1/L
    if k_pitch is not None:
        K[nb, nb] += k_pitch
    # the coupled modes, as a tap test or stress_and_modes sees them: the first mostly bending and the first mostly
    # twisting by kinetic energy (fitting the uncoupled ones read the torsion 2-2.4 % high on AGARD 445.6)
    lam, vec = np.linalg.eig(np.linalg.solve(M, K))
    order = np.argsort(lam.real)
    lam, vec = lam.real[order], vec.real[:, order]
    bend = np.einsum("im,ij,jm->m", vec[:nb], M[:nb, :nb], vec[:nb]) / np.einsum("im,ij,jm->m", vec, M, vec)
    f_bend, f_tors = (math.sqrt(lam[np.argmax(sel)]) / (2 * math.pi) for sel in (bend > 0.5, bend <= 0.5))
    if modes_only:
        return math.inf, 0.0, f_bend, f_tors
    Kinv = np.linalg.inv(K)
    bref = b[int(0.75 * (len(b) - 1))]
    sw = np.broadcast_to(np.asarray(sw, float), b.shape)
    v_f, f_f = vg(M, Kinv, nb, (ph, ph1, ps, ps1), b, a, sw, w, bref, rho, 0.0, aero)
    for _ in range(8 if sound else 0):                   # matched point: the Mach number at the flutter speed
        if v_f == math.inf:
            break
        v0, (v_f, f_f) = v_f, vg(M, Kinv, nb, (ph, ph1, ps, ps1), b, a, sw, w, bref, rho, v_f / sound, aero)
        if abs(v_f / v0 - 1) < 1e-3:
            break
    return v_f, f_f, f_bend, f_tors


def strips(sec, st, n=61, aft=(-1.0, 0.0, 0.0), lifting=True):
    """A surface's beam along its elastic axis from its sections ([x, y, z, chord_mm, ...] root to tip; aft: the stream's
    direction in those axes) and its structure block: SI arrays. Chord-wise sizes (b, s_a, i_a) are normal to the axis
    (the streamwise chord times cos(sweep)); c is the streamwise chord, sw the sine of the axis's sweep (+ back). aero(mach):
    each strip's normal lift-curve slope / 2 pi and aerodynamic centre (semichords aft of mid-chord) from lifting_surface on
    the panel's planform, root on a mirror plane (Yates's modified strip analysis); None for 2D strips (lifting False)."""
    import numpy as np
    sec, aft = np.array(sec, float), np.asarray(aft, float)
    le, ch = sec[:, :3] / 1000, sec[:, 3] / 1000
    f_sec = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(le, axis=0), axis=1))])
    f_sec /= f_sec[-1]
    frac = lambda key, d, x: np.interp(x, [0, 1], st[key] if isinstance(st.get(key), (list, tuple)) else [st.get(key, d)] * 2)
    ax_sec = le + (frac("ea_frac", 0.35, f_sec) * ch)[:, None] * aft
    s_sec = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(ax_sec, axis=0), axis=1))])
    s = np.linspace(0, s_sec[-1], n)
    c = np.interp(s, s_sec, ch)
    along = lambda v: np.interp(s / s[-1], [0, 1], v if isinstance(v, (list, tuple)) else [v, v])
    ea, cg, rg = along(st.get("ea_frac", 0.35)), along(st.get("cg_frac", 0.40)), along(st.get("r_cg_frac", 0.25))
    ax = np.array([np.interp(s, s_sec, ax_sec[:, i]) for i in range(3)]).T
    sw = np.clip(np.gradient(ax, s, axis=0) @ aft, -0.98, 0.98)
    cn = c * np.sqrt(1 - sw ** 2)
    if "mass_kg_m" in st:
        m = along(st["mass_kg_m"])
    else:
        m = st["mass_kg"] * c / np.trapezoid(c, s)
    xa = (cg - ea) * cn                                    # the centre of mass aft of the elastic axis, m
    b = cn / 2
    le_s = ax - (ea * c)[:, None] * aft
    aero = None
    if lifting:
        span = lambda p: np.linalg.norm((p - le[0]) - np.outer((p - le[0]) @ aft, aft), axis=1)
        y_sec, y_s, cos_s = span(le), span(le_s), np.sqrt(1 - sw ** 2)

        def aero(mach):
            yc, cla, xac = lifting_surface(y_sec, (le - le[0]) @ aft, ch, mach)
            return np.interp(y_s, yc, cla) / (2 * math.pi * cos_s), 2 * np.interp(y_s, yc, xac) - 1
    return dict(s=s, b=b, a=(ea * cn - b) / b, m=m, s_a=m * xa, i_a=m * ((rg * cn) ** 2 + xa ** 2), c=c, ea=ea, sw=sw,
                le=le_s, aero=aero,
                ei=along(st["EI_Nm2"]) if "EI_Nm2" in st else (c / c[0]) ** 3,
                gj=along(st["GJ_Nm2"]) if "GJ_Nm2" in st else (c / c[0]) ** 3)


def fit(g, st):
    """Scale a surface's EI and GJ (strips()'s, in place) so its coupled modes land on the given frequencies; returns
    which were fitted."""
    root = st.get("root") or {}
    fitted = set()
    for _ in range(12):                                    # coupling and the joint springs make the fit not quite square: settle it
        if not ("f_bend_Hz" in st and "EI_Nm2" not in st or "f_tors_Hz" in st and "GJ_Nm2" not in st):
            break
        _, _, fb, ft = flutter(g["s"], g["b"], g["a"], g["m"], g["s_a"], g["i_a"], g["ei"], g["gj"], 0.0, sw=g["sw"],
                               k_flap=root.get("k_flap_Nm_rad"), k_pitch=root.get("k_pitch_Nm_rad"), modes_only=True)
        if abs(fb / st.get("f_bend_Hz", fb) - 1) < 1e-4 and abs(ft / st.get("f_tors_Hz", ft) - 1) < 1e-4:
            break
        if "f_bend_Hz" in st and "EI_Nm2" not in st:
            g["ei"] = g["ei"] * (st["f_bend_Hz"] / fb) ** 2
            fitted.add("EI")
        if "f_tors_Hz" in st and "GJ_Nm2" not in st:
            g["gj"] = g["gj"] * (st["f_tors_Hz"] / ft) ** 2
            fitted.add("GJ")
    return sorted(fitted)


def surface(sec, st, rho, aft=(-1.0, 0.0, 0.0), sound=None, lifting=True):
    """One surface's flutter, its EI and GJ fitted to the given frequencies when it has them."""
    import numpy as np
    g = strips(sec, st, aft=aft, lifting=lifting)
    root = st.get("root") or {}
    fitted = fit(g, st)
    v, f, fb, ft = flutter(g["s"], g["b"], g["a"], g["m"], g["s_a"], g["i_a"], g["ei"], g["gj"], rho, sw=g["sw"], sound=sound,
                           aero=g["aero"], k_flap=root.get("k_flap_Nm_rad"), k_pitch=root.get("k_pitch_Nm_rad"))
    return dict(flutter_ms=round(float(v), 1) if v < math.inf else None, flutter_Hz=round(float(f), 2), bend_Hz=round(fb, 2), torsion_Hz=round(ft, 2),
                span_m=round(float(g["s"][-1]), 3), mass_kg=round(float(np.trapezoid(g["m"], g["s"])), 3),
                sweep_deg=round(float(np.degrees(np.arcsin(np.mean(g["sw"])))), 1),
                EI_root_Nm2=round(float(g["ei"][0]), 4), GJ_root_Nm2=round(float(g["gj"][0]), 4),
                fitted_to_frequencies=fitted)


def model(parts, rigid, nb=4, nt=4):
    """Mass and stiffness of a half plane and its aero as a function of k. parts: [dict(g (strips), flex, x (forward of
    the centre of mass, m, per strip), y (outboard, m), kf, kp)]; rigid: the half plane's rigid mass matrix, 2x2 for
    symmetric (heave down, pitch nose up), 1x1 for antisymmetric (roll, the right wing down), None for clamped. A flex
    part bends and twists on the body; the others ride it rigidly. Returns M, K, the strip sets, bref, and M's rigid block from
    the strips alone (the body's own is rigid minus it)."""
    import numpy as np
    nr = 0 if rigid is None else len(rigid)
    sets, n = [], nr
    for q in parts:
        g = q["g"]
        if q["flex"]:
            ph, _, ph2, ps, ps1 = shapes(g["s"], nb, nt, q.get("kf"), q.get("kp"))
            sets.append(dict(q, off=n, ph=ph, ph2=ph2, ps=ps, ps1=ps1))
            n += len(ph) + len(ps)
        else:
            sets.append(dict(q, off=None))
    M, K = np.zeros((n, n)), np.zeros((n, n))
    for q in sets:
        g, w, npt = q["g"], weights(q["g"]["s"]), len(q["g"]["s"])
        H, Al = np.zeros((n, npt)), np.zeros((n, npt))
        if nr == 2:
            H[0], H[1], Al[1] = 1, -q["x"], 1
        elif nr == 1:
            H[0] = q["y"]
        if q["off"] is not None:
            o, nbp, ntp = q["off"], len(q["ph"]), len(q["ps"])
            H[o:o + nbp], Al[o + nbp:o + nbp + ntp] = q["ph"], q["ps"]
            K[o:o + nbp, o:o + nbp] = (q["ph2"] * g["ei"] * w) @ q["ph2"].T
            K[o + nbp:o + nbp + ntp, o + nbp:o + nbp + ntp] = (q["ps1"] * g["gj"] * w) @ q["ps1"].T
            if q.get("kf") is not None:
                K[o, o] += q["kf"] / g["s"][-1] ** 2
            if q.get("kp") is not None:
                K[o + nbp, o + nbp] += q["kp"]
        q.update(H=H, Al=Al, w=w)
        M += (H * g["m"] * w) @ H.T + (H * g["s_a"] * w) @ Al.T + (Al * g["s_a"] * w) @ H.T + (Al * g["i_a"] * w) @ Al.T
    strips_rigid = M[:nr, :nr].copy()
    if nr:
        M[:nr, :nr] = rigid
    b0 = next((q["g"]["b"] for q in sets if q["flex"]), sets[0]["g"]["b"])
    return M, K, sets, b0[int(0.75 * (len(b0) - 1))], strips_rigid


def roots(M, K, sets, rho, V0):
    """Every root (growth + i omega, 1/s) at airspeed V, in the time domain: Theodorsen's strips with R.T. Jones's C as
    two lag states a strip, C w = w/2 + 0.165 z1 + 0.335 z2, z_j' = beta_j V/b (w - z_j), w the downwash at 3/4 chord.
    Rigid modes (no stiffness) come out right, with no root matching as p-k needs. With strips()'s aero, Yates's modified
    strip analysis (incompressible): the lift-curve slope, its centre and the downwash point from the lifting surface."""
    import numpy as np
    n = len(M)
    Qdd, Qd, Q0, Qz, Zq, Zd, Zz = np.zeros((n, n)), np.zeros((n, n)), np.zeros((n, n)), [], [], [], []
    for q in sets:
        g, H, Al, w = q["g"], q["H"], q["Al"], q["w"]
        b, a = g["b"], g["a"]
        V = V0 * np.sqrt(1 - g["sw"] ** 2)                                # shortcut: swept strips at the normal speed only, BCG's bending-slope term left out here
        f, ac = g["aero"](0.0) if g.get("aero") else (1.0, -0.5)          # the modified strip analysis, incompressible here
        P, Lc, e, r = math.pi * rho * b ** 2, 2 * math.pi * rho * V * b * f, b * (f + ac - a), b * (a - ac)
        e2 = b * (0.5 - a)                                                 # the pumping moment's 2D arm, as loads()
        Ww = lambda c: H * (-c[0] * w) + Al * (c[1] * w)                  # generalised force of lift c[0], moment c[1] per unit motion
        Hd = H.T + e[:, None] * Al.T                                       # downwash per unit rate
        Qdd += Ww((P, P * b * a)) @ H.T + Ww((-P * b * a, -P * b ** 2 * (0.125 + a * a))) @ Al.T
        Qd += Ww((P * V, -P * V * e2)) @ Al.T + Ww((0.5 * Lc, 0.5 * Lc * r)) @ Hd
        Q0 += Ww((0.5 * Lc * V, 0.5 * Lc * r * V)) @ Al.T
        for c, beta in ((0.165, 0.0455), (0.335, 0.3)):
            Qz.append(Ww((c * Lc, c * Lc * r)))
            rate = beta * V / b
            Zq.append(rate[:, None] * V[:, None] * Al.T)
            Zd.append(rate[:, None] * Hd)
            Zz.append(rate)
    Mi = np.linalg.inv(M - Qdd)
    nz = sum(len(z) for z in Zz)
    S = np.zeros((2 * n + nz, 2 * n + nz))
    S[:n, n:2 * n] = np.eye(n)
    S[n:2 * n, :n] = Mi @ (Q0 - K)
    S[n:2 * n, n:2 * n] = Mi @ Qd
    S[n:2 * n, 2 * n:] = Mi @ np.hstack(Qz)
    o = 2 * n
    for zq, zd, zz in zip(Zq, Zd, Zz):
        S[o:o + len(zz), :n], S[o:o + len(zz), n:2 * n] = zq, zd
        S[o:o + len(zz), o:o + len(zz)] = -np.diag(zz)
        o += len(zz)
    p = np.linalg.eigvals(S)
    return p[p.imag >= 0]


def onset(M, K, sets, rho, speeds, w_min=1.0):
    """The first speed an oscillating root grows (flutter: speed, Hz) and the first a still one does (divergence, or the
    body statically unstable): from the largest growth among each kind, speed by speed."""
    import numpy as np
    fl, dv, prev = None, None, None
    for V in speeds:
        p = roots(M, K, sets, rho, V)
        osc, still = p[p.imag > w_min], p[p.imag <= w_min]
        top = osc[np.argmax(osc.real)] if len(osc) else None
        tol = 1e-6 * V
        if fl is None and top is not None and top.real > tol:
            v = V if prev is None or prev[1] >= 0 else prev[0] + (V - prev[0]) * -prev[1] / (top.real - prev[1])
            fl = (float(v), float(top.imag / (2 * math.pi)))
        if dv is None and len(still) and still.real.max() > tol:
            dv = float(V)
        prev = (V, top.real if top is not None else -1.0)
        if fl and dv:
            break
    return fl, dv

def free_body(spec, d, fl, rho, vtop):
    """The whole plane free in the air: each structured surface bends and twists on a body that heaves, pitches and
    rolls; the other surfaces (a tail without a structure block) ride the body rigidly. Mass, centre of mass and inertia
    from the placed parts (as fixed_wing). The symmetric case (heave, pitch) and the antisymmetric (roll), each in the time domain."""
    import numpy as np
    from . import flight
    design = Path(spec["design"]).resolve()
    asm = Path(spec.get("assembly_dir") or design.parent / "assembly") / "assembly.json"
    if not asm.is_file():
        return {"error": f"free needs the plane's mass and inertia: no assembly at {asm}: run assemble_in_blender first"}
    try:
        m, cg, R, I = flight.mass_props(d, json.loads(asm.read_bytes()), fl)
    except ValueError as e:
        return {"error": str(e)}
    aft = -R[0]
    parts, fins = [], []
    for k, sf in enumerate(fl.get("surfaces") or []):
        name, st = sf.get("name") or f"surface {k}", sf.get("structure")
        if len(sf.get("sections") or []) < 2:
            return {"error": f"{name}: sections, 2 or more [x, y, z, chord_mm, twist_deg] root to tip"}
        g = strips(sf["sections"], st or dict(mass_kg_m=0.0, ea_frac=0.25), 31 if st is None else 61, aft, spec.get("aero") != "strip")
        if st:
            fit(g, st)                                                     # the frequencies given, as clamped (they were ignored here)
        r = (g["le"] + (g["ea"] * g["c"])[:, None] * aft - cg) @ R.T       # the axis's points: forward, right, down
        if np.ptp(r[:, 2]) > np.ptp(r[:, 1]):
            fins.append(name)                                              # shortcut: fins left out (yaw and sideslip not modelled), add them for tail flutter
            continue
        root = (st or {}).get("root") or {}
        parts.append(dict(g=g, flex=st is not None, x=r[:, 0], y=np.abs(r[:, 1]), kf=root.get("k_flap_Nm_rad"), kp=root.get("k_pitch_Nm_rad")))
    V = np.linspace(vtop / 100, vtop, 100)
    out = dict(mass_kg=round(m, 3), Iyy_kgm2=round(float(I[1, 1]), 4), Ixx_kgm2=round(float(I[0, 0]), 4), fins_left_out=fins)
    for case, rigid in (("symmetric", np.diag([m / 2, I[1, 1] / 2])), ("antisymmetric", np.diag([I[0, 0] / 2]))):
        M, K, sets, bref, own = model(parts, rigid)
        if np.linalg.eigvalsh(rigid - own).min() <= 0:
            return {"error": f"free, {case}: the structure blocks' panels carry more mass or inertia ({np.round(np.diag(own), 4).tolist()} a side) "
                             f"than the placed parts give the half plane ({np.round(np.diag(rigid), 4).tolist()}): check mass_kg and the parts' mass_g"}
        fl_, dv = onset(M, K, sets, rho, V)
        out[case] = dict(flutter_ms=round(fl_[0], 1) if fl_ else None, flutter_Hz=round(fl_[1], 2) if fl_ else None,
                         still_root_grows_ms=round(dv, 1) if dv else None)
    return out


def run(spec: dict) -> dict:
    import numpy as np
    design = Path(spec["design"])
    if not design.is_file():
        return {"error": f"no design at {design}"}
    d = json.loads(design.read_bytes())
    fl = dict(d.get("flight") or {}, **(spec.get("flight") or {}))
    surfs = [s for s in fl.get("surfaces") or [] if s.get("structure")]
    if not surfs:
        return {"error": "no surface with a structure block: flight.surfaces[].structure {EI_Nm2 and GJ_Nm2, or f_bend_Hz and f_tors_Hz; "
                         "mass_kg or mass_kg_m; ea_frac 0.35, cg_frac 0.40, r_cg_frac 0.25; root {k_flap_Nm_rad, k_pitch_Nm_rad}}"}
    v_max = spec.get("v_max_ms") or fl.get("v_max_ms")
    v_dive = spec.get("v_dive_ms") or fl.get("v_dive_ms") or (v_max and DIVE * v_max)
    rho = float(spec.get("rho") or RHO)
    sound = spec.get("sound_ms", SOUND) or None
    if spec.get("aero", "lifting_surface") not in ("lifting_surface", "strip"):
        return {"error": "aero: lifting_surface (the modified strip analysis, the default) or strip (2D Theodorsen strips)"}
    lifting = spec.get("aero") != "strip"
    aft = -np.array(fl.get("forward") or [1, 0, 0], float)
    aft /= np.linalg.norm(aft)
    out, findings = {}, []
    for k, s in enumerate(surfs):
        st, name = s["structure"], s.get("name") or f"surface {k}"
        if not ("EI_Nm2" in st or "f_bend_Hz" in st) or not ("GJ_Nm2" in st or "f_tors_Hz" in st):
            return {"error": f"{name}.structure: EI_Nm2 or f_bend_Hz, and GJ_Nm2 or f_tors_Hz"}
        if not ("mass_kg" in st or "mass_kg_m" in st):
            return {"error": f"{name}.structure: mass_kg (the panel's, one side) or mass_kg_m"}
        if len(s.get("sections") or []) < 2:
            return {"error": f"{name}: sections, 2 or more [x, y, z, chord_mm, twist_deg] root to tip"}
        r = out[name] = surface(s["sections"], st, rho, aft, sound, lifting)
        vf = r["flutter_ms"]
        if vf and v_dive:
            r["margin"] = round(vf / v_dive, 2)
            if v_max and vf < v_max:
                findings.append(dict(severity="safety", id=f"{name}_flutters", what=f"{name} flutters at {vf} m/s, under its top speed {v_max} m/s",
                                     fix="stiffer in torsion (a closed skin or a D-box), the mass forward (a nose weight on the elastic axis), or a lower top speed"))
            elif vf < MARGIN * v_dive:
                findings.append(dict(severity="function", id=f"{name}_flutter_margin",
                                     what=f"{name} flutters at {vf} m/s, under {MARGIN} x its dive speed ({v_dive:.1f} m/s)",
                                     fix="stiffer in torsion, the centre of mass forward of the elastic axis, or the dive speed limited"))
        if r["torsion_Hz"] < 1.5 * r["bend_Hz"]:
            findings.append(dict(severity="improve", id=f"{name}_close_modes", what=f"{name}: torsion {r['torsion_Hz']} Hz is close to bending "
                                 f"{r['bend_Hz']} Hz: they couple easily", fix="more torsional stiffness: torsion at twice bending or more"))
    free = None
    if spec.get("free"):
        fv = [r["flutter_ms"] for r in out.values() if r["flutter_ms"]]
        free = free_body(spec, d, fl, rho, 1.5 * v_dive if v_dive else 2 * min(fv) if fv else 300.0)
        if "error" in free:
            return free
        bend = min(r["bend_Hz"] for r in out.values())
        for case in ("symmetric", "antisymmetric"):
            c = free[case]
            if c["flutter_ms"] and c["flutter_Hz"] < 1.2 * bend:                 # at the wing's bending, not between it and torsion
                c["kind"] = "body freedom: the body's pitch or roll couples with the wing's bending"
            vf = c["flutter_ms"]
            if vf and v_dive and vf < MARGIN * v_dive:
                sev = "safety" if v_max and vf < v_max else "function"
                findings.append(dict(severity=sev, id=f"free_{case}_flutter", what=f"the whole plane flutters {case}ally at {vf} m/s "
                                     f"({c['flutter_Hz']} Hz), under {'its top speed' if sev == 'safety' else f'{MARGIN} x its dive speed'}",
                                     fix="stiffer wing in bending and torsion; for body freedom, more pitch inertia or the centre of mass forward"))
            if c["still_root_grows_ms"] and v_dive and c["still_root_grows_ms"] < v_dive:
                findings.append(dict(severity="function", id=f"free_{case}_still_root", what=f"a non-oscillating root grows from "
                                     f"{c['still_root_grows_ms']} m/s ({case}): wing divergence or the plane statically unstable",
                                     fix="fixed_wing's static margin settles which; downwash on the tail is not modelled here"))
    notes = [f"Sea-level air ({rho} kg/m3) unless rho is given; strips normal to the elastic axis at V cos(sweep) with the bending "
             "slope's angle of attack (Barmby, Cunningham & Garrick); "
             + ("Yates's modified strip analysis: each strip's lift-curve slope and aerodynamic centre from a vortex lattice on the "
                "planform, root on a mirror plane; " if lifting else "2D strips (no finite-span relief: reads low on a short or swept wing); ")
             + (f"compressible at the flutter point's Mach number (sound {sound} m/s): past normal Mach 0.7 it misses the transonic "
                "dip, read it high; " if sound else "incompressible; ")
             + "no structural damping credited.",
             "est: against the AGARD 445.6 wing's six measured flutter points (Mach 0.34-0.68) the speed read 1-14 % low "
             "and the frequency 16-25 % low" + (" (2D strips: speed 15-23 % low)" if lifting else "") + "; a tap test's frequencies, the "
             "elastic axis and the centre of mass move it more than that. Clear the dive speed by 20 % (14 CFR 23.629) and "
             "flight-test with care.",
             "Each surface clamped at its root (or on root's springs); free: true adds the whole plane free in the air."]
    if v_max and not (spec.get("v_dive_ms") or fl.get("v_dive_ms")):
        notes.append(f"Dive speed taken as {DIVE} x top speed: give v_dive_ms if it is known.")
    if not v_max:
        notes.append("No top speed given (v_max_ms): flutter speeds only, no margin.")
    if free:
        notes.append("free: the plane free in heave, pitch and roll (time domain); the body itself rigid (its bending not coupled), fins "
                     "left out, no downwash on the tail (it reads the plane more stable than it is).")
    return dict(surfaces=out, free=free, findings=findings, notes=notes, v_max_ms=v_max, v_dive_ms=v_dive and round(v_dive, 1),
                aero="lifting_surface" if lifting else "strip")
