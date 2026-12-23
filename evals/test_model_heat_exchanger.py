"""The heat exchanger model: the spec's ranges, the sizing against the two measured gyroids in the learning store,
each check failing, and the built block measured (closed, one piece, two hollows a wall apart). The first build makes
~/.cache/scotty/cad with uv."""
import importlib
import json
import math
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from scotty import models, server

phys = importlib.import_module("scotty.models.heat_exchanger.size")
hx = importlib.import_module("scotty.models.heat_exchanger")
needs_uv = pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not installed")


def sized(spec):
    return models.size("heat_exchanger", spec, "unused")


def codes(r):
    return {f["code"]: f["level"] for f in r["findings"]}


@needs_uv
def test_the_build_script_has_no_undefined_names():
    """CI's security job runs ruff F821 on this script. params is injected by cad.build, and the tent's
    finer gyroid layer is deleted after the distances, so the nested function has to bind it."""
    script = Path(hx.__file__).with_name("build.py")
    r = subprocess.run(["uvx", "ruff@0.17.6", "check", "--select", "E9,F821,F822,F823",
                        "--target-version", "py310", str(script)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_the_heat_exchanger_is_listed_with_its_spec():
    m = next(x for x in server.list_models()["models"] if x["model"] == "heat_exchanger")
    fields = {f["name"]: f for f in m["spec"]}
    assert list(fields)[:5] == ["heat_w", "hot_in_c", "cold_in_c", "hot_l_min", "cold_l_min"]
    assert all(f["about"] and ("choices" in f or f["min"] < f["max"]) for f in fields.values())
    assert [f for f in fields if fields[f]["default"] is None] == ["cell_mm", "core_mm", "voxel_mm"]
    assert len(m["checks"]) == 6 and "heat_low_w" in m["numbers"]


@pytest.mark.parametrize("spec, says", [
    (dict(heat_w=10), "heat_w = 10 W is outside the allowed range, 50 to 20000 W"),
    (dict(hot_in_c=22), "hot_in_c = 22 C is outside the allowed range for cold water at 20 C, 25 to 95 C"),
    (dict(material="PA12"), "PA12 is not a printed metal"),
    (dict(material="6061-T6"), "name one of AlSi10Mg, AlSi10Mg as built, 316L printed, Ti-6Al-4V printed, IN718 printed, IN625 printed, CuCrZr printed"),
    (dict(material="CuCrZr printed"), "wall_mm = 0.5 mm is outside the allowed range for CuCrZr printed, 0.8 to 2 mm"),
    (dict(voxel_mm=0.5), "voxel_mm = 0.5 mm is outside the allowed range for this block, 0.23 to 0.4 mm"),
    (dict(core_mm=120, cell_mm=10), "wall_mm = 0.5 mm is outside the allowed range for a 120 mm core, 0.77 to 2 mm"),
    (dict(core_mm=20, cell_mm=5, port_bore_mm=25), "port_bore_mm = 25 mm is outside the allowed range for a 20 mm core, 3 to 18.4 mm"),
    (dict(cells=4), "no spec field called 'cells'"),
])
def test_a_bad_spec_is_refused_with_the_range_and_nothing_is_built(tmp_path, spec, says):
    r = server.run_model("heat_exchanger", spec, str(tmp_path / "out"))
    assert says in r.get("error", ""), r
    assert not (tmp_path / "out").exists()


def test_the_lattice_and_the_film_match_the_two_measured_gyroids():
    s, void, dh = phys.lattice(4.6e-3, 0.3e-3)                       # W4220984747: 670 m2/m3, 80 % open, 2.39 mm
    assert s == pytest.approx(670, rel=0.005) and 2 * void == pytest.approx(0.80, abs=0.005) and dh * 1000 == pytest.approx(2.39, abs=0.02)
    assert 0.49 * 792 ** 0.62 * 0.71 ** 0.4 == pytest.approx(26.0, rel=0.04)     # W4410155950: Nu 26.0 at Re 792 in air
    assert phys.ROUGH * 7.2 * 31.47 ** -0.43 / phys.ROUGH == pytest.approx(1.62, rel=0.02)   # W4396707238's two ends
    assert 7.2 * 1573.53 ** -0.43 == pytest.approx(0.30, rel=0.02)
    assert phys.water(20)[2] == pytest.approx(7.01) and phys.water(25)[0] == pytest.approx(0.6065)
    assert phys.effectiveness(1.0, 0.0) == pytest.approx(0.632, abs=0.001)
    assert phys.effectiveness(1.0, 1.0) == pytest.approx(0.476, abs=0.01)        # Kays & London's table; the formula is 1.6 % low


def test_the_default_block_is_the_smallest_that_moves_the_heat_on_the_low_estimate():
    r = sized({})
    assert "error" not in r and r["passed"], r
    c = r["checks"]
    assert (c["core_mm"], c["cell_mm"]) == (40, 5) and r["sizing"]["cells_across"] == 8
    assert 1000 <= c["heat_low_w"] < 1150 and 1.7 < c["heat_formula_w"] / c["heat_low_w"] < 2.1
    smaller = sized(dict(core_mm=35, cell_mm=5))
    assert smaller["checks"]["heat_low_w"] < 1000 and codes(smaller)["too_little_heat"] == "function"
    # each estimate's outlets carry its heat: flow x density x specific heat x the temperature change
    for i, key in enumerate(("heat_low_w", "heat_formula_w")):
        hot = 1.5 / 60000 * phys.water(60)[3] * phys.CP * (60 - c["hot_out_c"][i])
        cold = 1.5 / 60000 * phys.water(20)[3] * phys.CP * (c["cold_out_c"][i] - 20)
        assert hot == pytest.approx(c[key], rel=0.01) and cold == pytest.approx(c[key], rel=0.01)
    assert codes(r) == {"flow_spread": "improve"}                    # 1.5 L/min barely loads a 40 mm core
    assert c["area_m2"] == pytest.approx(3.0915 / 0.005 * 0.04 ** 3, rel=1e-3)
    assert any("Nothing from this model has been built and measured" in n for n in r["notes"])


@pytest.mark.parametrize("spec, code, level", [
    (dict(heat_w=20000), "too_little_heat", "function"),
    (dict(hot_l_min=40, cold_l_min=40, pressure_drop_max_kpa=1), "pressure_drop", "function"),
    (dict(hot_l_min=0.2, cold_l_min=0.2, heat_w=50), "outside_correlation", "improve"),
    (dict(pressure_bar=12), "strength", "function"),
    (dict(pressure_bar=20, skin_mm=0.8), "strength", "safety"),
    (dict(cell_mm=3, core_mm=30), "not_printable", "function"),
    (dict(wall_mm=0.4, core_mm=30, cell_mm=5, heat_w=300), "not_printable", "function"),
    (dict(cell_mm=15, heat_w=300), "needs_support", "function"),
])
def test_each_check_fails_when_it_should(spec, code, level):
    r = sized(spec)
    assert "error" not in r, r
    assert codes(r).get(code) == level, r["findings"]
    assert r["passed"] is (level == "improve")


def test_more_flow_spreads_the_water_and_moves_more_heat():
    slow, fast = sized(dict(core_mm=40, cell_mm=5)), sized(dict(core_mm=40, cell_mm=5, hot_l_min=6, cold_l_min=6))
    assert fast["checks"]["heat_formula_w"] > 2 * slow["checks"]["heat_formula_w"]
    assert fast["checks"]["flow_spread"] < slow["checks"]["flow_spread"]         # the jet grows faster than the loss
    assert fast["checks"]["pressure_drop_pa"] > 5 * slow["checks"]["pressure_drop_pa"]


def test_what_the_built_shape_says_becomes_findings():
    s = sized({})
    good = dict(closed=True, metal_pieces=1, hollows=2, wall_min_mm=0.5, voxel_mm=0.3, unsupported_mm2=2.2, unsupported_patch_mm2=0.2)
    assert hx.verify(s["spec"], s, good)["findings"] == []
    for change, code, says in ((dict(closed=False), "open_surface", "not closed"), (dict(metal_pieces=3), "loose_metal", "3 separate"),
                               (dict(hollows=1), "hollows", "the two waters meet"), (dict(hollows=5), "hollows", "sealed off"),
                               (dict(wall_min_mm=0.41), "thin_wall", "0.41 mm"), (dict(unsupported_patch_mm2=3.4), "unsupported", "3.4 mm2")):
        f = hx.verify(s["spec"], s, dict(good, **change))["findings"]
        assert [x["code"] for x in f] == [code] and f[0]["level"] == "function" and says in f[0]["msg"], f
    assert len(hx.verify(s["spec"], s, {})["findings"]) == 5         # no facts at all fails every check


def test_a_size_that_needs_support_is_answered_with_one_that_does_not():
    def named(text):
        m = re.search(r"cell_mm = (\S+) with core_mm = (\S+), which moves (\d+) W", text)
        again = sized(dict(heat_w=50, wall_mm=0.8, skin_mm=2, cell_mm=float(m[1]), core_mm=float(m[2])))
        assert again["passed"] and "needs_support" not in codes(again)
        assert again["checks"]["heat_low_w"] == pytest.approx(float(m[3]), abs=1)          # the heat it was said to move
        return float(m[1]), float(m[2])
    coarse = sized(dict(heat_w=50, wall_mm=0.8, skin_mm=2, cell_mm=15, core_mm=60))
    assert named(next(f["msg"] for f in coarse["findings"] if f["code"] == "needs_support")) == (12, 60)
    broken = sized(dict(heat_w=50, wall_mm=0.8, skin_mm=2, cell_mm=8, core_mm=34))                    # 4.25 cells
    assert named(hx.verify(broken["spec"], broken, dict(unsupported_patch_mm2=1.15))["findings"][-1]["msg"]) == (8.5, 34)
    stood = sized(dict(heat_w=50, wall_mm=0.8, cell_mm=11, core_mm=44))                    # whole already: the next finer
    assert named(hx.verify(stood["spec"], stood, dict(unsupported_patch_mm2=0.72))["findings"][-1]["msg"]) == (8.8, 44)
    assert sized(dict(core_mm=37))["checks"]["cell_mm"] == pytest.approx(37 / 7, abs=1e-4)     # a core alone gets whole cells


def test_the_ports_roof_stays_inside_the_circle_the_drill_clears():
    for bore in (3, 10.1, 25):
        r, c = bore / 2, phys.roof(bore / 2)
        assert r < c < r * math.sqrt(2)                                                    # flats that cut the circle
        n = 800
        inside = sum(x * x + z * z < r * r and abs(x) + z < c for x in (r * (2 * i / n - 1) for i in range(n))
                     for z in (r * (2 * j / n - 1) for j in range(n)))
        assert phys.port_area(bore / 1000) * 1e6 == pytest.approx(inside * (2 * r / n) ** 2, rel=0.005)


@needs_uv
@pytest.mark.parametrize("spec", [
    dict(core_mm=32, cell_mm=8, wall_mm=1.83, skin_mm=0.85, port_bore_mm=22.3),    # crumbled, hollow walls, the port's roof hung
    dict(core_mm=28, cell_mm=7, wall_mm=1.48, skin_mm=0.81, port_bore_mm=23.9, voxel_mm=0.49),    # a film across both inlets
    dict(core_mm=56, cell_mm=14, wall_mm=1.11, skin_mm=1.61, port_bore_mm=21.1),   # tents flatter than 45 degrees
])
def test_blocks_that_came_out_unprintable_build_sound(tmp_path, spec):
    r = server.run_model("heat_exchanger", dict(heat_w=50, **spec), str(tmp_path))
    r = r if isinstance(r, dict) else next(x for x in r if isinstance(x, dict))
    assert "error" not in r, r
    c = r["checks"]
    assert c["closed"] and c["metal_pieces"] == 1 and c["hollows"] == 2 and c["unsupported_patch_mm2"] <= 0.5, c
    assert not {"loose_metal", "hollows", "unsupported", "outside_solid", "open_surface"} & set(codes(r)), r["findings"]
    assert c["hollow_cm3"][0] == pytest.approx(c["hollow_cm3"][1], rel=0.03)


@needs_uv
def test_a_small_block_builds_closed_in_one_piece_with_two_waters_a_wall_apart(tmp_path):
    """The build reads the injected params and tents each channel from a gyroid slice four times finer."""
    r = server.run_model("heat_exchanger", dict(heat_w=100, core_mm=20, cell_mm=5, voxel_mm=0.4), str(tmp_path))
    r = r if isinstance(r, dict) else next(x for x in r if isinstance(x, dict))
    assert "error" not in r, r
    c, p = r["checks"], r["parts"][0]
    assert r["passed"], r["findings"]
    assert c["closed"] and c["metal_pieces"] == 1 and c["hollows"] == 2
    assert c["hollow_cm3"][0] == pytest.approx(c["hollow_cm3"][1], rel=0.03)     # the two waters get the same room
    assert c["wall_min_mm"] == pytest.approx(0.5, abs=0.01)
    assert c["unsupported_mm2"] < 1 and c["pockets_filled_mm3"] < 10
    assert c["triangles"] < 0.7 * c["triangles_meshed"] and c["thinned_moved_mm"] <= 0.03
    assert c["outside_off_mm"] < 0.5 and c["outside_volume"] == pytest.approx(1, abs=0.005)     # the STEP is the print's outside
    d = server.make_drawing(str(tmp_path / p["step"]), str(tmp_path / "design.json"))
    assert len(d["holes"]) == 2 and all(h.startswith("2× Ø10.1 ") for h in d["holes"]), d      # each water's two ports
    assert p["size_mm"] == pytest.approx(r["sizing"]["size_mm"], abs=0.06)          # (sizing rounds to 0.1)
    assert r["mass_g"] == pytest.approx(p["volume_mm3"] * 2670e-6, rel=1e-4) and 10 < r["mass_g"] < 60
    assert (tmp_path / "stl" / "heat_exchanger.stl").stat().st_size == 84 + 50 * c["triangles"]
    part = json.loads((tmp_path / "design.json").read_text())["parts"][0]
    assert part["form"] == "mesh" and part["params"]["cell_mm"] == 5


def test_every_printed_alloy_sizes_a_block_and_the_poor_conductors_lose_little():
    """Water films, not the wall, hold most of the heat back: a wall of nickel alloy (10 W/m K) moves within 15 % of
    a copper one (320). Copper needs its 0.8 mm wall, so all are sized with it."""
    from scotty.fea import TABLE
    heat = {}
    for k in (k for k, m in TABLE.items() if m.get("prints")):
        s = sized(dict(material=k, core_mm=40, cell_mm=5, wall_mm=0.8))
        assert "error" not in s, (k, s)
        heat[k] = s["checks"]["heat_low_w"]
    assert len(heat) == 7
    assert heat["CuCrZr printed"] > heat["AlSi10Mg"] > heat["316L printed"] > heat["IN625 printed"]
    assert heat["IN625 printed"] > 0.85 * heat["CuCrZr printed"]
