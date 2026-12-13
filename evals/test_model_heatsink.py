"""The heat sink model: the spec's ranges, the built solid, the correlations against a measured sink and against the
heat tool's own films, and each check failing. The first build makes ~/.cache/scotty/cad with uv."""
import importlib
import shutil

import pytest

from scotty import heat, models, server

phys = importlib.import_module("scotty.models.heatsink.size")     # the module: the package's size is the function
needs_uv = pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not installed")


def sized(spec):
    """Sized and checked, nothing built: all of run_model's answer but the solid."""
    return models.size("heatsink", spec, "unused")


def test_the_heat_sink_is_listed_with_its_spec():
    m = next(x for x in server.list_models()["models"] if x["model"] == "heatsink")
    fields = {f["name"]: f for f in m["spec"]}
    assert list(fields)[:4] == ["heat_w", "ambient_c", "base_max_c", "air_speed_m_s"]
    assert fields["process"]["choices"] == ["machined", "printed"] and fields["material"]["choices"] == "materials"
    assert all(f["about"] and ("choices" in f or f["min"] < f["max"]) for f in fields.values())
    assert [f for f in fields if fields[f]["default"] is None] == ["fins", "fin_mm", "fin_height_mm"]
    assert len(m["checks"]) == 4 and "mass_g" in m["numbers"]


@pytest.mark.parametrize("spec, says", [
    (dict(heat_w=0), "heat_w = 0 W is outside the allowed range, 0.5 to 1000 W"),
    (dict(air_speed_m_s=0.2), "air_speed_m_s = 0.2 m/s is outside the allowed range, 0 (still air) or 0.5 to 20 m/s"),
    (dict(base_max_c=27), "base_max_c = 27 C is outside the allowed range for air at 25 C, 30 to 200 C"),
    (dict(base_mm=10, height_max_mm=11), "base_mm = 10 mm is outside the allowed range for a height_max_mm of 11 mm, 1 to 9 mm"),
    (dict(fin_height_mm=38), "fin_height_mm = 38 mm is outside the allowed range over a 3 mm base in 40 mm, 1 to 37 mm"),
    (dict(process="cast"), "process: no choice called 'cast': name one of machined, printed"),
    (dict(material="unobtainium"), "no material called 'unobtainium'"),
    (dict(fins=2.5), "fins is a whole number, 2 to 300"),
    (dict(width_mm=10, fins=20, fin_mm=1), "no fins fit: 20 fins 1 mm thick leave no gap in a width_mm of 10 mm"),
])
def test_a_bad_spec_is_refused_with_the_range_and_nothing_is_built(tmp_path, spec, says):
    r = server.run_model("heatsink", spec, str(tmp_path / "out"))
    assert says in r.get("error", ""), r
    assert not (tmp_path / "out").exists()


@needs_uv
def test_the_default_sink_is_one_solid_that_holds_the_temperature_with_margin(tmp_path):
    r = server.run_model("heatsink", {}, str(tmp_path))
    assert "error" not in r, r
    assert r["passed"] and not r["findings"], r["findings"]
    c, p = r["checks"], r["parts"][0]
    assert len(r["parts"]) == 1 and not any("separate solids" in n for n in r["notes"]), r["notes"]
    assert p["size_mm"] == pytest.approx([100, 100, 3 + c["fin_height_mm"]], abs=0.01)
    volume = 100 * 100 * 3 + c["fins"] * c["fin_mm"] * c["fin_height_mm"] * 100          # base + fins, mm3
    assert p["volume_mm3"] == pytest.approx(volume, rel=1e-6)
    assert r["mass_g"] == pytest.approx(c["mass_g"], rel=1e-4) == pytest.approx(volume * 2700e-6, rel=1e-4)   # 6061
    assert c["fins"] * c["fin_mm"] + (c["fins"] - 1) * c["gap_mm"] == pytest.approx(100, abs=0.01)
    assert not phys.broken(phys.LIMITS["machined"], c["fin_mm"], c["gap_mm"], c["fin_height_mm"])
    assert 25 + 10 * c["thermal_resistance_K_W"] == pytest.approx(c["base_temp_c"], abs=0.01)
    assert 9 <= c["margin_c"] < 13                       # 20 % of the 45 C rise kept, and not much more: the lightest
    assert c["pressure_drop_Pa"] is None and 0 < c["radiated_W"] < 1


def test_a_measured_sink_in_still_air_comes_out_at_its_measured_temperature():
    """Kirincic, Fadiga & Delac, 'Experimental-Numerical Investigation of Natural Convection from a Plate Fin Heat Sink
    with Correlation Assessment', Thermo 5(4), 57 (2025), doi 10.3390/thermo5040057: a bare extruded aluminium sink, 123
    x 100 mm, 6 mm base, 11 fins 3 mm thick and 30 mm high (9 mm gaps), vertical, shed a measured 9.22 W with its base
    at 50.0 C in 29.02 C air: 2.28 K/W. Bare aluminium is the model's default emissivity, 0.1."""
    r = sized(dict(heat_w=9.22, ambient_c=29.02, base_max_c=60, width_mm=123, length_mm=100, height_max_mm=36, base_mm=6,
                   fins=11, fin_mm=3, fin_height_mm=30))
    c = r["checks"]
    assert c["gap_mm"] == 9 and c["film_W_m2K"] == pytest.approx(5.46, rel=0.05)         # their measured film coefficient
    assert c["base_temp_c"] - 29.02 == pytest.approx(50.0 - 29.02, rel=0.05)             # the rise, within 5 %
    assert c["thermal_resistance_K_W"] == pytest.approx(20.98 / 9.22, rel=0.05)


def test_the_films_agree_with_the_heat_tools_where_the_fins_are_far_apart():
    """Fins too far apart to feel each other are lone plates: heat.film's vertical side (Churchill & Chu) in still air
    and its flat plate in a stream, both with radiation off."""
    tf = 273.15 + 37.5
    still = heat.film(1.0, 0.1, None, 0.0, 0.1, 0.05, 0.0, 50, 25)                       # 1 m2 of 0.1 m tall side, W/K
    assert phys.h_plate(0.1, 25, tf) == pytest.approx(still, rel=0.15)
    assert phys.h_natural(0.2, 0.1, 25, tf) == pytest.approx(phys.h_plate(0.1, 25, tf), rel=0.01)
    stream = heat.film(1.0, 0.1, 3.0, 0.0, 0.1, 0.05, 0.0, 50, 25)
    assert phys.h_forced(0.05, 0.1, 3.0, tf) == pytest.approx(stream, rel=0.15)


def test_ducted_air_never_leaves_hotter_than_the_fins():
    """Many long fins in slow air: the heat shed is what the air can carry away warmed to the fins' temperature, and
    no more (mass flow x cp x rise), which is Teertstra's fully developed limit."""
    g = dict(W=0.1, L=0.4, n=40, t=0.001, H=0.03)
    q = phys.shed(**g, k=167, eps=0.1, ta=25, v=0.5, dT=30)["q"]
    nu, k, pr, rho = phys.air(273.15 + 40)
    carried = 0.5 * 0.1 * 0.03 * phys.air(273.15 + 25)[3] * (pr * k / (rho * nu)) * 30    # W: flow x inlet density x cp x rise
    assert 0.9 * carried < q <= carried


@pytest.mark.parametrize("spec, code, level", [
    (dict(heat_w=100), "over_temperature", "function"),
    (dict(heat_w=24), "thin_margin", "improve"),
    (dict(fins=40, fin_mm=1, fin_height_mm=30), "not_makeable", "function"),
    (dict(material="PLA"), "fin_efficiency", "improve"),
    (dict(air_speed_m_s=20, fins=3, fin_height_mm=37, heat_w=50), "turbulent", "improve"),
    (dict(process="printed"), "alloy_for_process", "improve"),
])
def test_each_check_can_fail(spec, code, level):
    r = sized(spec)
    f = {x["code"]: x for x in r["findings"]}
    assert f[code]["level"] == level, r["findings"]
    assert r["passed"] == (not any(x["level"] in ("safety", "function") for x in r["findings"]))
    assert r["findings"][0]["level"] == min((x["level"] for x in r["findings"]), key=("safety", "function", "improve").index)


def test_moving_air_and_better_metal_make_a_lighter_sink():
    still, duct = sized(dict(heat_w=30))["checks"], sized(dict(heat_w=30, air_speed_m_s=3))["checks"]
    assert still["margin_c"] < 0 < duct["margin_c"] and duct["pressure_drop_Pa"] > 0 and duct["reynolds"] < 2300
    printed = sized(dict(heat_w=30, air_speed_m_s=3, process="printed", material="AlSi10Mg"))
    assert printed["passed"] and printed["checks"]["mass_g"] < duct["mass_g"]             # thinner fins than a cutter leaves
    assert printed["checks"]["fin_mm"] < 1 <= duct["fin_mm"]
    copper = sized(dict(heat_w=30, air_speed_m_s=3, material="copper"))
    assert copper["spec"]["material"] == "C110 copper" and copper["checks"]["fin_efficiency"] > duct["fin_efficiency"]


@needs_uv
def test_a_sweep_ranks_sinks_by_mass_without_building_them_all(tmp_path):
    r = server.sweep_model("heatsink", dict(heat_w=20, air_speed_m_s=2), dict(length_mm=[60, 100], process=["machined", "printed"]),
                           str(tmp_path), "min mass_g", build=1)
    assert "error" not in r, r
    rows = r["rows"]
    assert len(rows) == 4 and all(x["mass_g"] for x in rows) and r["best"]["n"] == rows[0]["n"]
    assert [x["mass_g"] for x in rows if x["result"] == "pass"] == sorted(x["mass_g"] for x in rows if x["result"] == "pass")
    assert sum(bool(x["built"]) for x in rows) == 1 and rows[0]["built"]
