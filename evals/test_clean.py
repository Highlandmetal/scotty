"""The clean-design check on shapes small enough to know the answer to."""
import json
import math
import shutil
import struct

import pytest

from scotty import clean

pytestmark = pytest.mark.skipif(not shutil.which("uv"), reason="needs uv")


def stl(path, boxes):
    """Boxes (lo, hi) that only touch, as one mesh: their shared walls dropped, so it is one closed body."""
    quads = [(0, 2, 6, 4), (1, 5, 7, 3), (0, 4, 5, 1), (2, 3, 7, 6), (0, 1, 3, 2), (4, 6, 7, 5)]
    cut = [sorted({b[e][k] for b in boxes for e in (0, 1)}) for k in range(3)]
    cells = set()
    for i in range(len(cut[0]) - 1):
        for j in range(len(cut[1]) - 1):
            for k in range(len(cut[2]) - 1):
                m = [(cut[a][n] + cut[a][n + 1]) / 2 for a, n in enumerate((i, j, k))]
                if any(all(lo[a] < m[a] < hi[a] for a in range(3)) for lo, hi in boxes):
                    cells.add((i, j, k))
    tri = []
    for c in cells:
        p = [[cut[a][c[a] + (n >> a & 1)] for a in range(3)] for n in range(8)]
        for (a, s), q in zip(((0, -1), (0, 1), (1, -1), (1, 1), (2, -1), (2, 1)), quads):
            if tuple(v + (s if n == a else 0) for n, v in enumerate(c)) not in cells:
                tri += [(p[q[0]], p[q[1]], p[q[2]]), (p[q[0]], p[q[2]], p[q[3]])]
    path.write_bytes(b"\0" * 80 + struct.pack("<I", len(tri)) + b"".join(struct.pack("<12fH", 0, 0, 0, *a, *b, *c, 0) for a, b, c in tri))


def go(tmp_path, parts, **kw):
    for p in parts:
        stl(tmp_path / f"{p['id']}.stl", p.pop("boxes"))
        p["mesh"] = f"{p['id']}.stl"
    (tmp_path / "d.json").write_text(json.dumps(dict(parts=parts, **kw)))
    r = clean.run(dict(design=str(tmp_path / "d.json")))
    assert "error" not in r, r
    return r, {(f["code"], f["where"]) for f in r["findings"]}


BASE = dict(id="base", root=True, boxes=[((0, 0, 0), (40, 40, 5))])


def test_a_clean_stack_is_clean(tmp_path):
    r, f = go(tmp_path, [dict(BASE), dict(id="lid", boxes=[((5, 5, 5), (35, 35, 8))], held_by=[dict(to="base", how="bond", area_mm2=900)])], clean=dict(gap_mm=0.5))
    assert r["clean"] and not f, r
    assert r["least_joints"][0]["touches_mm2"] == pytest.approx(900, rel=0.05)


def test_clash_gap_short_open_and_loose(tmp_path):
    r, f = go(tmp_path, [
        dict(BASE),
        dict(id="sunk", boxes=[((2, 2, 3), (8, 8, 9))], held_by=[dict(to="base", how="screw")]),                       # 2 mm into the base
        dict(id="near", boxes=[((8.2, 2, 5), (12, 8, 9))], held_by=[dict(to="base", how="screw")]),                    # 0.2 off sunk
        dict(id="short", boxes=[((20, 2, 5), (24, 6, 9)), ((24, 2, 6), (36, 6, 9))], held_by=[dict(to="base", how="solder", area_mm2=64)]),   # 16 of its 64 mm2
        dict(id="open", boxes=[((20, 20, 5.4), (30, 30, 9))], held_by=[dict(to="base", how="screw")]),
        dict(id="loose", boxes=[((2, 30, 5), (8, 36, 9))])], clean=dict(gap_mm=0.5, gaps=[dict(parts=["short", "near"], mm=10, why="heat")]))
    assert f >= {("clash", "base+sunk"), ("gap_small", "sunk+near"), ("joint_short", "base+short"), ("joint_open", "base+open"),
                 ("held_by_nothing", "loose"), ("touch_unsaid", "base+loose"), ("gap_small", "near+short")}, f
    assert not any(c == "clash" and "open" in w for c, w in f) and not any(c == "locked_in" for c, _ in f), f


def test_what_comes_apart_and_what_is_locked(tmp_path):
    """A 1 mm tab snug in its slot comes out; a bar whose both ends are wider than its hole does not; two halves round a
    ball come apart together though neither the ball nor a half leaves the other alone along most ways."""
    plate = lambda i, z, hole: dict(id=i, boxes=[((0, 0, z), (hole[0], 20, z + 2)), ((hole[1], 0, z), (20, 20, z + 2)), ((hole[0], 0, z), (hole[1], hole[2], z + 2)), ((hole[0], hole[3], z), (hole[1], 20, z + 2))])
    r, f = go(tmp_path, [
        dict(plate("slotted", 0, (9, 10, 5, 15)), root=True), dict(id="tab", boxes=[((9, 5, 0), (10, 15, 12))], held_by=[dict(to="slotted", how="bond")]),
        dict(plate("holed", 40, (8, 12, 8, 12)), held_by=[dict(to="tab", how="bond")]),
        dict(id="bar", boxes=[((8.1, 8.1, 35), (11.9, 11.9, 47)), ((6, 6, 33), (14, 14, 35)), ((6, 6, 47), (14, 14, 49))], held_by=[dict(to="holed", how="screw")])])
    locked = [f["where"] for f in r["findings"] if f["code"] == "locked_in"]
    assert locked == ["holed+bar"], r
    r, f = go(tmp_path, [
        dict(id="low", root=True, boxes=[((0, 0, 0), (20, 20, 2)), ((0, 0, 2), (2, 20, 10)), ((18, 0, 2), (20, 20, 10)), ((2, 0, 2), (18, 2, 10)), ((2, 18, 2), (18, 20, 10))]),
        dict(id="inside", boxes=[((4, 4, 2), (16, 16, 18))], held_by=[dict(to="low", how="bond")]),
        dict(id="top", boxes=[((0, 0, 18), (20, 20, 20)), ((0, 0, 10), (2, 20, 18)), ((18, 0, 10), (20, 20, 18)), ((2, 0, 10), (18, 2, 18)), ((2, 18, 10), (18, 20, 18))], held_by=[dict(to="low", how="screw")])])
    assert not r["locked"], r


def test_what_is_not_known_is_said_not_passed(tmp_path):
    (tmp_path / "d.json").write_text(json.dumps(dict(parts=[dict(id="a", box=[10, 10, 10], root=True), dict(id="b"), dict(id="c", box=[4, 4, 4], pos=[0, 0, 7], held_by=[dict(to="a")])])))
    r = clean.run(dict(design=str(tmp_path / "d.json")))
    said = " ".join(f"{u['where']}: {u['what']}" for u in r["unknown"])
    assert not r["clean"] and "b: no shape" in said and "a+c: joined, but not how" in said and "no gap rule" in said, r


def test_round_parts_that_only_touch_do_not_clash(tmp_path):
    """A pin in its sleeve, both faceted the same: their long thin triangles touch all the way round, none is inside."""
    def tube(path, r0, r1, n=96, h=60.0):
        at = lambda r, k, z: (r * math.cos(2 * math.pi * k / n), r * math.sin(2 * math.pi * k / n), z)
        tri = []
        for k in range(n):
            for r, s in ((r1, 1), (r0, -1)) if r0 else ((r1, 1),):
                a, b, c, d = at(r, k, 0), at(r, k + 1, 0), at(r, k + 1, h), at(r, k, h)
                tri += [(a, b, c), (a, c, d)] if s > 0 else [(a, c, b), (a, d, c)]
            for z, s in ((h, 1), (0.0, -1)):
                a, b, c, d = at(r0, k, z), at(r1, k, z), at(r1, k + 1, z), at(r0, k + 1, z)
                cap = [(a, b, c)] + ([(a, c, d)] if r0 else [])
                tri += cap if s > 0 else [(p, r, q) for p, q, r in cap]
        path.write_bytes(b"\0" * 80 + struct.pack("<I", len(tri)) + b"".join(struct.pack("<12fH", 0, 0, 0, *a, *b, *c, 0) for a, b, c in tri))
    tube(tmp_path / "pin.stl", 0.0, 8.0)
    tube(tmp_path / "sleeve.stl", 8.0, 10.0)
    tube(tmp_path / "fat.stl", 7.5, 10.0)
    for other, codes in (("sleeve", set()), ("fat", {"clash"})):
        f = tmp_path / "d.json"
        f.write_text(json.dumps(dict(clean=dict(gap_mm=0.3), parts=[dict(id="pin", root=True, mesh="pin.stl"), dict(id="s", mesh=f"{other}.stl", held_by=[dict(to="pin", how="press")])])))
        r = clean.run(dict(design=str(f)))
        assert {x["code"] for x in r["findings"]} == codes and not r["unknown"], r
    assert abs(r["findings"][0]["size"] - 0.5) < 0.05


def test_a_part_with_its_own_path(tmp_path):
    """A block under a ledge comes out only by sliding right, then lifting: locked in straight lines, out along its path;
    a path into the wall is named."""
    case = dict(id="case", root=True, boxes=[((0, 0, 0), (30, 20, 2)), ((0, 0, 2), (2, 20, 20)), ((28, 0, 2), (30, 20, 20)),
                                             ((2, 0, 2), (28, 2, 20)), ((2, 18, 2), (28, 18.01, 20)), ((2, 18.01, 2), (28, 20, 20)),
                                             ((2, 2, 10), (14, 18, 12))])                        # the ledge over the block
    block = lambda path: dict(id="block", boxes=[((3, 3, 2), (11, 17, 9.8))], held_by=[dict(to="case", how="screw")], path=path)
    r, f = go(tmp_path, [dict(case), block(None)])
    assert ("locked_in", "case+block") in f, r
    r, f = go(tmp_path, [dict(case), block([dict(move=[14, 0, 0]), dict(move=[0, 0, 20])])])
    assert not r["locked"] and r["out_by_path"] == ["block"], r
    r, f = go(tmp_path, [dict(case), block([dict(move=[20, 0, 0])])])
    assert ("path_blocked", "block+case") in f and r["locked"], r
    r, f = go(tmp_path, [dict(case), block([dict(move=[12, 0, 0]), dict(turn=30, axis=[0, 1, 0], about=[11, 10, 2]), dict(move=[0, 0, 20])])])
    assert r["out_by_path"] == ["block"], r
    plate = dict(id="plate", boxes=[((11, 3, 2.5), (12, 17, 9.5))], held_by=[dict(to="block", how="screw")])
    r, f = go(tmp_path, [dict(case), block([dict(move=[14, 0, 0]), dict(move=[0, 0, 20])]), dict(plate)])
    assert ("path_blocked", "block+plate") in f, r                   # the plate in its way
    b = block([dict(move=[14, 0, 0]), dict(move=[0, 0, 20])])
    r, f = go(tmp_path, [dict(case), dict(b, path_with=["plate"]), dict(plate)])
    assert not r["locked"] and r["out_by_path"] == ["block", "plate"], r
