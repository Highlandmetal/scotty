"""The heat sink's physics and its search: textbook correlations in plain Python (no packages, no network, no
randomness: the same spec gives the same sink). Lengths in metres, temperatures in C unless a name says K.

Correlations, each named where it is used:
- Still air between vertical fins: Bar-Cohen & Rohsenow (1984), symmetric isothermal plates (Incropera eq. 9.45):
  Nu_s = [576 / El^2 + 2.873 / sqrt(El)]^-1/2, El = g beta dT s^4 / (nu alpha L). Its wide-gap limit is the lone
  vertical plate, Nu_L = 0.59 Ra_L^1/4 (McAdams), used on the two end fins' outer faces.
- Ducted air between fins: Teertstra, Yovanovich & Culham (1999), developing to fully developed laminar channel flow,
  on the inlet air temperature (so the air's own warming is in it):
  Nu_b = [(Re* Pr / 2)^-3 + (0.664 sqrt(Re*) Pr^1/3 sqrt(1 + 3.65 / sqrt(Re*)))^-3]^-1/3, Re* = (V b / nu)(b / L).
- Fins: the straight rectangular fin with an adiabatic tip and the corrected length H + t / 2 (Incropera eqs. 3.89,
  3.94): efficiency tanh(m Hc) / (m Hc), m = sqrt(2 h / (k t)).
- Pressure drop: Muzychka & Yovanovich's developing-flow friction factor, f_app Re = sqrt((3.44 / sqrt(L+))^2 +
  (f Re)^2), on Shah & London's fully developed f Re for a rectangular duct, with Kays & London's entry and exit
  losses Kc = 0.42 (1 - sigma^2), Ke = (1 - sigma^2)^2 (as Culham & Muzychka 2001 and Simons 2003 assemble them).
- Radiation (still air only): the sink's outer envelope as a grey surface at the base's temperature.
- Air: heat.film's property fits at the film temperature, sea level.
"""
import math

SIGMA, G = 5.670e-8, 9.81
MARGIN = 0.2              # of the allowed rise, kept in hand when sizing: the correlations are good to about +-20 %
# Process limits, all est (a shop's or a printer's own numbers override them): thinnest fin and narrowest gap in mm,
# deepest slot as fin height / gap, slenderest fin as height / thickness.
LIMITS = dict(machined=dict(fin=1.0, gap=2.0, depth=8.0, slender=20.0),    # slitting saw or long end mill from solid
              printed=dict(fin=0.6, gap=1.0, depth=30.0, slender=40.0))    # laser powder bed: powder must clear the gaps
STEPS = (1.0, 1.25, 1.5, 2.0, 3.0, 4.0, 6.0)    # fin thicknesses tried, x the process's thinnest


def air(tf_K):
    """nu (m2/s), k (W/m K), Pr and density (kg/m3) of air at the film temperature: heat.film's fits."""
    return 1.5e-5 * (tf_K / 293.15) ** 1.75, 0.0257 * (tf_K / 293.15) ** 0.85, 0.71, 1.204 * 293.15 / tf_K


def h_natural(s, L, dT, tf_K):
    """Still air between vertical plates s apart and L tall, dT over the air: Bar-Cohen & Rohsenow. W/m2 K."""
    nu, k, pr, _ = air(tf_K)
    el = G / tf_K * dT * s ** 4 / (nu * nu / pr * L)
    return k / s * (576 / el ** 2 + 2.873 / math.sqrt(el)) ** -0.5


def h_plate(L, dT, tf_K):
    """A lone vertical plate L tall in still air: 0.59 Ra_L^1/4, the wide-gap limit of h_natural. W/m2 K."""
    nu, k, pr, _ = air(tf_K)
    return 0.59 * (G / tf_K * dT * L ** 3 / (nu * nu / pr)) ** 0.25 * k / L


def h_forced(s, L, v, tf_K):
    """Air at v (m/s, in the gap) between plates s apart and L long: Teertstra, Yovanovich & Culham. W/m2 K."""
    nu, k, pr, _ = air(tf_K)
    re = v * s / nu * s / L
    developing = 0.664 * math.sqrt(re) * pr ** (1 / 3) * math.sqrt(1 + 3.65 / math.sqrt(re))
    return k / s * ((re * pr / 2) ** -3 + developing ** -3) ** (-1 / 3)


def efficiency(h, k, t, H):
    m = math.sqrt(2 * h / (k * t)) * (H + t / 2)
    return math.tanh(m) / m if m > 1e-9 else 1.0


def shed(W, L, n, t, H, k, eps, ta, v, dT):
    """Heat leaving the sink (W) with its fin roots dT over the air at ta, and the pieces: the film coefficient between
    the fins, their efficiency, and the radiated share. v: approach speed of ducted air, 0 for still air."""
    s, tf = (W - n * t) / (n - 1), ta + 273.15 + dT / 2
    Hc = H + t / 2
    if v:
        h, out = h_forced(s, L, v * W / (W - n * t), tf), 0.0      # the duct's walls cover the end fins and the tips
    else:
        h, out = h_natural(s, L, dT, tf), h_plate(L, dT, tf)
    eta = efficiency(h, k, t, H)
    q = dT * (h * (n - 1) * L * (s + 2 * eta * Hc) + out * efficiency(out, k, t, H) * 2 * Hc * L)
    if v:                                                # the air cannot leave hotter than the fins: flow x rho x cp x dT
        nu, ka, pr, rho = air(tf)
        q = min(q, v * W * H * air(ta + 273.15)[3] * pr * ka / (nu * rho) * dT)
    rad = 0.0 if v else eps * SIGMA * (W * L + 2 * H * (W + L)) * ((ta + 273.15 + dT) ** 4 - (ta + 273.15) ** 4)
    return dict(q=q + rad, h=h, eta=eta, radiated=rad)


def pressure(W, L, n, t, H, ta, v):
    """Ducted air through the fins at approach speed v: pressure drop (Pa), Reynolds number on the gap's hydraulic
    diameter, and the flow (m3/h). The duct is the fins' own height: no air goes over or round."""
    nu, _, _, rho = air(ta + 273.15)
    s, sigma = (W - n * t) / (n - 1), 1 - n * t / W
    vc, dh, e = v / sigma, 2 * s * H / (s + H), min(s, H) / max(s, H)
    re = vc * dh / nu
    f_fd = 24 * (1 - 1.3553 * e + 1.9467 * e ** 2 - 1.7012 * e ** 3 + 0.9564 * e ** 4 - 0.2537 * e ** 5)   # Shah & London
    f_app = math.hypot(3.44 / math.sqrt(L / (dh * re)), f_fd) / re
    dp = (4 * f_app * L / dh + 0.42 * (1 - sigma ** 2) + (1 - sigma ** 2) ** 2) * rho * vc * vc / 2
    return dict(pa=dp, re=re, flow_m3_h=v * W * H * 3600)


def solve(g, tb, c, heat):
    """The sink's state at heat (W): the fin roots' rise over the air by bisection on shed(), and the mounting face's,
    which adds the base plate's own conduction (heat spread evenly over it)."""
    lo, hi = 1e-3, 2000.0
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if shed(**g, **c, dT=mid)["q"] < heat else (lo, mid)
    return dict(shed(**g, **c, dT=hi), root_rise=hi, rise=hi + heat * tb / (c["k"] * g["W"] * g["L"]))


def broken(lim, t, gap, h):
    """Which of the process's limits a fin t thick and h tall beside a gap breaks (all mm): {name: (value, limit)}."""
    tests = dict(fin=(t, lim["fin"], t < lim["fin"]), gap=(gap, lim["gap"], gap < lim["gap"]),
                 depth=(h / gap, lim["depth"], h / gap > lim["depth"]), slender=(h / t, lim["slender"], h / t > lim["slender"]))
    return {k: (round(v, 2), need) for k, (v, need, bad) in tests.items() if bad}


def search(spec, k, density):
    """(geometry, conditions): the lightest fin count, thickness and height within the envelope and the process's
    limits that sheds the heat with MARGIN in hand; when none does, the one that sheds the most. A given fins, fin_mm
    or fin_height_mm is kept as given; when that leaves nothing within the limits, the limits are dropped and the
    check reports the breach. geometry is None when no fin fits the width at all."""
    lim = LIMITS[spec["process"]]
    W, L, tb = spec["width_mm"] / 1000, spec["length_mm"] / 1000, spec["base_mm"] / 1000
    room = spec["height_max_mm"] - spec["base_mm"]
    step = 1.0 if room <= 60 else 2.0
    ts = [spec["fin_mm"]] if spec["fin_mm"] else [round(lim["fin"] * x, 2) for x in STEPS]
    hs = [spec["fin_height_mm"]] if spec["fin_height_mm"] else sorted({min(2 + step * i, room) for i in range(int(room / step) + 1)})
    c = dict(k=k, eps=spec["emissivity"], ta=spec["ambient_c"], v=spec["air_speed_m_s"])
    dT = (1 - MARGIN) * (spec["base_max_c"] - spec["ambient_c"]) - spec["heat_w"] * tb / (k * W * L)   # at the fin roots
    given = spec["fins"] or spec["fin_mm"] or spec["fin_height_mm"]
    best, most = {}, {}                                  # by within the limits (True) or not: (mass, n, h, g), (q, g)
    for t in ts:
        for n in [spec["fins"]] if spec["fins"] else range(2, int((spec["width_mm"] + lim["gap"]) / (t + lim["gap"])) + 1):
            gap = (spec["width_mm"] - n * t) / (n - 1)
            if gap <= 0:
                continue
            for h in hs:
                ok, g = not broken(lim, t, gap, h), dict(W=W, L=L, n=n, t=t / 1000, H=h / 1000)
                if not ok and not given:                 # nothing is forced: the limits always hold
                    continue
                q = shed(**g, **c, dT=dT)["q"] if dT > 0 else 0.0
                key = (density * L * (W * tb + n * t * h / 1e6), n, h)
                if q >= spec["heat_w"] and (ok not in best or key < best[ok][0]):
                    best[ok] = (key, g)
                if ok not in most or q > most[ok][0]:
                    most[ok] = (q, g)
    tier = True if True in most else False
    pick = best[tier][1] if tier in best else most[tier][1] if tier in most else None
    return pick, c
