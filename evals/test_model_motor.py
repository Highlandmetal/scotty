"""list_models, run_model and sweep_model on the motor model: the spec's ranges, the eight built parts and their mass,
the design point's arithmetic, each check failing, and the model against one real motor's published figures.
The build makes ~/.cache/scotty/cad with uv the first time."""
import importlib
import json
import math
import shutil
from pathlib import Path

import pytest

from scotty import server
from scotty.models import declaration, motor, validate

S = importlib.import_module("scotty.models.motor.size")     # the package's size() hides the module's name
needs_uv = pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not installed")


def sized(**spec):
    clean, bad = validate(declaration("motor"), spec)
    assert not bad, bad
    s = motor.size(clean, "")
    assert "error" not in s, s
    return clean, s, motor.check(clean, s)


def test_the_motor_is_listed_with_its_spec():
    m = [x for x in server.list_models()["models"] if x["model"] == "motor"][0]
    fields = {f["name"]: f for f in m["spec"]}
    assert list(fields) == ["power_w", "rpm", "volts", "throttle", "max_diameter_mm", "max_length_mm", "magnet_grade",
                            "magnet_max_c", "airflow_m_s"]
    assert all(f["about"] and f["min"] < f["max"] for f in fields.values())
    assert (fields["power_w"]["min"], fields["power_w"]["max"], fields["volts"]["max"]) == (10, 5000, 50.4)
    assert len(m["checks"]) == 6 and {"kv", "resistance_ohm", "efficiency", "mass_g", "winding_c"} <= set(m["numbers"])


@pytest.mark.parametrize("spec, says", [
    (dict(power_w=6000), "power_w = 6000 W is outside the allowed range, 10 to 5000 W"),
    (dict(volts=60), "volts = 60 V is outside the allowed range, 3 to 50.4 V"),
    (dict(magnet_grade=42.5), "magnet_grade is a whole number, 35 to 52"),
    (dict(airflow_m_s=-1), "airflow_m_s = -1 m/s is outside the allowed range, 0 to 40 m/s"),
    (dict(cooling="fan"), "no spec field called 'cooling': the fields are power_w"),
    (dict(max_diameter_mm=14), "no motor for 0.239 N m fits inside the limits: the smallest this model draws is 22.1 mm "
                               "across and 13.4 mm long"),
    (dict(max_length_mm=8), "fits inside the limits"),
])
def test_a_bad_spec_is_refused_with_the_range_and_nothing_is_built(tmp_path, spec, says):
    r = server.run_model("motor", spec, str(tmp_path / "out"))
    assert says in r.get("error", ""), r
    assert not (tmp_path / "out").exists()


def test_the_default_motor_carries_its_design_point():
    spec, s, c = sized()
    k, q = s["summary"], c["checks"]
    assert not c["findings"], c["findings"]
    assert (k["slots"], k["poles"], k["stator_diameter_mm"], k["stack_mm"]) == (12, 14, 32.0, 9.5)
    torque = 150 / (6000 * math.pi / 30)
    assert q["kt_Nm_A"] * (q["current_A"] - q["no_load_A"]) == pytest.approx(torque, rel=2e-3)        # torque = Kt (I - I0)
    assert q["back_emf_V"] * q["current_A"] == pytest.approx(150 + q["iron_W"], rel=2e-3)             # power in = out + losses
    assert q["copper_W"] == pytest.approx(q["current_A"] ** 2 * q["resistance_hot_ohm"], rel=2e-3)
    assert q["efficiency"] == pytest.approx(150 / (150 + q["loss_W"]), abs=1e-4) and 0.8 < q["efficiency"] < 0.9
    assert q["supply_share"] <= 0.85 + 0.01 and q["winding_C"] <= 120 and q["slot_fill"] <= 0.4
    # Kv at the winding's working flux: back EMF = rpm / Kv, with the magnets a little under their cold flux
    assert 6000 / q["kv"] == pytest.approx(q["back_emf_V"], rel=0.05) and q["kv"] * q["kt_Nm_A"] < 60 / (2 * math.pi)
    assert sized()[1]["summary"] == k                    # the same spec gives the same motor


def test_more_airflow_or_a_hotter_limit_makes_a_smaller_motor_and_still_air_a_larger_one():
    mass = lambda **kw: sized(**kw)[2]["checks"]["mass_g"]
    assert mass(airflow_m_s=12) < mass() < mass(airflow_m_s=0)
    assert sized(throttle=0.55)[1]["summary"]["kv"] > 1.3 * sized()[1]["summary"]["kv"]      # headroom for a hover point
    assert sized(volts=22.2)[1]["summary"]["turns"] > sized()[1]["summary"]["turns"]


def test_a_fast_motor_takes_fewer_poles():
    """5 kW at 8,000 rpm: 42 poles would turn 2.8 kHz in the iron, so the model steps down until copper leads."""
    _, s, c = sized(power_w=5000, rpm=8000, volts=50.4)
    assert s["summary"]["poles"] <= 14 and c["checks"]["iron_W"] <= c["checks"]["copper_W"]
    assert not [f for f in c["findings"] if f["level"] != "improve"], c["findings"]


@pytest.mark.parametrize("spec, code, level", [
    (dict(power_w=600, volts=7.4), "voltage", "function"),                                   # one turn is still too many
    (dict(max_diameter_mm=30, max_length_mm=14), "winding_temperature", "safety"),           # too small an envelope
    (dict(max_diameter_mm=30, max_length_mm=14), "current_density", "function"),
    (dict(max_diameter_mm=30, max_length_mm=14, magnet_max_c=80), "magnet_temperature", "function"),
    (dict(power_w=2000, rpm=40000, volts=50.4), "bell_stress", "function"),                  # a 63 mm bell at 50,000 rpm
    (dict(power_w=10, rpm=500), "efficiency", "improve"),
])
def test_each_check_can_fail(spec, code, level):
    _, _, c = sized(**spec)
    f = {x["code"]: x for x in c["findings"]}
    assert code in f and f[code]["level"] == level, c["findings"]


def test_wire_too_thin_to_wind_is_flagged(monkeypatch):
    """10 W at 6,000 rpm on 12S is the thinnest wire in the spec's range, AWG 37, one gauge inside the limit: the
    check is shown firing by moving the limit, not the motor."""
    spec, s, c = sized(power_w=10, rpm=6000, volts=50.4)
    assert s["summary"]["awg"] == 37 and not c["findings"]
    monkeypatch.setattr(motor, "AWG_THIN", 36)
    f = motor.check(spec, s)["findings"]
    assert [x["code"] for x in f] == ["slot_fill"] and "93 turns a coil need wire thinner than AWG 36" in f[0]["msg"]


@needs_uv
def test_the_default_motor_builds_as_eight_parts_that_weigh_what_the_sizing_says(tmp_path):
    out = tmp_path / "motor"
    r = server.run_model("motor", {}, str(out))
    assert "error" not in r, r
    assert r["passed"] and not r["findings"], r["findings"]
    parts = {p["id"]: p for p in r["parts"]}
    assert list(parts) == ["stator", "winding", "magnets", "flux_ring", "bell", "base", "shaft", "bearings"]
    for pid, grams in r["sizing"]["parts_g"].items():    # build.py's solids against size.py's formulas
        assert parts[pid]["mass_g"] == pytest.approx(grams, rel=0.02), pid
    assert r["mass_g"] == pytest.approx(r["checks"]["mass_g"], rel=0.01)
    assert parts["flux_ring"]["size_mm"][0] == pytest.approx(r["sizing"]["outer_diameter_mm"], abs=0.01)
    assert parts["shaft"]["size_mm"][2] == pytest.approx(r["sizing"]["length_mm"], abs=0.01)
    assert parts["stator"]["size_mm"][:2] == [32.0, 32.0] and parts["stator"]["size_mm"][2] == pytest.approx(9.5)
    assert any("'magnets' holds 14 separate solids" in n for n in r["notes"])
    assert not any("'stator'" in n or "'winding'" in n for n in r["notes"])                 # each is one solid
    d = json.loads(Path(r["design"]).read_bytes())["parts"]
    assert {p["id"]: p.get("material") for p in d}["base"] == "6061-T6" and Path(r["record"]).is_file()


def test_sweep_model_tabulates_the_motor_without_building(tmp_path):
    r = server.sweep_model("motor", {}, dict(rpm=[4000, 6000, 8000]), str(tmp_path / "sweep"), "min mass_g", build=0)
    assert "error" not in r, r
    assert r["variants"] == 3 and r["passed"] == 3 and r["best"]["rpm"] == 8000          # less torque, less motor
    assert all(row["mass_g"] and row["kv"] and row["efficiency"] for row in r["rows"])


# T-Motor MN3508 KV380, from the maker's product page (store.tmotor.com/goods-354-MN3508.html, read 2026-12-12):
# 12N14P, stator 35 x 8 mm, motor 41.8 x 26.5 mm, 4 mm shaft, 82 g without cables, 205 mohm, idle 0.4 A at 10 V.
# Its test table at 22.2 V with a 14 x 4.8 propeller, full throttle: 11.5 A, 6,500 rpm, 1,730 g of thrust, 63 C on the
# motor's surface after 10 minutes.
REAL = dict(kv=380, ohm=0.205, grams=82, stator=35, stack=8, od=41.8, length=26.5, idle_A=0.4, amps=11.5, surface_C=63)
POINT = dict(power_w=190.0,       # shaft: back EMF (6,500 / 380 V) x (11.5 - 0.4 A)
             rpm=6500, volts=22.2,
             airflow_m_s=8.35)    # the 14 in disc's mean induced speed at 1,730 g: sqrt(T / (2 rho A))


def test_against_a_real_motor_on_its_own_stator():
    """The model's formulas on the MN3508's 35 x 8 mm stator at its published test point. Nothing here is fitted: the
    bands record how far off the model is, so a change that moves it shows."""
    spec, _ = validate(declaration("motor"), POINT)
    torque = spec["power_w"] / (spec["rpm"] * math.pi / 30)
    g = S.geometry(torque, REAL["stator"], REAL["stack"], spec["magnet_grade"])
    wd = S.wind(g, spec, torque)
    op = S.settle(g, wd, spec, torque)
    kv = 60 / (2 * math.pi * S.flux_turn(g, spec["magnet_grade"], 20) * wd["turns"])
    assert (g["slots"], g["poles"], g["d_sh"]) == (12, 14, 4)                               # as the real one
    assert kv / REAL["kv"] == pytest.approx(1.011, abs=0.02)                                # 384: +1 %
    assert S.resistance(g, wd, 20) / REAL["ohm"] == pytest.approx(0.73, abs=0.03)           # 0.149 ohm: -27 %
    assert S.mass(g, wd)["total"] / REAL["grams"] == pytest.approx(1.09, abs=0.03)          # 89.5 g: +9 %
    assert g["outer_diameter"] / REAL["od"] == pytest.approx(1.026, abs=0.01)               # 42.9 mm: +3 %
    assert g["length"] / REAL["length"] == pytest.approx(0.70, abs=0.03)                    # 18.5 mm: no prop mount drawn
    assert op["amps"] / REAL["amps"] == pytest.approx(1.026, abs=0.02)                      # 11.8 A: +3 %
    idle = S.operate(g, wd, spec, 0, kv * 10, 25, 25)["i0"]                                 # no load at 10 V
    assert idle / REAL["idle_A"] == pytest.approx(0.58, abs=0.04)                           # 0.23 A: -42 % (iron only)
    # the maker's 63 C is on "the motor's surface": the model's bell is cooler and its winding much hotter
    assert op["magnet_c"] == pytest.approx(41, abs=2) and op["winding_c"] == pytest.approx(112, abs=3)


def test_against_a_real_motor_sized_freely_inside_its_envelope():
    """The whole model, given the MN3508's test point and outside size: the motor it picks against the real one."""
    _, s, c = sized(**POINT, max_diameter_mm=REAL["od"], max_length_mm=REAL["length"])
    k, q = s["summary"], c["checks"]
    assert not c["findings"], c["findings"]
    assert (k["slots"], k["poles"]) == (12, 14)
    assert (k["stator_diameter_mm"], k["stack_mm"]) == (33.5, 10.0)                         # the real one: 35 x 8
    assert k["kv"] / REAL["kv"] == pytest.approx(1.015, abs=0.02)                           # 386
    assert q["resistance_ohm"] / REAL["ohm"] == pytest.approx(0.68, abs=0.03)               # 0.139 ohm: -32 %
    assert q["mass_g"] / REAL["grams"] == pytest.approx(1.17, abs=0.03)                     # 95.7 g: +17 %
