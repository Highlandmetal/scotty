"""Field parts (scotty/fields.py) through build_cad: the surface closes whatever the pattern, shapes hold their volume,
walls made by offset are the thickness asked, and a part that is a mesh is written without a STEP file. Shapes written
here only. The first run makes ~/.cache/scotty/cad with uv."""
import json
import math
import shutil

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

facts = dict(ball=[ball.closed(), ball.volume], bar=[bar.closed(), bar.volume],              grown=[grown.closed(), grown.volume], rough=[rough.closed(), rough.volume, len(rough.tris)],
             lattice=[lattice.closed(), lattice.volume], gap=F.gap(one, two), channels=len(F.pieces(F.union(one, two) < 0, k.h)),
             filled=filled, left=len(F.pieces(kept < 0, g.h)), table=hang(table), funnel=hang(funnel),
             brick=[brick.closed(), brick.volume, hang(F.box(g, (-5, -4, -3), (5, 4, 3)))])
parts = {"ball": ball, "lattice": lattice}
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


def test_a_field_part_is_a_mesh_with_no_step_file(built):
    r, out = built
    ball = next(p for p in r["parts"] if p["id"] == "ball")
    assert ball["step"] == "" and ball["triangles"] > 5000 and ball["size_mm"] == pytest.approx([16, 16, 16], abs=0.05)
    assert ball["mass_g"] == pytest.approx(ball["volume_mm3"] * 2670e-6, rel=1e-4)
    assert not list((out / "cad").glob("*.step")) and not (out / "shapes.step").exists()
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
