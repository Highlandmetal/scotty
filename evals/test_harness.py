"""route_wires on a made-up box: two boards either side of a wall with one hole in it, a hot pipe, and wires drawn the way
they come out when nobody works them out: straight through the wall, through each other, hanging, ending askew."""
import json
import math
import shutil

import pytest

from scotty import harness

pytestmark = pytest.mark.skipif(not shutil.which("uv"), reason="uv fetches scikit-image")


def box(i, size, pos, **k):
    return dict(id=i, kind="made", box=size, pos=pos, **k)


def design():
    wall = [box("wall_low", [4, 120, 30], [100, 0, 15]), box("wall_top", [4, 120, 30], [100, 0, 65]),
            box("wall_l", [4, 50, 20], [100, -35, 40]), box("wall_r", [4, 50, 20], [100, 35, 40])]      # a 20 x 20 hole at z 40
    pin = lambda x, y, d: dict(kind="contact", at=[x, y, 12], dir=[d, 0, 0])
    lead = lambda i, y, **k: dict(id=i, pts=[[21, y, 12], [179, -y, 12]], **{"from": f"a.{i}", "to": f"b.{i}"}, **k)
    sig = dict(cores=[dict(wire="ul1061_28", n=4, colour=["red", "black", "yellow", "green"])], plugs={"from": "jst_gh", "to": "jst_gh"})
    ys = dict(s1=12, s2=0, pwr=-12)
    return dict(name="two boards and a wall", requirements={"for": "a made-up test"},
                parts=[box("floor", [240, 120, 2], [100, 0, -1], root=True), *wall, box("pipe", [160, 8, 8], [100, 50, 50], hot_c=400),
                       box("a", [20, 50, 16], [10, 0, 8]), box("b", [20, 50, 16], [190, 0, 8])],
                devices={"a": dict(needs=[], pins={k: pin(20, y, 1) for k, y in ys.items()}), "b": dict(needs=[], pins={k: pin(180, -y, -1) for k, y in ys.items()})},
                leads=[lead("s1", 12, **sig), lead("s2", 0, **sig),
                       lead("pwr", -12, cores=[dict(wire="silicone_20", n=2, colour=["red", "black"])], plugs={"from": "solder", "to": "solder"})])


@pytest.fixture(scope="module")
def routed(tmp_path_factory):
    f = tmp_path_factory.mktemp("wall") / "design.json"
    f.write_text(json.dumps(design()))
    r = harness.wires(str(f), picture=False)
    assert "error" not in r, r
    return r, json.loads(open(r["design"]).read()), json.loads(open(r["harness"]).read()), f


def test_the_wires_go_through_the_hole(routed):
    r, d, _, _ = routed
    assert r["before"]["by_check"]["in_part"] == 3 and r["before"]["by_check"]["hangs"] == 3
    assert r["after"]["routing_faults"] == 0 and r["better_pct"] == 100, r["faults"]
    for l in d["leads"]:
        at = min(l["pts"], key=lambda p: abs(p[0] - 100))
        assert abs(at[1]) < 10 and 30 < at[2] < 50, l["id"]


def test_ties_stand_on_a_part_and_hold_every_span(routed):
    _, d, _, _ = routed
    parts = {p["id"] for p in d["parts"]}
    for l in d["leads"]:
        assert l["tied"] and all(t.get("shared_with") or t["host"] in parts for t in l["tied"])
        for t in l["tied"]:                                      # a mount stands beside its wire, never ahead of it
            if t.get("foot"):
                v = [a - b for a, b in zip(t["foot"], t["at"])]
                assert abs(sum(a * b for a, b in zip(v, t["dir"]))) < 0.55 * math.hypot(*v), t


def test_the_harness_is_its_real_conductors(routed):
    _, d, h, _ = routed
    n = {l["id"]: len(l["conductors"]) for l in h["leads"]}
    assert n == dict(s1=4, s2=4, pwr=2)
    s1 = next(l for l in h["leads"] if l["id"] == "s1")
    ends = [c["pts"][0] for c in s1["conductors"]]               # fanned out at the plug's 1.25 mm pitch
    assert all(abs(math.dist(a, b) - 1.25) < 0.05 for a, b in zip(ends, ends[1:]))
    assert len([q for q in h["plugs"] if q["type"] == "jst_gh"]) == 4


def test_check_design_agrees(routed):
    from scotty import checks
    said = [f for f in checks.wiring(routed[1]) + checks.crossings(routed[1]) if f["code"] not in ("pin_shared",)]
    assert not said, said


def test_the_design_is_not_touched(routed):
    assert json.loads(routed[3].read_text()) == design()


def test_no_way_through_names_the_wall(tmp_path):
    d = design()
    d["parts"] += [box("plug_in_hole", [4, 20, 20], [100, 0, 40]), box("shut_a", [2, 120, 60], [100, 0, 108])]
    d["parts"][0]["box"] = [240, 400, 2]
    for s, y in (("n", 130), ("s", -130)):
        d["parts"].append(box(f"wing_{s}", [4, 140, 140], [100, y, 70]))
    d["leads"] = d["leads"][1:2]
    (f := tmp_path / "design.json").write_text(json.dumps(d))
    r = harness.wires(str(f), picture=False)
    assert r["faults"]["s2"]["in_part"] > 0 and r["notes"]["s2"]["how"] == "through" and r["notes"]["s2"]["blocked_by"]


def test_packing():
    from scotty import harness3d as H
    assert H.pack([1.0])[1] == 1.0
    assert abs(H.pack([1.0] * 2)[1] - 2.0) < 0.03
    assert abs(H.pack([1.0] * 7)[1] - 3.0) < 0.12                # one in the middle, six round it


def test_inside_counts_a_ball_with_a_hole_and_points_far_off():
    """The points are sorted into cells first: the answer must not change where a triangle or the points span many."""
    import numpy as np
    from scotty import harness
    u, v = np.meshgrid(np.linspace(0, np.pi, 41), np.linspace(0, 2 * np.pi, 81), indexing="ij")
    p = np.stack([np.sin(u) * np.cos(v), np.sin(u) * np.sin(v), np.cos(u)], -1)
    ball = np.concatenate([np.stack([p[:-1, :-1], p[1:, :-1], p[1:, 1:]], -2).reshape(-1, 3, 3), np.stack([p[:-1, :-1], p[1:, 1:], p[:-1, 1:]], -2).reshape(-1, 3, 3)])
    tris = np.concatenate([ball * 10, ball * 4])
    q = np.random.default_rng(0).uniform(-12, 12, (20000, 3))
    r = np.linalg.norm(q, axis=1)
    sure = (np.abs(r - 10) > 0.05) & (np.abs(r - 4) > 0.05)
    assert (harness.inside(tris, q)[sure] == ((r < 10) & (r > 4))[sure]).all()
    assert list(harness.inside(tris, np.array([[7.0, 0, 0], [1e5, 1e5, 0], [0, 0, 0]]))) == [True, False, False]
    assert not harness.inside(tris, np.zeros((0, 3))).any()
