"""The Blender assembly on made-up boxes: one floats, one passes through the plate, one bond does not meet."""
import json

import pytest

from scotty import server

BOX = [(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1), (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4),
       (1, 5, 7), (1, 7, 3)]


def box_stl(path, lo, hi):
    v = [(x, y, z) for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
    rows = ["solid b"]
    for t in BOX:
        rows += ["facet normal 0 0 0", "outer loop"] + ["vertex %g %g %g" % v[i] for i in t] + ["endloop", "endfacet"]
    path.write_text("\n".join(rows + ["endsolid b"]))


@pytest.mark.skipif(server.find_blender() is None, reason="Blender is not installed")
def test_assembly_finds_floating_clash_and_open_bond(tmp_path):
    shapes = dict(plate=((0, 0, 0), (100, 60, 2)), block=((10, 10, 2), (30, 30, 12)), rod=((60, 28, -10), (64, 32, 20)),
                  lost=((40, 10, 30), (50, 20, 40)), lid=((70, 5, 7), (90, 25, 9)))
    for k, (lo, hi) in shapes.items():
        box_stl(tmp_path / f"{k}.stl", lo, hi)
    held = lambda: [dict(to="plate", how="bond")]
    design = dict(parts=[dict(id="plate", mesh="plate.stl", root=True),
                         dict(id="block", mesh="block.stl", held_by=held()),
                         dict(id="rod", mesh="rod.stl", held_by=held()),
                         dict(id="lost", mesh="lost.stl"),
                         dict(id="lid", mesh="lid.stl", held_by=held()),
                         dict(id="ghost")])
    (tmp_path / "design.json").write_text(json.dumps(design))
    r = server.assemble_in_blender(str(tmp_path / "design.json"))
    assert "error" not in r, r
    got = {(f["code"], f["where"]) for f in r["findings"]}
    assert got == {("passes_through", "plate+rod"), ("floating", "lost"), ("floating", "lid"), ("bond_open", "lid"),
                   ("nothing_to_mount_on", "lost"), ("nothing_to_mount_on", "lid"), ("not_drawn", "ghost")}, got
    assert [s["touches"] for s in r["steps"]][:2] == [[], ["plate"]]
    assert len(r["images"]) == 2 and all((tmp_path / "assembly" / n).stat().st_size > 5000
                                         for n in ("outside.png", "exploded.png"))
