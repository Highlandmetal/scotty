"""stress_and_modes on a cantilever, 200 x 20 x 10 mm of 6061-T6 (E 68.9 GPa, nu 0.33, 2700 kg/m3), held at its root,
100 N down at its tip, against beam theory (Timoshenko & Gere, Mechanics of Materials; Blevins, Formulas for Natural
Frequency and Mode Shape, 1979, table 8-1):
  tip deflection P L^3 / 3EI + P L / (k G A), k = 5/6: 2.327 mm (bending 2.322 + shear 0.005);
  bending stress at mid-span M c / I = 30.0 MPa;
  first bending modes (1.8751^2 / 2 pi) sqrt(EI / rho A L^4): 204.2 Hz across the 10 mm, 408.4 Hz across the 20 mm.
The beam is evals/cases/fea/cantilever.step, built from these dimensions. Four mesh sizes.
"""
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import err_pct, save  # noqa: E402

from scotty import server  # noqa: E402

BEAM = str(Path(__file__).parents[1] / "cases" / "fea" / "cantilever.step")
E, NU, RHO, L, B, H, P = 68900, 0.33, 2.7e-9, 200, 20, 10, 100
I = B * H ** 3 / 12
TIP = P * L ** 3 / (3 * E * I) + P * L / (5 / 6 * E / (2 * (1 + NU)) * B * H)
SIG = P * L / 2 * H / 2 / I
F1 = 1.8751 ** 2 / (2 * math.pi) * math.sqrt(E * I / (RHO * B * H * L ** 4))


def main():
    t0 = time.time()
    levels = []
    for h in (10.0, 6.67, 4.44, 2.96):
        t = time.time()
        r = server.stress_and_modes(BEAM, "6061-T6", [dict(box=[-1, -1, -1, 1, 99, 99])],
                                    [dict(box=[199, -1, -1, 201, 99, 99], force_N=[0, 0, -P])], modes=2, mesh_mm=h,
                                    mesh_check=False, probes=[[L / 2, B / 2, H]])
        assert "error" not in r, r
        levels.append(dict(mesh_mm=h, nodes=r["nodes"], elements=r["elements"], tip_mm=-r["max_deflection_mm"]["xyz"][2],
                           mid_span_MPa=r["probes"][0]["stress_MPa"]["xx"], f1_hz=r["modes"][0]["hz"], f2_hz=r["modes"][1]["hz"],
                           seconds=round(time.time() - t, 1)))
        print(levels[-1], flush=True)
    f = levels[-1]
    rows = [dict(quantity="tip deflection (mm)", published=round(TIP, 4), scotty=f["tip_mm"], error_pct=err_pct(f["tip_mm"], TIP)),
            dict(quantity="bending stress at mid-span, top face (MPa)", published=round(SIG, 2), scotty=f["mid_span_MPa"],
                 error_pct=err_pct(f["mid_span_MPa"], SIG)),
            dict(quantity="first bending mode (Hz)", published=round(F1, 1), scotty=f["f1_hz"], error_pct=err_pct(f["f1_hz"], F1)),
            dict(quantity="first sideways mode (Hz)", published=round(2 * F1, 1), scotty=f["f2_hz"], error_pct=err_pct(f["f2_hz"], 2 * F1))]
    save("fea_cantilever", rows, t0, levels=levels)


if __name__ == "__main__":
    main()
