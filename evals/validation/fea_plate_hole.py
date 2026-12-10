"""stress_and_modes on a plate with a central hole in tension: the peak stress at the hole's edge against the stress
concentration factor. Plate 100 mm wide (W), 200 mm long, 2 mm thick, hole d = 10 mm (d/W = 0.1), 10 MPa pulling on the
ends. Kirsch (1898) gives Kt = 3 in an infinite plate; for d/W = 0.1 Heywood's finite-width formula, Kt_net = 2 + (1 -
d/W)^3, gives 3.032 on the gross stress (Peterson's Stress Concentration Factors, Pilkey & Pilkey, 3rd ed. 2008, chart
4.1). One eighth of the plate, held on its three symmetry planes. Six mesh sizes; gmsh refines at the hole by its
curvature as it does for any part.
"""
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import err_pct, gmsh_step, save  # noqa: E402

from scotty import server  # noqa: E402

W, L, T, D, S = 100.0, 200.0, 2.0, 10.0, 10.0
KT = (2 + (1 - D / W) ** 3) / (1 - D / W)                               # 3.032 on the gross stress
STEEL = dict(E_GPa=210, nu=0.3, density=7850, yield_MPa=1000)


def main():
    t0 = time.time()
    step = gmsh_step(f"occ.cut([(3, occ.addBox(0, 0, 0, {L / 2}, {W / 2}, {T / 2}))], "
                     f"[(3, occ.addCylinder(0, 0, -1, 0, 0, {T / 2 + 2}, {D / 2}))])", Path(tempfile.mkdtemp()) / "plate.step")
    held = [dict(box=[-0.01, -1, -1, 0.01, 99, 99], dofs="x"), dict(box=[-1, -0.01, -1, 999, 0.01, 99], dofs="y"),
            dict(box=[-1, -1, -0.01, 999, 99, 0.01], dofs="z")]
    pull = [dict(box=[L / 2 - 0.01, -1, -1, L / 2 + 0.01, 99, 99], pressure_MPa=-S)]
    levels = []
    for h in (4.0, 2.67, 1.78, 1.19, 0.79, 0.53):
        t = time.time()
        r = server.stress_and_modes(step, STEEL, held, pull, modes=0, mesh_mm=h, mesh_check=False,
                                    probes=[[0, D / 2, 0], [0, D / 2, T / 2]])
        assert "error" not in r, r
        mid, face = (p["stress_MPa"]["xx"] for p in r["probes"])
        levels.append(dict(mesh_mm=h, nodes=r["nodes"], elements=r["elements"], kt_mid_plane=round(mid / S, 4),
                           kt_face=round(face / S, 4), probe_at=r["probes"][0]["at"], peak_von_mises_MPa=r["peak_MPa"]["von_mises"], seconds=round(time.time() - t, 1)))
        print(levels[-1], flush=True)
    d = server.stress_and_modes(step, STEEL, held, pull, modes=0, probes=[[0, D / 2, 0]])   # as a user runs it: default size
    default = dict(mesh_mm=d["mesh_mm"], kt_mid_plane=round(d["probes"][0]["stress_MPa"]["xx"] / S, 4), mesh_check=d["mesh_check"])
    print("default mesh:", default)
    kt = levels[-1]["kt_mid_plane"]
    rows = [dict(quantity="Kt at the hole, mid-plane (gross stress)", published=round(KT, 3), scotty=kt, error_pct=err_pct(kt, KT)),
            dict(quantity="Kt against Kirsch's infinite plate", published=3.0, scotty=kt, error_pct=err_pct(kt, 3.0)),
            dict(quantity="Kt on the default mesh (one run, as a user gets it)", published=round(KT, 3),
                 scotty=default["kt_mid_plane"], error_pct=err_pct(default["kt_mid_plane"], KT))]
    save("fea_plate_hole", rows, t0, levels=levels, default_mesh=default)


if __name__ == "__main__":
    main()
