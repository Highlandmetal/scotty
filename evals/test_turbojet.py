"""turbojet: pyCycle's own simple turbojet benchmark (example_cycles/tests/benchmark_simple_turbojet.py, checked
against NPSS) through Scotty's cycle, and a hobby-sized engine's off-design physics and findings."""
import pytest

from scotty import turbojet

LBF, LBM = 4.4482216, 0.45359237


@pytest.fixture(scope="module")
def bench():
    e = dict(thrust_N=11800 * LBF, T4_K=2370 / 1.8, PR=13.5, eta_c=0.83, eta_t=0.86, rpm=8070, burner_dP=0.03, nozzle_Cv=0.99,
             inlet_recovery=1.0, nozzle="cd", eta_b=1.0, points=[dict(name="OD0", thrust_N=11000 * LBF)])
    return turbojet.run(dict(engine=e))


@pytest.fixture(scope="module")
def hobby():
    e = dict(thrust_N=150, PR=3.0, rpm=110000, egt_max_C=800,
             points=[dict(name="hot", thrust_frac=1.0, dT_C=20), dict(name="cruise", thrust_frac=0.8, mach=0.3, alt_m=1000),
                     dict(name="idle", thrust_frac=0.05)])
    return turbojet.run(dict(engine=e))


def near(a, b, tol=1e-3):
    return abs(a / b - 1) < tol


def test_pycycle_benchmark(bench):
    d, od = bench["design"], bench["points"][0]
    assert near(d["airflow_kg_s"], 147.333 * LBM), d
    assert near(d["FAR"], 0.01776487) and near(d["turb_PR"], 3.8591364) and near(d["TSFC_lbm_h_lbf"], 0.7985165), d
    assert near(d["T3_K"], 1187.7610184 / 1.8), d
    assert od["converged"] and near(od["airflow_kg_s"], 142.786698 * LBM) and near(od["rpm"], 7943.933121), od
    assert near(od["FAR"], 0.01676938946, 2e-3) and near(od["TSFC_lbm_h_lbf"], 0.783636794), od


def test_hobby_engine(hobby):
    d, hot, cruise, idle = hobby["design"], *hobby["points"]
    assert 400 < d["specific_thrust_N_kg_s"] < 700 and 30 < d["TSFC_g_kNs"] < 50, d    # small turbojets: about 0.13-0.16 kg/(N h)
    assert abs(hobby["combustor"]["exit_vs_cycle_pct"]) < 3, hobby["combustor"]       # Cantera's equilibrium against the cycle's T4
    assert 2250 < hobby["combustor"]["primary_zone_stoich_K"] < 2500
    assert hot["converged"] and hot["rpm_pct"] > 100 and hot["T4_K"] > d["T4_K"], hot   # a hot day: more rpm, hotter, same thrust
    assert cruise["converged"] and cruise["airflow_kg_s"] < d["airflow_kg_s"] * 1.05, cruise
    ids = {f["id"]: f["severity"] for f in hobby["findings"]}
    assert ids["hot_turbine_hot"] == "safety" and ids["hot_egt"] == "function", ids
    assert not idle["converged"] and ids["idle_no_solution"] == "function" and idle["reached"]["thrust_N"] < 150, idle   # off the generic map


def test_needs_thrust_and_pr():
    assert "error" in turbojet.run(dict(engine=dict(thrust_N=100)))
    assert "error" in turbojet.run(dict(engine=dict(thrust_N=100, PR=3, nozzle="bell")))
