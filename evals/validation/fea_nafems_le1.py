"""stress_and_modes on NAFEMS LE1, the elliptic membrane: the target is sigma_yy = 92.7 MPa at point D (2000, 0)
(NAFEMS, The Standard NAFEMS Benchmarks, rev. 3, 1990, test LE1; the target is quoted widely, the document is NAFEMS's
and not reproduced here). A quarter of the plate, inner ellipse 2000 x 1000 mm, outer 3250 x 2750 mm, half its 100 mm
thickness, E 210 GPa, nu 0.3, 10 MPa pulling on the outer edge, held on its three symmetry planes:
evals/cases/fea/nafems-le1-quarter.step, built from the published dimensions. Four mesh sizes.
"""
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import err_pct, save  # noqa: E402

from scotty import server  # noqa: E402

STEP = str(Path(__file__).parents[1] / "cases" / "fea" / "nafems-le1-quarter.step")
TARGET = 92.7


def main():
    t0 = time.time()
    faces = server.part_faces(STEP)["faces"]
    plane = lambda axis: [f["id"] for f in faces if f["kind"] == "plane" and abs(f["normal"][axis]) > 0.99 and abs(f["centre"][axis]) < 1]
    outer = [f["id"] for f in faces if f["kind"] != "plane" and math.hypot(*f["centre"][:2]) > 2500]
    levels = []
    for h in (100.0, 66.7, 44.4, 29.6):
        t = time.time()
        r = server.stress_and_modes(STEP, dict(E_GPa=210, nu=0.3, density=7800, yield_MPa=1000),
                                    [dict(faces=plane(0), dofs="x"), dict(faces=plane(1), dofs="y"), dict(faces=plane(2), dofs="z")],
                                    [dict(faces=outer, pressure_MPa=-10)], modes=0, mesh_mm=h, mesh_check=False, probes=[[2000, 0, 0]])
        assert "error" not in r, r
        levels.append(dict(mesh_mm=h, nodes=r["nodes"], elements=r["elements"], syy_D=r["probes"][0]["stress_MPa"]["yy"],
                           seconds=round(time.time() - t, 1)))
        print(levels[-1], flush=True)
    s = levels[-1]["syy_D"]
    save("fea_nafems_le1", [dict(quantity="sigma_yy at D (MPa)", published=TARGET, scotty=s, error_pct=err_pct(s, TARGET))], t0, levels=levels)


if __name__ == "__main__":
    main()
