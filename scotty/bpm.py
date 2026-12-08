"""Airfoil self-noise of a hovering rotor: Brooks, Pope and Marcolini (BPM), NASA RP-1218 (1989).

Ported from AcousticAnalogies.jl, https://github.com/OpenMDAO/AcousticAnalogies.jl (Copyright 2023 NASA, Apache-2.0),
with changes: numpy for Julia, the sources of one element in one function, a hovering rotor only, and the time average
taken over a whole revolution in observer time (the reference normalises each blade's blade pass by its own observer-time
span, which reads up to 0.7 dB higher on the ideally twisted rotor). The rotor uses the reference's defaults for rotor
source elements: Brooks and Burley's directivity (AIAA 2001-2210, eqs 19, 20), flow speed with induction, the
Prandtl-Glauert factor on TBL-TE, Doppler shift. Names follow the reference's src/boundary_layers.jl, tbl_te.jl,
lbl_vs.jl, teb_vs.jl, tip_vortex.jl and abstract_broadband.jl so a reader can find each formula there; equation numbers
are the BPM report's. Levels are 1/3-octave band mean squares over (20 uPa)^2, i.e. 10**(dB/10). Runs on numpy alone.
"""
import numpy as np

NU, C0 = 1.81e-5 / 1.225, 340.3            # rotor.py's air
LBLVS_MAX_RE = 1.6e5                       # reference's ITR rule: laminar vortex shedding only on elements under this Re_c


def third_octaves(lo, hi):
    """Exact base-2 1/3-octave band centres (Hz) of the bands that hold lo to hi."""
    k = np.arange(round(3 * np.log2(lo / 1000)), round(3 * np.log2(hi / 1000)) + 1)
    return 1000 * 2 ** (k / 3)


# boundary layers, NACA 0012 (boundary_layers.jl); a is alphastar in degrees, >= 0 (the sides swap when it is negative)
def bl_thickness_0(re, tripped):           # eq 2 tripped, eq 5 untripped
    lr = np.log10(re)
    return 10 ** ((1.892 if tripped else 1.6569) - 0.9045 * lr + 0.0596 * lr ** 2)


def disp_thickness_0(re, tripped):         # eq 3 tripped, eq 6 untripped
    lr = np.log10(re)
    if tripped:
        return np.where(re <= 0.3e6, 0.0601 * re ** -0.114, 10 ** (3.411 - 1.5397 * lr + 0.1059 * lr ** 2))
    return 10 ** (3.0187 - 1.5397 * lr + 0.1059 * lr ** 2)


def _bl_thickness_p(a):                    # eq 8
    return 10 ** (-0.04175 * a + 0.00106 * a ** 2)


def _disp_thickness_p(a):                  # eq 9
    return 10 ** (-0.0432 * a + 0.00113 * a ** 2)


def _disp_thickness_s(a, tripped):         # eq 12 tripped, eq 15 untripped; held at 25 deg past it, as the reference
    a = np.minimum(a, 25.0)
    if tripped:
        return np.select([a <= 5, a <= 12.5], [10 ** (0.0679 * a), 0.381 * 10 ** (0.1516 * a)], 14.296 * 10 ** (0.0258 * a))
    return np.select([a <= 7.5, a <= 12.5], [10 ** (0.0679 * a), 0.0162 * 10 ** (0.3066 * a)], 52.42 * 10 ** (0.0258 * a))


# turbulent boundary layer, trailing edge (tbl_te.jl)
def K_1(re):                               # eq 47
    lr = np.log10(re)
    return np.select([re < 2.47e5, re < 8.0e5], [-4.31 * lr + 156.3, -9.0 * lr + 181.6], 128.5)


def DeltaK_1(a, re_dsp):                   # eq 48
    return np.where(re_dsp < 5000, a * (1.43 * np.log10(re_dsp) - 5.29), 0.0)


def St_1(M):                               # eq 31
    return 0.02 * M ** -0.6


def St_2(st1, a):                          # eq 34
    return st1 * np.select([a < 1.333, a <= 12.5], [1.0, 10 ** (0.0054 * (a - 1.333) ** 2)], 4.72)


def A_min(a):                              # eq 35
    return np.select([a < 0.204, a <= 0.244], [np.sqrt(67.552 - 886.788 * a ** 2) - 8.219, -32.665 * a + 3.981],
                     -142.795 * a ** 3 + 103.656 * a ** 2 - 57.757 * a + 6.006)


def A_max(a):                              # eq 36
    return np.select([a < 0.13, a <= 0.321], [np.sqrt(67.552 - 886.788 * a ** 2) - 8.219, -15.901 * a + 1.098],
                     -4.669 * a ** 3 + 3.491 * a ** 2 - 16.699 * a + 1.149)


def A(st_over_peak, re):                   # eqs 37-40
    a = np.abs(np.log10(st_over_peak))
    a0 = np.select([re < 9.52e4, re <= 8.57e5], [0.57, -9.57e-13 * (re - 8.57e5) ** 2 + 1.13], 1.13)
    A_R = (-20 - A_min(a0)) / (A_max(a0) - A_min(a0))
    return A_min(a) + A_R * (A_max(a) - A_min(a))


def B_min(b):                              # eq 41
    return np.select([b < 0.13, b <= 0.145], [np.sqrt(16.888 - 886.788 * b ** 2) - 4.109, -83.607 * b + 8.138],
                     -817.810 * b ** 3 + 355.201 * b ** 2 - 135.024 * b + 10.619)


def B_max(b):                              # eq 42
    return np.select([b < 0.10, b <= 0.187], [np.sqrt(16.888 - 886.788 * b ** 2) - 4.109, -31.330 * b + 1.854],
                     -80.541 * b ** 3 + 44.174 * b ** 2 - 39.381 * b + 2.344)


def B(st_over_peak, re):                   # eqs 43-46
    b = np.abs(np.log10(st_over_peak))
    b0 = np.select([re < 9.52e4, re <= 8.57e5], [0.30, -4.48e-13 * (re - 8.57e5) ** 2 + 0.56], 0.56)
    B_R = (-20 - B_min(b0)) / (B_max(b0) - B_min(b0))
    return B_min(b) + B_R * (B_max(b) - B_min(b))


def gamma0(M):                             # eq 50
    return 23.43 * M + 4.651


def K_2(re, M, a):                         # eq 49, 50
    gamma, beta, beta0 = 27.094 * M + 3.31, 72.65 * M + 10.74, -34.19 * M - 13.82
    k1 = K_1(re)
    top = gamma0(M) + np.sqrt(gamma ** 2 - (gamma / beta) ** 2 * (-12 - beta0) ** 2)   # the reference's edge: meets k1 - 12
    mid = k1 + np.sqrt(beta ** 2 - (beta / gamma) ** 2 * (a - gamma0(M)) ** 2) + beta0
    return np.select([a < gamma0(M) - gamma, a <= top], [k1 - 1000, mid], k1 - 12)


# laminar boundary layer, vortex shedding (lbl_vs.jl)
def St_1_prime(re):                        # eq 55
    return np.select([re <= 1.3e5, re <= 4.0e5], [0.18, 0.001756 * re ** 0.3931], 0.28)


def G1(e):                                 # eq 57
    le = np.log10(e)
    return np.select([e <= 0.5974, e <= 0.8545, e <= 1.17, e <= 1.674],
                     [39.8 * le - 11.12, 98.409 * le + 2.0, -5.076 + np.sqrt(2.484 - 506.25 * le ** 2), -98.409 * le + 2.0],
                     -39.8 * le - 11.12)


def Re_c0(a):                              # eq 59
    return np.where(a <= 3.0, 10 ** (0.215 * a + 4.978), 10 ** (0.120 * a + 5.263))


def G2(d):                                 # eq 58
    ld = np.log10(d)
    return np.select([d <= 0.3237, d <= 0.5689, d <= 1.7579, d <= 3.0889],
                     [77.852 * ld + 15.328, 65.188 * ld + 9.125, -114.052 * ld ** 2, -65.188 * ld + 9.125],
                     -77.852 * ld + 15.328)


# trailing-edge bluntness, vortex shedding (teb_vs.jl); hd = h / average displacement thickness, psi in degrees
def St_3prime_peak(hd, psi):               # eq 72
    return np.where(hd < 0.2, 0.1 * hd + 0.095 - 0.00243 * psi, (0.212 - 0.0045 * psi) / (1 + 0.235 / hd - 0.0132 / hd ** 2))


def G4(hd, psi):                           # eq 74
    return np.where(hd <= 5, 17.5 * np.log10(hd) + 157.5 - 1.114 * psi, 169.7 - 1.114 * psi)


def G5_Psi14(hd, ratio):                   # eqs 76-81
    eta = np.log10(ratio)
    mu = np.select([hd < 0.25, hd < 0.62, hd < 1.15], [0.1211, -0.2175 * hd + 0.1755, -0.0308 * hd + 0.0596], 0.0242)
    m = np.select([hd < 0.02, hd <= 0.5, hd <= 0.62, hd < 1.15, hd < 1.2],
                  [0.0, 68.724 * hd - 1.35, 308.475 * hd - 121.23, 224.811 * hd - 69.354, 1583.28 * hd - 1631.592], 268.344)
    m = np.maximum(m, 0.0)
    eta_0 = -np.sqrt(m ** 2 * mu ** 4 / (6.25 + m ** 2 * mu ** 2))
    k = 2.5 * np.sqrt(1 - (eta_0 / mu) ** 2) - 2.5 - m * eta_0
    return np.select([eta < eta_0, eta < 0, eta < 0.03616],
                     [m * eta + k, 2.5 * np.sqrt(1 - (eta / mu) ** 2) - 2.5, np.sqrt(1.5625 - 1194.99 * eta ** 2) - 1.25],
                     -155.543 * eta + 4.375)


def G5(hd, psi, ratio):                    # eq 75: between Psi = 0 (eq 82) and 14 deg
    g0 = G5_Psi14(6.724 * hd ** 2 - 4.019 * hd + 1.107, ratio)
    return np.minimum(g0 + 0.0714 * psi * (G5_Psi14(hd, ratio) - g0), 0.0)


def spectra(f, U, chord, span, alpha_deg, tripped, dh, dl, c0=C0, nu=NU, h=None, psi_deg=None):
    """Each source's band levels at frequencies f (Hz): a dict of (elements, times, bands) arrays. U (flow speed, m/s),
    chord, span (m), alpha_deg: one value per element. dh, dl: the high- and low-frequency directivity over r_e**2, per
    element and time, (elements, times). LBL-VS uses the untripped boundary layer whatever `tripped` says, and tip is every
    element's as if it were the tip: the caller keeps what applies. Bluntness only when h (m) and psi_deg are given."""
    U, chord, span = (np.asarray(v, float).reshape(-1, 1, 1) for v in (U, chord, span))
    a = np.abs(np.asarray(alpha_deg, float)).reshape(-1, 1, 1)     # alphastar_positive; zero-lift angle 0, as NACA 0012
    dh, dl = (np.asarray(v, float).reshape(len(U), -1, 1) for v in (dh, dl))
    f = np.asarray(f, float)
    M, re = U / c0, U * chord / nu
    with np.errstate(invalid="ignore", divide="ignore", over="ignore"):   # np.select evaluates the branches it drops
        dstar0 = disp_thickness_0(re, tripped)
        ds_s, ds_p = _disp_thickness_s(a, tripped) * dstar0 * chord, _disp_thickness_p(a) * dstar0 * chord
        deep_stall = a > np.minimum(gamma0(M), 12.5)            # alphastar0 = 12.5 deg
        st1 = St_1(M)
        st2 = St_2(st1, a)
        k1 = K_1(re)
        out = {}
        out["tbl_te_pressure"] = np.where(deep_stall, 0.0, ds_p * M ** 5 * span * dh * 10 ** (0.1 * (
            A(f * ds_p / U / st1, re) + k1 - 3 + DeltaK_1(a, U * ds_p / nu))))
        out["tbl_te_suction"] = np.where(deep_stall, 0.0, ds_s * M ** 5 * span * dh * 10 ** (0.1 * (
            A(f * ds_s / U / (0.5 * (st1 + st2)), re) + k1 - 3)))
        k2 = K_2(re, M, a)
        out["separation"] = ds_s * M ** 5 * span * np.where(deep_stall, dl * 10 ** (0.1 * (A(f * ds_s / U / st2, 3 * re) + k2)),
                                                             dh * 10 ** (0.1 * (B(f * ds_s / U / st2, re) + k2)))
        delta_p = _bl_thickness_p(a) * bl_thickness_0(re, False) * chord
        st_peak_prime = St_1_prime(re) * 10 ** (-0.04 * a)         # eq 56
        out["lbl_vs"] = delta_p * M ** 5 * span * dh * 10 ** (0.1 * (
            G1(f * delta_p / U / st_peak_prime) + G2(re / Re_c0(a)) + 171.04 - 3.03 * a))   # G3, eq 60
        if h is not None:
            hd = h / (0.5 * (ds_p + ds_s))                         # eq 73
            ratio = f * h / U / St_3prime_peak(hd, psi_deg)        # eq 71
            g5 = np.minimum(G5(hd, psi_deg, ratio), G5_Psi14(0.25, ratio))     # F4TEMP in the report's code listing
            out["bluntness"] = h * M ** 5.5 * span * dh * 10 ** (0.1 * (G4(hd, psi_deg) + g5))
        M_max = (1 + 0.036 * a) * M                                # eq 64, flat tip, no alpha correction (tip_vortex.jl)
        l = chord * np.where(a < 2, 0.0230 + 0.0169 * a, 0.0378 + 0.0095 * a)    # eq 67
        St_pp = f * l / (M_max * c0)                               # eq 62
        out["tip_vortex"] = M ** 2 * M_max ** 3 * l ** 2 * dh * 10 ** (0.1 * (-30.5 * (np.log10(St_pp) + 0.3) ** 2 + 126))  # eq 61
    return out


def rotor(f, r, dr, chord, U, alpha_deg, phi_deg, rpm, B, dist, obs_deg, tripped, h=None, psi_deg=None, c0=C0, nu=NU, steps=20):
    """A hovering rotor's broadband band levels at band centres f (Hz), at an observer dist m from the hub and obs_deg below
    the rotor plane. Per element (radius r, length dr, chord, m; flow speed U with induction; angle of attack and inflow
    angle, deg): its sources in its own frame, Doppler-shifted, energy-averaged in observer time over a revolution of
    B * steps positions, energy-summed over elements and blades. The last element carries the tip vortex. LBL-VS only
    untripped, on elements under Re_c 160,000, as the reference does for the ideally twisted rotor."""
    r, dr, chord, U, a, phi = (np.asarray(v, float).reshape(-1, 1) for v in (r, dr, chord, U, alpha_deg, phi_deg))
    psi = 2 * np.pi * np.arange(B * steps) / (B * steps)        # one blade over a revolution: every blade over a blade pass
    b = np.radians(obs_deg)
    rv = np.stack([dist * np.cos(b) - r * np.cos(psi), -r * np.sin(psi), np.full((r.size, psi.size), -dist * np.sin(b))])
    r_er = np.sqrt((rv ** 2).sum(0))
    rt = (-rv[0] * np.sin(psi) + rv[1] * np.cos(psi)) / r_er     # r_hat . the direction of motion; thrust along +z
    rz = rv[2] / r_er
    pitch, phi = np.radians(a + phi), np.radians(phi)
    x_er = -(np.cos(pitch) * rt + np.sin(pitch) * rz)            # along the chord, leading to trailing edge (over r_er)
    y_er = (rv[0] * np.cos(psi) + rv[1] * np.sin(psi)) / r_er    # along the span
    z_er = np.cos(pitch) * rz - np.sin(pitch) * rt               # chord x span
    sin2Phi = z_er ** 2 / (y_er ** 2 + z_er ** 2)
    conv_amp = (1 - U / c0 * (np.cos(phi) * rt + np.sin(phi) * rz)) ** -4.0   # Vtotal: the element through the local air
    dh = (1 - x_er) * sin2Phi * conv_amp / r_er ** 2              # Brooks and Burley eq 20
    dl = (1 - x_er ** 2) * sin2Phi * conv_amp / r_er ** 2         # eq 19
    fs = third_octaves(f[0] / 4, f[-1] * 4)                       # source bands to cover any Doppler shift under Mach 0.75
    s = spectra(fs, U, chord, dr, a, tripped, dh, dl, c0, nu, h, psi_deg)
    for k in ("tbl_te_pressure", "tbl_te_suction", "separation"):
        s[k] /= (1 - (U / c0) ** 2)[..., None]                   # PrandtlGlauertMachCorrection
    s["lbl_vs"] *= 0.0 if tripped else (U * chord / nu < LBLVS_MAX_RE)[..., None]
    s["tip_vortex"][:-1] = 0.0
    doppler = 1 / (1 - rpm * np.pi / 30 * r / c0 * rt)            # observer stands still, the element moves at omega r
    w = 1 / doppler / (1 / doppler).sum(1, keepdims=True)         # each position's share of observer time
    k6 = 2 ** (1 / 6)
    lo, hi = fs / k6 * doppler[..., None], fs * k6 * doppler[..., None]
    share = np.clip(np.minimum(hi[..., None], f * k6) - np.maximum(lo[..., None], f / k6), 0, None) / (hi - lo)[..., None]
    return {k: B * np.einsum("nk,nks,nkso->o", w, v, share) for k, v in s.items()}   # spread each shifted band by overlap
