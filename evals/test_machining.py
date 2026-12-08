"""Highland's machining checks, run by Scotty on made-up parts. Needs Node, and OpenCascade's reader: from SCOTTY_OCCT,
the Highland site's copy beside this repo, or npm."""
import json
import os
import shutil
from pathlib import Path

import pytest

from scotty import machining

CASES = Path(__file__).parent / "cases" / "machining"
SITE = Path(__file__).resolve().parents[2] / "Highland"
if not os.environ.get("SCOTTY_OCCT") and (SITE / "vendor" / "occt-import-js-0.0.23.wasm").exists():
    os.environ["SCOTTY_OCCT"] = str(SITE / "vendor")
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs Node")


def test_the_site_checks_unchanged():
    if not (SITE / "cad-dfm.js").exists():
        pytest.skip("the Highland site is not beside Scotty")
    for f in ("cad-dfm.js", "cad-worker.js"):
        assert (SITE / f).read_bytes() == (machining.RUNNER.parent / f).read_bytes(), f"{f} differs from the site's: copy it again"


def test_thin_wall_fails():
    r = machining.check_model(CASES / "thin-wall.step", "Aluminum 6061 T6")
    assert r["dims_mm"] == [40, 30, 20]
    wall = next(f for f in r["findings"] if f["rule"] == "thin_wall")
    assert wall["level"] == "fail" and wall["value"] == 0.15 and "Thicken" in wall["fix"]


def test_angled_hole_found():
    r = machining.check_model(CASES / "angled-hole.step", "Aluminum 6061 T6")
    assert len(r["holes"]) == 1 and r["holes"][0]["d"] == 5 and r["setups"]["angled"] == 1
    assert r["summary"]["fail"] == 0


def test_on_a_design(tmp_path):
    for f in ("thin-wall.step", "angled-hole.step"):
        shutil.copy(CASES / f, tmp_path)
    (tmp_path / "design.json").write_text(json.dumps(dict(parts=[
        dict(id="cup", kind="made", material="6061", process="CNC", cad="thin-wall.step"),
        dict(id="block", kind="made", material="6061", process="CNC", cad="angled-hole.step"),
        dict(id="motor", kind="bought"),
        dict(id="frame", kind="made", cad="frame.stl")])))
    r = machining.check_design(tmp_path / "design.json")
    assert set(r["parts"]) == {"cup", "block"}
    assert any(f["code"] == "dfm_thin_wall" and f["level"] == "function" and f["where"] == "cup" for f in r["findings"])
    assert any(f["code"] == "dfm_unread" and f["where"] == "frame" and "STEP or IGES" in f["msg"] for f in r["findings"])
