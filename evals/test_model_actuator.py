"""The actuator model: the spec's ranges and reasons, its teeth against AGMA's own tables and Shigley's worked example,
the mesh it draws, each check failing, three makers' actuators, and the whole thing built, weighed and put together.
The first build makes ~/.cache/scotty/cad with uv."""
import importlib
import json
import math
import shutil
from pathlib import Path

import numpy as np
import pytest

from scotty import assemble, checks, models, server
from scotty.models import actuator

S = importlib.import_module("scotty.models.actuator.size")     # the package's size() hides the module's name
G = importlib.import_module("scotty.models.actuator.gears")
needs_uv = pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not installed")
KNEE = dict(continuous_nm=80, peak_nm=240, speed_rad_s=12, ratio=25, max_diameter_mm=115, max_mass_g=2000)
HIP = dict(continuous_nm=40, peak_nm=120, speed_rad_s=8, ratio=36)
FINGER = dict(continuous_nm=1.5, peak_nm=4, speed_rad_s=6, ratio=150, max_diameter_mm=22, max_mass_g=60)
MOTOR = {"stator", "winding", "magnets", "flux_ring", "bell"}


def sized(**spec):
    """Sized and checked, nothing built: all of run_model's answer but the solids."""
    r = models.size("actuator", spec, "unused")
    assert "error" not in r, r
    return r


@pytest.fixture(scope="module")
def knee():
    return sized(**KNEE)


def test_the_actuator_is_listed_with_its_spec():
    m = next(x for x in server.list_models()["models"] if x["model"] == "actuator")
    fields = {f["name"]: f for f in m["spec"]}
    assert list(fields)[:6] == ["continuous_nm", "peak_nm", "speed_rad_s", "volts", "max_diameter_mm", "max_mass_g"]
    assert [f for f in fields if fields[f]["default"] is None] == ["ratio", "stages", "max_length_mm"]
    assert fields["gear_material"]["choices"] == list(S.STEELS)


@pytest.mark.parametrize("spec, says", [
    (dict(ratio=2), "ratio = 2 is outside the allowed range, 4 to 300"),
    (dict(continuous_nm=20, peak_nm=10), "peak_nm = 10 N m is outside the allowed range for a continuous_nm of 20 N m, 20 to 1500 N m"),
    (dict(continuous_nm=400, peak_nm=400, speed_rad_s=20), "8000 W: over the 4000 W"),
    (dict(KNEE, max_diameter_mm=60), "what stops it is the gears: no planetary train in 8620 carburised near 25:1 carries 80 N m (240 peak) inside"),
    (dict(FINGER, max_diameter_mm=20), "One fits at max_diameter_mm = 22"),
    (dict(ratio=4, speed_rad_s=1), "what stops it is the motor: rpm = 38.2 rpm is outside the allowed range"),
])
def test_a_spec_that_cannot_be_met_says_what_stops_it(tmp_path, spec, says):
    r = server.run_model("actuator", spec, str(tmp_path / "out"))
    assert says in r.get("error", ""), r
    assert not (tmp_path / "out").exists()


# ANSI/AGMA 908-B89, the table for 20 degree spur teeth of equal addendum, whole depth 2.250, tool edge radius 0.250, teeth
# thinned 0.024, loaded at the highest point of single-tooth contact: {(pinion, gear): (J pinion, J gear)}; and I
AGMA_J = {(21, 21): (.33, .33), (21, 26): (.33, .35), (26, 26): (.35, .35), (21, 35): (.34, .37), (26, 35): (.36, .38), (35, 35): (.39, .39),
          (21, 55): (.34, .40), (26, 55): (.37, .41), (35, 55): (.40, .42), (55, 55): (.43, .43), (21, 135): (.35, .43), (26, 135): (.38, .44),
          (35, 135): (.41, .45), (55, 135): (.45, .47), (135, 135): (.49, .49)}
AGMA_I = {(21, 21): .078, (21, 26): .084, (26, 26): .079, (21, 35): .091, (26, 35): .088, (35, 35): .080, (21, 55): .102, (26, 55): .101,
          (35, 55): .095, (55, 55): .080, (21, 135): .118, (26, 135): .121, (35, 135): .120, (55, 135): .112, (135, 135): .080}


def test_the_teeth_against_agmas_own_tables():
    """J from the drawn outline, and I (the contact's geometry), at AGMA's tool: each J within -1 and +3 % of the
    table's two figures, I within 4 % either way."""
    j = [G.j_factor(a, float(G.highest(a, b)), 0.024, 0.25) / t for (p, g), (jp, jg) in AGMA_J.items() for a, b, t in ((p, g, jp), (g, p, jg))]
    assert 0.985 < min(j) and max(j) < 1.03 and np.mean(j) == pytest.approx(1.003, abs=0.005), j
    i = [float(G.external(p, g)[0]) * math.cos(G.PHI) / p / v for (p, g), v in AGMA_I.items()]
    assert 0.96 < min(i) and max(i) < 1.04, i


def test_against_shigleys_worked_example(monkeypatch):
    """Example 14-4 (10th ed. in SI): 17 and 52 teeth, module 2.5 mm, 38.1 mm wide, 744.67 N at 4.0055 m/s, quality 6, a
    commercial enclosed unit. The book: Kv 1.377, Ks 1.4708, Km 1.22, pinion bending 64.44 MPa at J = 0.30, gear 48.73 MPa at
    0.40 and Ks 1.4829, contact 585.3 MPa at I = 0.121. Its own J, read off a chart, is 13 % under this model's for the pinion."""
    assert G.speed_factor(4.00553, 6) == pytest.approx(1.377, abs=1e-3)
    assert G.face_factor(38.1, 42.5, (0.127, 0.0158, -0.930e-4)) == pytest.approx(1.22, abs=3e-3)
    r, path = 17 / 2 * math.sin(G.PHI), 69 / 2 * math.sin(G.PHI)
    pitch = r * (path - r) / path                        # the book takes the contact at the pitch point
    assert pitch * math.cos(G.PHI) / 17 == pytest.approx(0.121, abs=5e-4)
    monkeypatch.setattr(G, "speed_factor", lambda v: 1.377 * 1.4708)
    monkeypatch.setattr(G, "face_factor", lambda b, d: 1.22)
    t = dict(s=17, js=0.30, jp=0.40 * 1.4708 / 1.4829, jr=1.0, ext=pitch, inn=pitch)
    sf, (st, sc, _, _) = S.stresses(t, 2.5, 38.1, 744.67, 4.0, "8620 carburised", False), S.STEELS["8620 carburised"]
    assert st / sf["sun_bending"] == pytest.approx(64.44, rel=2e-3)
    assert S.REVERSED * st / sf["planet_bending"] == pytest.approx(48.73, rel=2e-3)
    assert sc / sf["sun_contact"] == pytest.approx(585.3, rel=2e-3)
    assert pitch >= G.external(17, 52)[0]                # this model's contact is at the worst point: no less stress
    assert G.j_factor(17, float(G.highest(17, 52)), 0.0, 0.25) / 0.30 == pytest.approx(1.09, abs=0.01)


def test_the_knee(knee):
    """The joint this model was written for: its gears by arithmetic that is not the model's."""
    c, z = knee["checks"], knee["sizing"]
    assert knee["passed"] and c["mass_g"] <= 2000 and c["diameter_mm"] <= 115, (c, knee["findings"])
    total, peak = 1.0, 240.0
    for g, row in list(zip(z["gears"], c["stages"]))[::-1]:
        s, p, r, n, m, b = (g[k] for k in ("sun", "planet", "ring", "planets", "module_mm", "face_mm"))
        assert r == s + 2 * p and (s + r) % n == 0 and min(s, p) >= 18
        assert (s + p) * math.sin(math.pi / n) > p + 2                                     # neighbours clear each other
        i = 1 + r / s                                                                      # Willis, the ring held
        assert row["ratio"] == pytest.approx(i, abs=1e-3) and row["peak_out_nm"] == pytest.approx(peak, rel=1e-3)
        pin = 1000 * peak / (n * m * (s + p) / 2) * S.SHARE[n]                             # the torque on the carrier's pins
        assert row["planet_peak_N"] == pytest.approx(pin, rel=1e-3)
        lewis = pin / 2 / (b * m * (0.484 - 2.87 / s))                                     # Lewis, with nothing added
        assert 1.5 < 690 / lewis                                                           # on 8620's core yield (est)
        assert min(row["safety"].values()) >= 1.1 and min(v for k, v in row["safety"].items() if "bending" in k) >= 1.5
        total, peak = total * i, peak / i / row["efficiency"]
    assert total == pytest.approx(c["ratio"], abs=1e-3) and abs(total / 25 - 1) <= S.RATIO_TOL
    m = z["motor"]
    assert m["power_w"] == pytest.approx(960 / c["gear_efficiency"], rel=0.02) and m["rpm"] == pytest.approx(12 * 25 * 30 / math.pi, rel=1e-3)
    own = models.size("motor", {k: m[k] for k in ("power_w", "rpm", "volts", "max_diameter_mm", "peak_nm", "hold_still", "airflow_m_s")}, "unused")
    assert own["sizing"]["stack_mm"] == m["stack_mm"] and own["checks"]["loss_W"] == c["motor"]["loss_W"]     # its motor, not a copy
    assert c["motor"]["winding_still_C"] <= 130                                            # 80 N m held out for good, not only turning
    assert c["peak_seconds"] >= 1 and c["speed_at_peak_rad_s"] >= 12                       # 240 N m is there when it is asked for
    assert sized(**KNEE)["params"] == knee["params"]                                       # the same spec, the same actuator


def test_the_drawn_teeth_mesh_without_touching(knee):
    """Every planet's outline against its sun and its ring, where they are drawn: no point inside a tooth, and somewhere a
    flank within the backlash. (Blender's check lets 1 mm3 pass; this lets nothing.)"""
    p = knee["params"]
    side = lambda g: np.array([q for run in p["teeth"][g["teeth"]] for q in run])
    gears = {g["id"]: g for g in p["gear"]}
    for pid, g in gears.items():
        if not pid.startswith("planet"):
            continue
        r, h = side(g).T
        a = np.concatenate([g["turn"] + 2 * math.pi * k / g["z"] + s * h for k in range(g["z"]) for s in (1, -1)])
        r = np.tile(r, 2 * g["z"])
        x, y = g["x"] + r * np.cos(a), g["y"] + r * np.sin(a)
        R, A = np.hypot(x, y), np.arctan2(y, x)
        for mate in (gears[f"sun{pid[6]}"], gears[f"ring{pid[6]}"]):
            mr, mh = side(mate).T
            off = np.abs((A - mate["turn"] + math.pi / mate["z"]) % (2 * math.pi / mate["z"]) - math.pi / mate["z"])
            near = (R > mr[0]) & (R < mr[-1])                     # beside the mate's teeth, not over their tips or under their roots
            gap = (np.interp(R[near], mr, mh) - off[near]) * R[near] * (1 if mate.get("inside") else -1)
            assert near.any() and 0 < gap.min() < G.THIN * 2 * g["b"], (pid, mate["id"], gap.min())
            assert R.max() < mr[-1] if mate.get("inside") else R.min() > mr[0]


def test_the_hip_the_finger_and_a_ratio_left_open():
    hip, finger, free = sized(**HIP), sized(**FINGER), sized()
    assert hip["passed"] and 700 < hip["checks"]["mass_g"] < 1100
    assert finger["passed"] and finger["checks"]["diameter_mm"] <= 22 and 30 < finger["checks"]["mass_g"] < 60
    assert finger["checks"]["stages"][0]["planet_bearing"]["name"].startswith("plain")           # no needle cage is that small
    assert free["passed"] and 4 <= free["checks"]["ratio"] <= 300
    stainless = sized(**HIP, gear_material="17-4 PH H900")
    assert stainless["checks"]["mass_g"] > hip["checks"]["mass_g"]                              # softer teeth, wider gears
    assert len(sized(**HIP, stages=3)["sizing"]["gears"]) == 3


@pytest.mark.parametrize("spec, code, level", [
    (dict(KNEE, max_mass_g=1000), "mass", "function"),
    (dict(KNEE, max_length_mm=60), "length", "function"),
    (KNEE, "heat", "improve"),
    (FINGER, "efficiency", "improve"),                                                          # the motor model's own
])
def test_each_check_can_fail(spec, code, level):
    r = sized(**spec)
    f = {x["code"]: x for x in r["findings"]}
    assert code in f and f[code]["level"] == level, r["findings"]
    assert r["passed"] == (not any(x["level"] in ("safety", "function") for x in r["findings"]))


def test_each_sun_goes_in_between_the_pins_of_the_carrier_that_turns_it():
    """It did not in the hip's first design: its second sun ran 0.2 mm into the first stage's pins."""
    for spec in (KNEE, HIP, FINGER):
        p = sized(**spec)["params"]
        gears = {g["id"]: g for g in p["gear"]}
        for cage in (q for q in p["cages"].values() if "spline" in q):
            tip = max(r for run in p["teeth"][gears[cage["spline"]]["teeth"]] for r, _ in run)
            pin = p["turned"][f"pin{int(cage['spline'][3:]) - 1}_1"][0][0]
            assert cage["a"] - pin > tip + 0.3, (spec, cage["spline"])


def test_room_air_and_a_better_motor_never_make_it_heavier(monkeypatch):
    """The hip got 14 % heavier when the motor model got better: its light motors all failed the actuator's own rule for the
    peak torque, which the motor had not been asked for. And its walls were as thick as the widest housing allowed needs."""
    hip = dict(HIP, max_diameter_mm=90)
    grams = lambda **k: sized(**dict(hip, **k))["checks"]["mass_g"]
    base = grams()
    assert base < 850 and grams(max_diameter_mm=80) > base             # the lightest motor that holds still needs 90 mm
    for wide in (100, 125, 150):
        assert grams(max_diameter_mm=wide) == pytest.approx(base, rel=0.01), wide
    assert base > grams(airflow_m_s=2) > grams(airflow_m_s=10)
    assert grams(peak_nm=60) < base < grams(peak_nm=160)
    monkeypatch.setattr(S, "NARROWER", 0.98)             # every motor between the ones it tries, and far heavier ones
    monkeypatch.setattr(S, "HEAVIEST", 2.5)
    assert grams() > 0.99 * base


def test_a_length_limit_is_met_when_it_can_be():
    turning = dict(KNEE, hold_still="no")                # held still, the knee's motor fills its diameter: nothing shorter to find
    short = sized(**turning, max_length_mm=91)["checks"]
    assert short["length_mm"] <= 91 and short["mass_g"] >= sized(**turning)["checks"]["mass_g"] - 0.1


def test_a_joint_that_only_turns_says_what_holding_still_would_do():
    r = sized(**dict(HIP, hold_still="no"))
    f = {x["code"]: x for x in r["findings"]}
    assert r["passed"] and f["held_still"]["level"] == "improve" and r["checks"]["motor"]["winding_still_C"] > 130
    assert "held_still" not in {x["code"] for x in sized(**HIP)["findings"]}


def test_weak_teeth_and_bonds_are_flagged(monkeypatch):
    """The sizing never hands these over, so the limits are moved, not the actuator."""
    clean, _ = models.validate(models.declaration("actuator"), KNEE)
    s = actuator.size(clean, "")
    assert not {"teeth", "bond"} & {f["code"] for f in actuator.check(clean, s)["findings"]}
    monkeypatch.setattr(actuator, "SF_BEND", 2.0)
    monkeypatch.setattr(actuator, "SF_GRIP", 3.0)
    f = {x["code"]: x for x in actuator.check(clean, s)["findings"]}
    assert f["teeth"]["level"] == f["bond"]["level"] == "function"


# CubeMars' page for the AK80-64 (cubemars.com/goods.php?id=1143, read 2026-12-15), its comparison table at 48 V: rated
# and peak torque (N m), rated speed (rpm), ratio, diameter x length (mm), mass (g). Geared motors with their drive boards.
MAKERS = [("AK80-64", 48, 120, 48, 64, 98, 61.9, 850, 0.89), ("AK60-39 V3", 24, 72, 70, 39, 79, 67, 750, 0.73),
          ("AK80-9 V3", 9, 22, 390, 9, 98, 38.5, 490, 1.00), ("AK10-9 V3", 18, 53, 235, 9, 98, 61.7, 940, 0.86)]


@pytest.mark.parametrize("name, cont, peak, rpm, ratio, dia, length, grams, share", MAKERS)
def test_against_actuators_on_sale(name, cont, peak, rpm, ratio, dia, length, grams, share):
    """The same torque, speed, ratio, voltage and diameter: the model's mass / the maker's. The band records how far off
    it is, so a change that moves it shows. The model's are all longer and thinner than the maker's."""
    r = sized(continuous_nm=cont, peak_nm=peak, speed_rad_s=round(rpm * math.pi / 30, 2), ratio=ratio, volts=48, max_diameter_mm=dia)
    assert r["checks"]["mass_g"] / grams == pytest.approx(share, abs=0.04), (name, r["checks"]["mass_g"])
    assert r["checks"]["diameter_mm"] < dia and r["checks"]["length_mm"] > length


@needs_uv
def test_the_knee_is_built_weighed_and_put_together(tmp_path):
    out = tmp_path / "knee"                              # the finger goes together too, but takes Blender 5 minutes
    r = server.run_model("actuator", KNEE, str(out))
    assert "error" not in r, r
    parts, d = {p["id"]: p for p in r["parts"]}, json.loads(Path(r["design"]).read_bytes())
    for pid, grams in r["sizing"]["parts_g"].items():    # build.py's solids against size.py's sums
        assert parts[pid]["mass_g"] == pytest.approx(grams, rel=0.02, abs=0.005), pid
    assert r["mass_g"] == pytest.approx(r["checks"]["mass_g"], rel=0.005)
    assert max(p["box_mm"][1][2] for p in r["parts"]) == pytest.approx(r["checks"]["length_mm"], abs=0.01)
    n = sum(2 + g["planets"] * 3 + 1 for g in r["sizing"]["gears"])                     # sun, ring, planets, their needles and pins, carrier
    assert set(parts) >= MOTOR and len(parts) == len(MOTOR) + n + 10
    assert [x for x in r["notes"] if "separate solids" in x] == [x for x in r["notes"] if "'magnets'" in x]
    roles = {p["role"] for p in d["parts"]}
    assert roles == {"housing", "stator", "rotor", "shaft", "sun", "planet", "ring", "carrier", "output", "bearing", "board", "pin"}
    assert not checks.fastening(d) and all(p["material"] and p["mass_g"] for p in d["parts"])
    assert not any(k in p for p in d["parts"] for k in ("maker", "url", "price"))           # none is made up
    if not assemble.find():
        pytest.skip("needs Blender for the assembly")
    a = assemble.local(assemble.find(), Path(r["design"]), out / "asm", False)
    assert "error" not in a and not a["findings"], a
