"""rotor_hover (blade-element momentum on NeuralFoil polars) against the UIUC Propeller Data Site's static tests
(Brandt & Selig, AIAA 2011-1255; data m-selig.ae.illinois.edu/props): the APC Thin Electric 10x5 and the DA4002
5x3.75, each from its measured geometry, at the three rpm measured. The APC's airfoil is not published: Clark-Y is assumed. The
DA4002's is SDA1075, from its designers' paper (Deters, Ananda & Selig, AIAA 2014-2151, appendix A); the geometry tables
and the coordinates are evals/test_rotor.py's. Resolution: the model's own element count; the measured
stations are the input.

Its broadband noise model (scotty/bpm.py) against the BPM report's measured airfoil self-noise (Brooks, Pope &
Marcolini, NASA RP-1218, 1989, figures 12a, 45a and 54a as digitized in AcousticAnalogies.jl's test data): the
largest deviation over each figure's 1/3-octave points.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import err_pct, from_tests, save  # noqa: E402

from_tests()
from test_rotor import AIRFOIL, APC_10x5, DA4002_5x375, FIGURES, SDA1075, coords, in_rotor_env, stations  # noqa: E402

from scotty import server  # noqa: E402

# UIUC volume 2's other SDA1075 props (Deters, Ananda & Selig, AIAA 2014-2151): not used for the drag factor; they chose
# Du & Selig's stall delay over Snel's (both published, neither fitted here: docs/validation.md). Measured geometry m-selig.ae.illinois.edu/props/volume-2/data/<name>_geom.txt and static tests <name>_static_<run>.txt.
DA4002_9x675 = """0.15 0.1198 42.481  0.20 0.1128 44.647  0.25 0.1436 41.154  0.30 0.1689 37.475  0.35 0.1775 34.027
0.40 0.1782 30.549  0.45 0.1773 27.875  0.50 0.1782 25.831  0.55 0.1790 23.996  0.60 0.1787 22.396
0.65 0.1787 21.009  0.70 0.1786 19.814  0.75 0.1785 18.786  0.80 0.1790 17.957  0.85 0.1792 17.245
0.90 0.1792 16.657  0.95 0.1692 13.973  1.00 0.0154 2.117"""
DA4022_5x375 = """0.15 0.1269 41.630  0.20 0.1291 44.363  0.25 0.1807 40.568  0.30 0.2226 36.964  0.35 0.2341 33.869
0.40 0.2315 30.788  0.45 0.2299 28.316  0.50 0.2306 26.401  0.55 0.2313 24.686  0.60 0.2312 23.127
0.65 0.2314 21.825  0.70 0.2316 20.734  0.75 0.2317 19.766  0.80 0.2319 18.922  0.85 0.2319 18.172
0.90 0.2318 17.520  0.95 0.2228 15.544  1.00 0.0134 14.050"""
DA4022_9x675 = """0.15 0.1193 42.796  0.20 0.1286 44.686  0.25 0.1828 40.682  0.30 0.2233 37.035  0.35 0.2332 33.643
0.40 0.2301 30.338  0.45 0.2288 27.662  0.50 0.2302 25.566  0.55 0.2310 23.829  0.60 0.2304 22.353
0.65 0.2299 21.112  0.70 0.2300 20.013  0.75 0.2301 18.971  0.80 0.2303 18.002  0.85 0.2307 17.117
0.90 0.2308 16.205  0.95 0.2179 12.840  1.00 0.0282 6.329"""

PROPS = [("APC 10x5", APC_10x5, 254, "clarky", {3093: (0.0937, 0.0371), 5025: (0.0964, 0.0369), 6708: (0.0994, 0.0379)}),
         ("DA4002 5x3.75", DA4002_5x375, 127, coords(SDA1075), {3060: (0.1225, 0.0934), 4967: (0.1248, 0.0905), 6913: (0.1296, 0.0893)}),
         ("DA4002 9x6.75", DA4002_9x675, 228.6, coords(SDA1075), {2053: (0.129033, 0.087836), 3940: (0.134936, 0.082488), 5943: (0.14045, 0.080081)}),          # static_1107rd
         ("DA4022 5x3.75", DA4022_5x375, 127, coords(SDA1075), {2953: (0.150965, 0.101674), 4923: (0.148096, 0.096453), 6920: (0.151774, 0.092246)}),            # static_0642rb
         ("DA4022 9x6.75", DA4022_9x675, 228.6, coords(SDA1075), {1953: (0.146078, 0.083298), 3950: (0.149582, 0.077088), 5940: (0.156683, 0.079983)})]          # static_0767rd


def main():
    t0 = time.time()
    rows = []
    for name, table, d, airfoil, measured in PROPS:
        r = server.rotor_hover(d, stations(table, d), blades=2, airfoil=airfoil, rpm=list(measured))
        assert "error" not in r, r
        for row in r["curve"]:
            ct, cp = measured[row["rpm"]]
            rows.append(dict(quantity=f"{name} at {row['rpm']} rpm: CT", published=ct, scotty=round(row["ct"], 4), error_pct=err_pct(row["ct"], ct),
                             re_75=row["re_75"]))
            rows.append(dict(quantity=f"{name} at {row['rpm']} rpm: CP", published=cp, scotty=round(row["cp"], 4), error_pct=err_pct(row["cp"], cp)))
    for fig, (case, pts) in FIGURES.items():
        dev = in_rotor_env(AIRFOIL, [case, {k: [float(x) for x in v.split()] for k, v in pts.items()}])
        worst = max(abs(d) for v in dev.values() for d in v)
        rows.append(dict(quantity=f"BPM figure {fig}: largest deviation over {sum(len(v) for v in dev.values())} points (dB)",
                         published=0, scotty=round(worst, 2), error_pct=None))
    save("rotor_hover", rows, t0)


if __name__ == "__main__":
    main()
