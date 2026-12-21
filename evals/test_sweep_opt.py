"""Optimizer modes on sweep.py: Stage-0 size() pre-filter, multi-fidelity promotion, Bayesian sampling, and a
synthetic refusal-region benchmark. Default grid calls stay in test_sweep.py."""
import math

import numpy as np
import pytest

from scotty.models import sweep


def test_axes_of_accepts_a_product_over_the_grid_cap():
    decl = dict(spec=[
        dict(name="x", unit="", default=0.0, min=0.0, max=1.0),
        dict(name="y", unit="", default=0.0, min=0.0, max=1.0),
    ], numbers={"f": "f"})
    vary = dict(x=dict(min=0, max=1, steps=20), y=dict(min=0, max=1, steps=20))
    axes, bad = sweep.axes_of(decl, None, vary)
    assert bad is None and len(axes["x"]) == 20 and len(axes["y"]) == 20
    combos, err = sweep.grid(decl, None, vary)
    assert combos == [] and "400 variants is over the limit of 200" in err


def test_coarse_spec_doubles_voxel_and_clamps_to_the_field_max():
    decl = dict(spec=[dict(name="voxel_mm", min=0.1, max=1.0, default=None)])
    sized = dict(params=dict(voxel_mm=0.3), spec=dict(voxel_mm=None))
    c = sweep.coarse_spec(decl, dict(voxel_mm=None, wall_mm=0.5), sized)
    assert c["voxel_mm"] == pytest.approx(0.6) and c["wall_mm"] == 0.5
    sized = dict(params=dict(voxel_mm=0.8))
    c = sweep.coarse_spec(decl, dict(voxel_mm=0.8), sized)
    assert c["voxel_mm"] == pytest.approx(1.0)
    assert sweep.coarse_spec(decl, dict(voxel_mm=1.0), dict(params=dict(voxel_mm=1.0))) is None
    assert sweep.resolution_field(dict(spec=[dict(name="heat_w")])) == (None, None)


def test_promote_keeps_the_top_fraction_of_passing_rows():
    rows = [dict(n=i, result="pass", f=float(i)) for i in range(10)]
    rows.append(dict(n=99, result="fail", f=0.0))
    top = sweep.promote_rows(rows, "f", 1, 0.2)
    assert [r["n"] for r in top] == [0, 1]
    top = sweep.promote_rows(rows, "f", -1, 0.2)          # maximise
    assert [r["n"] for r in top] == [9, 8]


def test_gp_ei_prefers_a_point_near_the_observed_minimum():
    X = np.array([[0.0], [0.5], [1.0]])
    y = np.array([1.0, 0.0, 1.0])
    pred = sweep.gp_fit(X, y)
    assert pred is not None
    mu, std = pred(np.array([[0.5], [0.0], [0.9]]))
    assert mu[0] < mu[1] and mu[0] < mu[2]
    ei = sweep.expected_improvement(mu, std, best=0.0)
    # the uncertain far point can have EI, but the known minimum is not the unique worst
    assert ei.shape == (3,) and np.all(ei >= 0)
    ucb = sweep.ucb_score(mu, std)
    assert ucb[0] > ucb[1]                                 # lower mean wins under minimising UCB score (higher is better)


def _bowl(combo, fidelity):
    """Synthetic model: a refusal square, a cheap size() check, a noisy coarse value, a true full value."""
    x, y = combo["x"], combo["y"]
    if x < 0.25 and y < 0.25:
        return dict(refused=True, y=None, result="error")
    truth = (x - 0.75) ** 2 + (y - 0.75) ** 2
    if fidelity == "size":
        return dict(refused=False, y=truth, result="pass")
    if fidelity == "coarse":
        noise = 0.15 * math.sin(20 * x) * math.sin(20 * y)
        return dict(refused=False, y=truth + noise, result="pass")
    return dict(refused=False, y=truth, result="pass")


def _axes_20():
    xs = [round(i / 19, 6) for i in range(20)]
    return dict(x=xs, y=xs)


def test_stage0_never_full_evaluates_a_refused_candidate():
    axes = _axes_20()
    seen_full = []

    def evaluate(combo, fidelity):
        if fidelity == "full":
            seen_full.append(combo)
        return _bowl(combo, fidelity)

    got = sweep.search(axes, evaluate, strategy="grid", budget=400, multifidelity=False)
    refused = [r for r in got["rows"] if r["refused"]]
    assert refused and all(r["full"] is None and r["coarse"] is None for r in refused)
    assert all(not (c["x"] < 0.25 and c["y"] < 0.25) for c in seen_full)
    assert got["counts"]["full"] == got["counts"]["size"] - got["counts"]["refused"]


def test_multifidelity_cuts_full_evaluations_against_a_blind_grid():
    axes = _axes_20()
    blind = sweep.search(axes, _bowl, strategy="grid", budget=400, multifidelity=False)
    mf = sweep.search(axes, _bowl, strategy="grid", budget=400, multifidelity=True, promote=0.2)
    assert blind["counts"]["full"] > 300                    # 400 minus the refusal square
    assert mf["counts"]["full"] <= math.ceil(0.2 * (400 - mf["counts"]["refused"])) + 1
    assert mf["counts"]["full"] < 0.3 * blind["counts"]["full"]
    assert mf["counts"]["coarse"] > mf["counts"]["full"]
    best_blind = min(r["y"] for r in blind["rows"] if r["y"] is not None)
    best_mf = min(r["y"] for r in mf["rows"] if r["fidelity"] == "full" and r["y"] is not None)
    # coarse noise can drop the true best, but the promoted set still holds a near-optimum
    assert best_mf < 0.05 and best_blind < 0.01


def test_bo_with_refusal_filter_uses_fewer_full_evals_than_the_grid_and_finds_the_basin():
    axes = _axes_20()
    grid = sweep.search(axes, _bowl, strategy="grid", budget=400, multifidelity=True, promote=0.2)
    bo = sweep.search(axes, _bowl, strategy="bo", budget=40, seed=1, acquisition="ei",
                      multifidelity=True, promote=0.2)
    assert bo["counts"]["full"] < grid["counts"]["full"]
    assert bo["seen"] <= 40
    full = [r for r in bo["rows"] if r["fidelity"] == "full" and r["y"] is not None]
    assert full and min(r["y"] for r in full) < 0.08
    late = bo["rows"][sweep.N_GP:]
    late_refused = sum(1 for r in late if r["refused"]) / max(len(late), 1)
    assert late_refused <= 0.15                             # refusal filter after 20 observations
    refused_share = bo["counts"]["refused"] / bo["seen"]
    assert refused_share < 0.20


def test_bo_ucb_also_reaches_the_basin():
    axes = _axes_20()
    bo = sweep.search(axes, _bowl, strategy="bo", budget=36, seed=2, acquisition="ucb", multifidelity=False)
    full = [r for r in bo["rows"] if r["y"] is not None]
    assert min(r["y"] for r in full) < 0.1
    assert bo["counts"]["full"] <= 36


def test_an_oversized_grid_is_refused_with_its_count_before_range_checks(tmp_path):
    r = sweep.plan("propeller", {}, dict(diameter_mm=dict(min=200, max=900, steps=201)),
                   str(tmp_path / "out"), "min power_w")
    assert isinstance(r, dict) and "201 variants is over the limit of 200" in r["error"], r


def test_plan_bo_allows_a_space_the_grid_refuses(tmp_path):
    vary = dict(heat_w=dict(min=5, max=40, steps=20), width_mm=dict(min=40, max=120, steps=15))
    grid = sweep.plan("heatsink", {}, vary, str(tmp_path / "g"), "min mass_g")
    assert isinstance(grid, dict) and "over the limit of 200" in grid["error"]
    bo = sweep.plan("heatsink", {}, vary, str(tmp_path / "b"), "min mass_g", strategy="bo")
    assert not isinstance(bo, dict), bo
    auto = sweep.plan("heatsink", {}, vary, str(tmp_path / "a"), "min mass_g", strategy="auto")
    assert not isinstance(auto, dict), auto
    bad = sweep.plan("heatsink", {}, vary, str(tmp_path / "x"), "min mass_g", strategy="random")
    assert "strategy is" in bad["error"]


def test_default_run_matches_the_original_grid_on_a_heatsink(tmp_path):
    vary = dict(heat_w=[8, 12], width_mm=[80, 100])
    a = sweep.run("heatsink", {}, vary, str(tmp_path / "a"), "min mass_g", n_build=0)
    b = sweep.run("heatsink", {}, vary, str(tmp_path / "b"), "min mass_g", n_build=0,
                  strategy="grid", multifidelity=False)
    assert "error" not in a and a["variants"] == 4 and a["passed"] >= 1, a
    keys = ("variants", "passed", "failed", "errors", "objective")
    assert {k: a[k] for k in keys} == {k: b[k] for k in keys}
    assert [(r["heat_w"], r["width_mm"], r["result"], r["mass_g"]) for r in a["rows"]] == \
           [(r["heat_w"], r["width_mm"], r["result"], r["mass_g"]) for r in b["rows"]]
    assert "strategy" not in a                              # default answer stays the original schema


def test_auto_on_a_small_heatsink_grid_is_the_cartesian_sweep(tmp_path):
    vary = dict(heat_w=[8, 12], width_mm=[80, 100])
    r = sweep.run("heatsink", {}, vary, str(tmp_path / "out"), "min mass_g", n_build=0, strategy="auto")
    assert "error" not in r and r["variants"] == 4 and "strategy" not in r, r


def test_bo_heatsink_samples_under_the_budget_and_ranks(tmp_path):
    vary = dict(heat_w=dict(min=5, max=40, steps=12), width_mm=dict(min=40, max=140, steps=12))
    r = sweep.run("heatsink", {}, vary, str(tmp_path / "out"), "min mass_g", n_build=0,
                  strategy="bo", budget=24, seed=0)
    assert "error" not in r, r
    assert r["strategy"] == "bo" and r["variants"] <= 24 and r["space"] == 144
    assert r["passed"] >= 1 and r["best"]["mass_g"] == min(x["mass_g"] for x in r["rows"] if x["result"] == "pass")
    assert r["evaluations"]["size"] >= r["variants"]
    assert r["evaluations"]["full"] == 0                     # n_build=0 and mass_g comes from sizing


def test_multifidelity_falls_back_when_the_model_has_no_voxel(tmp_path):
    vary = dict(heat_w=[10, 20], width_mm=[80, 120])
    r = sweep.run("heatsink", {}, vary, str(tmp_path / "out"), "min mass_g", n_build=0, multifidelity=True)
    assert "error" not in r, r
    assert r["multifidelity"] is False
    assert any("no voxel or mesh field" in n for n in r["notes"])
    assert r["variants"] == 4


def test_bad_optimizer_options_are_refused_before_a_folder_is_kept(tmp_path):
    vary = dict(heat_w=[10, 12])
    assert "stages is" in sweep.run("heatsink", {}, vary, str(tmp_path / "s"), "min mass_g", stages=0)["error"]
    assert "stages is" in sweep.run("heatsink", {}, vary, str(tmp_path / "s3"), "min mass_g", stages=3)["error"]
    r = sweep.run("heatsink", {}, vary, str(tmp_path / "p"), "min mass_g", strategy="bo", promote=0)
    assert "promote is" in r["error"] and not (tmp_path / "p").exists()
    r = sweep.run("heatsink", {}, vary, str(tmp_path / "a"), "min mass_g", strategy="bo", acquisition="pi")
    assert "acquisition is" in r["error"] and not (tmp_path / "a").exists()
    r = sweep.run("heatsink", {}, vary, str(tmp_path / "b"), "min mass_g", strategy="bo", budget=0)
    assert "budget is" in r["error"] and not (tmp_path / "b").exists()


def test_finish_writes_a_csv_when_later_rows_carry_fidelity(tmp_path):
    rows = [dict(n=1, x=1, result="pass", worst="", built="", mass_g=1.0),
            dict(n=2, x=2, result="pass", worst="", built="", mass_g=2.0, fidelity="coarse")]
    out = tmp_path / "csv"
    out.mkdir()
    sweep._finish("heatsink", {}, dict(x=[1, 2]), out, dict(numbers={"mass_g": "mass_g"}),
                  [("mass_g", 1)], rows, [], [], 0, 10, "1", 10)
    text = (out / "sweep.csv").read_text()
    assert "fidelity" in text.splitlines()[0]


def test_stages_2_turns_multifidelity_on(tmp_path):
    r = sweep.run("heatsink", {}, dict(heat_w=[10, 20]), str(tmp_path / "out"), "min mass_g",
                  n_build=0, stages=2)
    assert "error" not in r and r["multifidelity"] is False   # heatsink still falls back
    assert any("no voxel or mesh field" in n for n in r["notes"])
