"""Flight: the rate loops as ArduPilot flies them, against Highland's Scout (sims11/sitl/pid.py, whose stock-gain roll
instability the real firmware then showed in SITL as a 10.7 Hz limit cycle) and against loops with known margins."""
import json
import math

import numpy as np

from scotty import flight as F

W = np.logspace(-0.5, 3.6, 3000)


def scout():
    """Scout rev 11 as its physics.py has it (forward, right, down about the centre of mass), its own Lua mix
    (scout9_motors.lua: roll and pitch 0.5 on every motor, yaw 0.37 front and 0.5 rear), prop11's thrust at a full pack."""
    at = dict(FR=[0.05253, 0.10476, 0.0062], RL=[-0.05495, -0.07843, 0.0062], FL=[0.05253, -0.10456, 0.0062],
              RR=[-0.05495, 0.07863, 0.0062])
    spin = dict(FR="ccw", RL="ccw", FL="cw", RR="cw")
    return dict(mass=0.5178, inertia=np.diag([6.7452e-4, 2.14834e-3, 2.59022e-3]), kq=0.0055, tau=0.045,
                j_rotor=1.4e-6, rpm_hover=2083.92 * 60 / 2 / math.pi,
                rotors=[dict(at=np.array(at[k]), spin=spin[k], thrust=4.2 * (12.6 / 11) ** 2, name=k) for k in at],
                mix=dict(roll=[-0.5, 0.5, 0.5, -0.5], pitch=[0.5, -0.5, 0.5, -0.5], yaw=[0.37, 0.5, -0.37, -0.5]))


def test_the_scouts_stock_gains_are_unstable_in_roll_as_its_own_study_found():
    """ArduCopter's stock gains with scout9.parm's filters (gyro 20 Hz, a static notch at 312 Hz): pid.py read roll
    -49.3 deg / -6.9 dB at 16.24 Hz, pitch 41.0 / 7.8 at 4.85 Hz, yaw 118.9 / 17.7 at 0.85 Hz."""
    md = scout()
    g = dict(F.DEFAULTS, INS_HNTCH_ENABLE=1, INS_HNTCH_FREQ=312, INS_HNTCH_BW=80, INS_HNTCH_HMNCS=3)
    want = dict(roll=(16.24, -49.3, -6.9), pitch=(4.85, 41.0, 7.8), yaw=(0.85, 118.9, 17.7))
    for ax, (fc, pm, gm) in want.items():
        m = F.margins(F.loop(md, ax, g, W), W)
        assert abs(m["crossover_hz"] - fc) < 0.05 and abs(m["phase_margin_deg"] - pm) < 0.3 and abs(m["gain_margin_db"] - gm) < 0.2, (ax, m)


def test_start_gains_match_what_the_scout_flew():
    """With the gyro filter at 60 Hz and the notch's floor at 120 Hz, pid.py picked roll P 0.0387, pitch 0.2127, yaw
    0.38 (fix.parm, flown in SITL): the search here lands within its grid of them, every margin met."""
    md = scout()
    g = dict(F.DEFAULTS, INS_GYRO_FILTER=60, INS_HNTCH_ENABLE=1, INS_HNTCH_FREQ=120, INS_HNTCH_BW=60, INS_HNTCH_HMNCS=3)
    for ax, p in dict(roll=0.0387, pitch=0.2127, yaw=0.38).items():
        s = F.start_gains(md, ax, g, W)
        assert abs(s["P"] / p - 1) < 0.05 and s["phase_margin_deg"] >= 45 and s["gain_margin_db"] >= 8, (ax, s)


def test_margins_of_a_known_loop():
    """L = wc e^(-s T) / s crosses at wc with a phase margin of 90 - wc T (deg) and a gain margin of pi / (2 wc T)."""
    wc, T = 50.0, 0.004
    w = np.logspace(0, 4, 20000)
    m = F.margins(wc * np.exp(-1j * w * T) / (1j * w), w)
    assert abs(m["crossover_hz"] - wc / 2 / math.pi) < 0.01
    assert abs(m["phase_margin_deg"] - (90 - math.degrees(wc * T))) < 0.2
    assert abs(m["gain_margin_db"] - 20 * math.log10(math.pi / (2 * wc * T))) < 0.1


def quad(tmp_path, thrust=5.0, spins=("ccw", "ccw", "cw", "cw"), mass_g=500, extra=None):
    """A quad X: 120 mm from the middle to each motor (front right, rear left, front left, rear right: ArduPilot's
    order and spins), a 400 g body and 4 x 25 g motors, flown x forward, z up."""
    r = 120 / math.sqrt(2)
    places = dict(m1=(r, -r), m2=(-r, r), m3=(r, r), m4=(-r, -r))             # y is left in the design
    parts = [dict(id="body", mass_g=mass_g - 100)] + [dict(id=k, mass_g=25) for k in places]
    asm = dict(parts=dict(body=dict(at=[0, 0, 0], lo=[-60, -40, -20], hi=[60, 40, 20]),
                          **{k: dict(at=[x, y, 10], lo=[x - 14, y - 14, 0], hi=[x + 14, y + 14, 20]) for k, (x, y) in places.items()}))
    fl = dict(forward=[1, 0, 0], up=[0, 0, 1], rotors=[dict(part=k, spin=s, thrust_N=thrust) for k, s in zip(places, spins)],
              **(extra or {}))
    (tmp_path / "d.json").write_text(json.dumps(dict(name="quad", parts=parts, flight=fl)))
    (tmp_path / "assembly").mkdir(exist_ok=True)
    (tmp_path / "assembly" / "assembly.json").write_text(json.dumps(asm))
    return str(tmp_path / "d.json")


def test_a_quad_x_from_its_design(tmp_path):
    """ArduPilot's quad X mix (every factor 0.5), each motor a quarter of the weight, the hover throttle under
    MOT_THST_EXPO 0.65, and the inertia of the parts as boxes."""
    r = F.run(dict(design=quad(tmp_path)))
    assert "error" not in r, r
    assert r["mass_g"] == 500 and r["thrust_to_weight"] == round(20 / (0.5 * F.G), 2)
    for ro, (rl, pt, yw) in zip(r["rotors"], [(-0.5, 0.5, 0.5), (0.5, -0.5, 0.5), (0.5, 0.5, -0.5), (-0.5, -0.5, -0.5)]):
        assert (ro["roll"], ro["pitch"], ro["yaw"]) == (rl, pt, yw), ro
        assert abs(ro["hover_thrust_N"] - 0.5 * F.G / 4) < 1e-3
        f = 0.5 * F.G / 4 / 5.0
        assert abs(ro["hover_throttle"] - F.throttle(f, 0.65)) < 1e-3 and abs(0.35 * ro["hover_throttle"] + 0.65 * ro["hover_throttle"] ** 2 - f) < 2e-3
    # 4 motors of 25 g at 120 mm from the middle: 4 x 0.025 x (0.0849)^2 = 7.2e-4 about roll alone, plus the body's own
    assert 7.2e-4 < r["inertia_kgm2"]["roll"] < 1.5e-3 and r["inertia_kgm2"]["yaw"] > r["inertia_kgm2"]["roll"]
    assert set(r["axes"]) == {"roll", "pitch", "yaw"} and all(a["start"] for a in r["axes"].values())


def test_what_it_flags(tmp_path):
    weak = F.run(dict(design=quad(tmp_path, thrust=1.6)))                 # T/W 1.31
    assert "low_thrust" in {f["code"] for f in weak["findings"]}, weak["findings"]
    hot = tmp_path / "hot.parm"
    hot.write_text("ATC_RAT_RLL_P,0.6\nATC_RAT_RLL_I 0.6  # far too much\n")
    r = F.run(dict(design=quad(tmp_path), params_path=str(hot)))
    assert any(f["code"] == "rate_loop_unstable" and f["where"] == "roll" for f in r["findings"]), r["findings"]
    assert r["params"]["used"]["ATC_RAT_RLL_P"] == 0.6 and r["params"]["used"]["ATC_RAT_PIT_P"] == 0.135
    assert "spin" in F.run(dict(design=quad(tmp_path, spins=("ccw", "left", "cw", "cw"))))["error"]
    assert "mix" in F.run(dict(design=quad(tmp_path, extra=dict(mix=dict(roll=[0.5], pitch=[0.5], yaw=[0.5])))))["error"]
    assert "assembly" in F.run(dict(design=quad(tmp_path), assembly_dir=str(tmp_path / "nowhere")))["error"]
