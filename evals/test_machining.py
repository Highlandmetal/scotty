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


def test_a_radius_cut_from_the_side_is_judged_by_its_depth_there():
    """An open I section, 50 x 50 x 300 with R2.5 along its web, and a slot 8 wide and 60 deep with R1 along its floor: a
    cutter comes down the web's or the floor's normal. A closed pocket's upright R2 corners, 60 deep, have no such way in."""
    corner = {c: next(f for f in machining.check_model(CASES / f"{c}.step", "Aluminum 6061 T6")["findings"] if f["rule"] == "corner_radius")
              for c in ("i-section", "i-section-turned", "deep-slot", "deep-corner")}
    assert corner["i-section"]["level"] == corner["i-section-turned"]["level"] == "pass", corner     # 22.5 deep, not 300
    assert corner["deep-slot"]["level"] == "warn" and "at 60 mm deep" in corner["deep-slot"]["title"], corner  # 60 / 8, not 200
    assert corner["deep-corner"]["level"] == "fail" and "at 60 mm deep" in corner["deep-corner"]["title"], corner


def test_a_channel_is_milled_from_its_open_side(tmp_path):
    """A 300 mm channel, 14 wide and 13 deep, closed by a block at each end: not a pocket 290 mm deep. Closed all round, it is."""
    from scotty import cad
    for name, open_ in (("channel", True), ("well", False)):
        (tmp_path / f"{name}.py").write_text("from build123d import *\nb = Box(34, 33, 300)\n"
                                             + ("b = b - Pos(0, 10.5, 0) * Box(14, 13, 280) - Pos(0, -10.5, 0) * Box(14, 13, 280)" if open_ else "b = b - Pos(0, 0, 10) * Box(14, 13, 300)")
                                             + "\nparts = {'p': b}\n")
        b = cad.build(str(tmp_path / f"{name}.py"), str(tmp_path / name), {}, "7075-T6")
        rules = {f["rule"]: f["level"] for f in machining.check_model(tmp_path / name / b["parts"][0]["step"], "7075-T6")["findings"]}
        assert ("pocket_depth" in rules) is not open_, (name, rules)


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
