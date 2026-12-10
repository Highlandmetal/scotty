"""heat_check (a lumped network) against hand sums of its own films, and its still-air film against a textbook
correlation.

1. Verification (the network solves what it says): 5 W in a 50 mm, 100 g cube in still air, G = (6 + 4) W/m2K x
   0.015 m2: 33.3 K over the air; 3 W in a board in a sealed 100 mm box, three films in series; a 10 W motor in an
   8 m/s prop wash, film 6 + 3.9 sqrt(V / L). The designs are evals/test_heat.py's.
2. Validation of the film: the same cube's steady temperature with the film from Churchill & Chu's correlation for a
   vertical surface (Int. J. Heat Mass Transfer 18, 1975; as in Incropera, Fundamentals of Heat and Mass Transfer, eq.
   9.26) on its four sides, Lloyd & Moran / McAdams for its top and bottom (Incropera eqs. 9.30-9.32), and radiation at
   an emissivity of 0.9 (painted or anodised) and of 0.1 (bare aluminium), solved for the surface temperature. The
   tool's 6 + 4 W/m2K is one estimate for every part, so this shows how far it sits from the correlation on one shape.
There is no mesh: one node a part.
"""
import json
import math
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import err_pct, save  # noqa: E402

from scotty import server  # noqa: E402


def run(parts, phases):
    tmp = Path(tempfile.mkdtemp())
    (tmp / "d.json").write_text(json.dumps(dict(name="t", parts=parts)))
    r = server.heat_check(str(tmp / "d.json"), phases=phases)
    assert "error" not in r, r
    return {p["part"]: p for p in r["parts"]}


def correlation(q_w, side, t_air=20.0, eps=0.9):
    """A cube's steady surface temperature from Churchill-Chu (sides), Lloyd-Moran/McAdams (top, bottom) and radiation."""
    g, ts = 9.81, t_air + 30
    for _ in range(100):
        tf = (ts + t_air) / 2 + 273.15                                 # air's properties at the film temperature
        nu, k, pr = 1.5e-5 * (tf / 293.15) ** 1.75, 0.0257 * (tf / 293.15) ** 0.85, 0.71
        ra = lambda L: g / tf * (ts - t_air) * L ** 3 / (nu * nu / pr)
        side_nu = (0.825 + 0.387 * ra(side) ** (1 / 6) / (1 + (0.492 / pr) ** (9 / 16)) ** (8 / 27)) ** 2
        Lc = side / 4                                                   # a square's area over its perimeter
        top_nu, bot_nu = 0.54 * ra(Lc) ** 0.25, 0.27 * ra(Lc) ** 0.25
        hA = (4 * side_nu * k / side + (top_nu + bot_nu) * k / Lc) * side ** 2
        T = ts + 273.15
        hr = eps * 5.670e-8 * (T ** 2 + (t_air + 273.15) ** 2) * (T + t_air + 273.15)
        ts = t_air + q_w / (hA + hr * 6 * side ** 2)
    return ts, hA / (6 * side ** 2), hr


def main():
    t0 = time.time()
    rows = []
    esc = run([dict(id="esc", mass_g=100, heat_W=5, box=[50, 50, 50], pos=[0, 0, 0])], [dict(name="on", minutes=60, ambient_c=20)])["esc"]
    rows.append(dict(quantity="verification: cube in still air, steady (C)", published=round(20 + 5 / 0.15, 2), scotty=esc["steady_c"],
                     error_pct=err_pct(esc["steady_c"] - 20, 5 / 0.15)))
    parts = [dict(id="skin", mass_g=60, box=[100, 100, 100], pos=[0, 0, 0]),
             dict(id="board", mass_g=20, heat_W=3, box=[40, 30, 10], pos=[0, 0, 0])]
    a_b, a_s = 2 * (0.04 * 0.03 + 0.03 * 0.01 + 0.01 * 0.04), 0.06
    want = 20 + 3 * (1 / (10 * a_b) + 1 / (10 * a_s) + 1 / (10 * a_s))
    b = run(parts, [dict(name="on", minutes=240)])["board"]
    rows.append(dict(quantity="verification: board in a sealed box, steady (C)", published=round(want, 2), scotty=b["steady_c"],
                     error_pct=err_pct(b["steady_c"] - 20, want - 20)))
    A = 2 * (0.03 * 0.03 + 0.03 * 0.02 + 0.02 * 0.03)
    want = 20 + 10 / ((6 + 3.9 * math.sqrt(8 / 0.03)) * A)
    m = run([dict(id="motor", mass_g=30, heat_W=dict(hover=10), box=[30, 30, 20], pos=[0, 0, 0], thermal=dict(air_ms=8))],
            [dict(name="ground", minutes=5), dict(name="hover", minutes=60)])["motor"]
    rows.append(dict(quantity="verification: motor in its prop wash, steady (C)", published=round(want, 2), scotty=m["steady_c"],
                     error_pct=err_pct(m["steady_c"] - 20, want - 20)))
    corr = []
    for eps in (0.9, 0.1):
        ts, hc, hr = correlation(5, 0.05, eps=eps)
        corr.append(dict(emissivity=eps, surface_c=round(ts, 2), h_convection=round(hc, 2), h_radiation=round(hr, 2)))
        rows.append(dict(quantity=f"validation of the film: the cube's rise over the air (K), correlation at emissivity {eps}",
                         published=round(ts - 20, 2), scotty=round(esc["steady_c"] - 20, 2), error_pct=err_pct(esc["steady_c"] - 20, ts - 20)))
    save("heat", rows, t0, correlation=corr)


if __name__ == "__main__":
    main()
