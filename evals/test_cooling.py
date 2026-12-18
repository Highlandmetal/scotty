"""cooling: the throat's heat flux and the cooled wall's temperature against NASA's fired hydrogen-oxygen chambers, the heat
balance, a plug's surface from plug_nozzle's contour, the findings and the refusals."""
import math

import pytest

from scotty import server

# NASA's plug-nozzle rig (Quentmeyer 1977, NTRS 19770024295; Carlile & Quentmeyer 1992, TM-105679): a 66 mm bore, a centerbody
# 40.6 mm in the chamber and 53.3 mm at the throat, and 7.5 degrees back down; hydrogen and oxygen at O/F 6 and 41.36 bar
RIG = [dict(x_mm=0, r_mm=33, r_other_mm=20.3), dict(x_mm=60, r_mm=33, r_other_mm=20.3), dict(x_mm=95, r_mm=33, r_other_mm=26.65),
       dict(x_mm=143.2, r_mm=33, r_other_mm=20.3), dict(x_mm=152.4, r_mm=33, r_other_mm=20.3)]
GAS = dict(fuel="gh2", oxidizer="lox", of=6, pc_bar=41.36)
BORE = [dict(x_mm=0, r_mm=30), dict(x_mm=80, r_mm=30), dict(x_mm=110, r_mm=12), dict(x_mm=150, r_mm=26)]
CHANNELS = dict(channels=40, channel_width_mm=1, channel_height_mm=1.5, wall_mm=1)


def test_throat_flux_against_nasa():
    r = server.rocket_cooling(**GAS, stations=RIG, wall_K=765)
    assert abs(r["peak_flux"]["q_MW_m2"] / 54 - 1) < 0.12 and r["peak_flux"]["x_mm"] == 95, r["peak_flux"]
    lo, hi = r["peak_flux"]["range_MW_m2"]
    assert lo < r["peak_flux"]["q_MW_m2"] < hi
    twice = server.rocket_cooling(**GAS, stations=RIG, wall_K=765, gas_factor=2)
    assert abs(twice["total_heat_kW"] / r["total_heat_kW"] - 2) < 1e-3 and "range_MW_m2" not in twice["peak"]


def test_cooled_wall_against_nasa():
    """Configuration 2 (100 channels 1.02 x 1.52 mm): 727 K at 0.841 kg/s; the inlet pressure (95 bar) is assumed, it was not printed."""
    r = server.rocket_cooling(**GAS, stations=RIG, coolant="lh2", coolant_kg_s=0.841, coolant_in_K=28, coolant_in_bar=95, channels=100,
                              channel_width_mm=1.02, channel_height_mm=1.52, wall_mm=0.89)
    c = r["coolant"]
    assert abs(r["peak"]["wall_gas_side_K"] / 727 - 1) < 0.12 and r["peak"]["x_mm"] > 80, r["peak"]
    assert "wall_margin" in [f["id"] for f in r["findings"]] and 20 < c["drop_bar"] < 45
    # the heat is the coolant's enthalpy rise: hydrogen, 28 K and 95 bar to the outlet's, about 1.5 MJ/kg over that span
    assert 12e3 < r["total_heat_kW"] * 1000 / c["flow_kg_s"] / (c["out_K"] - 28) < 20e3


def test_plug_contour_goes_straight_in():
    n = server.plug_nozzle(fuel="methane", oxidizer="lox", of=3.0, pc_bar=20, area_ratio=6, thrust_N=5000, keep_pct=30, points=12)
    r = server.rocket_cooling("methane", "lox", 3.0, 20, stations=n["contour"], throat_area_mm2=n["size"]["throat_area_mm2"], coolant="methane",
                              coolant_in_K=115, coolant_in_bar=80, channels=90, channel_width_mm=1, channel_height_mm=1, wall_mm=0.8, wall="grcop42")
    assert "error" not in r and "stopped" not in r["coolant"], r
    assert abs(r["gas"]["throat_area_mm2"] - n["size"]["throat_area_mm2"]) < 0.01 and r["stations"][0]["mach"] == 1.0
    assert r["stations"][0]["q_MW_m2"] > 1.2 * r["stations"][-1]["q_MW_m2"]                      # the throat end is the hot one
    assert abs(r["coolant"]["flow_kg_s"] - r["gas"]["fuel_kg_s"]) < 1e-4                          # all the fuel, as no flow was given


def test_findings():
    ids = lambda r: [f["id"] for f in r["findings"]]
    boil = server.rocket_cooling("ethanol", "lox", 1.4, 20, BORE, coolant="ethanol", coolant_in_K=298, coolant_in_bar=15, **CHANNELS)
    assert {"boiling", "coolant_lost"} <= set(ids(boil)) and "safety" in {f["severity"] for f in boil["findings"]}
    coke = server.rocket_cooling("rp1", "lox", 2.3, 20, BORE, coolant="rp1", coolant_in_K=298, coolant_in_bar=60, **CHANNELS)
    assert {"coking", "laminar", "wall_hot"} <= set(ids(coke))
    water = server.rocket_cooling("rp1", "lox", 2.3, 20, BORE, coolant="water", coolant_in_K=290, coolant_in_bar=40, coolant_kg_s=2, **CHANNELS)
    assert ids(water) == [] and water["peak"]["wall_gas_side_K"] < 500
    # 2 kg/s of water at 4.18 kJ/kgK takes up the wall's heat (and its own friction's, so slightly warmer)
    assert abs(2 * 4180 * (water["coolant"]["out_K"] - 290) / (water["total_heat_kW"] * 1000) - 1) < 0.06
    assert math.isclose(water["stations"][-1]["coolant_K"], 290, abs_tol=0.01)                   # counterflow: in at the nozzle's end


def test_refuses_bad_input():
    ok = dict(fuel="rp1", oxidizer="lox", of=2.3, pc_bar=20, stations=BORE, coolant="rp1", coolant_in_K=298, coolant_in_bar=60, **CHANNELS)
    for bad in (dict(stations=[]), dict(stations=BORE[::-1]), dict(stations=[dict(x_mm=0), dict(x_mm=1)]), dict(coolant="n2o"), dict(coolant="water"),
                dict(coolant_in_K=0), dict(channels=200), dict(wall="cheese"), dict(wall_k=20), dict(flow="up"), dict(cstar_eff=0), dict(fuel="coal"),
                dict(coolant_in_K=100), dict(wall_mm=float("nan")), dict(coolant="", wall_K=5)):
        assert "error" in server.rocket_cooling(**dict(ok, **bad)), bad


def test_isopropanol_from_its_table():
    import json
    from pathlib import Path

    import numpy as np
    d = json.loads((Path(server.__file__).parent / "fluids" / "isopropanol.json").read_text())
    T = np.array(d["T_K"])
    assert np.interp(293.15, T, np.array(d["rho_kg_m3"])[:, 0]) == pytest.approx(785.5, rel=0.01)       # CRC handbook, 20 C
    assert np.interp(101325, d["psat_Pa"], T) == pytest.approx(355.4, abs=1.0)                            # boils at 82.3 C
    from scotty import rocket
    gas = rocket.run(dict(fuel="isopropanol", oxidizer="lox", of=1.6, pc_bar=10, thrust_N=2000))
    st = [dict(x_mm=x, r_mm=r, channels=60, channel_width_mm=1.2, channel_height_mm=2.0) for x, r in ((0, 40), (60, 40), (90, 23), (130, 30))]
    got = server.rocket_cooling(fuel="isopropanol", oxidizer="lox", of=1.6, pc_bar=10, stations=st, coolant="isopropanol", coolant_in_K=298,
                                coolant_in_bar=60, channels=60, channel_width_mm=1.2, channel_height_mm=2.0, wall_mm=0.8, wall="grcop42")
    assert "error" not in got and gas["sizing"]["isp_s"] > 150, got
    assert 298 < got["coolant"]["out_K"] < 483 and any("isopropanol" in n for n in got["notes"])
