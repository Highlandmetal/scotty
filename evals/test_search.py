"""search_design (scotty/search.py): sizes searched by quick simulations and confirmed by full ones. The simulations are
faked by formulas here, except in the last test, which builds and solves a real bracket."""
import csv
import json
import math
import os
import shutil
import time
from pathlib import Path

import pytest

from scotty import fea, search, server
from scotty.models import memory

SCRIPT = "from build123d import *\nparams = globals().get('params') or {}\n"
VARY = dict(w=dict(min=10, max=60, steps=26), t=dict(min=2, max=14, steps=25), h=dict(min=0, max=40, steps=21))
STRESS = [dict(tool="stress_and_modes", args=dict(loads=[dict(box=[0, 0, 0, 1, 1, 1], force_N=[0, 0, -600])]))]
LIMITS = {"stress_and_modes.safety_factor": [2, None]}


class Now:
    """A pool that runs each job at once, in this process, so a fake reaches it."""
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def submit(self, f, *a):
        from concurrent.futures import Future
        out = Future()
        out.set_result(f(*a))
        return out


@pytest.fixture
def faked(tmp_path, monkeypatch):
    """A bracket by formula. Its quick runs read 25 % too strong, as a coarse mesh can."""
    calls = []

    def tried(job, params, folder, full, deadline):
        w, t, h = params["w"], params["t"], params["h"]
        if time.time() > deadline:
            return {"error": search.sweep.LATE}
        calls.append(dict(full=full, folder=folder, **params))
        if h > 0 and t > 12:
            return {"error": "not built: the rib does not fit"}
        sf = w * (t * t + 0.3 * h * t) / 1500 * params.get("grade", 1)
        return dict(numbers=dict(build=dict(mass_g=w * t * 0.27 + h * 0.8), stress_and_modes=dict(safety_factor=sf * (1 if full else 1.25), modes=[dict(hz=100 * t)])))
    monkeypatch.setattr(search, "tried", tried)
    monkeypatch.setattr(search.sweep, "_pool", lambda n: (Now(), "faked"))
    script = tmp_path / "part.py"
    script.write_text(SCRIPT)
    return dict(script=str(script), calls=calls)


def go(faked, out, **k):
    return search.run(**{**dict(script_path=faked["script"], vary=VARY, study=STRESS, objective="min build.mass_g", limits=LIMITS, out_dir=str(out)), **k})


def test_the_answer_holds_its_limits_in_a_full_run_not_only_a_quick_one(faked, tmp_path):
    r = go(faked, tmp_path / "s", tries=40)
    best = r["best"]
    assert best["run"] == "full" and best["stress_and_modes.safety_factor"] >= 2, r
    assert r["full_against_quick_pct"]["stress_and_modes.safety_factor"] == -20
    assert r["tried"] == 40 and sum(not c["full"] for c in faked["calls"]) == 40
    # the best there is, by trying all 13,650
    grid = [(w * t * 0.27 + h * 0.8) for w in range(10, 61, 2) for t in (2 + 0.5 * i for i in range(25)) for h in range(0, 41, 2)
            if w * (t * t + 0.3 * h * t) / 1500 >= 2 and not (h > 0 and t > 12)]
    assert best["build.mass_g"] < 1.35 * min(grid), (best, min(grid))
    with open(r["csv"], newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 40 and rows[0]["n"] == str(best["n"]) and rows[0]["result"] == "pass"
    for x in rows:                                       # no quick run is ever called a pass
        assert x["result"] != "pass" or x["run"] == "full", x


def test_the_same_call_tries_the_same_designs(faked, tmp_path, monkeypatch):
    monkeypatch.setenv("SCOTTY_SWEEPS", "off")
    a = go(faked, tmp_path / "a", tries=24)
    n = len(faked["calls"])
    b = go(faked, tmp_path / "b", tries=24)
    strip = [[{k: v for k, v in c.items() if k != "folder"} for c in part] for part in (faked["calls"][:n], faked["calls"][n:])]
    assert strip[0] == strip[1] and a["best"]["n"] == b["best"]["n"]


def test_no_design_that_holds_is_said_so(faked, tmp_path):
    r = go(faked, tmp_path / "s", tries=16, limits={"stress_and_modes.safety_factor": [500, None]})
    assert r["best"] is None and any("no design held every limit" in n for n in r["notes"]), r
    assert r["run_in_full"] == 0


def test_a_limit_a_full_run_breaks_is_not_the_answer(faked, tmp_path):
    """Two tries of the same mass: the quick run lets both through, the full run only one."""
    r = go(faked, tmp_path / "s", vary=dict(w=[20, 40], t=[10], h=[0, 10]), tries=4, confirm=4)
    got = {(x["w"], x["h"]): x["result"] for x in r["rows"]}
    assert got[(20, 0)] == "fail" and r["best"]["stress_and_modes.safety_factor"] >= 2, r["rows"]


def test_an_earlier_search_of_the_script_teaches_the_next_and_another_script_does_not(faked, tmp_path):
    go(faked, tmp_path / "a", tries=24)
    r = go(faked, tmp_path / "b", tries=16, params=dict(grade=1.3))
    assert not any("earlier searches" in n for n in r["notes"])          # other fields held fixed: not comparable
    r = go(faked, tmp_path / "c", tries=16, params=dict(grade=0.9))
    assert any("16 tries of earlier searches" in n for n in r["notes"]), r["notes"]
    Path(faked["script"]).write_text(SCRIPT + "# changed\n")
    r = go(faked, tmp_path / "d", tries=16, params=dict(grade=0.9))
    assert not any("earlier searches" in n for n in r["notes"])


def test_time_up_stops_it_and_says_so(faked, tmp_path):
    r = go(faked, tmp_path / "s", tries=16, time_limit_s=-1)
    assert r["best"] is None and any("time limit" in n for n in r["notes"]), r


@pytest.mark.parametrize("change, says", [
    (dict(script_path="nowhere.py"), "no script"),
    (dict(vary={}), "vary is needed"),
    (dict(params=dict(w=3)), "in vary or in params"),
    (dict(study=[dict(tool="drop_study")]), "study is a list"),
    (dict(objective="min mass_g"), "objective is"),
    (dict(objective="lightest"), "objective is"),
    (dict(limits={"stress_and_modes.safety_factor": 2}), "limits is"),
    (dict(limits={"airflow.drag_N": [None, 3]}), "limits is"),
    (dict(tries=0), "tries is"),
    (dict(tries=5000), "tries is"),
    (dict(out_dir=""), "out_dir is needed"),
])
def test_a_bad_call_is_refused_before_anything_is_built(faked, tmp_path, change, says):
    r = go(faked, tmp_path / "s", **change)
    assert says in r.get("error", ""), r
    assert not faked["calls"]


def test_how_far_inside_a_limit():
    assert search.slack(4, 2, None) == pytest.approx(math.log(2)) and search.slack(1, 2, None) == pytest.approx(-math.log(2))
    assert search.slack(50, None, 100) == pytest.approx(math.log(2)) and search.slack(200, None, 100) < 0
    assert search.slack(5, 2, 6) == pytest.approx(math.log(6 / 5)) and search.slack(-5, 0, None) < 0 and search.slack(-5, None, 0) > 0
    got = dict(a=dict(b=[dict(hz=3), dict(hz=5)], no=None, yes=True))
    kept = {k: v for k, v in search.flat(got).items() if v is not True}
    assert search.pick(got, "a.b.1.hz") == search.pick(search.flat_back(kept), "a.b.1.hz") == 5
    assert search.pick(got, "a.b.7.hz") is search.pick(got, "a.no") is search.pick(got, "a.yes") is search.pick(got, "x") is None


def test_a_file_of_tries_with_a_broken_line_still_teaches(faked, tmp_path):
    go(faked, tmp_path / "a", tries=16)
    f, = Path(memory.os.environ["SCOTTY_SWEEPS"]).glob("script-*.jsonl")
    assert os.name == "nt" or f.stat().st_mode & 0o777 == 0o600      # Windows has no such modes
    f.write_text(f.read_text() + '{"spec": {"w": 1\n[1]\n')
    r = go(faked, tmp_path / "b", tries=16)
    assert any("16 tries of earlier searches" in n for n in r["notes"])


BRACKET = '''
from build123d import *
w, t = params.get("w", 30), params.get("t", 6)
parts = {"arm": Pos(50, 0, t / 2) * Box(100, w, t)}
'''


@pytest.mark.skipif(not (shutil.which("uv") and fea.ccx_there()), reason="needs uv and CalculiX")
def test_a_real_bar_is_built_solved_and_confirmed(tmp_path):
    """A cantilever: the mass falls with w x t, the strength with w x t squared, so the best is narrow and thick."""
    script = tmp_path / "bar.py"
    script.write_text(BRACKET)
    box = lambda x: [dict(box=[x - 0.1, -99, -99, x + 0.1, 99, 99])]     # noqa: E731
    study = [dict(tool="stress_and_modes", args=dict(fixed=box(0), loads=[dict(box(100)[0], force_N=[0, 0, -100])], modes=1), quick=dict(mesh_mm=6))]
    r = server.search_design(str(script), dict(w=[20, 40], t=[4, 8]), study, "min build.mass_g", LIMITS, str(tmp_path / "out"),
                             material="6061-T6", tries=4, confirm=1)
    assert (r["best"]["w"], r["best"]["t"]) == (20, 8), r
    assert r["best"]["build.mass_g"] == pytest.approx(43.2, rel=0.01) and (Path(r["best"]["folder"]) / "design.json").is_file()
    wrong = server.search_design(str(script), dict(w=[20, 40], t=[4, 8]), study, "min build.weight", LIMITS, str(tmp_path / "no"),
                                 material="6061-T6", tries=4)
    assert "no number called build.weight" in wrong["error"] and "build.mass_g" in wrong["error"]
    json.dumps([r, wrong])


def test_sizes_that_must_change_together_are_found():
    """A cantilever of three steps (six sizes, 5.5 billion combinations), its best 68,512 mm3 by a long climb."""
    from concurrent.futures import ThreadPoolExecutor

    import numpy as np
    sweep, P = search.sweep, 50_000
    at = lambda a, b, n: [a + (b - a) * i / (n - 1) for i in range(n)]
    axes = {f"{k}{i}": at(*v) for i in range(3) for k, v in dict(b=(1, 8, 29), h=(20, 80, 61)).items()}

    def ran(c):
        vol, room, sag = 0, [], 0
        for i, x in enumerate((500, 333, 167)):
            b, h = c[f"b{i}"], c[f"h{i}"]
            vol, sag = vol + b * h * 167, sag + P * (x**3 - (x - 167 if i < 2 else 0)**3) / (3 * 2e7 * b * h**3 / 12)
            room += [search.slack(6 * P * x / (b * h * h), None, 14_000), search.slack(h / b, None, 20)]
        room.append(search.slack(sag, None, 2.7))
        return dict(combo=c, refused=min(room) < 0, y=vol, slack=room)

    def best(seed):
        rng = np.random.default_rng(seed)
        obs = [ran(c) for c in sweep.lhs_combos(axes, 14, rng)]
        while len(obs) < 40:
            obs += [ran(c) for c in sweep.propose(axes, {sweep.combo_key(o["combo"], axes) for o in obs}, obs, rng, k=min(4, 40 - len(obs)))]
        return min(o["y"] for o in obs if not o["refused"])
    with ThreadPoolExecutor(3) as ex:
        found = list(ex.map(best, range(3)))
    assert max(found) < 1.03 * 68_512, found            # draws alone stopped 3 to 13 % short


def test_a_best_that_came_late_is_said(faked, tmp_path):
    r = go(faked, tmp_path / "s", tries=12)
    assert any("best came late" in n for n in r["notes"]) == (r["best"]["n"] > 9), r


def test_only_a_quick_airflow_run_skips_the_checks(tmp_path, monkeypatch):
    from scotty import cad
    asked = []
    monkeypatch.setattr(cad, "build", lambda *a: dict(design=str(tmp_path / "design.json"), parts=[dict(id="pod", mass_g=1.0, volume_mm3=1.0, size_mm=[1, 1, 1])]))
    monkeypatch.setattr(search, "airflow", lambda args, *_: asked.append(args) or dict(drag_N=1.0))
    job = dict(script="", material="", names=["airflow.drag_N"], study=[dict(tool="airflow", args=dict(speed_ms=20, look=True), quick={}, part="")])
    for full in (False, True):
        search.tried(job, {}, str(tmp_path), full, time.time() + 9)
    assert [a["look"] for a in asked] == [True, False] and asked[0]["mesh"] == "coarse" and "mesh" not in asked[1]


CASE = """from build123d import *
params = globals().get("params") or {}
with BuildPart() as b:
    Box(params["w"], params["w"], 20)
parts = {"case": b.part}
"""


def test_a_real_heat_search_is_given_its_watts_and_sees_the_part_s_size(tmp_path):
    (tmp_path / "case.py").write_text(CASE)
    call = dict(script_path=str(tmp_path / "case.py"), vary=dict(w=list(range(30, 121, 10))), objective="min build.mass_g",
                limits={"heat_check.parts.0.peak_c": [None, 60]}, material="6061-T6", tries=8, confirm=2)
    study = dict(tool="heat_check", args=dict(phases=[dict(name="on", minutes=300)]))
    assert "watts" in search.run(study=[study], out_dir=str(tmp_path / "no"), **call)["error"]
    r = search.run(study=[dict(study, design=dict(parts=[dict(id="case", heat_W=8)]))], out_dir=str(tmp_path / "s"), **call)
    best = r["best"]
    assert best["run"] == "full" and 45 < best["heat_check.parts.0.peak_c"] <= 60 and 40 < best["w"] < 120, r


def test_another_version_of_the_simulation_starts_afresh(faked, tmp_path, monkeypatch):
    go(faked, tmp_path / "a", tries=8)
    assert any("earlier searches" in n for n in go(faked, tmp_path / "b", tries=8)["notes"])
    monkeypatch.setitem(search.CODE, "stress_and_modes", "heat.py")
    assert not any("earlier searches" in n for n in go(faked, tmp_path / "c", tries=8)["notes"])
