"""plug_nozzle against printed numbers: the contour of NASA's two plugs in TN D-3852 (Berrier & Mercer 1967, NTRS
19670009635: gamma 1.266, pressure ratio 16.5, coordinates read from its Figure 2's table), the thrust coefficient with
pressure ratio of the DemoP1 plug (Aerospace 13 (1) 12, 2026, doi 10.3390/aerospace13010012, Table 5: gamma 1.206, area ratio
5, its own theory and its CFD), and the 1976 standard atmosphere. No fired plug. Closed forms: no mesh.
"""
import math
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from common import save  # noqa: E402

from scotty import plug, server  # noqa: E402

# x from the lip : radius, cm
ONE = {0: 4.78, .5: 4.34, 1.0: 3.97, 1.5: 3.63, 2.0: 3.34, 3.0: 2.82, 4.0: 2.39, 5.0: 2.01, 6.0: 1.66, 7.5: 1.23, 9.0: .88, 10.5: .56, 12.0: .30, 13.8: .08}
TWO = {0: 4.43, .5: 4.00, 1.0: 3.63, 1.5: 3.30, 2.0: 3.02, 3.0: 2.54, 4.0: 2.14, 5.0: 1.78, 6.0: 1.45, 7.5: 1.02, 9.0: .69, 10.5: .41, 12.0: .20, 12.8: .07}
# pc/pa, the CFD's loss of thrust coefficient against its theory in %, the theory's thrust coefficient
DEMO = [(90, -2.88, 1.59), (60, -2.83, 1.56), (44.41, -2.75, 1.53), (31.76, -2.64, 1.48), (22.5, -2.33, 1.43), (16.32, -2.88, 1.37), (15, -2.82, 1.35),
        (11.25, -2.88, 1.29), (9, -2.72, 1.24), (7.5, -2.65, 1.20), (6.43, -2.89, 1.16), (5.62, -2.83, 1.12), (4.5, -3.03, 1.06), (3.75, -2.81, 1.00), (3.21, -2.90, 0.95)]


def main():
    t0, rows = time.time(), []

    def row(q, ref, mine, err=None):
        rows.append(dict(quantity=q, published=ref, scotty=round(float(mine), 4), error_pct=round(float(100 * (mine / ref - 1)) if err is None else err, 2)))
    for name, R, L, pts in (("configuration 1", 6.53, 14.48, ONE), ("configuration 2", 6.13, 13.35, TWO)):
        r = server.plug_nozzle(gamma=1.266, pc_bar=16.5, pressure_ratio=16.5, throat_area_mm2=math.pi * (R * 10) ** 2 / 2.9402, points=400)
        x, y = ([p[k] / 10 for p in r["contour"]] for k in ("x_mm", "r_mm"))
        off = [(float(np.interp(a, x, y)) - b) / R * 100 for a, b in pts.items()]
        row(f"TN D-3852 {name}: exit Mach", 2.456, r["design"]["exit_mach"])
        row(f"TN D-3852 {name}: area ratio", 2.940, r["design"]["area_ratio"])
        row(f"TN D-3852 {name}: throat angle (deg)", 43.817, r["design"]["throat_angle_deg"])
        row(f"TN D-3852 {name}: length from the lip (cm)", L, r["size"]["full_length_mm"] / 10)
        worst = max(range(len(off)), key=lambda i: abs(off[i]))
        row(f"TN D-3852 {name}: radius where it is furthest off, x {list(pts)[worst]} cm (cm; error in % of the lip radius)", list(pts.values())[worst],
            np.interp(list(pts)[worst], x, y), round(off[worst], 2))

    for npr, loss, cf in DEMO:
        pc = npr * 1.01325                                      # at sea level, the ratio set by the chamber pressure
        r = server.plug_nozzle(gamma=1.206, pc_bar=pc, area_ratio=5, throat_area_mm2=1000, altitudes_m=[0])
        mine = r["altitude"][0]["cf"]
        row(f"DemoP1 at pc/pa {npr}: thrust coefficient against its theory", cf, mine)
        row(f"DemoP1 at pc/pa {npr}: thrust coefficient against its CFD", round(cf * (1 + loss / 100), 4), mine)
    for alt, bar in ((5000, 0.54020), (11000, 0.22632), (20000, 0.054749), (32000, 0.0086802)):
        row(f"US Standard Atmosphere 1976 at {alt} m (geopotential): pressure (bar)", bar, plug.ambient(alt))
    save("plug", rows, t0)
    for key in ("theory", "CFD"):
        e = [r["error_pct"] for r in rows if key in r["quantity"]]
        print(f"  DemoP1 {key}: {min(e):+.2f} to {max(e):+.2f} %")


if __name__ == "__main__":
    main()
