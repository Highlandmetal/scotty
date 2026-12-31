"""list_models, run_model and sweep_model on the motor model: the spec's ranges, the eight built parts and their mass,
the design point's arithmetic, each check failing, and the model against twelve real motors' published figures.
The build makes ~/.cache/scotty/cad with uv the first time."""
import importlib
import json
import math
import random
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
                            "magnet_max_c", "peak_nm", "hold_still", "airflow_m_s"]
    assert all(f["about"] and (f.get("choices") or f["min"] < f["max"]) for f in fields.values())
    assert (fields["power_w"]["min"], fields["power_w"]["max"], fields["volts"]["max"]) == (10, 5000, 50.4)
    assert len(m["checks"]) == 8 and {"kv", "resistance_ohm", "efficiency", "mass_g", "winding_c"} <= set(m["numbers"])


@pytest.mark.parametrize("spec, says", [
    (dict(power_w=6000), "power_w = 6000 W is outside the allowed range, 10 to 5000 W"),
    (dict(volts=60), "volts = 60 V is outside the allowed range, 3 to 50.4 V"),
    (dict(magnet_grade=42.5), "magnet_grade is a whole number, 35 to 52"),
    (dict(airflow_m_s=-1), "airflow_m_s = -1 m/s is outside the allowed range, 0 to 40 m/s"),
    (dict(cooling="fan"), "no spec field called 'cooling': the fields are power_w"),
    (dict(max_diameter_mm=14), "no motor for 0.239 N m fits inside the limits: the smallest this model draws is 22.1 mm "
                               "across and 17.0 mm long"),
    (dict(max_length_mm=8), "fits inside the limits"),
    (dict(peak_nm=0.2), "peak_nm = 0.2 N m is outside the allowed range: the continuous torque is already 0.2387 N m"),
])
def test_a_bad_spec_is_refused_with_the_range_and_nothing_is_built(tmp_path, spec, says):
    r = server.run_model("motor", spec, str(tmp_path / "out"))
    assert says in r.get("error", ""), r
    assert not (tmp_path / "out").exists()


def test_the_default_motor_carries_its_design_point():
    spec, s, c = sized()
    k, q = s["summary"], c["checks"]
    assert not c["findings"], c["findings"]
    assert (k["slots"], k["poles"], k["stator_diameter_mm"], k["stack_mm"]) == (24, 28, 45.5, 4.0)
    torque = 150 / (6000 * math.pi / 30)
    assert q["kt_Nm_A"] * (q["current_A"] - q["no_load_A"]) == pytest.approx(torque, rel=2e-3)        # torque = Kt (I - I0)
    assert q["back_emf_V"] * q["current_A"] == pytest.approx(150 + q["iron_W"] + q["friction_W"], rel=2e-3)             # power in = out + losses
    assert q["copper_W"] == pytest.approx(q["current_A"] ** 2 * q["resistance_hot_ohm"], rel=2e-3)
    assert q["efficiency"] == pytest.approx(150 / (150 + q["loss_W"]), abs=1e-4) and 0.75 < q["efficiency"] < 0.9
    assert q["supply_share"] <= 0.85 + 0.01 and q["winding_C"] <= 120 and q["slot_fill"] <= 0.4
    # Kv at the winding's working flux: back EMF = rpm / Kv, with the magnets a little under their cold flux
    assert 6000 / q["kv"] == pytest.approx(q["back_emf_V"], rel=0.05) and q["kv"] * q["kt_Nm_A"] < 60 / (2 * math.pi)
    assert sized()[1]["summary"] == k                    # the same spec gives the same motor


def test_more_airflow_or_a_hotter_limit_makes_a_smaller_motor_and_still_air_a_larger_one():
    mass = lambda **kw: sized(**kw)[2]["checks"]["mass_g"]
    assert mass(airflow_m_s=12) <= mass() < mass(airflow_m_s=0)      # the default is at the current density's limit
    assert mass(power_w=600, airflow_m_s=12) < mass(power_w=600) < mass(power_w=600, airflow_m_s=0)
    assert sized(throttle=0.55)[1]["summary"]["kv"] > 1.3 * sized()[1]["summary"]["kv"]      # headroom for a hover point
    assert sized(volts=22.2)[1]["summary"]["turns"] > sized()[1]["summary"]["turns"]


def test_a_fast_motor_takes_fewer_poles():
    """5 kW at 8,000 rpm: 42 poles would turn 2.8 kHz in the iron, and the heat makes that motor the heavier one."""
    _, s, c = sized(power_w=5000, rpm=8000, volts=50.4)
    assert S.families(s["summary"]["stator_diameter_mm"])[0][1] == 42 and s["summary"]["poles"] == 28
    assert not [f for f in c["findings"] if f["level"] != "improve"], c["findings"]


@pytest.mark.parametrize("spec, code, level", [
    (dict(power_w=3000, rpm=20000, volts=3), "voltage", "function"),                         # one turn is still too many
    (dict(max_diameter_mm=30, max_length_mm=19), "winding_temperature", "safety"),           # too small an envelope
    (dict(max_diameter_mm=30, max_length_mm=19), "current_density", "function"),
    (dict(max_diameter_mm=30, max_length_mm=19, magnet_max_c=80), "magnet_temperature", "function"),
    (dict(power_w=3500, rpm=40000, volts=50.4), "bell_stress", "safety"),                    # no bell that stays cool holds
    (dict(power_w=10, rpm=500), "efficiency", "improve"),
    (dict(peak_nm=2.4, max_diameter_mm=40, max_length_mm=30), "peak_torque", "function"),
    (dict(power_w=3000, rpm=20000, volts=3, peak_nm=4), "peak_speed", "function"),
    (dict(power_w=97.7, rpm=1146, volts=48, airflow_m_s=0, max_diameter_mm=60, max_length_mm=30, hold_still="yes"), "winding_held_still", "safety"),
    (dict(power_w=97.7, rpm=1146, volts=48, airflow_m_s=0, max_diameter_mm=60, max_length_mm=30, hold_still="yes", magnet_max_c=80), "magnets_held_still", "function"),
])
def test_each_check_can_fail(spec, code, level):
    _, _, c = sized(**spec)
    f = {x["code"]: x for x in c["findings"]}
    assert code in f and f[code]["level"] == level, c["findings"]


def test_wire_too_thin_to_wind_is_flagged(monkeypatch):
    """10 W at 6,000 rpm on 12S is the thinnest wire in the spec's range, AWG 38, at the limit: the check is shown
    firing by moving the limit, not the motor. (So small a motor is under 75 % efficient: that finding stays.)"""
    spec, s, c = sized(power_w=10, rpm=6000, volts=50.4)
    assert s["summary"]["awg"] == 38 and [x["code"] for x in c["findings"]] == ["efficiency"]
    monkeypatch.setattr(motor, "AWG_THIN", 37)
    f = motor.check(spec, s)["findings"]
    assert [x["code"] for x in f] == ["slot_fill", "efficiency"]
    assert "147 turns a coil need wire thinner than AWG 37" in f[0]["msg"]


# A humanoid's joints on 12S in still air, 15 Dec: the knee (14 % more torque than the hip roll) came out 2.4 x its
# mass, and lighter when it was allowed less room.
KNEE = dict(power_w=1077.33, rpm=2866, volts=44.4, magnet_grade=50, magnet_max_c=180, airflow_m_s=0)


@pytest.mark.parametrize("limit, values", [("max_diameter_mm", range(72, 126, 4)), ("max_length_mm", range(32, 56, 4))])
def test_a_wider_envelope_never_gives_a_heavier_motor(limit, values):
    runs = [sized(**KNEE, **{limit: v})[2] for v in values]
    assert not [f for c in runs for f in c["findings"] if f["level"] != "improve"]
    grams = [c["checks"]["mass_g"] for c in runs]
    assert grams == sorted(grams, reverse=True), grams


def test_mass_runs_smoothly_from_the_hip_roll_to_the_knee():
    grams = [sized(**dict(KNEE, power_w=628.44 + k * 448.89, rpm=1911 + k * 955), max_diameter_mm=109)[2]["checks"]["mass_g"]
             for k in (i / 10 for i in range(11))]
    assert all(0.98 < b / a < 1.05 for a, b in zip(grams, grams[1:])) and grams[-1] < 1.2 * grams[0], grams


def test_a_spec_no_motor_meets_gets_the_lightest_that_stays_cool():
    """One turn is too many at 3 V and 20,000 rpm: the voltage fails, on a motor of a sane size."""
    _, s, c = sized(power_w=5000, rpm=20000, volts=3)
    assert s["summary"]["set_by"] == ["voltage"] and c["checks"]["mass_g"] < 800 and c["checks"]["winding_C"] <= 120
    assert [f["code"] for f in c["findings"] if f["level"] != "improve"] == ["voltage"]


def test_the_answer_says_what_sets_the_size():
    by = lambda **kw: sized(**kw)[1]["summary"]["set_by"]
    assert by(**KNEE) == ["winding temperature"] and by() == ["current density"]
    assert by(**KNEE, max_diameter_mm=80) == ["winding temperature", "max_diameter_mm"]
    assert by(**KNEE, max_diameter_mm=120) == ["winding temperature"]                        # room to spare
    assert "max_length_mm" in by(**KNEE, max_length_mm=32)
    assert by(**KNEE, peak_nm=3 * 3.59) == ["peak torque"]


def test_a_peak_torque_is_held_for_a_second_at_full_speed():
    """The knee's 3 x: by arithmetic that is not the model's. Without peak_nm the lightest motor's winding has 0.7 s, so a joint has to ask for it; asking costs little mass, as a little more copper is enough."""
    _, plain, _ = sized(**KNEE)
    spec, s, c = sized(**KNEE, peak_nm=3 * 3.59)
    q, p, d = c["checks"], c["checks"]["peak"], s["design"]
    kg = d["mass"]["parts"]["winding"] / 1000
    hot = q["resistance_ohm"] * (1 + 0.00393 * 135)                                  # the copper at 155 C
    rise = (p["current_A"] ** 2 * hot - q["copper_W"]) * p["seconds"] / (kg * 385)
    assert q["winding_C"] + rise == pytest.approx(155, abs=1.5) and p["seconds"] >= 1
    assert p["rpm_reached"] >= 2866 and p["current_A"] == pytest.approx(3 * 3.59 / q["kt_Nm_A"], rel=0.06)
    assert S.peak(*(plain["design"][k] for k in ("g", "wd", "op")), spec)["seconds"] < 0.75
    assert plain["design"]["mass"]["total"] < d["mass"]["total"] < 1.1 * plain["design"]["mass"]["total"]


# A robot's elbow, 0.81 N m: until 31 Dec 2026 the model passed it at 119 C turning and never said it reaches 231 C with the arm held out.
ELBOW = dict(power_w=97.7, rpm=1146, volts=48, magnet_grade=52, max_diameter_mm=90, max_length_mm=45, airflow_m_s=0)


def test_a_motor_that_holds_still_is_sized_for_it():
    """The heat it holds still at is worked out here from its resistance and torque, not taken from the model's own sum."""
    _, _, turns = sized(**ELBOW)
    spec, s, holds = sized(**ELBOW, hold_still="yes")
    a, b, d = turns["checks"], holds["checks"], s["design"]
    assert a["winding_C"] < 120 and a["winding_still_C"] > 200 and any("hold_still yes" in n for n in turns["notes"])
    assert not {f["code"] for f in turns["findings"] + holds["findings"]} - {"efficiency"}
    assert b["winding_still_C"] <= 120 and a["mass_g"] < b["mass_g"] < 1.4 * a["mass_g"] and s["summary"]["set_by"] == ["winding held still"]
    amps = d["torque"] / (b["kt_Nm_A"] * (1 - 0.0012 * (b["magnet_still_C"] - b["magnet_C"])))                  # no iron loss at a standstill
    watts = amps ** 2 * b["resistance_ohm"] * (1 + 0.00393 * (b["winding_still_C"] - 20))
    gs, gr, gg = S.links(d["g"], 0.0, 0.0, b["winding_still_C"], b["magnet_still_C"])
    assert watts == pytest.approx((b["winding_still_C"] - 25) * (gs + gg * gr / (gg + gr)), rel=0.01)
    # a peak starts from the hotter of the two
    peak = sized(**ELBOW, hold_still="yes", peak_nm=2.4)[2]["checks"]["peak"]["seconds"]
    assert peak >= 1
    assert sized()[2]["checks"]["mass_g"] == sized(hold_still="yes")[2]["checks"]["mass_g"]                     # in a wash of air it was already cool enough


def test_no_motor_sized_to_hold_still_passes_hot():
    """The sweep that found the fault: random joints of 0.1 to 4 N m in still air. 58 of 60 passed, all of them over 130 C held still."""
    rng, passed = random.Random(3), 0
    for _ in range(12):
        torque, rpm = math.exp(rng.uniform(math.log(.1), math.log(4))), rng.uniform(800, 4000)
        _, _, c = sized(power_w=max(10, torque * rpm * math.pi / 30), rpm=rpm, volts=48, magnet_grade=52, airflow_m_s=0,
                        max_diameter_mm=rng.choice([60, 75, 90, 120, 150]), max_length_mm=60, hold_still="yes")
        ok = not [f for f in c["findings"] if f["level"] != "improve"]
        passed += ok
        assert not ok or c["checks"]["winding_still_C"] <= 130, c["checks"]
    assert passed >= 8


@pytest.mark.parametrize("spec", [
    dict(power_w=15, rpm=9000, volts=44.4, airflow_m_s=0, max_diameter_mm=20),             # a finger
    dict(),
    dict(power_w=250, rpm=25000, volts=22.2, throttle=0.6, max_length_mm=30),              # iron loss, bell stress
    dict(power_w=60, rpm=5000, volts=11.1, airflow_m_s=0, max_diameter_mm=45, max_length_mm=24),
    dict(power_w=410, rpm=2750, volts=44.4, airflow_m_s=0, max_diameter_mm=70, peak_nm=4.3),                         # a hip's peak torque
    dict(ELBOW, hold_still="yes"),
])
def test_nothing_lighter_passes(spec):
    """The search leaves ranges of stacks unsolved: here every lighter motor on the grid is solved, and fails."""
    spec, s, c = sized(**spec)
    torque, best = spec["power_w"] / (spec["rpm"] * math.pi / 30), s["design"]["mass"]["total"]
    assert max(S.limits(s["design"]["g"], s["design"]["wd"], s["design"]["op"], spec).values()) <= 1
    tried = 0
    for ds in (i * S.STEP for i in range(16, 401)):
        for fam in S.families(ds):
            for n in range(4, round(S.STACK_MAX * ds / S.STEP) + 1):
                g = S.geometry(torque, ds, n * S.STEP, spec["magnet_grade"], fam)
                if isinstance(g, str) or g["outer_diameter"] > (spec["max_diameter_mm"] or 1e9) \
                        or g["length"] > (spec["max_length_mm"] or 1e9):
                    break
                wd = S.wind(g, spec, torque)
                grams = S.mass(g, wd)["total"]
                if grams >= best:
                    if grams > 1.15 * best:                  # past what a thinner whole gauge could bring back
                        break
                    continue
                tried += 1
                assert max(S.limits(g, wd, S.settle(g, wd, spec, torque), spec).values()) > 1, (ds, n, fam, grams)
    assert tried > 20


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
    assert parts["stator"]["size_mm"][:2] == [45.5, 45.5] and parts["stator"]["size_mm"][2] == pytest.approx(4)
    assert any("'magnets' holds 28 separate solids" in n for n in r["notes"])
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
    """The model's formulas on the MN3508's 35 x 8 mm stator at its published test point. The bands record how far off
    the model is, so a change that moves it shows."""
    spec, _ = validate(declaration("motor"), POINT)
    torque = spec["power_w"] / (spec["rpm"] * math.pi / 30)
    g = S.geometry(torque, REAL["stator"], REAL["stack"], spec["magnet_grade"])
    wd = S.wind(g, spec, torque)
    op = S.settle(g, wd, spec, torque)
    kv = 60 / (2 * math.pi * S.flux_turn(g, spec["magnet_grade"], 20) * wd["turns"])
    assert (g["slots"], g["poles"], g["d_sh"]) == (12, 14, 4)                               # as the real one
    assert kv / REAL["kv"] == pytest.approx(1.011, abs=0.02)                                # 384: +1 %
    assert S.resistance(g, wd, 20) / REAL["ohm"] == pytest.approx(0.905, abs=0.03)          # 0.186 ohm; the 205 mohm has 25 of leads
    assert S.mass(g, wd)["total"] / REAL["grams"] == pytest.approx(1.14, abs=0.03)          # 93.7 g
    assert g["outer_diameter"] / REAL["od"] == pytest.approx(1.026, abs=0.01)               # 42.9 mm: +3 %
    assert g["length"] / REAL["length"] == pytest.approx(0.96, abs=0.03)                    # 25.4 mm
    assert op["amps"] / REAL["amps"] == pytest.approx(1.044, abs=0.02)                      # 12.0 A: +4 %
    idle = S.operate(g, wd, spec, 0, kv * 10, 25, 25)["i0"]                                 # no load at 10 V
    assert idle / REAL["idle_A"] == pytest.approx(1.02, abs=0.04)                           # 0.41 A
    # the maker's 63 C is on "the motor's surface": the model's bell is cooler, its winding hotter
    assert op["magnet_c"] == pytest.approx(42, abs=2) and op["winding_c"] == pytest.approx(107, abs=3)


def test_against_a_real_motor_sized_freely_inside_its_envelope():
    """The whole model, given the MN3508's test point and outside size: the motor it picks against the real one."""
    _, s, c = sized(**POINT, max_diameter_mm=REAL["od"], max_length_mm=REAL["length"])
    k, q = s["summary"], c["checks"]
    assert not c["findings"], c["findings"]
    assert (k["slots"], k["poles"]) == (12, 14)
    assert (k["stator_diameter_mm"], k["stack_mm"]) == (34.0, 8.0)                          # the real one: 35 x 8
    assert k["kv"] / REAL["kv"] == pytest.approx(1.041, abs=0.02)                           # 396
    assert q["resistance_ohm"] / REAL["ohm"] == pytest.approx(0.894, abs=0.03)              # 0.183 ohm
    assert q["mass_g"] / REAL["grams"] == pytest.approx(1.089, abs=0.03)                    # 89.3 g


# Twelve outrunners from their makers' pages, read 2026-12-13 (T-Motor: store.tmotor.com/product/<name>.html; KDE:
# kdedirect.com/products/kde7215xf-135). Stator diameter x stack from the model name; slots, poles, Kv, resistance
# (line to line, leads included where the page says so), mass (with cables but the MN3508's and the KDE's), outside
# diameter and length (None: a long-shaft type), idle current at a voltage, and the full-throttle row of the first
# propeller in the test table: volts, amps, rpm, torque (N m), the motor's surface temperature and the air's (None: not
# given, taken as 25 C). Leads: the two leads' resistance in the published figure, from the page's lead gauge and
# length. Seven motors ("fit") set the model's two constants taken from data (K_NOLOAD, J_MAX); five ("held") did not.
MOTORS = [
    # name, set, ds, stack, slots, poles, kw, kv, ohm, leads, grams, od, length, (idle A, V), (V, A, rpm, N m, surface, air)
    ("AT2308 KV1450", "fit", 23, 8, 12, 14, .933, 1450, .090, .0067, 47, 28.8, None, (0.8, 10), (10.97, 19.07, 9858, .132, 53, None)),
    ("MN2806 KV400", "fit", 28, 6, 12, 14, .933, 400, .645, 0, 46, 35.0, 26.0, (0.2, 18), (22.86, 6.30, 6235, .15, 45, None)),
    ("MN3508 KV380", "fit", 35, 8, 12, 14, .933, 380, .205, .0251, 82, 41.8, 26.5, (0.4, 10), None),
    ("MN4112 KV320", "fit", 41, 12, 12, 14, .933, 320, .094, .0040, 172, 47.4, 38.7, (1.1, 10), (23.19, 16.59, 6632, .46, 79, 15)),
    ("AT4120 KV250", "fit", 41, 20, 12, 14, .933, 250, .076, 0, 304, 50.0, None, (1.0, 10), (43.73, 36.52, 8963, 1.347, 65, None)),
    ("MN8014 KV100", "fit", 80, 14, 36, 42, .933, 100, .065, .0015, 392, 87.8, 31.5, (1.4, 24), (46.77, 45.68, 3947, 4.19, 66, None)),
    ("AT8020 KV180", "fit", 80, 20, 24, 28, .933, 180, .016, 0, 865, 90.0, None, (4.6, 10), (42.31, 89.84, 6660, 4.71, 63, None)),
    ("AT2312 KV1150", "held", 23, 12, 12, 14, .933, 1150, .075, .0067, 60, 28.4, None, (0.85, 10), (14.53, 22.44, 11400, .197, 74, None)),
    ("MN4116 KV340", "held", 41, 16, 12, 14, .933, 340, .059, .0040, 212, 47.4, 42.7, (1.2, 10), (23.41, 31.49, 6855, .80, 72, 23)),
    ("MN5008 KV170", "held", 50, 8, 24, 28, .933, 170, .270, 0, 128, 55.6, 32.0, (0.4, 22), (47.03, 11.46, 6294, .69, 63, None)),
    ("AT5220-A KV220", "held", 52, 20, 24, 28, .933, 220, .036, 0, 450, 60.0, None, (1.8, 10), (43.33, 48.86, 8141, 2.037, 81, None)),
    ("KDE7215XF-135", "held", 72, 15, 24, 22, .949, 135, .074, 0, 555, 80.8, 49.5, (0.5, 10), None),
]
WASH = 8.0                # m/s over the motor at the test points: not published (est: a propeller's wash at full throttle)


def on_own_stator(row):
    """The model on a real motor's stator with the whole number of turns nearest its Kv: the ratios model / real."""
    name, _, ds, stack, slots, poles, kw, kv, ohm, leads, grams, od, length, (i0, v0), test = row
    torque = test[3] if test else 0.3
    g = S.geometry(torque, ds, stack, 42, (slots, poles, kw))
    turns = max(1, round(60 / (2 * math.pi * S.flux_turn(g, 42, 20) * kv)))
    spec = dict(magnet_grade=42, volts=v0, rpm=1000, airflow_m_s=WASH, throttle=0.9, power_w=100)
    wd = S.wind(g, spec, torque, turns=turns)
    kv_m = 60 / (2 * math.pi * S.flux_turn(g, 42, 20) * turns)
    out = dict(rkv2=S.resistance(g, wd, 20) * kv_m ** 2 / (ohm * kv ** 2),     # turn-free: R x Kv^2
               rkv2_bare=S.resistance(g, wd, 20) * kv_m ** 2 / ((ohm - leads) * kv ** 2),
               i0=S.operate(g, wd, spec, 0, kv_m * v0, 25, 25)["i0"] / i0,
               mass=S.mass(g, wd)["total"] / grams, od=g["outer_diameter"] / od,
               length=g["length"] / length if length else None)
    if test:
        V, A, rpm, tq, surface, air = test
        sp = dict(spec, volts=V, rpm=rpm, power_w=tq * rpm * math.pi / 30)
        op = S.operate(g, wd, sp, tq, rpm, surface + 20, surface)    # the winding taken 20 K over the surface (est)
        measured = V * A - tq * rpm * math.pi / 30                       # the ESC's loss is in it
        out.update(amps=op["amps"] / A, loss=(op["copper"] + op["iron"] + op["friction"]) / measured,
                   j=A * math.sqrt(2 / 3) / wd["copper_mm2"], g=g, wd=wd, sp=sp, tq=tq, surface=surface, air=air or 25.0)
    return out


def median(xs):
    xs = sorted(x for x in xs if x is not None)
    return xs[len(xs) // 2] if len(xs) % 2 else (xs[len(xs) // 2 - 1] + xs[len(xs) // 2]) / 2


@pytest.fixture(scope="module")
def ratios():
    return {row[0]: dict(on_own_stator(row), set=row[1]) for row in MOTORS}


# quantity: (fit median, held-out median, lowest, highest of all twelve); the bands are the measured scatter
SCATTER = dict(rkv2=(0.92, 0.99, 0.58, 1.35), i0=(1.01, 1.37, 0.62, 2.34), mass=(0.99, 0.96, 0.67, 1.16),
               od=(1.01, 1.03, 0.99, 1.05), length=(0.92, 0.80, 0.77, 1.18), amps=(1.09, 1.11, 0.96, 1.24),
               loss=(0.73, 0.75, 0.45, 1.03))


@pytest.mark.parametrize("key", list(SCATTER))
def test_against_twelve_real_motors_on_their_own_stators(ratios, key):
    """Model / real on each motor's own stator, the seven fit motors and the five held out apart (docs/validation.md
    has the table). A change that moves a median by more than 0.04, or a motor outside the scatter, shows here."""
    fit, held, lo, hi = SCATTER[key]
    got = {s: median(r[key] for r in ratios.values() if r["set"] == s and r.get(key) is not None) for s in ("fit", "held")}
    assert got["fit"] == pytest.approx(fit, abs=0.04) and got["held"] == pytest.approx(held, abs=0.04), got
    values = [r[key] for r in ratios.values() if r.get(key) is not None]
    assert lo - 0.02 <= min(values) and max(values) <= hi + 0.02, values


def test_real_motors_at_full_throttle_current_density_and_heat(ratios, monkeypatch):
    """Makers' full-throttle points: the current density they run at on this model's wire, and the model's winding at
    each point against the measured surface. No winding temperature has been published for any of them; the surface
    only bounds the winding from below."""
    tested = {n: r for n, r in ratios.items() if "j" in r}
    j_fit = median(r["j"] for r in tested.values() if r["set"] == "fit")
    assert 30 < j_fit and S.J_MAX < max(r["j"] for r in tested.values())          # J_MAX = 40 sits inside the spread
    under, runaway = [], []
    for n, r in tested.items():
        monkeypatch.setattr(S, "AMBIENT_C", r["air"])
        op = S.settle(r["g"], r["wd"], dict(r["sp"], airflow_m_s=WASH), r["tq"])
        (runaway if op["winding_c"] >= 600 else under if op["winding_c"] < r["surface"] else []).append(n)
    assert under == ["MN4112 KV320"] and runaway == ["AT2312 KV1150"], (under, runaway)


def test_against_a_thin_real_motor():
    """T-Motor MN7005 KV115 (store.tmotor.com/product/mn7005-kv115-motor-antigravity-type.html, read 2026-12-15), a
    70 x 5 mm stator: half the stack / diameter of the thinnest of the twelve, where the lightest motors now lie. Not
    used to set anything. The model is the more pessimistic of the two: 40 % more resistance, 16 % more mass."""
    r = on_own_stator(("MN7005 KV115", "held", 70, 5, 24, 28, .933, 115, .288, 0, 188, 79.0, 21.0, (0.4, 22),
                       (48, 14.07, 4038, 1.32, 66, 20)))
    got = {k: r[k] for k in ("rkv2", "i0", "mass", "od", "length", "amps", "loss")}
    assert got == pytest.approx(dict(rkv2=1.40, i0=0.95, mass=1.16, od=1.01, length=1.35, amps=1.20, loss=1.42), abs=0.04), got
