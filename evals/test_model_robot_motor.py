"""The robot motor model: its field solver against another team's and against itself, its heat against a tested motor, what its
spec refuses, the drive it brings, and one motor sized, built, weighed and checked. The solver runs under uv (numpy, scipy)."""
import json
import math
import shutil

import pytest

from scotty import checks, models, server
from scotty.cfd import uv_python
from scotty.models import robot_motor as M
from scotty.models.robot_motor import drive

pytestmark = pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not installed")
ELBOW = dict(torque_nm=0.814, rpm=1146, volts=48, max_diameter_mm=90, max_length_mm=45, effort="glance")

BENCH = r'''
import json, math, sys
sys.path[:0] = json.loads(sys.stdin.read())["path"]
import numpy as np
import field as F, search as R
out = {}
# the wrist motor: 24 slots, 28 poles, 43.69 x 10 mm stator, 17 W of copper at 17.9 A/mm2
d = dict(slots=24, poles=28, ro=43.69 / 2, gap=.45, lm=1.205, arc=.95, halbach=False, shoe=.7, open=1.6, ht=43.69 / 2 - .7 - 12.5 - .79, br=1.30, iron="silicon",
         b_tooth=1, b_yoke=1, b_ring=1, ring_min=.5, yoke_min=.5, d_sh=5, bear_od=11, bear_w=4)
s, L = dict(tooth=np.full(9, 1.6), yoke=np.full(33, .79), ring=np.full(33, 1.)), 10.
side, coil, turn = R.slot(d, s)
at = math.sqrt(2) * 17.9 * 17 / (17.9e6 ** 2 * 1.724e-8) * 1e9 / 24 / (2 * L + turn)
S, T = F.Section(d, s, "fine"), []
m = S.N // S.P
for k in (0, m // 9, 2 * m // 9):
    i = F.currents(R.axis(S, k), at)
    T.append(S.pull(S.solve(S.at(k), i), i))
out["wrist_2d_nm"] = float(np.mean(T)) * L * 1e-3
out["wrist_nm"] = out["wrist_2d_nm"] * R.end_loss(d, L)
# every family: the winding's axis written down against the one the solved field shows
out["axis"] = []
for fam in R.FAMILIES:
    for h in (False, True):
        d = dict(slots=fam[0], poles=fam[1], ro=40., gap=.5, lm=2., arc=.7, halbach=h, shoe=.7, open=1.2, ht=6., br=1.3, iron="silicon", b_tooth=1.5, b_yoke=1.4, b_ring=1.7,
                 ring_min=.6, yoke_min=1., d_sh=5, bear_od=11, bear_w=4)
        S = F.Section(d, F.shape0(d), "coarse")
        z = (S.solve(S.at(1), [0, 0, 0]) * F.VEC).sum() / (R.axis(S, 1) * F.VEC).sum()
        out["axis"].append(math.degrees(abs(np.angle(z))))
# shaped iron against plain iron at one loading
x = dict(zip(R.VARS, (.97, 1.6, .85, .2, 11., 1.5, 1.4, 1.7, .7, .3, 0.)))
spec = dict(torque_nm=.814, rpm=1146, volts=48, throttle=.9, max_diameter_mm=90, max_length_mm=None, peak_nm=None, hold_still=True, winding_max_c=120, magnet_grade=48, magnet_c=70, iron="silicon",
            slot_fill=.42, gap_mm=None, magnet_min_mm=1.5, ring_min_mm=.5, yoke_min_mm=.8, max_loss_w=None, grams_per_watt=0, structure="aluminium", back_screws=0, back_screw="M3",
            back_circle_mm=40, shaft_out_mm=0, wall_min_mm=1, air_w_m2k=None, coil_w_mk=None, joint_w_m2k=None, iron_built=None, coat_mm=.2, bell_min_mm=1.)
a, b = (R.judge(x, (60, 70), False, spec, "coarse", 3, plain=p, full=True) for p in (False, True))
out["shaped"], out["plain"] = ([r["total"], r["mass"]["back_iron"], r["loss"]] for r in (a, b))
# T-Motor U8 held still at 15.7 W of copper: winding to air, K/W
d = dict(slots=36, poles=42, ro=39., gap=.5, lm=2., ht=8., shoe=1., open=1.5, d_sh=8, bear_od=16, bear_w=5, arc=.85, halbach=False)
s = dict(tooth=np.full(9, 3.), yoke=np.full(33, 2.), ring=np.full(33, 1.5))
side, coil, turn = R.slot(d, s); g = R.structure(d, s, 10., coil, dict(spec, torque_nm=1.)); j = 4.
for _ in range(30):
    h = R.heat(d, s, g, 10., side, turn, .35, spec, j, 0, 0.); j *= math.sqrt(15.7 / h[3])
out["u8_K_W"] = (h[1] + (h[0] - h[1]) / 2 - 25) / 15.7
out["webs"] = [(ri, f) for ri in (22, 28, 35, 48, 70) for q in (.3, .6, 1.) if (f := R.finned(ri, .8, 6., 18., 2.6, 6, q, -10, 5))]
print(json.dumps(out))
'''


@pytest.fixture(scope="module")
def bench(tmp_path_factory):
    f = tmp_path_factory.mktemp("bench") / "bench.py"
    f.write_text(BENCH, encoding="utf-8")
    r = uv_python(shutil.which("uv"), str(f), M.PKGS, dict(path=[str(M.HERE), str(M.HERE.parents[2])]), 300, python="3.12")
    assert "error" not in r, r
    return r


@pytest.fixture(scope="module")
def elbow():
    s = models.size("robot_motor", ELBOW, "unused")
    assert "error" not in s, s
    return s


@pytest.fixture(scope="module")
def built(elbow, tmp_path_factory):
    out = tmp_path_factory.mktemp("elbow")
    r = models.build(elbow, str(out))
    assert "error" not in r, r
    return r


def test_torque_against_another_teams_field_solution(bench):
    """A 24/28 wrist motor (doi 10.3390/biomimetics11060412): 0.488 N m in their 2D field solution, so set against this one's 2D figure. Their bench read
    about 0.9 of it, through a planetary gearbox; with the ends' leak taken off this model says 0.93 of it. Their 17 W is taken with the copper at 20 C."""
    assert bench["wrist_2d_nm"] == pytest.approx(0.488, rel=0.03)
    assert 0.9 < bench["wrist_nm"] / 0.488 < 1


def test_the_current_sits_square_to_the_magnets(bench):
    assert max(bench["axis"]) < 1.0                                       # degrees, every family, plain and steered magnets; a degree is 0.02 % of the torque


def test_iron_that_follows_the_field_is_lighter_for_the_same_torque(bench):
    (g, ring, loss), (g0, ring0, loss0) = bench["shaped"], bench["plain"]
    assert ring < 0.8 * ring0 and g < 0.97 * g0 and loss < 1.03 * loss0


def test_heat_against_a_motor_measured_stalled(bench):
    """T-Motor U8: 4.7 K/W winding to air (doi 10.1109/IROS40897.2019.8967626). The network reads hotter, the safe side; colder than measured would be a fault."""
    assert 4.7 <= bench["u8_K_W"] <= 6.2


@pytest.mark.parametrize("spec, says", [
    (dict(torque_nm=0.01), "torque_nm = 0.01 N m is outside the allowed range"),
    (dict(magnet_grade=52, magnet_max_c=150), "the strongest sold at that working limit is N48"),
    (dict(magnets="ferrite"), "magnets"),
    (dict(torque_nm=9.2, max_diameter_mm=32, magnet_min_mm=14, effort="glance"), "what stops the nearest one"),
])
def test_a_spec_that_cannot_be_met_says_why(tmp_path, spec, says):
    r = server.run_model("robot_motor", spec, str(tmp_path / "out"))
    assert says in r.get("error", ""), r


def test_every_published_number_has_its_source():
    for k, v in M.LIB.items():
        if isinstance(v, dict):
            assert v["doi"] or v["basis"].startswith(("judged", "maker")), k
            if "range" in v: assert v["range"][0] <= v["value"] <= v["range"][1], k


def test_the_elbow_motor_passes_and_can_be_run(elbow):
    c = elbow["checks"]
    assert elbow["passed"], elbow["findings"]
    assert elbow["sizing"]["outer_diameter_mm"] < 90 and c["winding_still_C"] <= 120.5 and abs(c["field"]["two_ways"] - 1) < 0.03
    assert c["drive"]["board"] == "moteus-c1" and c["mass_with_drive_g"] > c["mass_g"]
    w = elbow["sizing"]["winding"]
    teeth = w["teeth"].split()
    assert len(teeth) * w["repeats"] == elbow["sizing"]["slots"]
    assert all(sum(t[0] == p for t in teeth) == len(teeth) // 3 for p in "ABC")            # each phase the same number of coils


def test_the_same_spec_gives_the_same_motor(elbow):
    again = models.size("robot_motor", ELBOW, "unused")
    assert json.dumps(again, sort_keys=True, default=str) == json.dumps(elbow, sort_keys=True, default=str)


def test_a_motor_no_board_runs_is_said_so(elbow):
    need = elbow["checks"]["drive"]["needs"]
    assert drive.pick(need)[0]["id"] == "moteus-c1"
    assert drive.pick(dict(need, amps=12, amps_peak=40))[0]["id"] == "moteus-n1"
    board, why = drive.pick(dict(need, volts=80))
    assert board is None and "moteus-n1 takes 10 to 54 V, not 80" in why[1]
    assert "moteus-c1 turns the field at 2000 Hz" in drive.pick(dict(need, electrical_hz=2500))[1][0]
    f = M.undriven(dict(drive="auto"), dict(need=need, board=None, why=why))
    assert f["code"] == "no_drive" and f["level"] == "function" and f"{need['pole_pairs']} pole pairs" in f["msg"]
    assert M.undriven(dict(drive="none"), dict(need=need, board=None, why=[]))["level"] == "improve"


def test_built_it_weighs_what_was_sized_and_nothing_overlaps(built):
    assert built["passed"], built["findings"]
    assert abs(built["checks"]["built"]["against_sizing"]) < M.MASS_OFF and built["checks"]["built"]["overlap_mm3"] < 0.5
    assert {p["id"] for p in built["parts"]} == {"stator", "winding", "magnets", "back_iron", "bell", "base", "shaft", "bearings", "drive", "sense_magnet", "leads", "screws"}


def test_its_design_lacks_only_the_robots_supply_and_bus(built):
    d = checks.load(built["design"])
    f = [x for x in checks.check(d) if x["level"] != "improve"]
    assert {x["where"] for x in f} == {"drive.V+", "drive.GND", "drive.CAN_H", "drive.CAN_L"}, f
    d["devices"].update(pack=dict(pins={"+": "power", "-": "gnd"}), host=dict(pins=dict(H="can_h", L="can_l")))
    end = [0, 0, -40]
    d["leads"] += [dict(id=a, **{"from": a, "to": b}, pts=[[0, 0, -20], end]) for a, b in (("pack.+", "drive.V+"), ("pack.-", "drive.GND"), ("host.H", "drive.CAN_H"), ("host.L", "drive.CAN_L"))]
    assert not [x for x in checks.check(d) if x["level"] != "improve"]


def test_cooling_webs_leave_the_air_its_way(bench):
    """Five millimetres between neighbours where they are closest, and round each screw's boss."""
    assert len(bench["webs"]) > 4
    for ri, f in bench["webs"]:
        off = 2 * math.pi / 6 / (f["k"] + 1)
        r = max(f["a"], 18 * math.cos(off))
        assert 2 * f["a"] * math.sin(off / 2) - .8 >= 5 and f["long"] > 3
        assert math.dist((r * math.cos(off), r * math.sin(off)), (18, 0)) - 2.6 - .4 >= 5


def test_without_a_drive_the_design_check_asks_for_one():
    """A motor nobody can power or control: the owner's own complaint."""
    d = dict(parts=[dict(id="stator"), dict(id="winding")], **M.UNDRIVEN)
    assert "motor_no_controller" in {f["code"] for f in checks.check(d)}
    d = dict(parts=[dict(id="stator"), dict(id="winding")])
    assert "motor_not_wired" in {f["code"] for f in checks.check(d)}


def test_with_a_flat_back_the_arm_holds_it(tmp_path):
    """No drive or plate behind: tapped holes in a flat back at z = 0, the shaft standing out in front, and the base solved in 3D as drawn."""
    spec = dict(torque_nm=.9, rpm=900, volts=48, max_diameter_mm=95, max_length_mm=40, peak_nm=2.2, max_loss_w=20, structure="magnesium", wall_min_mm=.8,
                back_screws=6, back_screw="M3", back_circle_mm=36, shaft_out_mm=8, air_w_m2k=6, coil_w_mk=.5, joint_w_m2k=6000, iron_built=1.5, effort="glance")
    s = models.size("robot_motor", spec, "unused")
    assert "error" not in s, s
    r = models.build(s, str(tmp_path))
    assert r["passed"], r
    box = [p["bbox_mm"] for p in checks.load(r["design"])["parts"] if "bbox_mm" in p]
    assert not box or min(b[0][2] for b in box) > -.01
    hold = r["checks"]["structure"]
    assert hold["rotor"]["gap_closes_mm"] < s["sizing"]["gap_mm"] / 4 and hold["rotor"]["stress_MPa"] < hold["rotor"]["allowed_MPa"]          # the rule that sizes the bell, against the bell solved
    assert hold["stress_MPa"] < hold["allowed_MPa"] and "drive" not in {p["id"] for p in r["parts"]}
    assert "drive_to_place" in {f["code"] for f in r["findings"]}


@pytest.mark.parametrize("variants, each", [(8, "1"), (2, "2")])
def test_a_sweep_shares_the_cores_out_among_its_workers(monkeypatch, variants, each):
    """Four motors at once on four cores: one search worker and one solver thread in each, not four."""
    import os
    from scotty.models import sweep
    monkeypatch.setenv("SCOTTY_CORES", "4")
    monkeypatch.setattr(os, "cpu_count", lambda: 4)      # GitHub's Mac has three
    with sweep._pool(variants)[0] as ex:
        assert ex.submit(os.getenv, "SCOTTY_CORES").result() == each
    assert os.environ["SCOTTY_CORES"] == "4"
