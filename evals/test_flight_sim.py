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


def body(tmp_path, wind=None, pack=None, **kw):
    p = S.plan(dict(design=quad(tmp_path, **kw), flight=dict(pack=pack) if pack else None))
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


PACK = dict(series=4, capacity_mah=1300, cell="lipo", prop_mm=127)


def test_the_pack_sags_drains_and_feels_the_cold(tmp_path):
    """4S 1300 mAh LiPo: 16.8 V full; 1.3 A for an hour empties it; a cold pack sags more under the same current."""
    p = S.plan(dict(design=quad(tmp_path), flight=dict(pack=PACK)))["job"]["pack"]
    assert p["v_full"] == 16.8 and "BATT_CAPACITY" not in p
    warm, cold = S.Pack(p), S.Pack(dict(p, temp_c=-20.0))
    assert abs(warm.voltage(0.0, 0.0) - 16.8) < 1e-9
    assert warm.voltage(20.0, 0.0) < 16.8 - 20 * 0.62 * p["r_cell"] * 4 + 1e-9
    assert abs(cold.r() / warm.r() - 4) < 1e-6 and cold.voltage(20.0, 0.0) < warm.voltage(20.0, 0.0)
    for _ in range(3599):
        warm.voltage(1.3, 1.0)
    assert 0 < warm.soc < 0.002 and warm.temp > 25.0
    b, job = body(tmp_path, pack=PACK)
    fly(b, [1000 + 1000 * job["hover_throttle"]] * 4 + [1000] * 12, 1.0)
    assert 60 < b.volt * b.amps < 90 and b.volt < 16.8, (b.volt, b.amps)  # 4 x 17.6 W + 5 W: momentum theory, FM 0.55, 0.8
    assert "BATT_MONITOR,4" in S.plan(dict(design=quad(tmp_path), flight=dict(pack=PACK)))["parm"]["overlay"]
    assert "BATT_CAPACITY,1300" in S.plan(dict(design=quad(tmp_path), flight=dict(pack=PACK)))["parm"]["user"]
    assert "needs flight.pack" in S.plan(dict(design=quad(tmp_path), cases=["battery"]))["error"]
    assert "hover_W" in S.plan(dict(design=quad(tmp_path), flight=dict(pack=dict(series=4, capacity_mah=1300))))["error"]


@pytest.mark.skipif(os.name == "nt" or not S.built(), reason="needs ArduPilot's SITL built (the first flight_sim builds it)")
def test_the_firmware_flies_a_quad_through_every_case(tmp_path):
    """ArduCopter 4.7.3 itself: holds within a metre in 5 m/s and light gusts, flies into the wind at Loiter's speed,
    returns and lands on a lost radio, comes down on three motors (a quad can't fly on three), and on a pack taking off
    at 40 % its battery failsafe (3.7 V a cell) brings it home with charge left."""
    fs = tmp_path / "fs.parm"
    fs.write_text("BATT_LOW_VOLT,14.8\nBATT_CRT_VOLT,14.0\nBATT_FS_LOW_ACT,2\nBATT_FS_CRT_ACT,1\n")
    r = S.start(dict(design=quad(tmp_path), run_dir=str(tmp_path / "run"), hold_s=30, params_path=str(fs),
                     flight=dict(pack=dict(PACK, charge=0.4))))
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
    bt = c["battery"]["battery"]                                          # 3.7 V a cell: home with some left
    assert bt["minutes_to_low"] and "RTL" in bt["modes"] and bt["landed"] and bt["dist_end_m"] < 2, bt
    assert 0.05 < bt["charge_left"] < 0.3, bt
    assert res["findings"] == [] and any("three motors" in n for n in res["notes"]), res
    assert json.loads((tmp_path / "run" / "result.json").read_text())["findings"] == []


@pytest.mark.skipif(os.name == "nt" or not S.built(), reason="needs ArduPilot's SITL built (the first flight_sim builds it)")
def test_throw_mode_catches_a_good_throw_and_not_a_lob(tmp_path):
    """ArduCopter's Throw mode: 6 m/s at 45 deg from 1.5 m is caught well above the ground; 4 m/s at 30 deg is seen but
    falls too far for the motors to spool up in time (Highland's Scout found the same floor)."""
    runs = {v: S.start(dict(design=quad(tmp_path), cases=["throw"], throw_ms=v, throw_deg=d, run_dir=str(tmp_path / f"t{v}")))
            for v, d in ((6, 45), (4, 30))}
    t0, res = time.time(), {}
    while len(res) < 2:
        for v, r in runs.items():
            if v not in res and "findings" in (x := S.status(r["run_dir"])):
                res[v] = x
            assert "error" not in x and time.time() - t0 < 600, x
        time.sleep(3)
    good, lob = res[6]["cases"][0], res[4]["cases"][0]
    assert good["crash"] is None and good["throw"]["min_m"] > 1.0 and good["throw"]["height_held_s"], good
    assert any("throw detected" in m for _, m in good["texts"]) and res[6]["findings"] == []
    assert lob["crash"] and [f["code"] for f in res[4]["findings"]] == ["throw_failed"], res[4]



def test_status_never_reads_a_half_written_progress_file(tmp_path):
    """CI read progress.json mid-write (JSONDecodeError): the worker now writes it whole or not at all."""
    import threading
    (tmp_path / "c").mkdir()
    (tmp_path / "job.json").write_text(json.dumps(dict(cases=["c"], started=time.time())))
    S.put(tmp_path / "status.json", json.dumps(dict(pid=os.getpid(), stage="starting")))
    stop = threading.Event()

    def write():
        k = 0
        while not stop.is_set():
            S.put(tmp_path / "c" / "progress.json", json.dumps(dict(sim_s=k, pad="x" * 20000)))
            k += 1
    t = threading.Thread(target=write)
    t.start()
    try:
        for _ in range(300):
            assert "error" not in S.status(str(tmp_path))
    finally:
        stop.set()
        t.join()
    assert not list(tmp_path.rglob("*.tmp"))


def test_two_writers_of_one_status_file_dont_race(tmp_path):
    """The launcher writes 'starting' as the worker writes its first stage: each through its own tmp file."""
    import threading
    errors = []

    def write(who):
        try:
            for k in range(400):
                S.put(tmp_path / "status.json", json.dumps(dict(stage=f"{who} {k}")))
        except OSError as e:
            errors.append(e)
    ts = [threading.Thread(target=write, args=(w,)) for w in ("launcher", "worker")]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errors and json.loads((tmp_path / "status.json").read_bytes())["stage"].endswith("399")
    assert not list(tmp_path.glob("*.tmp"))


def test_a_run_that_just_finished_is_not_called_stopped(tmp_path):
    """status() looks for result.json, the worker writes it, says 'done' and exits, then status() reads 'done'."""
    import subprocess
    import sys
    from scotty import cfd
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()                                                                  # a pid that has ended
    assert cfd.gone(tmp_path, dict(pid=p.pid, stage="done"), "done") is None
    assert "stopped at 'meshing'" in cfd.gone(tmp_path, dict(pid=p.pid, stage="meshing"), "meshing")["error"]


def test_a_prebuilt_ardupilot_that_changed_is_never_run_and_the_pinned_commit_is_built(tmp_path, monkeypatch):
    """ArduPilot rebuilds a release's files in place (4.7.3's on 14 Dec 2026): the file is refused, the run goes on."""
    import subprocess
    from types import SimpleNamespace
    from scotty import flight_sim as FS
    ran = []

    def run(cmd, **kw):
        ran.append(cmd)
        if cmd[0] == "curl":
            open(cmd[cmd.index("-o") + 1], "wb").write(b"another build")
        if cmd[:2] == ["git", "clone"]:
            (FS.CACHE / "ardupilot").mkdir(parents=True)
            (FS.CACHE / "ardupilot" / "wscript").write_text("")
        return SimpleNamespace(returncode=0, stdout=FS.AP_COMMIT)
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(FS, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(FS, "built", lambda *a: None)
    monkeypatch.setattr(FS, "prebuilt_here", lambda: True)
    monkeypatch.setattr(FS.sys, "platform", "linux")
    monkeypatch.delenv("SCOTTY_ARDUPILOT", raising=False)
    monkeypatch.delenv("SCOTTY_OFFLINE", raising=False)
    tree = FS.build(tmp_path, "uv", "copter")
    assert tree == tmp_path / "cache" / "ardupilot" and (tree / "wscript").is_file()
    assert not any(str(c[0]).endswith("arducopter") for c in ran)        # the changed file never ran
    assert any(c[:2] == ["git", "clone"] for c in ran) and ran[-1][-5:] == ["waf", "configure", "--board", "sitl", "copter"]
    assert "building " + FS.AP_COMMIT[:12] in (tmp_path / "build.log").read_text()


def test_a_failed_ardupilot_build_says_why(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from scotty import flight_sim as FS
    tree = tmp_path / "ardupilot"
    tree.mkdir()
    (tree / "wscript").write_text("")

    def run(cmd, stdout=None, **kw):
        if cmd[-1] != "copter":
            return SimpleNamespace(returncode=0)
        stdout.write("[1/9] Compiling a.cpp\na.cpp:3:1: error: no such type\nBuild failed\n")
        stdout.flush()
        return SimpleNamespace(returncode=1)
    monkeypatch.setattr(FS.subprocess, "run", run)
    monkeypatch.setattr(FS.sys, "platform", "linux")
    monkeypatch.setenv("SCOTTY_ARDUPILOT", str(tree))
    monkeypatch.delenv("SCOTTY_OFFLINE", raising=False)
    with pytest.raises(RuntimeError, match=r"'waf configure --board sitl copter': a\.cpp:3:1: error: no such type"):
        FS.build(tmp_path, "uv", "copter")

@pytest.mark.skipif(os.name == "nt", reason="ArduPilot's SITL needs macOS or Linux")
def test_a_run_with_no_folder_named_gets_one_of_its_own(tmp_path, monkeypatch):
    """The usual call names no run_dir: flight_sim.start asks new_run for one (every other test here names its own)."""
    from scotty import cfd
    monkeypatch.setattr(S, "built", lambda *a: True)
    monkeypatch.setattr(cfd, "new_run", lambda base, stem: (_ for _ in ()).throw(RuntimeError(f"folder for {stem}")))
    with pytest.raises(RuntimeError, match="folder for "):
        S.start(dict(design=quad(tmp_path)))
