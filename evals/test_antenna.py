"""antenna: a half-wave dipole in free space against theory (73 ohm, 2.15 dBi), and the same dipole sealed in a carbon
box, which must cost it the horizon. Skips without openEMS (python -m scotty.antenna setup)."""
import json
import os
import time

import pytest

from scotty import antenna

pytestmark = pytest.mark.skipif(not antenna.openems_python(), reason="openEMS not installed")


def run(tmp_path, parts):
    os.environ.setdefault("SCOTTY_CORES", str(max(2, (os.cpu_count() or 4) // 2)))   # not the busy-machine share
    (tmp_path / "design.json").write_text(json.dumps(dict(name="t", parts=parts)))
    r = antenna.start(dict(design=str(tmp_path / "design.json"), where="local", run_dir=str(tmp_path / "run")))
    assert "error" not in r, r
    for _ in range(1800):
        s = antenna.status(r["run_dir"])
        if "antennas" in s or "error" in s:
            return s
        time.sleep(1)
    raise TimeoutError(s)


def radio(f=5800):
    return dict(id="vtx", kind="bought", antenna=dict(freq_MHz=f, at=[0, 0, 0], axis="z"))


def test_free_dipole(tmp_path):
    s = run(tmp_path, [radio()])
    fr = s["antennas"]["vtx"]["free"]
    assert abs(fr["f_res_MHz"] - 5800) / 5800 < 0.05, fr
    assert 55 < fr["Zin_ohm"][0] < 95, fr
    assert 1.8 < fr["Dmax_dBi"] < 2.5, fr
    assert fr["eta_rad"] > 0.95, fr
    assert abs(s["antennas"]["vtx"]["horizon_loss_dB"]) < 0.3 and not s["findings"], s


def test_carbon_box(tmp_path):
    w, t = 40.0, 1.0                                       # a closed 40 mm cube of 1 mm carbon round the dipole
    walls = []
    for k in range(3):
        for s in (-1, 1):
            box, pos = [w, w, w], [0, 0, 0]
            box[k], pos[k] = t, s * (w - t) / 2
            walls.append(dict(id=f"wall{k}{s}", material="1 mm carbon plate", box=box, pos=pos))
    s = run(tmp_path, [radio(), *walls, dict(id="lid", material="unobtainium", box=[5, 5, 5], pos=[60, 0, 0])])
    a = s["antennas"]["vtx"]
    assert a["horizon_loss_dB"] > 10, a
    assert any(f["id"] == "vtx_horizon" and f["severity"] == "function" for f in s["findings"]), s["findings"]
    assert any("lid" in n for n in s["notes"])
