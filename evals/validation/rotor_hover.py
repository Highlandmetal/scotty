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

PROPS = [("APC 10x5", APC_10x5, 254, "clarky", {3093: (0.0937, 0.0371), 5025: (0.0964, 0.0369), 6708: (0.0994, 0.0379)}),
         ("DA4002 5x3.75", DA4002_5x375, 127, coords(SDA1075), {3060: (0.1225, 0.0934), 4967: (0.1248, 0.0905), 6913: (0.1296, 0.0893)})]


def main():
    t0 = time.time()
    rows = []
    for name, table, d, airfoil, measured in PROPS:
        r = server.rotor_hover(d, stations(table, d), blades=2, airfoil=airfoil, rpm=list(measured))
        assert "error" not in r, r
        for row in r["curve"]:
            ct, cp = measured[row["rpm"]]
            rows.append(dict(quantity=f"{name} at {row['rpm']} rpm: CT", published=ct, scotty=round(row["ct"], 4), error_pct=err_pct(row["ct"], ct)))
            rows.append(dict(quantity=f"{name} at {row['rpm']} rpm: CP", published=cp, scotty=round(row["cp"], 4), error_pct=err_pct(row["cp"], cp)))
    for fig, (case, pts) in FIGURES.items():
        dev = in_rotor_env(AIRFOIL, [case, {k: [float(x) for x in v.split()] for k, v in pts.items()}])
        worst = max(abs(d) for v in dev.values() for d in v)
        rows.append(dict(quantity=f"BPM figure {fig}: largest deviation over {sum(len(v) for v in dev.values())} points (dB)",
                         published=0, scotty=round(worst, 2), error_pct=None))
    save("rotor_hover", rows, t0)


if __name__ == "__main__":
    main()
