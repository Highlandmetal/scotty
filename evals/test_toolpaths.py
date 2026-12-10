"""Tool paths on a made-up part built here with gmsh (a block with filleted top edges, a pocket with rounded corners,
through holes, a deep small hole and a blind hole with a drill point), the posts' dialects, and the z-map's sweep
against hand answers. Never a real user's files."""
import json
import math
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from scotty import cam_verify as cv, gcode, toolpaths

needs_uv = pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not installed")
MAKE = """
import sys, math, gmsh
gmsh.initialize()
gmsh.option.setNumber("General.Terminal", 0)
occ = gmsh.model.occ
b = occ.addBox(0, 0, 0, 70, 50, 20)
occ.synchronize()
occ.fillet([b], [c for _, c in gmsh.model.getEntitiesInBoundingBox(-1, -1, 19.99, 71, 51, 20.01, dim=1)], [3])
occ.synchronize()
vol = gmsh.model.getEntities(3)[0][1]
tools = [t for t in occ.extrude([(2, occ.addRectangle(20, 15, 12, 30, 20, roundedRadius=4))], 0, 0, 10) if t[0] == 3]
for x, y in ((8, 8), (62, 8), (8, 42), (62, 42)):
    tools.append((3, occ.addCylinder(x, y, -1, 0, 0, 22, 2.5)))
tools.append((3, occ.addCylinder(60, 25, -1, 0, 0, 22, 1.5)))
tools.append((3, occ.addCylinder(10, 25, 10, 0, 0, 11, 3)))
tools.append((3, occ.addCone(10, 25, 10, 0, 0, -3 / math.tan(math.radians(70)), 3, 0)))
occ.cut([(3, vol)], tools)
occ.synchronize()
gmsh.write(sys.argv[1])
"""


@pytest.fixture(scope="module")
def part(tmp_path_factory):
    d = tmp_path_factory.mktemp("cam")
    (d / "make.py").write_text(MAKE)
    subprocess.run(["uv", "run", "--no-project", "--quiet", "--with", "gmsh==4.15.2", "python", "-I", str(d / "make.py"),
                    str(d / "block.step")], check=True, capture_output=True)
    return d / "block.step"


@pytest.fixture(scope="module")
def result(part):
    return toolpaths.run(str(part), out_dir=str(part.parent / "out"), material="6061-T6", resolution_mm=0.1)


# ---------------------------------------------------------------------------------------------------- the z-map
def test_sweep_matches_the_hand_answer():
    """A ball's cut across a sloped move and a flat end mill's along one, against the tool placed point by point."""
    g = cv.Grid(-10, -10, 10, 10, 0.1)
    X, Y = np.meshgrid(g.xs, g.ys)
    for kind in ("ball", "flat"):
        t = dict(kind=kind, d=6)
        Z = cv.sweep(t, (-5, -2, 1.0), (5, 3, -2.0), X, Y, g.h)
        best = np.full(X.shape, np.inf)
        for s in np.linspace(0, 1, 2001):
            p = np.array([-5, -2, 1.0]) + s * np.array([10, 5, -3.0])
            best = np.minimum(best, p[2] + cv.profile(t, np.hypot(X - p[0], Y - p[1])))
        ok = np.isfinite(best)
        assert (np.isfinite(Z) == ok).mean() > 0.999
        both = ok & np.isfinite(Z)
        assert np.abs(Z[both] - best[both]).max() < 2e-3        # the point-by-point answer is the one that's off
        assert (Z[both] <= best[both] + 1e-9).all()


def test_gouge_and_holder_are_caught():
    g = cv.Grid(0, 0, 40, 40, 0.1)
    H = np.full((g.ny, g.nx), -10.0)
    st = cv.Stock(g, 0.0, -20.0, part_top=H, tol=0.01)
    t = dict(n=1, kind="flat", d=10, lcf=25, stick=8, holder_d=40)
    cv.run(st, gcode.parse("T1 M6\nG0 X20 Y20 Z5\nG1 Z-10.5 F500\nG0 Z5\n"), [t])
    gg = cv.gouges(st)
    assert gg["cells"] > 0 and abs(gg["max_mm"] - 0.5) < 1e-6
    assert any(e["code"] == "holder_hits_stock" for e in st.events)     # 10.5 deep on an 8 mm stick-out


def test_rapid_into_stock_is_caught():
    g = cv.Grid(0, 0, 20, 20, 0.1)
    st = cv.Stock(g, 0.0, -10.0)
    cv.run(st, gcode.parse("G0 X10 Y10 Z5\nG0 Z-2\n"), [dict(n=0, kind="flat", d=6, lcf=18, stick=30)])
    assert [e["code"] for e in st.events] == ["rapid_through_stock"]


# ---------------------------------------------------------------------------------------------------- the posts
PROG = dict(name="test", clear=5.0, header=["a header line"], tools=[
    dict(n=1, kind="flat", d=6, flutes=3, lcf=15, stick=25, desc="D6 3-flute end mill", s=10000, f=1500),
    dict(n=2, kind="drill", d=3, flutes=2, lcf=15, stick=30, desc="D3 drill", s=8000, f=400)],
    ops=[dict(name="Profile", tool=1, s=10000, coolant="flood", moves=[[0, 0, 0, 5, None], [0, 0, 0, 1, None], [1, 0, 0, -2, 750],
                                                                      [1, 10, 0, -2, 1500], [1, 10, 10.5, -2, 1500], [0, 10, 10.5, 5, None]]),
         dict(name="Peck", tool=2, s=8000, coolant="flood", cycle=dict(g=83, pts=[[5, 5], [15, 5]], r=2, z=-12, q=3, f=400))])


def test_posts_differ_as_their_controls_need():
    g, l, f = (gcode.emit(PROG, p) for p in ("grbl", "linuxcnc", "haas"))
    assert "M6" not in g and "M0" in g and "G83" not in g and "%" not in g and "M30" in g     # Grbl: no changer, no cycles
    assert "T2 M6" in l and "G43 H2" in l and "G98 G83" in l and "G64 P0.01" in l and "M2" in l
    assert f.startswith("%\nO01000") and "T2 M06" in f and "G43 H02" in f and "G91 G28 Z0." in f and "M30" in f
    assert re.search(r"X10\. ", f) and not re.search(r"X10 ", f)       # a Fanuc reads X10 as 10 microns: always a point
    assert all(c.isupper() or not c.isalpha() for c in re.findall(r"\(.*?\)", f)[0])
    assert all(ord(c) < 128 for c in g + l + f)


def test_posts_run_the_same_moves():
    """Read back, all three cut the same: the same feed moves to the same depths (Grbl's written-out pecks feed from
    R each time, so its pecks are compared by where they end)."""
    ends = {}
    for p in ("grbl", "linuxcnc", "fanuc"):
        m = gcode.parse(gcode.emit(PROG, p))
        ends[p] = sorted({tuple(round(v, 3) for v in x["to"]) for x in m if x["k"] == "feed"})
        assert min(x["to"][2] for x in m if x["k"] == "feed") == -12
        assert [x["tool"] for x in m if x["k"] == "feed"][-1] == 2
    assert ends["grbl"] == ends["linuxcnc"] == ends["fanuc"]


# ------------------------------------------------------------------------------------------------- the part
@needs_uv
def test_the_part(result):
    r = result
    assert "error" not in r, r.get("error")
    kinds = [o["name"].split(" D")[0] for o in r["ops"]]
    for k in ("Face the top", "Adaptive rough", "Finish walls", "Finish floors", "3D raster", "3D waterline", "Peck drill"):
        assert any(x.startswith(k) for x in kinds), (k, kinds)
    holes = sorted((h["d"], h["through"]) for h in r["holes"])
    assert holes == [(3.0, True), (5.0, True), (5.0, True), (5.0, True), (5.0, True), (6.0, False)]
    v = r["verification"]
    assert v["resolution_mm"] == 0.1
    assert v["gouges"]["cells"] == 0, v["gouges"]
    assert v["stock_left"]["over_allowance_mm2"] < 0.5, v["stock_left"]
    assert v["stock_left"]["p99_mm"] < toolpaths.ALLOW
    assert not [f for f in r["findings"] if f["level"] == "safety"], r["findings"]
    assert r["cycle"]["minutes"] > 1 and Path(r["preview"]).stat().st_size > 10000


@needs_uv
def test_gcode_parses_inside_the_stock(result):
    text = Path(result["gcode"]).read_text()
    m = gcode.parse(text, home_z=55)
    L, W, T = result["stock"]["size_mm"]
    feeds = [x for x in m if x["k"] == "feed"]
    assert len(feeds) > 1000 and sum(x["k"] == "tool" for x in m) == len(result["tools"])
    xyz = np.array([x["to"] for x in feeds])
    R = max(t["d"] for t in result["tools"]) / 2
    assert xyz[:, 0].min() > -R - 2.01 and xyz[:, 0].max() < L + R + 2.01      # within the stock and a tool's clearance
    assert xyz[:, 1].min() > -R - 2.01 and xyz[:, 1].max() < W + R + 2.01
    assert xyz[:, 2].max() <= 5 and xyz[:, 2].min() > -T
    assert all(abs(x["to"][2] - 5) < 1e-9 or x["to"][2] >= 55 - 1e-9 for x in m if x["k"] == "rapid"
               and (x["to"][0], x["to"][1]) != (x["frm"][0], x["frm"][1]) and x["to"][2] > 0)
    assert re.search(r"G83 X.* Q", text)


@needs_uv
def test_true_to_the_drawn_part(result):
    """Against the part as drawn, not its mesh: the ball stays off the true r3 fillet along the front top edge (a mesh
    that spanned the fillet with one chord made it a chamfer, cut up to 0.88 mm into the fillet), and the blind hole
    is drilled to its point's tip (read off a grid cell, it stopped 0.026 mm short)."""
    assert result["stock"]["model_origin"] == [-3.0, -3.0, 21.0]           # the fillet's axis: y 6, z -4 in the stock
    m = gcode.parse(Path(result["gcode"]).read_text(), home_z=55)
    ball = next(t["n"] for t in result["tools"] if t["kind"] == "ball")
    near = [x["to"] for x in m if x["k"] == "feed" and x["tool"] == ball and 6 <= x["to"][0] <= 70 and 3 < x["to"][1] < 6]
    assert len(near) > 20
    assert min(math.hypot(y - 6, z + 3 + 4) for _, y, z in near) > 6 - 0.01
    assert re.search(r"G81 X13\. Y28\. Z-12\.09[12]", Path(result["gcode"]).read_text())


@needs_uv
def test_a_bad_tool_is_found(part):
    """A finishing end mill held 4 mm out (its holder can't reach the pocket's floor) and a roughing one 80 mm out."""
    r = toolpaths.run(str(part), out_dir=str(part.parent / "bad"), material="6061", resolution_mm=0.2,
                      tools=[dict(use="finish", d=6, stick=4), dict(use="rough", d=12, stick=110)])
    codes = {(f["code"], f["level"]) for f in r["findings"]}
    assert ("holder_hits_stock", "safety") in codes, r["findings"]
    assert ("long_stick_out", "function") in codes
