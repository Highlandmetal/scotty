"""plug: the contour against NASA's plug (TN D-3852's printed coordinates), the thrust with pressure ratio against the DemoP1
study's, the sizing, the bell beside it and the refusals."""
import math

import numpy as np

from scotty import plug, server

# NASA TN D-3852, configuration 1: gamma 1.266, pressure ratio 16.5, lip radius 6.53 cm; x from the lip : r, cm
NASA = {0: 4.78, 1: 3.97, 2: 3.34, 3: 2.82, 4: 2.39, 5: 2.01, 6: 1.66, 7.5: 1.23, 9: .88, 10.5: .56, 12: .30, 13.8: .08}
# DemoP1 (Aerospace 13 (1) 12, 2026), gamma 1.206, area ratio 5: pc/pa : its theory's thrust coefficient
DEMO = {90: 1.59, 60: 1.56, 44.41: 1.53, 31.76: 1.48, 22.5: 1.43, 15: 1.35, 9: 1.24, 7.5: 1.20, 5.62: 1.12, 4.5: 1.06, 3.75: 1.00, 3.21: 0.95}


def test_contour_against_nasa():
    g, R = 1.266, 6.53
    Me = plug.mach_of(16.5, g)
    M, x, r = plug.contour(g, Me)
    assert abs(Me - 2.456) < 1e-3 and abs(plug.eps(Me, g) - 2.940) < 1e-3 and abs(math.degrees(plug.nu(Me, g)) - 43.817) < 0.3
    assert max(abs(np.interp(a, x * R, r * R) - b) for a, b in NASA.items()) < 0.04 * R and abs(x[-1] * R / 14.48 - 1) < 0.02
    assert r[-1] < 1e-6 and (np.diff(x) > 0).all()


def test_thrust_against_demop1():
    g = 1.206
    Me = plug.solve(lambda M: plug.eps(M, g) - 5.0, 1, 60)
    M, x, r = plug.contour(g, Me)
    for npr, cf in DEMO.items():
        assert abs(plug.thrust(g, Me, M, r, len(x), npr) / cf - 1) < 0.01, npr
    assert plug.thrust(g, Me, M, r, 400, 90) < plug.thrust(g, Me, M, r, 1200, 90) < plug.thrust(g, Me, M, r, len(x), 90)


def test_run_sizes_it_and_compares_the_bell():
    ok = dict(gamma=1.2, cstar_ms=1800, pc_bar=50, design_alt_m=8000, thrust_N=2000)
    r = server.plug_nozzle(**ok)
    sea, high = r["altitude"][0], r["altitude"][-1]
    assert abs(sea["thrust_N"] - 2000) < 0.1 and high["pa_bar"] == 0 and high["thrust_N"] > 2000
    s = r["size"]
    assert abs(s["flow_kg_s"] * sea["isp_s"] * 9.80665 / 2000 - 1) < 1e-3 and s["length_mm"] == s["full_length_mm"]
    # the straight gap passes the throat's area, as a cone between the lip and the plug
    p = r["contour"][0]
    assert abs(math.pi * (s["lip_radius_mm"] + p["r_mm"]) * s["throat_gap_mm"] / s["throat_area_mm2"] - 1) < 0.01
    assert sea["gain_over_bell_pct"] > 2 and abs(high["gain_over_bell_pct"]) < 0.01 and abs(plug.ambient(11000) - 0.22632) < 1e-4
    cut = server.plug_nozzle(**ok, keep_pct=25)
    assert 0 < cut["truncation"]["vacuum_thrust_lost_pct"] < 5 and cut["size"]["base_mm"] > 1 and cut["size"]["length_mm"] < s["length_mm"] / 2
    flat = server.plug_nozzle(gamma=1.2, pc_bar=50, area_ratio=8, throat_area_mm2=200, width_mm=100, shape="linear")
    assert abs(flat["size"]["lip_height_mm"] - 16) < 0.01 and abs(flat["size"]["throat_gap_mm"] - 2) < 0.02 and flat["altitude"][0]["isp_s"] is None


def test_gas_from_propellants():
    r = server.plug_nozzle(fuel="methane", oxidizer="lox", of=3.0, pc_bar=30, area_ratio=6, thrust_N=100)
    assert "error" not in r, r
    assert abs(r["design"]["area_ratio"] - 6) < 0.01 and 1.1 < r["gamma"] < 1.2 and r["gas"]["chamber_T_K"] > 3000
    assert "thin_gap" in [f["id"] for f in r["findings"]]


def test_refuses_bad_input():
    ok = dict(gamma=1.2, pc_bar=20, area_ratio=4, thrust_N=1000)
    for bad in (dict(gamma=0), dict(pc_bar=0), dict(area_ratio=0), dict(pressure_ratio=20), dict(thrust_N=0), dict(throat_area_mm2=5),
                dict(shape="round"), dict(shape="linear"), dict(keep_pct=1), dict(cf_eff=1.2), dict(altitudes_m=[-5]), dict(pc_bar=1.5),
                dict(altitudes_m=["high"]), dict(gamma=float("nan")), dict(fuel="coal", oxidizer="lox", of=2), dict(area_ratio=900, gamma=1.02)):
        assert "error" in server.plug_nozzle(**dict(ok, **bad)), bad
