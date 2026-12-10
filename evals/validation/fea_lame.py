"""stress_and_modes on a thick-walled cylinder under internal pressure against Lame's solution (Timoshenko & Goodier,
Theory of Elasticity, 3rd ed. 1970, sec. 33): bore a = 50 mm, outside b = 100 mm, 100 MPa inside, steel (E 210 GPa,
nu 0.3), in plane strain (both end faces held along the axis). Hoop stress p (b^2 + a^2) / (b^2 - a^2) = 166.7 MPa at
the bore and 2 p a^2 / (b^2 - a^2) = 66.7 MPa outside; radial stress -100 MPa at the bore; the bore grows
(1 + nu) p a^3 / (E (b^2 - a^2)) ((1 - 2 nu) + b^2 / a^2) = 0.0454 mm. A quarter, 10 mm long, held on its symmetry
planes. Four mesh sizes.
"""
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import err_pct, gmsh_step, save  # noqa: E402

from scotty import server  # noqa: E402

A, B, LEN, P, E, NU = 50.0, 100.0, 10.0, 100.0, 210000.0, 0.3
HOOP_A, HOOP_B = P * (B ** 2 + A ** 2) / (B ** 2 - A ** 2), 2 * P * A ** 2 / (B ** 2 - A ** 2)
U_A = (1 + NU) * P * A ** 3 / (E * (B ** 2 - A ** 2)) * ((1 - 2 * NU) + B ** 2 / A ** 2)


def main():
    t0 = time.time()
    step = gmsh_step(f"""ring = occ.cut([(3, occ.addCylinder(0, 0, 0, 0, 0, {LEN}, {B}))], [(3, occ.addCylinder(0, 0, -1, 0, 0, {LEN + 2}, {A}))])[0]
occ.intersect(ring, [(3, occ.addBox(0, 0, -1, {B + 1}, {B + 1}, {LEN + 2}))])""", Path(tempfile.mkdtemp()) / "ring.step")
    faces = server.part_faces(step)["faces"]
    bore = [f["id"] for f in faces if f["kind"] != "plane" and (f["centre"][0] ** 2 + f["centre"][1] ** 2) ** 0.5 < (A + B) / 2]
    held = [dict(box=[-0.01, -1, -1, 0.01, 999, 99], dofs="x"), dict(box=[-1, -0.01, -1, 999, 0.01, 99], dofs="y"),
            dict(box=[-1, -1, -0.01, 999, 999, 0.01], dofs="z"), dict(box=[-1, -1, LEN - 0.01, 999, 999, LEN + 0.01], dofs="z")]
    probes = [[A, 0, LEN / 2], [B, 0, LEN / 2]]
    levels = []
    for h in (10.0, 6.67, 4.44, 2.96):
        t = time.time()
        r = server.stress_and_modes(step, dict(E_GPa=E / 1000, nu=NU, density=7850, yield_MPa=1000), held,
                                    [dict(faces=bore, pressure_MPa=P)], modes=0, mesh_mm=h, mesh_check=False, probes=probes)
        assert "error" not in r, r
        pa, pb = r["probes"]
        levels.append(dict(mesh_mm=h, nodes=r["nodes"], elements=r["elements"], hoop_bore=pa["stress_MPa"]["yy"],
                           radial_bore=pa["stress_MPa"]["xx"], hoop_outside=pb["stress_MPa"]["yy"],
                           bore_growth_mm=pa["deflection_mm"][0], seconds=round(time.time() - t, 1)))
        print(levels[-1], flush=True)
    f = levels[-1]
    rows = [dict(quantity="hoop stress at the bore (MPa)", published=round(HOOP_A, 2), scotty=f["hoop_bore"], error_pct=err_pct(f["hoop_bore"], HOOP_A)),
            dict(quantity="hoop stress outside (MPa)", published=round(HOOP_B, 2), scotty=f["hoop_outside"], error_pct=err_pct(f["hoop_outside"], HOOP_B)),
            dict(quantity="radial stress at the bore (MPa)", published=-P, scotty=f["radial_bore"], error_pct=err_pct(f["radial_bore"], -P)),
            dict(quantity="bore growth (mm)", published=round(U_A, 5), scotty=f["bore_growth_mm"], error_pct=err_pct(f["bore_growth_mm"], U_A))]
    save("fea_lame", rows, t0, levels=levels)


if __name__ == "__main__":
    main()
