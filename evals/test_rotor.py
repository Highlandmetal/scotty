"""rotor_hover against measured props: the UIUC Propeller Data Site (Brandt, Deters, Selig), geometry and static tests.

APC Thin Electric 10x5: m-selig.ae.illinois.edu/props/volume-1/data/apce_10x5_geom.txt and apce_10x5_static_pg0819.txt
DA4002 5x3.75 (printed): m-selig.ae.illinois.edu/props/volume-2/data/da4002_5x3.75_geom.txt and _static_1121md.txt
The APC's airfoil is not published: Clark-Y is assumed. The DA4002's is SDA1075 (Deters, Ananda & Selig, AIAA 2014-2151). The bounds are the spread first measured (APC: thrust +4 %, power -9 %;
DA4002: thrust -12 %, power -18 %), so they guard against the model getting worse, not prove it right.

The broadband noise (scotty/bpm.py) against the digitized curves that ship with AcousticAnalogies.jl (github.com/OpenMDAO/
AcousticAnalogies.jl, test/bpm_data): the BPM report's airfoils (NASA RP-1218) and Pettingill et al.'s rotor (AIAA 2021-1928).
"""
import json
import math
import shutil
import subprocess
from pathlib import Path

import pytest

from scotty import rotor, server

needs_uv = pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not installed")

APC_10x5 = """0.15 0.130 32.76  0.20 0.149 37.19  0.25 0.173 33.54  0.30 0.189 29.25  0.35 0.197 25.64  0.40 0.201 22.54
0.45 0.200 20.27  0.50 0.194 18.46  0.55 0.186 17.05  0.60 0.174 15.97  0.65 0.160 14.87  0.70 0.145 14.09  0.75 0.128 13.39
0.80 0.112 12.84  0.85 0.096 12.25  0.90 0.081 11.37  0.95 0.061 10.19  1.00 0.041 8.99"""
DA4002_5x375 = """0.15 0.1253 41.466  0.20 0.1121 44.054  0.25 0.1384 40.139  0.30 0.1594 36.430  0.35 0.1705 33.121
0.40 0.1760 30.108  0.45 0.1780 27.726  0.50 0.1783 25.858  0.55 0.1778 24.093  0.60 0.1788 22.396  0.65 0.1801 20.921
0.70 0.1797 19.817  0.75 0.1804 18.933  0.80 0.1810 18.173  0.85 0.1796 17.534  0.90 0.1793 16.840  0.95 0.1555 14.427
1.00 0.0226 15.523"""

# The DA4002's own airfoil, SDA1075 (12 %, 0.005 in trailing edge on the 5 in prop), on its whole blade: Deters, Ananda
# & Selig, "Reynolds Number Effects on the Performance of Small-Scale Propellers", AIAA 2014-2151, sec. III and
# appendix A, table 4 (x/c, y/c, Selig order: the upper surface from the trailing edge, then the lower from the nose).
SDA1075 = """1.00014 0.005557  0.996593 0.005916  0.986424 0.007201  0.970307 0.009369  0.948605 0.012241  0.921585 0.015743
0.889621 0.019963  0.853243 0.024878  0.813012 0.030409  0.769531 0.036448  0.72343 0.042837  0.675369 0.049377
0.625945 0.055764  0.575694 0.061768  0.525145 0.067169  0.474806 0.071778  0.425168 0.075411  0.376692 0.077929
0.329814 0.0792  0.284932 0.079143  0.242417 0.077694  0.202594 0.074839  0.165758 0.070588  0.132147 0.06501
0.101982 0.058221  0.075425 0.050381  0.052643 0.041731  0.033775 0.032527  0.01896 0.023081  0.008287 0.013758
0.001894 0.005047  0.00028 -0.001921  0.004701 -0.007905  0.015056 -0.014217  0.030301 -0.020208  0.050355 -0.025609
0.075069 -0.03029  0.104265 -0.034146  0.137711 -0.03714  0.175126 -0.039253  0.216177 -0.040503  0.260479 -0.040926
0.307602 -0.040585  0.357073 -0.039554  0.408381 -0.037928  0.460985 -0.035812  0.514304 -0.033341
0.567727 -0.030638  0.620617 -0.027832  0.672308 -0.025029  0.72215 -0.0223  0.76951 -0.019711  0.813783 -0.017302
0.854396 -0.015105  0.890816 -0.013128  0.922559 -0.011366  0.949178 -0.009777  0.970411 -0.008207
0.986204 -0.006742  0.996295 -0.005793  0.999851 -0.005553"""


def coords(text):
    v = [float(x) for x in text.split()]
    return [[v[i], v[i + 1]] for i in range(0, len(v), 2)]


def stations(table, d_mm):
    v = [float(x) for x in table.split()]
    return [[v[i] * d_mm / 2, v[i + 1] * d_mm / 2, v[i + 2]] for i in range(0, len(v), 3)]


@needs_uv
@pytest.mark.parametrize("name, table, d_mm, airfoil, measured, ct_tol, cp_tol", [
    ("APC 10x5", APC_10x5, 254, "clarky", {3093: (0.0937, 0.0371), 5025: (0.0964, 0.0369), 6708: (0.0994, 0.0379)}, 0.07, 0.09),
    ("DA4002 5x3.75", DA4002_5x375, 127, coords(SDA1075), {3060: (0.1225, 0.0934), 4967: (0.1248, 0.0905), 6913: (0.1296, 0.0893)},
     0.23, 0.07),                                        # 3060 rpm: Re 11,000 at 75 %, thrust 21 % low (the tool says so)
])
def test_static_thrust_and_power_against_measured_props(name, table, d_mm, airfoil, measured, ct_tol, cp_tol):
    r = server.rotor_hover(d_mm, stations(table, d_mm), blades=2, airfoil=airfoil, rpm=list(measured))
    assert "error" not in r, r
    for row in r["curve"]:
        ct, cp = measured[row["rpm"]]
        assert abs(row["ct"] / ct - 1) < ct_tol and abs(row["cp"] / cp - 1) < cp_tol, (name, row, ct, cp)
    assert any("lower bound" in n for n in r["notes"]) == (name == "DA4002 5x3.75"), r["notes"]


UIUC = {p["name"]: p for p in json.loads((Path(__file__).parent / "validation" / "uiuc_props.json").read_text())["props"]}


@needs_uv
@pytest.mark.parametrize("name, ct_band, cp_band, wide", [
    ("da4002_9x8.95", (-0.07, 0.02), (-0.16, -0.08), False),     # high pitch: power low (seen -11 to -13 %)
    ("da4022_9x6.75_4b", (0.07, 0.14), (0.09, 0.20), False),     # wide blade, 4 blades: power high (seen +12 to +16 %)
    ("da4052_9x6.75", (0.22, 0.37), (0.34, 0.41), True),         # chord 1.16 of the radius inboard: flagged, reads far high
])
def test_more_measured_props(name, ct_band, cp_band, wide):
    """Three more of evals/validation/rotor_hover_uiuc.py's props at their two rpm over Re 20,000. Each band is the error
    seen on 13 Dec 2026 (docs/validation.md) widened by 3 points: it catches the model moving, and the sign of its bias."""
    p, d = UIUC[name], UIUC[name]["diameter_in"] * 25.4
    r = server.rotor_hover(d, [[x * d / 2, c * d / 2, b] for x, c, b in p["stations"]], blades=p["blades"],
                           airfoil=coords(SDA1075), rpm=[x[0] for x in p["points"][1:]])
    assert "error" not in r, r
    for row, (_, ct, cp) in zip(r["curve"], p["points"][1:]):
        assert ct_band[0] < row["ct"] / ct - 1 < ct_band[1] and cp_band[0] < row["cp"] / cp - 1 < cp_band[1], (name, row, ct, cp)
    assert any("of the local radius" in n for n in r["notes"]) == wide, r["notes"]


@needs_uv
def test_hover_and_its_noise():
    """The hover lifts what was asked; four rotors are 6 dB over one; ten times as far is 20 dB quieter."""
    r = server.rotor_hover(254, stations(APC_10x5, 254), airfoil="clarky", thrust_g=300, rotors=4, noise_at_m=[1, 10])
    h, n = r["hover"], r["noise"]
    assert abs(h["thrust_g"] - 300) < 0.5 and 0.5 < h["fm"] < 0.85 and 3000 < h["rpm"] < 7000, h
    assert abs(n["1 m"]["all_rotors_dBA"] - n["1 m"]["dBA"] - 10 * math.log10(4)) < 0.11, n
    assert abs(n["1 m"]["dBA"] - n["10 m"]["dBA"] - 20) < 0.2, n
    assert any("bench" in x for x in r["notes"]), r["notes"]


def in_rotor_env(code, data):
    """Run code with scotty/bpm.py importable, in the rotor's uv environment: numpy lives there, not in Scotty."""
    r = subprocess.run([shutil.which("uv"), "run", "--no-project", "--quiet", "--with", rotor.NEURALFOIL, "python", "-I", "-c",
                        f"import sys; sys.path.append({str(Path(rotor.__file__).parent)!r})\n{code}"],
                       input=json.dumps(data), capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


# BPM report figures as digitized in test/bpm_data/brooks_airfoil_self_noise_and_prediction_1989/19890016302-figure<N>-
# <source>.csv: kHz, 1/3-octave dB. Span 45.72 cm, observer 1.22 m square to the chord and span, as the report's tests.
FIGURES = {
    "12a": (dict(U=71.3, M=0.209, chord=0.3048, alpha=1.5, tripped=True), {               # figure12-U71.3-*.csv
        "tbl_te_pressure": """0.2 45.50 0.2496 47.75 0.3184 49.63 0.4062 51.50 0.5068 53.00 0.6325 54.50 0.8069 56.38 1.007 57.88
            1.256 59.38 1.603 60.13 2.022 59.38 2.496 57.88 3.184 56.38 4.017 54.69 5.068 53.00 6.325 51.50 8.069 49.63
            10.07 47.75 12.56 45.88 16.03 43.25 20 40.81""",
        "tbl_te_suction": """0.2 50.75 0.2496 52.63 0.3184 54.13 0.4062 56.00 0.5068 57.50 0.6325 59.00 0.8069 60.69 1.007 61.63
            1.256 61.25 1.603 60.13 2 58.25 2.523 56.75 3.184 55.25 4.062 53.38 5.068 51.88 6.325 50.00 7.892 48.13
            9.957 45.88 12.43 43.63 16.03 41.00""",
        "separation": """0.4062 42.88 0.5068 46.25 0.6325 50.00 0.8069 53.00 1.007 55.25 1.256 54.88 1.639 51.88 2 48.88
            2.496 45.50 3.184 41.00"""}),
    "45a": (dict(U=71.3, M=0.209, chord=0.3048, alpha=1.5, tripped=False), {              # figure45-a-*.csv
        "tbl_te_pressure": """0.4952 42.08 0.6287 44.50 0.8077 46.12 1.013 48.14 1.256 49.36 1.633 51.38 2.024 52.60 2.509 54.22
            3.185 55.44 4.043 56.26 5.012 55.48 6.516 53.90 8.077 52.32 10.25 51.14 12.71 49.16 16.13 47.58 20.48 46.00""",
        "tbl_te_suction": """0.2539 40.82 0.3147 43.24 0.3995 45.26 0.5072 47.28 0.6439 49.30 0.8174 50.92 1.013 52.54 1.256
            54.16 1.633 55.78 2.024 57.00 2.509 57.82 3.185 57.84 4.043 56.26 5.012 54.68 6.362 53.10 8.272 51.52 10.25
            49.54 12.71 47.96 16.13 46.38 20 44.00""",
        "separation": """1.256 42.96 1.633 46.58 2.024 49.40 2.509 51.42 3.185 51.44 4.043 48.26 5.133 45.08 6.362 41.10""",
        "lbl_vs": """2.515 47.07 3.151 48.94 4.009 41.83"""}),
    "54a": (dict(U=71.3, M=0.209, chord=0.1524, alpha=2.7, tripped=False), {              # figure54-a-LBL-VS.csv
        "lbl_vs": """1.256 51.21 1.613 55.45 2 59.49 2.509 63.33 3.147 67.78 4.043 77.88 6.362 80.71 8.077 71.01 10.01 64.55
            12.41 60.51 16.13 56.46 20 52.63"""}),
}
AIRFOIL = """
import json, sys
import bpm, numpy as np
c, pts = json.load(sys.stdin)
out = {}
for k, v in pts.items():
    f, spl = np.array(v).reshape(-1, 2).T
    s = bpm.spectra(f * 1000, [c["U"]], [c["chord"]], [0.4572], [c["alpha"]], c["tripped"], [1 / 1.22 ** 2], [1 / 1.22 ** 2],
                    c0=c["U"] / c["M"], nu=1.4529e-5)
    out[k] = (10 * np.log10(s[k][0, 0]) - spl).tolist()
print(json.dumps(out))
"""


@needs_uv
@pytest.mark.parametrize("fig", FIGURES)
def test_bpm_airfoil_against_the_report(fig):
    """One airfoil in the BPM report's tunnel: 12a tripped (TBL-TE on both sides, separation), 45a untripped (the same and
    laminar vortex shedding), 54a untripped vortex shedding. Every digitized point within 1 dB. Measured max 0.52 dB (12a),
    0.95 (45a), 0.94 (54a), mean 0.1-0.5; the reference's own bounds on the same figures (test/broadband_source_element_
    tests.jl, converted to dB) are 0.53, 0.94 and 0.77."""
    case, pts = FIGURES[fig]
    dev = in_rotor_env(AIRFOIL, [case, {k: [float(x) for x in v.split()] for k, v in pts.items()}])
    for k, d in dev.items():
        assert max(map(abs, d)) < 1.0, (fig, k, [round(x, 2) for x in d])


# Pettingill et al. 2021, figure 22b: the ideally twisted rotor's BPM sources (PAS+ROTONET+BARC), as digitized in
# test/bpm_data/pettingill_acoustic_performance_characteristics_of_ideally_twisted_rotor_in_hover_2021/figure22b-<source>
# .csv: Hz, dB in 20 Hz bands. With each, the reference's own bound per point on that curve (test/itr_figure22b_barc.jl).
ITR_22B = {
    "tbl_te_pressure": ("""2013.7 11.94 2511.3 17.07 3166.1 20.81 4035.2 23.41 5030.6 25.45 6340.6 27.00 8019.5 27.79 10070
        28.16 16164 25.19 20250 22.06 25370 19.19 31781 15.14 40471 10.45""", [0.543] * 13),          # -TBL-TE-pressure-2
    "tbl_te_suction": ("""626.61 10.96 790.07 15.62 1242.2 24.26 1600.8 27.55 2006.8 30.05 2501.9 32.07 3153.2 33.27 3995.9
        34.05 5035.8 34.41 6345.7 34.02 7995.2 32.33 12550 27.22 16160 23.25 20132 18.93 25194 15.00""",
                       [3.59, 2.71, 1.24] + [0.462] * 12),                                             # -TBL-TE-suction-2
    "separation": ("""313.17 12.68 401.23 15.51 497.63 17.77 627.19 18.97 795.29 19.90 996.21 20.72 1255.5 21.23 1599.8
        22.28 1994.5 24.28 2514 26.48 3169 28.77 4047.3 30.53 5034.1 31.57 6343.6 31.18 8080.2 28.55 10066 24.13 12536 17.42""",
                   [8.54, 7.63, 7.48, 6.82, 6.51, 6.60, 5.99, 4.87, 4.21, 2.58, 1.29, 0.299] + [0.466] * 5),   # -separation-2
    "bluntness": ("""5010.3 13.12 6334.5 18.74 8076.7 24.87 10073 30.40 12629 33.99 16184 35.79 20151 27.14 25218 14.61""",
                  [0.134, 0.349, 0.424, 0.133, 0.187, 0.603, 0.244, 2.60]),                            # -BVS
    "tip_vortex": ("""8020 11.59 10054 13.88 12470 15.58 16059 16.68 19930 16.94 25128 17.20 31782 16.51 40182 15.13
        50182 13.29""", [0.0641, 0.0426, 0.170, 0.0923, 0.116, 0.231, 0.228, 0.160, 0.121]),          # -tip_vortex_shedding
}
# Flow speed with induction (m/s) and angle of attack (deg) at the 50 stations, the reference's (CCBlade's), from
# test/gen_bpmjl_data/figure22b.jld2 (U and alpha)
ITR_U = """16.940 18.477 20.031 21.585 23.132 24.668 26.197 27.714 29.226 30.730 32.228 33.716 35.200 36.682 38.163 39.642
    41.120 42.596 44.070 45.544 47.017 48.488 49.959 51.428 52.897 54.365 55.832 57.299 58.765 60.231 61.695 63.159 64.623
    66.086 67.549 69.011 70.473 71.934 73.395 74.855 76.315 77.775 79.234 80.694 82.153 83.611 85.070 86.528 87.986 89.444"""
ITR_ALPHA = """10.2068 9.1948 8.4273 7.8064 7.2842 6.8335 6.4346 6.0796 5.7580 5.4656 5.1998 4.9778 4.7819 4.6025 4.4365
    4.2809 4.1387 4.0076 3.8871 3.7750 3.6665 3.5617 3.4665 3.3783 3.2955 3.2176 3.1446 3.0755 3.0094 2.9440 2.8781 2.8141
    2.7543 2.6995 2.6484 2.5995 2.5517 2.5037 2.4558 2.4093 2.3644 2.3210 2.2794 2.2394 2.2008 2.1637 2.1277 2.0929 2.0593
    2.0266"""
ITR = """
import json, sys
import bpm, numpy as np
U, alpha, pts = json.load(sys.stdin)
R, n = 0.1588, 50
r = 0.2 * R + (np.arange(n) + 0.5) * 0.8 * R / n                       # element centres, hub at 0.2 R
f = bpm.third_octaves(200, 60000)
s = bpm.rotor(f, r, np.full(n, 0.8 * R / n), np.full(n, 0.2 * R), U, alpha, 6.9 / (r / R) - np.array(alpha), 5465, 4, 2.27, 35,
              True, 0.8e-3, 16, c0=340.294, nu=1.4502e-5)
nb = 10 * np.log10(20 / (f * (2 ** (1 / 6) - 2 ** (-1 / 6))))           # 1/3 octave to Pettingill's 20 Hz bands
out = {}
for k, v in pts.items():
    v = np.array(v)
    out[k] = (np.interp(np.log(v[0::2]), np.log(f), 10 * np.log10(s[k]) + nb) - v[1::2]).tolist()
print(json.dumps(out))
"""


@needs_uv
def test_bpm_rotor_against_pettingill():
    """The ideally twisted rotor hovering (figure 22b: 4 blades, R 0.1588 m, chord 0.2 R, twist 6.9 deg/(r/R), NACA 0012,
    5465 rpm, tripped, bluntness 0.8 mm and 16 deg, microphone 2.27 m at 35 deg below the plane), on the reference's flow
    speed and angle of attack per station. Bound: the reference's own per-point bound on each curve, plus 1 dB. Measured
    excess over it: 0.44 dB pressure side, 0.66 suction, 0.59 separation, 0.89 bluntness, 0.85 tip vortex. The deviation
    itself is at most 1.12 dB (mean 0.6) where the reference's is under 0.7, and up to 8.9 dB on the low-frequency
    separation that the reference misses by 8.5 too. The excess is the time average: here each azimuth counts by its
    share of observer time over a revolution; the reference normalises each blade's pass by its own observer-time span,
    which reads 0.3-0.9 dB higher on this rotor. With that line swapped in, this code lands within 0.04 dB of the
    reference's bound everywhere."""
    pts = {k: [float(x) for x in v.split()] for k, (v, _) in ITR_22B.items()}
    dev = in_rotor_env(ITR, [[float(x) for x in ITR_U.split()], [float(x) for x in ITR_ALPHA.split()], pts])
    for k, (_, bound) in ITR_22B.items():
        assert all(abs(d) < b + 1.0 for d, b in zip(dev[k], bound)), (k, [round(x, 2) for x in dev[k]])
