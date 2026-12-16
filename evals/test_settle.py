"""Repeat until clean: the search on sums with a known answer, then on real parts through the CAD script and both checks."""
import json
import shutil

import pytest

from scotty import settle

SCRIPT = '''
from build123d import Align, Box, Pos
b = (Align.MIN,) * 3
parts = {"base": Box(80, 40, 6, align=b), "block": Pos(params.get("x", 22), 5, params.get("z", 6.0)) * Box(20, 30, 10, align=b)}
'''
VARY = dict(x=dict(start=22, min=0, max=60, step=1), z=dict(start=7.0, min=5, max=9, step=0.5))


def test_search_finds_it_and_says_why_it_stopped():
    def look(x):                                        # clean where a >= 7 and b <= 2: how far off, in all
        off = [max(0, 7 - x["a"]), max(0, x["b"] - 2)]
        return (sum(o > 0 for o in off), sum(off), 0), []
    v = dict(a=dict(min=0, max=10, step=1), b=dict(min=0, max=10, step=1))
    best, score, _, log, why = settle.search(look, dict(a=3, b=5), v)
    assert score[0] == 0 and best["a"] >= 7 and best["b"] <= 2 and "nothing left" in why
    best, score, _, log, why = settle.search(look, dict(a=3, b=5), dict(v, a=dict(min=0, max=5, step=1)))
    assert best["a"] == 5 and best["b"] <= 2 and score[0] == 1 and "layout" in why                     # (its best, and it says it isn't enough)
    assert "limit" in settle.search(look, dict(a=3, b=5), v, tries=2)[4]
    with pytest.raises(ValueError):
        settle.search(look, dict(a=30, b=5), v)


@pytest.fixture
def made(tmp_path):
    if not (shutil.which("uv") and shutil.which("node")):
        pytest.skip("needs uv and Node")
    from scotty import cad
    (tmp_path / "s.py").write_text(SCRIPT)
    out = tmp_path / "out"
    r = cad.build(str(tmp_path / "s.py"), str(out), dict(z=7.0), "6061-T6")
    assert "error" not in r, r
    f = out / "design.json"
    d = json.loads(f.read_bytes())
    d["clean"] = dict(gap_mm=1.0)
    for p in d["parts"]:
        p.update(dict(root=True) if p["id"] == "base" else dict(held_by=[dict(to="base", how="bolts", area_mm2=600)]))
    d["parts"].append(dict(id="battery", kind="bought", box=[15, 30, 13.8], pos=[17.5, 20, 13.1], held_by=[dict(to="base", how="strap", clearance_mm=0.5)]))
    f.write_text(json.dumps(d))
    return tmp_path / "s.py", out, f


def test_the_block_is_moved_clear_and_down(made):
    script, out, f = made
    r = settle.run(str(script), str(out), VARY, material="6061-T6")
    assert r.get("clean"), r
    assert r["sizes"]["x"] >= 26 and r["sizes"]["z"] == 6.0 and r["faults_first"] >= 2
    d = json.loads(f.read_bytes())
    assert d["clean"] == dict(gap_mm=1.0) and next(p for p in d["parts"] if p["id"] == "block")["params"]["x"] == r["sizes"]["x"]


def test_it_stops_and_says_so_when_it_cannot(made):
    script, out, f = made
    r = settle.run(str(script), str(out), dict(x=dict(VARY["x"], max=24)), dict(z=6.0), material="6061-T6", machining=False)
    assert not r["clean"] and r["faults_left"] and "layout" in r["why"], r
    assert json.loads(f.read_bytes())["clean"] == dict(gap_mm=1.0)
