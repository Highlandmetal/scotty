"""turbojet_cycle (pyCycle, Cantera) against pyCycle's own simple turbojet benchmark, which NASA checks against NPSS:
github.com/OpenMDAO/pyCycle, example_cycles/tests/benchmark_simple_turbojet.py. Design point 11,800 lbf, PR 13.5,
T4 2370 R, eta_c 0.83, eta_t 0.86, 8070 rpm; off design at 11,000 lbf. The engine block is evals/test_turbojet.py's.
A cycle model has no mesh; its solver tolerances are pyCycle's defaults.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import save  # noqa: E402

from scotty import server  # noqa: E402

LBF, LBM = 4.4482216, 0.45359237
ENGINE = dict(thrust_N=11800 * LBF, T4_K=2370 / 1.8, PR=13.5, eta_c=0.83, eta_t=0.86, rpm=8070, burner_dP=0.03, nozzle_Cv=0.99,
              inlet_recovery=1.0, nozzle="cd", eta_b=1.0, points=[dict(name="OD0", thrust_N=11000 * LBF)])


def main():
    t0 = time.time()
    r = server.turbojet_cycle(engine=ENGINE)
    assert "error" not in r, r
    d, od = r["design"], r["points"][0]
    pairs = [("design: airflow (kg/s)", 147.333 * LBM, d["airflow_kg_s"]), ("design: fuel-air ratio", 0.01776487, d["FAR"]),
             ("design: turbine pressure ratio", 3.8591364, d["turb_PR"]), ("design: TSFC (lbm/h/lbf)", 0.7985165, d["TSFC_lbm_h_lbf"]),
             ("design: T3 (K)", 1187.7610184 / 1.8, d["T3_K"]), ("off design: airflow (kg/s)", 142.786698 * LBM, od["airflow_kg_s"]),
             ("off design: rpm", 7943.933121, od["rpm"]), ("off design: fuel-air ratio", 0.01676938946, od["FAR"]),
             ("off design: TSFC (lbm/h/lbf)", 0.783636794, od["TSFC_lbm_h_lbf"])]
    rows = [dict(quantity=q, published=round(p, 6), scotty=g, error_pct=round(100 * (g / p - 1), 3)) for q, p, g in pairs]
    rows.append(dict(quantity="combustor: Cantera equilibrium exit against the cycle's T4 (%)", published=0,
                     scotty=r["combustor"]["exit_vs_cycle_pct"], error_pct=None))
    save("turbojet", rows, t0)


if __name__ == "__main__":
    main()
