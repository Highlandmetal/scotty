"""run_model and sweep_model on the pack model: the spec's ranges and named cell, the parallel count it picks, each
check failing, the built parts' masses by hand, and one cell against the Molicel P45B data sheet. The builds make
~/.cache/scotty/cad with uv."""
import json
import math
import shutil
from pathlib import Path

import pytest

from scotty import models, server
from scotty.models import pack

needs_uv = pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not installed")


def sized(tmp_path, **spec):
    s = models.size("pack", spec, str(tmp_path))
    assert "error" not in s, s
    return s, {f["code"]: f["level"] for f in s["findings"]}


def test_the_pack_is_listed_with_its_spec():
    m = {x["model"]: x for x in server.list_models()["models"]}["pack"]
    fields = {f["name"]: f for f in m["spec"]}
    assert fields["cell"]["choices"] == ["li-ion", "lipo", "lihv"] and (fields["series"]["min"], fields["series"]["max"]) == (1, 12)
    assert all(f["about"] and ("choices" in f or f["min"] < f["max"]) for f in fields.values())
    assert len(m["checks"]) == 5 and {"series", "parallel", "mass_g", "temp_peak_c"} <= set(m["numbers"])


@pytest.mark.parametrize("spec, says", [
    (dict(cell="nimh"), "cell: no choice called 'nimh': name one of li-ion, lipo, lihv"),
    (dict(cell=3), "cell: no choice called 3"),
    (dict(series=13), "series = 13 is outside the allowed range, 1 to 12"),
    (dict(voltage_v=46), "voltage_v = 46 V is 13 li-ion cells in series, outside the allowed range, 1 to 12 (3.6 to 43.2 V)"),
    (dict(peak_a=5), "peak_a = 5 A is outside the allowed range for continuous_a = 20 A, 20 to 800 A"),
    (dict(parallel=21), "parallel = 21 is outside the allowed range, 1 to 20"),
    (dict(cutoff_v=2.0), "cutoff_v = 2 V is outside the allowed range, 2.5 to 3.7 V"),
    (dict(continuous_a=400, peak_a=400, cell_max_a=5), "the spec needs 80 of this cell in parallel, over the 20 this model builds"),
    (dict(peak_a=800, ambient_c=-20), "no pack of up to 20 of this cell in parallel meets the spec: at 6S20P, at the end of the run the 800 A peak"),
])
def test_a_bad_spec_is_refused_and_nothing_is_built(tmp_path, spec, says):
    r = server.run_model("pack", spec, str(tmp_path / "out"))
    assert says in r.get("error", ""), r
    assert not (tmp_path / "out").exists()


def test_the_default_is_six_in_series_and_the_fewest_in_parallel_that_pass(tmp_path):
    s, f = sized(tmp_path)
    c = s["checks"]
    assert s["sizing"]["layout"] == "6S2P" and s["sizing"]["parallel_chosen"] and s["passed"] and not f
    assert (c["nominal_v"], c["capacity_ah"], c["energy_wh"], c["cells_mass_g"]) == (21.6, 9.0, 194.4, 840.0)
    r = 0.077 / 4.5                                      # flight_sim.R_AH over the cell's Ah
    assert s["sizing"]["cell_r_mohm"] == pytest.approx(r * 1000, abs=0.01)
    assert c["cell_a"]["continuous"] == 10 and c["sag_v"]["continuous"] == pytest.approx(6 * r * 10, abs=1e-3)
    assert c["run"]["used_pct"] == pytest.approx(100 * 20 * 0.25 / 9.0, abs=0.1) and c["run"]["cutoff_at_min"] is None
    start_w = 12 * r * 10 ** 2                           # I2R in 12 cells before they warm (their resistance then falls)
    assert 0.7 * start_w < c["heat_w"] <= start_w
    assert 0 < c["temp"]["rise_c"] < c["heat_w"] * 900 / (840 * 0.95)    # under the rise with no cooling at all
    one, f1 = sized(tmp_path, parallel=1)                # one fewer in parallel does not pass
    assert not one["passed"] and f1["pack_small"] == "function"


@pytest.mark.parametrize("spec, layout", [
    (dict(capacity_ah=20), "6S5P"),                      # 4.5 Ah cells: 5 make 22.5 Ah
    (dict(energy_wh=500), "6S6P"),                       # 500 Wh / 21.6 V = 23.1 Ah
    (dict(continuous_a=100, peak_a=100, run_min=1, cell_max_a=30, strip_width_mm=20, strip_thickness_mm=0.5), "6S4P"),   # 25 A a cell
    (dict(series=4, cell="lihv", cell_capacity_mah=1500, cell_max_a=100, continuous_a=30, peak_a=60, run_min=2), "4S1P"),
    (dict(voltage_v=14.8, cell="lipo"), "4S2P"),
])
def test_the_count_follows_the_capacity_the_energy_and_the_cell_rating(tmp_path, spec, layout):
    s, _ = sized(tmp_path, **spec)
    assert s["sizing"]["layout"] == layout and s["passed"], s["findings"]


@pytest.mark.parametrize("spec, code, level", [
    (dict(parallel=1), "pack_small", "function"),
    (dict(parallel=2, capacity_ah=10), "pack_small", "function"),
    (dict(parallel=2, energy_wh=200), "pack_small", "function"),
    (dict(parallel=2, continuous_a=100, peak_a=100, run_min=1), "cell_current", "function"),
    (dict(parallel=2, peak_a=95, cell_r_mohm=5), "cell_peak", "improve"),
    (dict(parallel=2, cutoff_v=3.6), "sag_continuous", "function"),
    (dict(parallel=2, peak_a=60), "sag_peak", "function"),
    (dict(series=1, parallel=1, continuous_a=45, peak_a=45, run_min=5, cutoff_v=2.5, ambient_c=40), "cells_hot", "safety"),
    (dict(strip_width_mm=5, strip_thickness_mm=0.1), "strip_hot", "function"),
])
def test_each_check_can_fail(tmp_path, spec, code, level):
    s, f = sized(tmp_path, **spec)
    assert f.get(code) == level, s["findings"]
    assert s["passed"] == (level == "improve" and set(f.values()) == {"improve"})
    assert s["findings"][0]["level"] == min(f.values(), key=models.LEVELS.index)        # worst first


def test_left_to_choose_the_model_adds_cells_until_the_peak_holds_and_more_in_the_cold(tmp_path):
    warm, _ = sized(tmp_path, peak_a=60)
    cold, _ = sized(tmp_path, peak_a=60, ambient_c=-20)
    assert warm["passed"] and cold["passed"]
    assert 2 < warm["checks"]["parallel"] < cold["checks"]["parallel"]
    assert warm["checks"]["cell_v_end"]["peak"] >= 3.3 and cold["checks"]["cell_v_end"]["peak"] >= 3.3


def test_the_strip_balance_is_the_hand_formula(tmp_path):
    s, _ = sized(tmp_path, parallel=4, continuous_a=24, strip_width_mm=8, strip_thickness_mm=0.15)
    st = s["checks"]["strip"]
    w, t, i = 8e-3, 0.15e-3, 24 / 4
    rise = i * i * 6.99e-8 * (1 + 0.006 * 40) / (w * t * 10 * (w + 2 * t))       # I2 rho / (A h (w + 2t)), rho at 60 C
    assert st["link_a"] == 6 and st["rise_c"] == pytest.approx(rise, abs=0.06) and st["temp_c"] == pytest.approx(25 + rise, abs=0.06)
    assert st["carries_a"] == pytest.approx(i * math.sqrt(35 / rise), abs=0.06)


def test_one_cell_delivers_what_the_p45b_data_sheet_says_within_ten_percent(tmp_path):
    """Molicel INR-21700-P45B: at least 4200, 4150 and 4100 mAh at 4.5, 10 and 20 A to 2.5 V at 23 C, 16.2 Wh, 70 g
    (the data sheet's numbers as resellers' listings give them). The model, on its estimated resistance, gives the
    typical 4500 mAh at low current and falls less with current than the cell's minimum does: 7 to 9 % over."""
    for amps, book in ((4.5, 4200), (10, 4150), (20, 4100)):
        s, _ = sized(tmp_path, series=1, parallel=1, continuous_a=amps, peak_a=amps, run_min=4.5 / amps * 72,
                     cutoff_v=2.5, ambient_c=23)
        mah = amps * s["checks"]["run"]["cutoff_at_min"] / 60 * 1000
        assert book <= mah <= 1.10 * book, (amps, mah)
    assert (s["checks"]["energy_wh"], s["checks"]["cells_mass_g"]) == (16.2, 70.0)


@pytest.fixture(scope="module")
def default(tmp_path_factory):
    out = tmp_path_factory.mktemp("pack")
    return out, server.run_model("pack", {}, str(out))


@needs_uv
def test_the_default_pack_is_built_as_cells_holders_and_strips_with_their_masses(default):
    out, r = default
    assert "error" not in r, r
    assert r["passed"] and not r["findings"], r["findings"]
    p = {x["id"]: x for x in r["parts"]}
    assert list(p) == ["cells", "holders", "strips"] and all((out / x["step"]).stat().st_size > 5_000 for x in p.values())
    d, ln, pitch, w, t = pack.CELL_D, pack.CELL_L, pack.CELL_D + 1, 10, 0.3
    assert p["cells"]["volume_mm3"] == pytest.approx(12 * math.pi / 4 * d * d * ln, rel=1e-4)
    assert p["cells"]["mass_g"] == pytest.approx(12 * 70, rel=1e-3)                      # the cells weigh what cell_g says
    x, y = pitch + d + 2 * pack.WALL, 5 * pitch + d + 2 * pack.WALL
    holders = 2 * pack.HOLDER_H * (x * y - 12 * math.pi * (d / 2 + pack.CLEARANCE) ** 2)
    assert p["holders"]["volume_mm3"] == pytest.approx(holders, rel=1e-4)
    assert p["holders"]["mass_g"] == pytest.approx(holders * 1270e-6, rel=1e-3)          # PETG
    strips = 2 * 6 * (pitch + w) * w * t + 5 * 2 * w * (pitch + w) * t                   # a strip a row at each end; 2 links a pair of rows
    assert p["strips"]["volume_mm3"] == pytest.approx(strips, rel=1e-4)
    assert p["strips"]["mass_g"] == pytest.approx(strips * 8908e-6, rel=1e-3)            # nickel
    assert r["mass_g"] == pytest.approx(sum(x["mass_g"] for x in p.values()), abs=0.01)
    box = [max(x["box_mm"][1][k] for x in p.values()) - min(x["box_mm"][0][k] for x in p.values()) for k in range(3)]
    assert r["sizing"]["envelope_mm"] == pytest.approx(box, abs=0.06)                    # the envelope it reports is the parts'
    saved = {x["id"]: x for x in json.loads(Path(r["design"]).read_bytes())["parts"]}
    assert saved["holders"]["material"] == "PETG" and saved["cells"]["params"]["parallel"] == 2
    assert Path(r["record"]).is_file()


@needs_uv
def test_a_lipo_pack_is_a_stack_of_pouches_with_no_strip_check(tmp_path):
    r = server.run_model("pack", dict(cell="lipo", cell_capacity_mah=1300, cell_max_a=97.5, continuous_a=40, peak_a=90,
                                      run_min=1.5), str(tmp_path / "out"))
    assert "error" not in r, r
    assert r["sizing"]["layout"] == "6S2P" and r["passed"] and "strip" not in r["checks"]
    assert [x["id"] for x in r["parts"]] == ["cells"] and r["mass_g"] == pytest.approx(12 * 25 * 1.3, rel=1e-3)
    k = (1.3 / 7.5) ** (1 / 3)                           # the Kokam pouch scaled to 1.3 Ah
    assert r["parts"][0]["size_mm"] == pytest.approx([106 * k, 100 * k, 12 * 7.5 * k], abs=0.1)
    assert any("Kokam pouch scaled" in n for n in r["notes"])


@needs_uv
def test_a_sweep_ranks_packs_by_mass_and_takes_a_named_cell(tmp_path):
    r = server.sweep_model("pack", dict(cell_max_a=30), dict(cell=["li-ion", "lipo"], cell_capacity_mah=[3000, 4500]),
                           str(tmp_path / "out"), "min cells_mass_g", build=1)
    assert "error" not in r, r
    assert len(r["rows"]) == 4 and all(x["result"] == "pass" for x in r["rows"])
    best = r["best"]                                     # 12 x 70 g of 4.5 Ah li-ion against 25 g an Ah of lipo
    assert (best["cell"], best["cell_capacity_mah"], best["parallel"], best["cells_mass_g"]) == ("li-ion", 4500, 2, 840)
    assert best["cells_mass_g"] == min(x["cells_mass_g"] for x in r["rows"])
    assert best["built"] and best["cells_mass_g"] < best["mass_g"] < 1.1 * best["cells_mass_g"]     # + holders and strips
    assert [x["mass_g"] for x in r["rows"][1:]] == [None] * 3                             # not built: no mass from a solid
