"""Plane sim: the checks before a run, and (where ArduPilot's SITL arduplane is built) the real firmware flying
fixed_wing's synthetic 2 m trainer through every case. Synthetic designs only."""
import json
import os
import time

import pytest

from scotty import flight_sim as FS
from scotty import plane_sim as P
from test_fixed_wing import trainer

PACK = dict(series=3, capacity_mah=1300, cell="lipo", full_W=150)


def plane(tmp_path):
    """fixed_wing's trainer with a 35 % rudder on its fin."""
    d = trainer(tmp_path)
    j = json.loads(open(d).read())
    j["flight"]["surfaces"][2]["rudder"] = dict(chord_frac=0.35)
    open(d, "w").write(json.dumps(j))
    return d


def test_what_it_checks_before_flying(tmp_path):
    d = plane(tmp_path)
    fc = tmp_path / "fc.param"
    fc.write_text("SERVO1_FUNCTION 77\nARSPD_TYPE 1\nCOMPASS_DEV_ID 97539\nRLL_RATE_P 0.12\nTECS_SPDWEIGHT 1.5\n")
    p = P.plan(dict(design=d, params_path=str(fc)))
    assert p["job"]["left_out"] == ["ARSPD_TYPE", "COMPASS_DEV_ID", "SERVO1_FUNCTION"], p["job"]["left_out"]
    assert p["user"] == "RLL_RATE_P,0.12\nTECS_SPDWEIGHT,1.5\n"
    assert p["job"]["cases"] == ["takeoff", "wind", "rc_loss", "mission"]                 # battery only with a pack
    assert p["job"]["rudder"]["surface"] == 2 and not p["job"]["aileron"]["given"]
    assert "cases" in P.plan(dict(design=d, cases=["loop"]))["error"]
    assert "turbulence" in P.plan(dict(design=d, turbulence="gale"))["error"]
    assert "needs flight.pack" in P.plan(dict(design=d, cases=["battery"]))["error"]
    assert "full_W" in P.plan(dict(design=d, flight=dict(pack=dict(series=3, capacity_mah=1300))))["error"]
    p = P.plan(dict(design=d, flight=dict(pack=PACK)))
    assert "battery" in p["job"]["cases"] and "BATT_CAPACITY,1300" in p["user"]
    assert "thrust_N" in P.plan(dict(design=d, flight=dict(thrust_N=0)))["error"]           # fixed_wing's own checks


@pytest.mark.skipif(os.name == "nt" or not FS.built("plane"), reason="needs ArduPilot's SITL arduplane (the first plane_sim builds it)")
def test_the_firmware_flies_the_trainer_through_every_case(tmp_path):
    """ArduPlane 4.7.3 itself, on the 2 m trainer: thrown at 1.25 x stall it climbs to 50 m and loiters within a few
    metres of its circle and height, in calm air and in 5 m/s with light gusts; on a lost radio it returns and circles
    home; it flies an AUTO circuit twice; and on a pack taking off at 60 % its battery failsafe (3.75 V a cell resting,
    a quarter left) sends it home with charge to spare. A
    3.5 m/s lob, nose down, is too soft to start the motor (TKOFF_THR_MINACC): it stalls and hits the ground."""
    fs = tmp_path / "fs.parm"
    fs.write_text("BATT_LOW_VOLT,11.25\nBATT_FS_VOLTSRC,1\nBATT_FS_LOW_ACT,1\n")
    runs = dict(flights=P.start(dict(design=plane(tmp_path), run_dir=str(tmp_path / "run"))),
                battery=P.start(dict(design=plane(tmp_path), run_dir=str(tmp_path / "bat"), cases=["battery"], params_path=str(fs),
                                     flight=dict(pack=dict(PACK, charge=0.6)))),
                lob=P.start(dict(design=plane(tmp_path), run_dir=str(tmp_path / "lob"), cases=["takeoff"], launch_ms=3.5, launch_deg=-5,
                                 hold_s=10)))
    t0, res = time.time(), {}
    while len(res) < 3:
        for k, r in runs.items():
            assert r.get("status") == "started", r
            if k not in res and "findings" in (x := FS.status(r["run_dir"])):
                res[k] = x
            assert "error" not in x and time.time() - t0 < 900, x
        time.sleep(3)
    c = {o["case"]: o for k, x in res.items() if k != "lob" for o in x["cases"]}
    assert all(o["crash"] is None and o["stall_s"] == 0 and o["launch"]["lowest_m"] > 1.0 for o in c.values()), c
    for case, err in (("takeoff", 6), ("wind", 15)):
        lo = c[case]["loiter"]
        assert lo["track_err_max_m"] < err and lo["alt_err_max_m"] < err / 2, (case, lo)
    a = c["rc_loss"]["after_loss"]
    assert "RTL" in a["modes"] and a["dist_at_loss_m"] > 150 and a["circle_centre_from_home_m"] < 10, a
    ci = c["mission"]["circuit"]
    assert ci["laps"] == 2 and ci["xtrack_rms_m"] < 12 and ci["alt_err_max_m"] < 8, ci
    bt = c["battery"]["battery"]
    assert bt["minutes_to_low"] > 5 and "RTL" in bt["modes"] and bt["charge_left"] > 0.15, bt
    assert res["flights"]["findings"] == [] and res["battery"]["findings"] == [], res
    lob = {f["code"]: f for f in res["lob"]["findings"]}                    # too soft to start the motor, nose down
    assert set(lob) == {"crashed", "stalled"} and "never started" in lob["crashed"]["msg"], lob

@pytest.mark.skipif(os.name == "nt", reason="ArduPilot's SITL needs macOS or Linux")
def test_a_run_with_no_folder_named_gets_one_of_its_own(tmp_path, monkeypatch):
    """The usual call names no run_dir: plane_sim.start asks new_run for one (every other test here names its own)."""
    from scotty import cfd
    monkeypatch.setattr(FS, "built", lambda *a: True)
    monkeypatch.setattr(cfd, "new_run", lambda base, stem: (_ for _ in ()).throw(RuntimeError(f"folder for {stem}")))
    with pytest.raises(RuntimeError, match="folder for plane-"):
        P.start(dict(design=plane(tmp_path)))
