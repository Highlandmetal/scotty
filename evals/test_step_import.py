"""import_step on made-up files built here with gmsh: a STEP assembly of two boxes and a cylinder with product names, a
STEP block written in metres, and an IGES of bare surfaces in inches. Never a real user's files."""
import json
import math
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from scotty import assemble, checks, server
from scotty.drop_sim import read_stl

needs_uv = pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not installed")
needs_blender = pytest.mark.skipif(assemble.find() is None, reason="Blender is not installed")
PLATE, LUG, PIN = 40 * 20 * 10, 10 * 10 * 5, math.pi * 5 ** 2 * 30
MAKE = """
import sys, gmsh
gmsh.initialize()
gmsh.option.setNumber("General.Terminal", 0)
occ = gmsh.model.occ
if sys.argv[1] == "asm":
    occ.addBox(0, 0, 0, 40, 20, 10); occ.addBox(0, 0, 10, 10, 10, 5); occ.addCylinder(20, 10, 10, 0, 0, 30, 5)
elif sys.argv[1] == "inch":
    occ.addBox(0, 0, 0, 2, 1, 0.5); occ.addCylinder(4, 0, 0, 0, 0, 1, 0.25)
else:
    occ.addBox(0, 0, 0, 0.03, 0.02, 0.005)
occ.synchronize()
gmsh.write(sys.argv[2])
"""


def make(tmp_path, kind):
    """gmsh writes its products as 'Open CASCADE STEP translator 7.8 1.n' in mm: rename them, or call the unit metres
    or inches."""
    (tmp_path / "make.py").write_text(MAKE)
    f = tmp_path / f"{kind}.{'igs' if kind == 'inch' else 'step'}"
    subprocess.run(["uv", "run", "--no-project", "--quiet", "--with", "gmsh==4.15.2", "python", "-I",
                    str(tmp_path / "make.py"), kind, str(f)], check=True, capture_output=True)
    t = f.read_text()
    if kind == "asm":
        for n, name in [("1.1", "Base Plate"), ("1.2", "Lug"), ("1.3", "Lug"), ("1", "Bracket")]:
            t = t.replace(f"'Open CASCADE STEP translator 7.8 {n}'", f"'{name}'")
    elif kind == "inch":                     # the global section's unit flag and name, its lines 72 columns wide
        g = next(x for x in t.splitlines() if x[72:73] == "G" and ",2,2HMM," in x)
        assert len(g[:72].rstrip()) <= 70, g
        t = t.replace(g, g[:72].rstrip().replace(",2,2HMM,", ",1,4HINCH,").ljust(72) + g[72:])
    else:
        assert "SI_UNIT(.MILLI.,.METRE.)" in t
        t = t.replace("SI_UNIT(.MILLI.,.METRE.)", "SI_UNIT($,.METRE.)")
    f.write_text(t)
    return f


def stl_volume(path):
    t = read_stl(path)
    return np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])).sum() / 6


@needs_uv
def test_an_assembly_becomes_a_design(tmp_path):
    mats = {"Lug": "304 stainless", "lug_2": "Ti-6Al-4V", "*": 2700}          # by STEP name, by id, the rest
    r = server.import_step(str(make(tmp_path, "asm")), str(tmp_path / "bracket"), mats)
    assert "error" not in r, r
    assert r["name"] == "Bracket" and r["failed"] == [], r
    ids = [p["id"] for p in r["parts"]]
    assert ids == ["base_plate", "lug", "lug_2"], ids                     # STEP order, unique ids from the names
    for p, v in zip(r["parts"], (PLATE, LUG, PIN)):
        assert abs(p["volume_mm3"] / v - 1) < 1e-6, p                     # the solid's exact volume
        assert abs(stl_volume(tmp_path / "bracket" / p["mesh"]) / v - 1) < 0.01, p   # and a closed STL that holds it
    assert r["box_mm"] == [[0, 0, 0], [40, 20, 40]], r["box_mm"]
    d = checks.load(tmp_path / "bracket" / "design.json")
    assert [p["mass_g"] for p in d["parts"]] == [round(PLATE * 2.7e-3, 3), round(LUG * 8e-3, 3), round(PIN * 4.43e-3, 3)]
    assert d["parts"][1]["material"] == "304 stainless" and "material" not in d["parts"][0], d
    found = server.check_design(str(tmp_path / "bracket" / "design.json"))["findings"]
    assert {f["code"] for f in found} <= {"not_held", "no_process", "no_requirements"}, found
    again = server.import_step(str(tmp_path / "asm.step"), str(tmp_path / "bracket"))
    assert "exists" in again["error"], again                              # the agent's edits are never overwritten


@needs_uv
def test_a_file_in_metres_comes_out_in_mm(tmp_path):
    r = server.import_step(str(make(tmp_path, "metre")))
    assert "error" not in r, r
    (p,) = r["parts"]
    assert r["box_mm"] == [[0, 0, 0], [30, 20, 5]] and abs(p["volume_mm3"] - 3000) < 1e-6, r
    assert abs(stl_volume(tmp_path / "metre" / p["mesh"]) - 3000) < 1e-6
    d = json.loads((tmp_path / "metre" / "design.json").read_text())
    assert "mass_g" not in d["parts"][0] and any("no mass" in n for n in r["notes"]), r


@needs_uv
def test_an_iges_of_surfaces_in_inches_is_sewn_into_solids_in_mm(tmp_path):
    r = server.import_step(str(make(tmp_path, "inch")))
    assert "error" not in r and r["failed"] == [], r
    assert [p["id"] for p in r["parts"]] == ["solid_1", "solid_2"], r     # IGES has no product names
    inch3 = 25.4 ** 3
    for p, v in zip(r["parts"], (2 * 1 * 0.5 * inch3, math.pi * 0.25 ** 2 * inch3)):
        assert abs(p["volume_mm3"] / v - 1) < 1e-4, p
        assert abs(stl_volume(tmp_path / "inch" / p["mesh"]) / v - 1) < 0.01, p
    assert r["box_mm"][1] == pytest.approx([4.25 * 25.4, 25.4, 25.4], abs=0.01), r["box_mm"]


def test_other_formats_are_sent_back_to_be_converted(tmp_path):
    (tmp_path / "part.dwg").write_bytes(b"made up")
    assert "convert it to STEP" in server.import_step(str(tmp_path / "part.dwg"))["error"]
    (tmp_path / "part.3dm").write_bytes(b"made up")
    assert "error" in server.import_step(str(tmp_path / "part.3dm"))


@needs_uv
@pytest.mark.skipif(not shutil.which("node"), reason="Node.js is not installed")
def test_a_rhino_file_in_inches(tmp_path):
    """A .3dm (Highland's plate-in test shape, in inches) through Highland's reader to STEP, then imported in mm."""
    src = tmp_path / "plate-in.3dm"
    shutil.copyfile(Path(__file__).parent / "cases" / "convert" / "plate-in.3dm", src)
    r = server.import_step(str(src))
    assert "error" not in r and r["failed"] == [] and len(r["parts"]) == 1, r
    assert (tmp_path / "plate-in.step").is_file()
    lo, hi = r["box_mm"]
    assert max(h - l for l, h in zip(lo, hi)) > 25.4, r["box_mm"]       # inches came out as millimetres


@needs_uv
@needs_blender
def test_the_import_assembles_in_blender(tmp_path):
    r = server.import_step(str(make(tmp_path, "asm")), str(tmp_path / "bracket"), 2700)
    res = server.assemble_in_blender(r["design"], render=False)
    assert "error" not in res, res
    assert set(res["parts"]) == {"base_plate", "lug", "lug_2"}, res
    assert res["parts"]["lug_2"]["lo"] == [15, 5, 10] and res["parts"]["lug_2"]["hi"] == [25, 15, 40], res["parts"]
    assert not {f["code"] for f in res["findings"]} & {"passes_through", "not_drawn"}, res["findings"]
    assert res["cg"]["mass_g"] == round((PLATE + LUG + PIN) * 2.7e-3, 1), res["cg"]
