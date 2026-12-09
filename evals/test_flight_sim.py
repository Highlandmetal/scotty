"""Flight sim: the physics ArduPilot's SITL flies against, the checks before a run, and (where ArduPilot is built) the
real firmware flying a quad X through all three cases."""
import json
import math
import os
import time

import numpy as np
import pytest

from scotty import flight_sim as S
from test_flight import quad


def body(tmp_path, wind=None, **kw):
    p = S.plan(dict(design=quad(tmp_path, **kw)))
    assert "error" not in p, p
    b = S.Body(p["job"], wind or (lambda t: np.zeros(3)))
    b.pos[2], b.on_ground = -10.0, False                                  # 10 m up, the rotors at hover speed
    b.w[:] = math.sqrt(p["job"]["model"]["mass"] * S.G / 4)
    return b, p["job"]


def fly(b, pwm, s):
    for _ in range(int(s / 0.001)):
        b.step(pwm, 0.001)


def test_it_hangs_still_at_the_hover_throttle(tmp_path):
    """The throttle plan() works out for MOT_THST_HOVER holds the body still: the thrust curve, mix and mass agree."""
    b, job = body(tmp_path)
    fly(b, [1000 + 1000 * job["hover_throttle"]] * 4 + [1000] * 12, 2.0)
    assert np.abs(b.vel).max() < 0.05 and np.abs(b.om).max() < 1e-3, (b.vel, b.om)


def test_each_motor_turns_it_the_way_ardupilot_expects(tmp_path):
    """Outputs 1 and 2 spin counter-clockwise: faster, they yaw the body right. Outputs 2 and 3 are on the left: faster,
    they roll it right. 1 and 3 are in front: faster, they pitch it up."""
    h = None
    for up, axis in (((0, 1), 2), ((1, 2), 0), ((0, 2), 1)):
        b, job = body(tmp_path)
        h = 1000 + 1000 * job["hover_throttle"]
        fly(b, [h + (60 if i in up else -60) for i in range(4)] + [1000] * 12, 0.3)
        assert b.om[axis] > 0.05 and abs(b.om[axis]) > 5 * np.delete(np.abs(b.om), axis).max(), (up, b.om)


def test_a_spin_is_damped_by_the_air_through_the_rotors(tmp_path):
    b, job = body(tmp_path)
    b.om[2] = 10.0
    fly(b, [1000 + 1000 * job["hover_throttle"]] * 4 + [1000] * 12, 2.0)
    assert 0 < b.om[2] < 9.5, b.om


def test_dryden_gusts_have_their_strength():
    """Light turbulence at 10 m: sigma_w 0.77 m/s and sigma_u about 1.5 m/s (MIL-F-8785C), through the filters."""
    d = S.Dryden("light", 5.0, seed=3)
    u = np.array([d.step(0.01) for _ in range(200000)])
    sw = 0.1 * 15 * 0.5144
    su = sw / (0.177 + 0.000823 * 10 / 0.3048) ** 0.4
    assert abs(u[:, 0].std() / su - 1) < 0.2 and abs(u[:, 2].std() / sw - 1) < 0.2, u.std(0)
    w = S.wind_fn(5.0, "none", 90.0)(0.0)                                 # from the east: the air moves west
    assert np.allclose(w, [0, -5, 0], atol=1e-9)


def test_what_it_checks_before_flying(tmp_path):
    assert "motor order" in S.plan(dict(design=quad(tmp_path, spins=("ccw", "cw", "ccw", "cw"))))["error"]
    fc = tmp_path / "fc.param"
    fc.write_text("COMPASS_DEV_ID 97539\nINS_ACCOFFS_X 0.02\nINS_GYRO_FILTER 60\nSERVO5_FUNCTION 33\nSERVO1_FUNCTION 0\n"
                  "ATC_RAT_RLL_P 0.1\nSERIAL2_PROTOCOL 2\n")
    p = S.plan(dict(design=quad(tmp_path), params_path=str(fc)))
    assert p["job"]["left_out"] == ["COMPASS_DEV_ID", "INS_ACCOFFS_X", "SERIAL2_PROTOCOL"], p["job"]["left_out"]
    assert "INS_GYRO_FILTER,60" in p["parm"]["user"] and "ATC_RAT_RLL_P,0.1" in p["parm"]["user"]
    assert p["job"]["outputs"] == [4, 1, 2, 3]                            # motor 1 on output 5
    assert "FRAME_CLASS,1" in p["parm"]["defaults"] and "MOT_THST_HOVER,0.4" in p["parm"]["defaults"]
    five = [dict(at_mm=[100 * math.cos(a), 100 * math.sin(a), 10], spin="cw" if k % 2 else "ccw", thrust_N=5.0)
            for k, a in enumerate(np.arange(5) * 2 * math.pi / 5)]
    assert "no standard X frame" in S.plan(dict(design=quad(tmp_path), flight=dict(rotors=five)))["error"]
    assert "climb" in S.plan(dict(design=quad(tmp_path, thrust=1.3)))["error"]
    assert "turbulence" in S.plan(dict(design=quad(tmp_path), turbulence="gale"))["error"]


@pytest.mark.skipif(os.name == "nt" or not S.built(), reason="needs ArduPilot's SITL built (the first flight_sim builds it)")
def test_the_firmware_flies_a_quad_through_every_case(tmp_path):
    """ArduCopter 4.7.3 itself: holds within a metre in 5 m/s and light gusts, flies into the wind at Loiter's speed,
    returns and lands on a lost radio, and comes down on three motors (a quad can't fly on three)."""
    r = S.start(dict(design=quad(tmp_path), run_dir=str(tmp_path / "run"), hold_s=30))
    assert r.get("status") == "started", r
    t0 = time.time()
    while "cases" not in (res := S.status(r["run_dir"])) or "findings" not in res:
        assert "error" not in res and time.time() - t0 < 600, res
        time.sleep(3)
    c = {o["case"]: o for o in res["cases"]}
    assert c["wind"]["hold"]["pos_max_m"] < 1.0 and c["wind"]["crash"] is None, c["wind"]
    assert c["wind"]["forward"]["ground_speed_ms"] > 8, c["wind"]["forward"]
    a = c["rc_loss"]["after_loss"]
    assert "RTL" in a["modes"] and a["landed"] and a["dist_end_m"] < 2, a
    assert c["motor_out"]["crash"], c["motor_out"]
    assert res["findings"] == [] and any("three motors" in n for n in res["notes"]), res
    assert json.loads((tmp_path / "run" / "result.json").read_text())["findings"] == []
