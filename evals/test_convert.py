"""Rhino, ACIS and Inventor files to STEP with Highland's readers (scotty/convert). Fixtures: NIST's public test part,
small test shapes, and an .ipt built here from an ACIS file (customer files are never kept)."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from scotty.cad_convert import to_step

CASES = Path(__file__).parent / "cases" / "convert"
pytestmark = pytest.mark.skipif(not (shutil.which("node") and shutil.which("npm")), reason="Node.js is not installed")


@pytest.mark.parametrize("name, unit, faces, solids", [("nist-part01.sat", "m", 29, 1), ("fusion-box.sat", "mm", 6, 1),
                                                      ("plate-in.3dm", "in", 11, 1), ("bushing-mm.3dm", "mm", 8, 1)])
def test_to_step(tmp_path, name, unit, faces, solids):
    r = to_step(CASES / name, tmp_path / "out.step")
    assert "error" not in r, r
    assert (r["unit"], r["counts"]["faces"], r["counts"]["solids"], r["closed"]) == (unit, faces, solids, True)
    step = (tmp_path / "out.step").read_text(errors="replace")
    assert step.startswith("ISO-10303-21;") and "MANIFOLD_SOLID_BREP" in step
    assert re.search(r"SI_UNIT\(\.MILLI\.,\.METRE\.\)", step)              # written in millimetres, whatever came in


def test_an_inventor_part_is_its_acis_solid(tmp_path):
    ipt = tmp_path / "to220.ipt"
    subprocess.run(["node", str(CASES / "make_ipt.mjs"), str(CASES / "fusion-to220.sat"), str(ipt)], check=True)
    a, b = to_step(CASES / "fusion-to220.sat", tmp_path / "a.step"), to_step(ipt)
    assert a["counts"] == b["counts"] and b["counts"]["solids"] == 5 and Path(b["step"]) == ipt.with_suffix(".step")


def test_what_it_does_not_read(tmp_path):
    (tmp_path / "x.ipt").write_bytes(b"ISO-10303-21;")
    assert to_step(tmp_path / "x.ipt")["error"] == "it is not an Inventor part"
    assert "the converters read" in to_step(tmp_path / "x.dwg")["error"]
