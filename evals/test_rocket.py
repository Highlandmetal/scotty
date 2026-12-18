"""rocket: Cantera's equilibrium on NASA's data against NASA's CEA code (run through RocketCEA 1.2.3, 14 Dec 2026) for
three propellant pairs, and the tool's bounds, sizing, sweep and findings."""
import pytest

from scotty import rocket

# (fuel, oxidizer, of, pc_bar, area_ratio): CEA's chamber K, c* m/s, vacuum Isp s shifting and frozen, molecular weight,
# equilibrium gamma, throat K, exit K and pc/pe
CEA = {("lh2", "lox", 6.0, 70, 40): (3485.02, 2304.57, 451.686, 430.536, 13.4604, 1.14016, 3292.37, 1440.64, 459.244),
       ("methane", "lox", 3.4, 50, 20): (3506.22, 1833.22, 353.102, 330.571, 21.5784, 1.12924, 3340.36, 2102.93, 159.214),
       ("htpb", "n2o", 7.0, 30, 5): (3389.39, 1608.07, 272.200, 258.269, 26.7531, 1.14964, 3195.04, 2208.10, 29.552)}


def got(r, pc):
    e = r["equilibrium"]
    return (e["chamber"]["T_K"], e["cstar_ms"], e["isp_vacuum_s"], r["frozen"]["isp_vacuum_s"], e["chamber"]["molecular_weight"],
            e["chamber"]["gamma_equilibrium"], e["throat"]["T_K"], e["exit"]["T_K"], pc / e["exit"]["p_bar"])


@pytest.mark.parametrize("case", CEA)
def test_against_cea(case):
    fuel, ox, of, pc, eps = case
    r = rocket.run(dict(fuel=fuel, oxidizer=ox, of=of, pc_bar=pc, area_ratio=eps, pa_bar=0))
    assert "error" not in r, r
    for g, c in zip(got(r, pc), CEA[case]):
        assert abs(g / c - 1) < 3e-3, (case, got(r, pc), CEA[case])
    assert abs(r["equilibrium"]["area_ratio"] / eps - 1) < 1e-3 and not r["findings"]


def test_sizing_sweep_and_findings():
    r = rocket.run(dict(fuel="methane", oxidizer="lox", of=3.2, pc_bar=20, thrust_N=2000, of_sweep=[2.4, 4.0, 5], cstar_eff=0.95))
    e, f, s = r["equilibrium"], r["frozen"], r["sizing"]
    assert e["exit"]["p_bar"] == 1.01325 and f["isp_ambient_s"] < e["isp_ambient_s"] < e["isp_vacuum_s"]      # frozen is the lower bound
    assert abs(s["isp_s"] / (0.95 * e["isp_ambient_s"]) - 1) < 1e-3 and abs(s["flow_kg_s"] * s["isp_s"] * 9.80665 / 2000 - 1) < 1e-3
    assert abs(s["flow_kg_s"] * 0.95 * e["cstar_ms"] / 20e5 * 1e6 / s["throat_area_mm2"] - 1) < 1e-3          # throat from c*
    assert abs(s["oxidizer_kg_s"] / s["fuel_kg_s"] - 3.2) < 1e-3
    assert len(r["sweep"]) == 5 and r["best_of"] in (2.8, 3.2) and abs(r["fuel_lower_heating_value_MJ_kg"] - 50.0) < 0.1
    deep = rocket.run(dict(fuel="methane", oxidizer="lox", of=3.2, pc_bar=20, area_ratio=40))
    assert [x["id"] for x in deep["findings"]] == ["overexpanded"]


def test_soot_against_cea():
    """Solid carbon in a rich flame: CEA's chamber K, throat K, exit K, c*, vacuum Isp shifting and frozen, pc/pe, then the
    solid carbon's mass share at the chamber, throat and exit in %."""
    r = rocket.run(dict(fuel="rp1", oxidizer="lox", of=0.8, pc_bar=20, area_ratio=5, pa_bar=0))
    e = r["equilibrium"]
    at = [e[k] for k in ("chamber", "throat", "exit")]
    mine = [*(a["T_K"] for a in at), e["cstar_ms"], e["isp_vacuum_s"], r["frozen"]["isp_vacuum_s"], 20 / at[2]["p_bar"]]
    for g, c in zip(mine, (1365.99, 1265.55, 968.58, 1303.7, 221.59, 209.548, 27.615)):
        assert abs(g / c - 1) < 3e-3, mine
    for a, c in zip(at, (14.36, 15.31, 21.97)):
        assert abs(a["solid_carbon_mass_pct"] - c) < 0.1, at
    assert [x["id"] for x in r["findings"]] == ["soot"]


def test_refuses_bad_input():
    ok = dict(fuel="lh2", oxidizer="lox", of=5, pc_bar=10)
    for bad in (dict(fuel="coal"), dict(of=0), dict(pc_bar=0), dict(pa_bar=0), dict(area_ratio=5, pe_bar=1), dict(pe_bar=8),
                dict(of="rich"), dict(of_sweep=[3, 2]), dict(cstar_eff=1.2), dict(area_ratio=0.5)):
        assert "error" in rocket.run(dict(ok, **bad)), bad
