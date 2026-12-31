"""sweep_model on the propeller: the grid's cap and ranges, a small sweep's table, best pick, Pareto set and CSV, and
variants that are refused or fail as rows. The first run fetches the airfoil model and makes ~/.cache/scotty/cad with uv."""
import csv
import shutil
from pathlib import Path

import pytest

from scotty import server

needs_uv = pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not installed")


@pytest.mark.parametrize("kw, says", [
    (dict(vary=dict(diameter_mm=dict(min=100, max=400, steps=50), thrust_n=[2, 4, 6, 8, 10])),
     "50 x 5 = 250 variants is over the limit of 200"),
    (dict(vary=dict(diameter_mm=[200, 900])), "vary.diameter_mm: diameter_mm = 900 mm is outside the allowed range, 50 to 800 mm"),
    (dict(vary=dict(blades=dict(min=2, max=4, steps=4))), "vary.blades: blades is a whole number, 2 to 4"),
    (dict(vary=dict(pitch=[1, 2])), "vary.pitch: no spec field called 'pitch'"),
    (dict(vary=dict(blades=3)), "vary.blades is a list of values, or min, max and steps"),
    (dict(vary={}), "vary is needed"),
    (dict(vary=dict(blades=[2, 3]), spec=dict(thrust_n=500)), "thrust_n = 500 N is outside the allowed range, 0.2 to 100 N"),
    (dict(vary=dict(blades=[2, 3]), objective="min weight"), "propeller's numbers are rpm, thrust_n, power_w, figure_of_merit, mass_g, safety_factor"),
    (dict(vary=dict(blades=[2, 3]), objective="power_w"), 'objective is "min <number>" or "max <number>"'),
])
def test_a_bad_sweep_is_refused_before_anything_runs(tmp_path, kw, says):
    r = server.sweep_model("propeller", **{"objective": "min power_w", "out_dir": str(tmp_path / "out"), **kw})
    assert says in r.get("error", ""), r
    assert not (tmp_path / "out").exists()


@pytest.fixture(scope="module")
def six(tmp_path_factory):
    out = tmp_path_factory.mktemp("sweep")
    return out, server.sweep_model("propeller", {}, dict(diameter_mm=[200, 254, 300], blades=[2, 3]), str(out),
                                   ["min power_w", "max safety_factor"], build=1)


@needs_uv
def test_six_variants_ranked_with_the_lowest_power_passing_one_first_and_built(six):
    out, r = six
    assert "error" not in r, r
    assert (r["variants"], len(r["rows"]), r["passed"] + r["failed"] + r["errors"]) == (6, 6, 6) and r["passed"] >= 2, r
    assert sorted((x["diameter_mm"], x["blades"]) for x in r["rows"]) == [(d, b) for d in (200, 254, 300) for b in (2, 3)]
    ok = [x for x in r["rows"] if x["result"] == "pass"]
    assert r["best"] == r["rows"][0] and r["best"]["power_w"] == min(x["power_w"] for x in ok)
    assert [x["result"] for x in r["rows"]] == sorted((x["result"] for x in r["rows"]), key=("pass", "fail", "error").index)
    assert all(x["rpm"] and x["thrust_n"] == pytest.approx(5, rel=0.03) and x["safety_factor"] for x in ok)
    # only the best is built: it alone has a folder, a mass and a run_model record beside the sweep's
    assert [x["built"] for x in r["rows"]] == [f"propeller-{r['best']['n']:03d}"] + [""] * 5
    assert r["best"]["mass_g"] > 5 and all(x["mass_g"] is None for x in r["rows"][1:])
    assert (out / r["best"]["built"] / "cad" / "propeller.step").stat().st_size > 10_000
    recs = sorted(p.name.split("-")[1] for p in Path(r["record"]).parent.glob("*.json"))
    assert recs == ["run_model", "sweep_model"], recs


@needs_uv
def test_the_whole_table_is_the_csv_and_the_pareto_set_is_not_beaten(six):
    out, r = six
    rows = list(csv.DictReader(open(r["csv"])))
    assert r["csv"] == str(out / "sweep.csv") and [int(x["n"]) for x in rows] == [x["n"] for x in r["rows"]]
    assert list(rows[0]) == ["n", "diameter_mm", "blades", "rpm", "thrust_n", "power_w", "figure_of_merit", "mass_g",
                             "safety_factor", "result", "worst", "built", "pareto"]
    assert float(rows[0]["power_w"]) == r["best"]["power_w"]
    ok = [x for x in r["rows"] if x["result"] == "pass"]
    front = {x["n"] for x in r["pareto"]}
    assert r["best"]["n"] in front and front == {int(x["n"]) for x in rows if x["pareto"]}
    for x in ok:                                         # off the front: some passing row is at least as good on both
        beaten = any(q["power_w"] <= x["power_w"] and q["safety_factor"] >= x["safety_factor"] and q["n"] != x["n"] for q in ok)
        assert (x["n"] in front) != beaten, x
    again = server.sweep_model("propeller", {}, dict(blades=[2, 3]), str(out), "min power_w")
    assert "already holds a sweep" in again["error"]


@needs_uv
def test_a_refused_variant_and_a_failing_one_are_rows(tmp_path):
    """10 N: a 6 mm bore leaves an 8 mm hub no wall (refused at sizing); a 3 mm bore in it breaks at hover."""
    r = server.sweep_model("propeller", dict(thrust_n=10), dict(hub_diameter_mm=[8, 14], bore_mm=[3, 6]),
                           str(tmp_path / "out"), "max safety_factor", build=0)
    assert "error" not in r and r["variants"] == 4, r
    at = {(x["hub_diameter_mm"], x["bore_mm"]): x for x in r["rows"]}
    assert at[8, 6]["result"] == "error" and "outside the allowed range for a 8 mm hub, 1.5 to 4 mm" in at[8, 6]["worst"]
    assert at[8, 6]["power_w"] is None and r["errors"] == 1
    assert at[8, 3]["result"] == "fail" and at[8, 3]["worst"].startswith("safety: ") and at[8, 3]["safety_factor"] < 1
    assert r["rows"][-1] is not None and r["rows"][-1]["result"] == "error"          # errors last
    assert not any(x["built"] for x in r["rows"]) and not list((tmp_path / "out").glob("propeller-*"))


def test_past_the_time_limit_every_variant_is_a_row_that_says_so(tmp_path):
    r = server.sweep_model("propeller", {}, dict(blades=[2, 3, 4]), str(tmp_path / "out"), "min power_w", time_limit_s=0)
    assert r["best"] is None and r["errors"] == 3 and all("time limit" in x["worst"] for x in r["rows"]), r
    assert "3 variants not run" in " ".join(r["notes"])


@pytest.mark.parametrize("how", [{}, dict(strategy="bo", budget=9)])
@pytest.mark.parametrize("bad", [(60.0, 80.0), (60.0, 80.0, 100.0)])
def test_a_built_shape_that_fails_its_own_checks_is_no_pass_no_best_and_not_learned_from(tmp_path, monkeypatch, how, bad):
    """heat_exchanger checks its built shape too. Here every size passes, and the shapes of the lighter ones fail."""
    from concurrent.futures import ThreadPoolExecutor

    from scotty import cad
    from scotty.models import memory, sweep
    say = [dict(level="function", msg="the built shape leaks")]

    def sized(model, spec, out, deadline):
        return dict(model=model, spec=spec, passed=True, findings=[], checks=dict(pressure_drop_pa=spec["core_max_mm"]))

    def built(s, folder, deadline):
        fails = s["spec"]["core_max_mm"] in bad
        return dict(t0=0, out=dict(s, passed=not fails, findings=say if fails else [], mass_g=1.0))
    monkeypatch.setattr(sweep, "sized", sized)
    monkeypatch.setattr(sweep, "built", built)
    monkeypatch.setattr(sweep, "_pool", lambda n: (ThreadPoolExecutor(2), "test"))
    monkeypatch.setattr(sweep, "_prebuild", lambda *a: None)
    monkeypatch.setattr(cad, "python", lambda: "")
    monkeypatch.setenv("SCOTTY_SWEEPS", str(tmp_path / "kept"))
    r = sweep.run("heat_exchanger", {}, dict(core_max_mm=[60, 80, 100]), str(tmp_path / "out"), "min pressure_drop_pa", n_build=2,
                  **how)
    rows = {x["core_max_mm"]: x for x in r["rows"]}
    assert all(rows[k]["result"] == "fail" and "leaks" in rows[k]["worst"] for k in (60, 80)), r
    kept = {k["spec"]["core_max_mm"]: k["ok"] for k in memory.last(memory.file("heat_exchanger"))}
    if len(bad) == 3:
        assert r["best"] is None and (r["passed"], r["failed"]) == (0, 3) and any("no variant passed" in n for n in r["notes"]), r
    else:                                                # the two best failed, so the next one was built too
        assert r["best"]["core_max_mm"] == 100 and r["best"]["built"] and r["passed"] == 1, r
    assert kept == {60: False, 80: False, 100: len(bad) == 2}
    r = sweep.run("heat_exchanger", {}, dict(core_max_mm=[60, 80, 100]), str(tmp_path / "none"), "min pressure_drop_pa", n_build=0, **how)
    assert r["best"] is None and any("3 rows pass on their sizes only" in n for n in r["notes"]), r
    assert len(list(memory.last(memory.file("heat_exchanger")))) == 3               # nothing learned from those
    monkeypatch.setattr(sweep, "built", lambda s, folder, deadline: dict(t0=0, out={"error": "no CAD here"}))
    r = sweep.run("heat_exchanger", {}, dict(core_max_mm=[60, 80, 100]), str(tmp_path / "broken"), "min pressure_drop_pa", n_build=1, **how)
    assert (r["passed"], r["errors"], r["best"]) == (2, 1, None), r                 # a broken build is not tried on every row
