"""design_heat_pipes and grow_heat_spreader: the carrying law against a maker's measured curves, contact measured off the
surfaces, a pipe that finds its way round a wall, and a grown cap that keeps its gap and is judged fairly."""
import json
import math
import shutil
import subprocess
from pathlib import Path

import pytest

from scotty import heat_grow, heat_pipe, server

needs_uv = pytest.mark.skipif(not shutil.which("uv"), reason="uv fetches scipy")
# Meyer 2016 fig. 4, read off the figure: attitude (degrees, + the source below) -> W
READ = {(8, "standard"): {30: 99, 10: 79, -10: 58, -30: 37, -50: 20}, (8, "gravity"): {30: 46, 10: 41, -10: 37, -30: 32, -50: 27},
        (6, "standard"): {30: 45, 10: 35, -10: 26, -30: 17, -50: 9}}


@pytest.mark.parametrize("pipe", READ)
def test_what_a_pipe_carries_follows_the_makers_curves(pipe):
    for deg, w in READ[pipe].items():
        assert heat_pipe.carries(*pipe, -150 * math.sin(math.radians(deg)), 105) == pytest.approx(w, abs=1.5)


def test_a_pipe_past_its_lift_carries_nothing_and_flattening_keeps_its_wall():
    assert heat_pipe.carries(8, "gravity", 260, 200) == 0
    assert [round(heat_pipe.width(d, t), 2) for d, t in ((3, 2), (6, 2), (8, 2.5))] == [3.57, 8.28, 11.14]      # his table 1


def box(i, size, pos, **k):
    return dict(id=i, kind="made", box=size, pos=pos, **k)


def pipe(**k):
    """A chip at x 0 and a sink's face at x 150, 40 mm higher."""
    return dict(dict(id="hp", heat_W=8.0, d_mm=8, wick="gravity",
                     hot=dict(at=[0, 0, 0], normal=[0, 0, 1], along=[1, 0, 0], source_mm=[16, 14], length_mm=40, plate_mm=2, flat_mm=4, slide_mm=[-12, 12], pad=dict(t=0.5, k=3.5)),
                     cold=dict(at=[150, 0, 40], normal=[0, 0, 1], along=[1, 0, 0], length_mm=40, plate_mm=1.5, flat_mm=4, slide_mm=[-12, 12])), **k)


LEVEL, NOSE_UP = dict(name="level", sink_c=50, up=[0, 0, 1]), dict(name="nose up", sink_c=50, up=[-1, 0, 0])


@pytest.fixture
def design(tmp_path):
    f = tmp_path / "design.json"
    f.write_text(json.dumps(dict(name="a chip and a sink", parts=[box("chip", [16, 14, 2], [0, 0, -1]), box("post", [8, 10, 60], [75, 0, 20])])))
    return f


@needs_uv
def test_a_pipe_goes_round_the_post_and_its_contact_is_its_own(design, tmp_path):
    r = server.design_heat_pipes(str(design), [pipe()], [LEVEL, NOSE_UP], out_dir=str(tmp_path / "out"))
    p = r["pipes"][0]
    assert not r["findings"] and p["room_mm"] >= 1 and p["bend_radius_mm"] >= 24, r
    assert min(abs(y) for x, y, z in p["pts"] if abs(x - 75) < 4) > 5 + 4 + 0.9            # clear of the post's side by the gap
    lift = {c["case"]: c["usable_W"] for c in p["cases"]}
    assert lift["nose up"] < 0.6 * lift["level"]
    # drawn back into the design on a plate it only crosses at one end: it is held to what it touches
    d = json.loads(design.read_text())
    d["parts"] += [dict(id="heat_pipe", kind="bought", mesh="out/hp.stl", held_by=[dict(to="plate", how="solder")]),
                   box("plate", [20, 40, 2], [p["pts"][0][0] + 10, p["pts"][0][1], 1.5])]        # its top at 2.5, the pipe's underside
    design.write_text(json.dumps(d))
    m = server.design_heat_pipes(str(design), measure=["heat_pipe"])["measured"][0]["touches"][0]
    assert m["along_mm"] == pytest.approx(20, abs=1) and m["touch_mm2"] == pytest.approx(20 * (heat_pipe.width(8, 4) - 4), rel=0.25)      # its flat, 20 mm of it
    c = p["pts"]                                                       # its ends lie flat for all their length: no bend starts in them
    for end, n in ((c, 12), (c[::-1], 12)):
        a, b = ([end[k + 1][m] - end[k][m] for m in range(3)] for k in (0, n))
        assert sum(x * y for x, y in zip(a, b)) / math.hypot(*a) / math.hypot(*b) > 0.99999


@needs_uv
def test_too_little_is_said_and_so_is_what_is_in_the_way(design):
    r = server.design_heat_pipes(str(design), [pipe(d_mm=6, wick="standard")], [NOSE_UP])
    assert r["findings"][0]["code"] == "too_much_heat"
    shut = json.loads(design.read_text())
    shut["parts"].append(box("wall", [4, 200, 200], [75, 0, 20]))
    design.write_text(json.dumps(shut))
    r = server.design_heat_pipes(str(design), [pipe()], [LEVEL])
    assert r["findings"][0]["code"] == "no_way" and "wall" in r["findings"][0]["msg"]
    assert "cases" in server.design_heat_pipes(str(design), [pipe()])["error"]


@needs_uv
def test_the_heat_sums_match_a_bar_worked_by_hand():
    code = """
import sys, numpy as np
sys.path.insert(0, %r)
from heat_grow import Block
n, h = (40, 4, 4), 1.0
q, g, room = np.zeros(n), np.zeros(n), np.ones(n, bool)
q[0] = 10 / 16; g[-1] = 5000 * 1e-6
b = Block(room, room & False, q, g, h, 160.0)
T, rise, *_ = b.solve(np.ones(b.n))
print(rise)
""" % str(Path(heat_grow.__file__).parent)
    r = subprocess.run(["uv", "run", "--no-project", "--quiet", "--python", "3.12"] + [a for k in heat_grow.PKGS for a in ("--with", k)] + ["python", "-c", code],
                       capture_output=True, text=True, timeout=600)
    by_hand = 10 * (0.0395 / (160 * 16e-6) + 1 / (5000 * 16e-6))      # the first cube's middle to the far end, then the film
    assert float(r.stdout) == pytest.approx(by_hand, rel=0.01), r.stderr


@needs_uv
def test_a_grown_cap_keeps_its_gap_and_is_set_against_an_ordinary_block(design, tmp_path):
    from scotty.drop_sim import read_stl
    server.design_heat_pipes(str(design), [pipe()], [LEVEL], out_dir=str(tmp_path / "out"))
    d = json.loads(design.read_text())
    d["parts"].append(box("part_beside", [10, 4, 6], [0, 12, 3]))
    design.write_text(json.dumps(d))
    spec = dict(design=str(design), base=str(tmp_path / "out"), pipes=[dict(mesh="hp.stl")], at=[0, 0, 0.5], normal=[0, 0, 1], along=[1, 0, 0], length_mm=44, width_mm=36,
                tall_mm=6, chip=dict(size_mm=[16, 14], heat_W=8), holds=[dict(at=[-18, -14, 1], r_mm=3, bore_mm=2.7, t_mm=1.2)], h_W_m2K=30000, gap_mm=0.5,
                mass_g=4.0, k=160, density=2.67, skin_mm=0.8, wall_mm=0.9, radius_mm=1.6, cell_mm=1.0, stock_mm=0.4)
    r = server.grow_heat_spreader(spec, str(tmp_path / "cap.stl"))
    assert "error" not in r, r
    assert r["solid_block"]["hottest_c"] < r["grown"]["hottest_c"] <= r["ordinary_same_mass"]["hottest_c"] * 1.02
    assert r["grown"]["mass_g"] == pytest.approx(4, rel=0.08) and r["as_printed"]["mass_g"] > r["mesh_mass_g"]      # (loose bits are dropped)
    t = read_stl(tmp_path / "cap.stl").reshape(-1, 3)
    assert t[:, 2].min() == pytest.approx(0.5, abs=0.05)                                  # flat on its pad
    off = [max(abs(x) - 5, 0) ** 2 + max(abs(y - 12) - 2, 0) ** 2 + max(abs(z - 3) - 3, 0) ** 2 for x, y, z in t.tolist()]
    assert math.sqrt(min(off)) >= 0.5
    import numpy as np
    flat = np.abs(t.reshape(-1, 3, 3)[:, :, 2] - 0.5).max(1) < 0.02                        # the chip's face, every triangle a cutter's
    assert flat.sum() > 100 and np.load(tmp_path / "cap.npz")["machined"][flat].all()
    assert "mass_g" in server.grow_heat_spreader({k: v for k, v in spec.items() if k != "mass_g"}, str(tmp_path / "x.stl"))["error"]
