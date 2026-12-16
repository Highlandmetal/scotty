"""Field parts (scotty/fields.py) through build_cad: the surface closes whatever the pattern, shapes hold their volume,
walls made by offset are the thickness asked, a mesh is thinned only as far as it was measured to hold, and a field part
is written as STL and 3MF, with a STEP of its outside when the script gives one. Shapes written here only. The first run makes ~/.cache/scotty/cad with uv."""
import json
import math
import shutil
import xml.etree.ElementTree as ET
import zipfile

import pytest

from scotty import server
from scotty.drop_sim import read_stl

pytestmark = pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not installed")

SHAPES = """
import fields as F
import numpy as np
g = F.Grid((-10,) * 3, (10,) * 3, 0.5)
ball = F.mesh(g, np.sqrt(g.x ** 2 + g.y ** 2 + g.z ** 2) - 8)
bar = F.mesh(g, F.cylinder(g, (-6, 0, 0), (6, 0, 0), 3))
brick = F.mesh(g, F.box(g, (-5, -4, -3), (5, 4, 3)))
grown = F.mesh(g, F.offset(F.box(g, (-5, -4, -3), (5, 4, 3), square=True), 1))       # square: 12 x 10 x 8
noise = np.random.default_rng(1).standard_normal(F.Grid((0,) * 3, (6,) * 3, 1.0).shape).astype("f4")
noise[[0, -1]] = noise[:, [0, -1]] = noise[:, :, [0, -1]] = 1                        # every corner pattern, shut in
rough = F.mesh(F.Grid((0,) * 3, (6,) * 3, 1.0), noise)

# a gyroid wall by offset, in a 12 mm cube of 6 mm cells
a, t = 6.0, 0.5
k = F.Grid((-6,) * 3, (6,) * 3, 0.25)
d = F.gyroid(k, a, band=1.0)
cube = F.box(k, (-6,) * 3, (6,) * 3)
one, two = F.intersect(t / 2 - d, cube), F.intersect(t / 2 + d, cube)                # the two channels, half a wall back each
wall = F.intersect(F.subtract(cube, one, two), cube)
lattice = F.mesh(k, wall)

# a pocket no port reaches is filled in
pocket = F.union(F.box(g, (-8, -2, -2), (-4, 2, 2)), F.box(g, (4, -2, -2), (8, 2, 2)))
kept, filled = F.joined(pocket, F.box(g, (-9, -1, -1), (-7, 1, 1)), g.h)

# printing: a table (a wide top on a thin post) hangs, a funnel that widens at 45 degrees does not
table = F.union(F.box(g, (-1, -1, -8), (1, 1, 0)), F.box(g, (-6, -6, 0), (6, 6, 2)))
funnel = F.intersect(*(F.halfspace(g, (0, 0, -8), n) for n in ((1, 0, -1), (-1, 0, -1), (0, 1, -1), (0, -1, -1))),
                     F.halfspace(g, (0, 0, 0), (0, 0, 1)))
hang = lambda f: float(F.unsupported(f < 0, g.h).sum()) * g.h ** 2

# thinned: the lattice keeps its surface; asked for what can't be held, the mesh comes back as it was
thin = F.lighter(k, wall, lattice)
same = F.lighter(k, wall, lattice, within=0.0, keep=(0.1,))
import build123d as bd
thin.outside = bd.Box(12, 12, 12)

# two corners a tenth of a micron apart are one to whoever reads the STL: the sliver between them goes, and it stays shut
v, t = [(0, 0, 0), (5, 0, 0), (5, 1e-4, 0), (0, 5, 0), (0, 0, 5)], [(0, 2, 1), (0, 3, 2), (0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4)]
tet = F._welded(v, t)
facts = dict(tet=[F.Mesh(v, t).closed(), tet.closed(), len(tet.verts), len(tet.tris), tet.volume], ball=[ball.closed(), ball.volume], bar=[bar.closed(), bar.volume],              grown=[grown.closed(), grown.volume], rough=[rough.closed(), rough.volume, len(rough.tris)],
             lattice=[lattice.closed(), lattice.volume], gap=F.gap(one, two), channels=len(F.pieces(F.union(one, two) < 0, k.h)),
             filled=filled, left=len(F.pieces(kept < 0, g.h)), table=hang(table), funnel=hang(funnel),
             thin=[thin.closed(), thin.volume, len(thin.tris), len(lattice.tris), thin.moved], same=same is lattice,
             brick=[brick.closed(), brick.volume, hang(F.box(g, (-5, -4, -3), (5, 4, 3)))])
parts = {"ball": ball, "lattice": thin}
"""


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("fields")
    (out / "shapes.py").write_text(SHAPES)
    r = server.build_cad(str(out / "shapes.py"), str(out / "out"), material="AlSi10Mg")
    r = r if isinstance(r, dict) else next(x for x in r if isinstance(x, dict))
    assert "error" not in r, r
    return r, out / "out"


def test_every_surface_closes_and_holds_its_volume(built):
    f = built[0]["facts"]
    assert all(f[k][0] for k in ("ball", "bar", "brick", "grown", "rough", "lattice")), f
    assert f["ball"][1] == pytest.approx(4 / 3 * math.pi * 8 ** 3, rel=0.005)
    assert f["bar"][1] == pytest.approx(math.pi * 9 * 12, rel=0.02)
    assert f["brick"][1] == pytest.approx(480, rel=0.03)             # a mesh bevels the edges by a voxel
    assert f["grown"][1] == pytest.approx(960, rel=0.03)             # grown 1 mm with its corners kept square
    assert f["rough"][2] > 1000 and f["rough"][1] > 0                # random signs: every ambiguous pattern is in it


def test_a_wall_made_by_offset_is_the_thickness_asked(built):
    f = built[0]["facts"]
    assert f["gap"] == pytest.approx(0.5, abs=0.005)                 # least metal between the two channels
    assert f["channels"] == 2                                        # and they never meet
    # the gyroid's area x the wall, less about 3 %: a saddle surface's wall holds a little less than area x thickness
    assert f["lattice"][1] == pytest.approx(0.97 * 3.0915 * 0.5 / 6 * 12 ** 3, rel=0.015)


def test_a_pocket_no_port_reaches_is_filled(built):
    f = built[0]["facts"]
    assert 3.5 ** 3 <= f["filled"] <= 4 ** 3 and f["left"] == 1     # the 4 mm pocket, counted by the grid points inside it


def test_metal_that_starts_in_mid_air_is_found(built):
    f = built[0]["facts"]
    assert f["brick"][2] == 0 and f["funnel"] == 0                   # on the plate; widening at 45 degrees
    assert 100 < f["table"] < 135                                    # a 12 mm top on a 2 mm post, less 1 mm of ledge round it


def test_a_mesh_is_thinned_only_as_far_as_it_is_measured_to_hold(built):
    f = built[0]["facts"]
    closed, volume, few, many, moved = f["thin"]
    assert closed and few < 0.7 * many and volume == pytest.approx(f["lattice"][1], rel=1e-3) and 0 < moved <= 0.03
    assert f["same"]                                                 # nothing passes: the full mesh, not a worse one
    assert f["tet"][:4] == [True, True, 4, 4] and f["tet"][4] == pytest.approx(125 / 6, rel=1e-3)


def test_the_3mf_is_the_same_part_as_the_stl(built):
    r, out = built
    for p in r["parts"]:
        with zipfile.ZipFile(out / p["mesh_3mf"]) as z:
            assert set(z.namelist()) == {"[Content_Types].xml", "_rels/.rels", "3D/3dmodel.model"}
            root = ET.fromstring(z.read("3D/3dmodel.model"))
        ns = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"
        assert root.get("unit") == "millimeter"
        v = [[float(x.get(a)) for a in "xyz"] for x in root.iter(ns + "vertex")]
        t = [[int(x.get(a)) for a in ("v1", "v2", "v3")] for x in root.iter(ns + "triangle")]
        tri = read_stl(str(out / p["stl"]))
        assert len(t) == len(tri) == p["triangles"] and len(v) < len(t)
        assert all(abs(v[i][c] - tri[n][k][c]) < 6e-4 for n in range(0, len(t), 97) for k, i in enumerate(t[n]) for c in range(3))
        assert min(min(x) for x in v) < 0                            # signs survive
        assert (out / p["mesh_3mf"]).stat().st_size < 0.4 * (out / p["stl"]).stat().st_size


def test_an_outside_solid_becomes_the_parts_step_and_its_mass_stays_the_meshs(built):
    r, out = built
    p = next(p for p in r["parts"] if p["id"] == "lattice")
    assert p["step"] == "cad/lattice.step" and (out / p["step"]).is_file()
    part = next(x for x in json.loads((out / "design.json").read_text())["parts"] if x["id"] == "lattice")
    assert part["form"] == "mesh" and part["cad"] == "cad/lattice.step" and part["mesh_3mf"] == "3mf/lattice.3mf"
    assert part["mass_g"] == pytest.approx(p["volume_mm3"] * 2670e-6, rel=1e-3) and part["mass_g"] < 0.5 * 12 ** 3 * 2670e-6
    assert any("outside only" in n for n in r["notes"])
    from scotty import machining
    assert machining.check_design(out / "design.json") == dict(parts={}, findings=[])     # a lattice is not machined
    d = server.make_drawing(str(out / "cad" / "lattice.step"), str(out / "design.json"))
    assert "error" not in d, d
    assert "Outside only: the inside is in the print file, lattice.3mf" in open(d["files"]["svg"]).read()


def test_a_field_part_with_no_outside_has_no_step_file(built):
    r, out = built
    ball = next(p for p in r["parts"] if p["id"] == "ball")
    assert ball["step"] == "" and ball["triangles"] > 5000 and ball["size_mm"] == pytest.approx([16, 16, 16], abs=0.05)
    assert ball["mass_g"] == pytest.approx(ball["volume_mm3"] * 2670e-6, rel=1e-4)
    assert not (out / "cad" / "ball.step").exists() and not (out / "shapes.step").exists()
    tri = read_stl(str(out / "stl" / "ball.stl"))
    assert len(tri) == ball["triangles"]
    part = next(p for p in json.loads((out / "design.json").read_text())["parts"] if p["id"] == "ball")
    assert part["form"] == "mesh" and "cad" not in part and part["mesh"] == "stl/ball.stl" and part["material"] == "AlSi10Mg"
    assert any("no STEP file" in n for n in r["notes"])


def test_an_open_or_inside_out_surface_is_refused(tmp_path):
    (tmp_path / "bad.py").write_text("import fields as F\nimport numpy as np\ng = F.Grid((-2,) * 3, (2,) * 3, 0.5)\n"
                                     "m = F.mesh(g, F.box(g, (-1,) * 3, (1,) * 3))\n"
                                     "parts = {'p': F.Mesh(m.verts, m.tris[:, ::-1])}\n")
    r = server.build_cad(str(tmp_path / "bad.py"), str(tmp_path / "out"))
    r = r if isinstance(r, dict) else next(x for x in r if isinstance(x, dict))
    assert "not a closed surface with its inside in" in r.get("error", ""), r
