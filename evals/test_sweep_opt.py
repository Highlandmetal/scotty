"""Optimizer modes on sweep.py: Stage-0 size() pre-filter, multi-fidelity promotion, Bayesian sampling, and a
synthetic refusal-region benchmark. Default grid calls stay in test_sweep.py."""
import math

import numpy as np
import os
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


def test_a_batch_holds_different_variants_none_of_them_tried():
    axes, rng = _axes_20(), np.random.default_rng(0)
    obs = [dict(combo=c, refused=False, y=_bowl(c, "full")["y"]) for c in sweep.lhs_combos(axes, 20, rng) if not _bowl(c, "full")["refused"]]
    seen = {sweep.combo_key(o["combo"], axes) for o in obs}
    got = {sweep.combo_key(c, axes) for c in sweep.propose(axes, seen, obs, rng, k=8)}
    assert len(got) == 8 and not got & seen


def test_a_maximised_number_is_searched_the_right_way():
    axes = _axes_20()
    up = sweep.search(axes, lambda c, f: dict(refused=False, y=-(1 + c["x"] * c["y"]), result="pass"), strategy="bo", budget=40)
    assert min(r["y"] for r in up["rows"]) == -2.0


WIDE = dict(width_mm=dict(min=40, max=160, steps=25), length_mm=dict(min=40, max=160, steps=25), fins=list(range(4, 44)),
            fin_height_mm=dict(min=4, max=40, steps=19))


def test_tries_searches_a_space_the_grid_refuses_and_the_next_sweep_starts_from_it(tmp_path):
    from scotty import server
    job = dict(air_speed_m_s=2, base_max_c=75)
    no = server.sweep_model("heatsink", job, WIDE, str(tmp_path / "no"), "min mass_g", build=0)
    assert "over the limit of 200" in no["error"] and "tries" in no["error"]
    a = server.sweep_model("heatsink", {**job, "heat_w": 12}, WIDE, str(tmp_path / "a"), "min mass_g", build=0, tries=60)
    assert a["variants"] == 60 and a["space"] == 475_000 and a["passed"] > 10, a
    assert not any("earlier sweeps" in n for n in a["notes"])
    b = server.sweep_model("heatsink", {**job, "heat_w": 25}, WIDE, str(tmp_path / "b"), "min mass_g", build=0, tries=40)
    assert any("60 variants of earlier sweeps" in n for n in b["notes"]), b["notes"]
    row = b["best"]                                      # what it answers with is computed, not guessed
    from scotty.models import size
    again = size("heatsink", {**job, "heat_w": 25, **{k: row[k] for k in WIDE}}, str(tmp_path))
    assert again["passed"] and row["mass_g"] == pytest.approx(sweep._cells_from(__import__("scotty.record").record, dict(m=sweep.declaration("heatsink")["numbers"]["mass_g"]), again)["m"])


def test_tries_outside_its_range_is_refused(tmp_path):
    from scotty import server
    for bad in (-1, 5001, 2.5, True):
        r = server.sweep_model("heatsink", {}, WIDE, str(tmp_path / "x"), "min mass_g", tries=bad)
        assert "1 to 5000" in r["error"] and not (tmp_path / "x").exists(), r


def test_memory_leaves_out_what_does_not_compare_and_can_be_switched_off(tmp_path, monkeypatch):
    from scotty.models import declaration, memory
    decl, axes = declaration("heatsink"), dict(width_mm=[80.0, 100.0])
    row = dict(n=1, width_mm=80.0, result="pass", worst="", mass_g=50.0)
    late = dict(n=2, width_mm=100.0, result="error", worst=sweep.LATE, mass_g=None)
    memory.keep("heatsink", decl, dict(heat_w=10), axes, [row, late])
    memory.keep("heatsink", decl, dict(heat_w=10, fins=12), axes, [row])                    # fins given: another question
    with open(memory.file("heatsink"), "a") as f:
        f.write('{"spec": {"wid')
    job, past = memory.recall("heatsink", decl, dict(heat_w=20), axes, "mass_g", -1)
    assert job["heat_w"] == 20 and [(o["combo"]["heat_w"], o["y"], o["refused"]) for o in past] == [(10, -50.0, False)]
    assert os.name == "nt" or memory.file("heatsink").stat().st_mode & 0o077 == 0      # Windows has no such modes
    monkeypatch.setenv("SCOTTY_SWEEPS", "off")
    assert memory.file("heatsink") is None and memory.recall("heatsink", decl, {}, axes, "mass_g", 1)[1] == []
