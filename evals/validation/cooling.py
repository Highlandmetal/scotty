"""rocket_cooling against NASA's fired hydrogen-oxygen chambers, all free on NTRS:

1. the annular-throat rig of Quentmeyer 1977 (19770024295) and Carlile & Quentmeyer 1992 (TM-105679, 19920016715): its average
   throat heat flux, 54 MW/m2 (33 Btu/in2 s; the 1992 report prints 97.1 MW/m2 beside the same 33), and the hot-gas wall of its
   three liquid-hydrogen-cooled copper cylinders. The coolant's inlet pressure was not printed: 95 bar is assumed, and 83 and
   110 bar give the band. The wall temperatures at 0.909 and 0.773 kg/s are read off Figure 12. Configuration 3's channels away
   from the throat (100 and 200) have no printed width: the same total width is assumed.
2. the 1972 round nozzle of TN D-6638 (19720009286): 109.2 mm throat, contraction 12, expansion 8, read off Figure 16 at its
   own wall temperatures (about 5 %).
3. DLR's fired chamber cooled by methane and by hydrogen, both over their critical pressure, in four channel shapes (Haemisch,
   Suslov & Oschwald 2021, doi 10.2322/tastj.19.96, open access): the coolant side alone, driven by the flux they measured.
   Hot-gas walls read off Figures 8 and 9 (about 5 K). Table 1 prints two heights that are the aspect ratios (30 and 9.2);
   0.3 x 30 and 0.5 x 9.2 mm match Figure 3. The 1.1 mm wall is scaled off Figure 3.
"""
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
if "--coolant-side" not in sys.argv:                                    # that run has CoolProp alone
    from common import save  # noqa: E402

    from scotty import server  # noqa: E402
    from scotty.cooling import PKGS  # noqa: E402

GAS = dict(fuel="gh2", oxidizer="lox", of=6, pc_bar=41.36)
AT = [(0, 20.3), (60, 20.3), (95, 26.65), (143.2, 20.3), (152.4, 20.3)]
RIG = [dict(x_mm=x, r_mm=33, r_other_mm=r) for x, r in AT]
W2, W1 = dict(channels=200, channel_width_mm=0.508), dict(channels=100, channel_width_mm=1.016)
RIG3 = [dict(x_mm=0, r_mm=33, r_other_mm=20.3, **W1), dict(x_mm=40, r_mm=33, r_other_mm=20.3, **W2), dict(x_mm=60, r_mm=33, r_other_mm=20.3, **W2),
        dict(x_mm=75, r_mm=33, r_other_mm=22.9), dict(x_mm=95, r_mm=33, r_other_mm=26.65), dict(x_mm=115, r_mm=33, r_other_mm=24, **W2),
        dict(x_mm=143.2, r_mm=33, r_other_mm=20.3, **W2), dict(x_mm=152.4, r_mm=33, r_other_mm=20.3, **W2)]
# configuration: stations, channels, height, width mm, then (coolant kg/s, measured hot-gas wall K)
COOLED = {"1 (72 channels, 1.27 x 1.70 mm)": (RIG, 72, 1.27, 1.70, [(0.841, 765)]),
          "2 (100 channels, 1.52 x 1.02 mm)": (RIG, 100, 1.52, 1.02, [(0.909, 700), (0.841, 727), (0.773, 753)]),
          "3 (400 channels, 1.27 x 0.254 mm)": (RIG3, 400, 1.27, 0.254, [(0.714, 492)])}
Rt = 54.6
ROUND = [dict(x_mm=-405, r_mm=Rt * 12 ** 0.5), dict(x_mm=-Rt * (12 ** 0.5 - 1), r_mm=Rt * 12 ** 0.5), dict(x_mm=0, r_mm=Rt),
         dict(x_mm=Rt * (8 ** 0.5 - 1) / 0.26795, r_mm=Rt * 8 ** 0.5)]


# channels per quarter, width, height mm; then coolant: g/s a channel, in K, out bar, flux in and out MW/m2, hot-gas walls K
SHAPES = {"1.2 x 2.0 mm": (25, 1.2, 2.0), "0.8 x 2.8 mm": (29, 0.8, 2.8), "0.5 x 4.6 mm": (34, 0.5, 4.6), "0.3 x 9.0 mm": (38, 0.3, 9.0)}
DLR = {"methane": [(20.1, 138.6, 78.1, 13.7, 14.7, (348, 406, 462, 484)), (15.0, 139.5, 77.8, 14.2, 12.5, (376, 395, 423)),
                   (11.3, 139.8, 78.6, 13.9, 13.8, (355, 365, 379, 381)), (11.0, 139.1, 78.0, 12.5, 14.9, (329, 347, 375, 391))],
       "lh2": [(7.5, 63.5, 155.3, 20.1, 25.2, (315, 348, 359, 368)), (5.5, 65.8, 155.7, 21.5, 18.4, (336, 344, 355)),
               (4.4, 66.0, 155.6, 23.0, 16.5, (327, 338, 339, 342)), (4.1, 65.0, 154.5, 17.0, 16.4, (314, 339, 350, 361))]}


def coolant_side():
    """Runs under uv with CoolProp: cooled() itself, on DLR's measured flux."""
    import math

    import numpy as np

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scotty"))
    import cooling
    xs, got = np.linspace(0, 200, 81), []
    for fluid, runs in DLR.items():
        for (n, w, h), (g_s, T, out_bar, q_in, q_out, seen) in zip(SHAPES.values(), runs):
            def film(i, Tw):
                return (q_in + (q_out - q_in) * xs[i] / 200) * 1e6 / 3000, Tw + 3000

            def row(i, Tg, h_, q):
                walls[i] = Tg
                return {}
            into = out_bar
            for _ in range(3):
                job = dict(coolant=fluid, fuel=fluid, of=0, coolant_kg_s=4 * n * g_s / 1e3, coolant_in_K=T, coolant_in_bar=into, wall_mm=1.1, roughness_um=1.1,
                           flow="with", k_table=[(300, 350)], stations=[dict(x_mm=0, r_mm=40, channels=4 * n, channel_width_mm=w, channel_height_mm=h)])
                out, walls = {}, {}
                cooling.cooled(job, out, [], row, film, 1, list(xs), [0.04] * 81, [0.0025] * 81, np)
                into += out_bar - out["coolant"]["out_bar"]
            assert math.isclose(out["coolant"]["out_bar"], out_bar, rel_tol=0.01), out
            got.append([float(np.interp(x, xs, [walls[i] for i in range(81)])) for x in (52, 85, 119, 152)[:len(seen)]])
    print(json.dumps(got))


def main():
    t0, rows = time.time(), []

    def row(q, measured, mine):
        rows.append(dict(quantity=q, published=measured, scotty=round(mine, 3), error_pct=round(100 * (mine / measured - 1), 2)))
    r = server.rocket_cooling(**GAS, stations=RIG, wall_K=765)
    row("annular rig, O/F 6, 41.4 bar: average throat heat flux (MW/m2)", 54, r["peak_flux"]["q_MW_m2"])
    for pc, of, Tw, q, h in ((21.1, 5.33, 960, 16.5, 7500), (42.61, 5.23, 1010, 31.5, 13900)):
        r = server.rocket_cooling("gh2", "lox", of, pc, ROUND, cstar_eff=1.0, wall_K=Tw)["peak_flux"]
        row(f"TN D-6638 nozzle, {pc} bar: throat heat flux (MW/m2)", q, r["q_MW_m2"])
        row(f"TN D-6638 nozzle, {pc} bar: throat heat-transfer coefficient (W/m2K)", h, r["h_W_m2K"])
    for name, (st, n, height, width, runs) in COOLED.items():
        for flow, measured in runs:
            for p in (83, 95, 110):
                r = server.rocket_cooling(**GAS, stations=st, coolant="lh2", coolant_kg_s=flow, coolant_in_K=28, coolant_in_bar=p, channels=n,
                                          channel_width_mm=width, channel_height_mm=height, wall_mm=0.89)
                assert "error" not in r, r
                row(f"annular rig, configuration {name}, {flow} kg/s of liquid hydrogen in at {p} bar ({'assumed' if p == 95 else 'band'}): hot-gas wall (K)",
                    measured, r["peak"]["wall_gas_side_K"])
                if flow == 0.841 and n == 72:
                    row(f"annular rig, configuration 1, {flow} kg/s in at {p} bar: coolant pressure drop (bar; measured with the manifolds, worked out without)",
                        41.36, r["coolant"]["drop_bar"])
    got = subprocess.run(["uv", "run", "--no-project", "--python", "3.12", *(a for k in PKGS for a in ("--with", k)), "python", __file__, "--coolant-side"],
                         capture_output=True, text=True, check=True).stdout
    walls = iter(json.loads(got.splitlines()[-1]))
    for fluid, runs in DLR.items():
        for shape, (*_, seen) in zip(SHAPES, runs):
            for x, T, mine in zip((52, 85, 119, 152), seen, next(walls)):
                row(f"DLR chamber, {'hydrogen' if fluid == 'lh2' else fluid} in {shape} channels, measured flux: hot-gas wall at {x} mm (K)", T, mine)
    save("cooling", rows, t0)


if __name__ == "__main__":
    coolant_side() if "--coolant-side" in sys.argv else main()
