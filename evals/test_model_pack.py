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


def test_the_strip_is_a_fin_with_its_own_heat_welded_to_the_cans(tmp_path):
    s, _ = sized(tmp_path, parallel=4, continuous_a=24, strip_width_mm=8, strip_thickness_mm=0.15)
    st, cans = s["checks"]["strip"], s["checks"]["temp"]["peak_c"]
    w, t, i, L = 8e-3, 0.15e-3, 24 / 4, (pack.CELL_D + 1) / 1000
    rho = 9.6e-8 * (1 + 0.0044 * 40)                     # Nickel 200 at the cells' 60 C limit
    q = i * i * rho / (w * t) ** 2                       # W/m3
    assert st["link_a"] == 6 and st["cans_c"] == cans
    assert st["rise_c"] == pytest.approx(q * L * L / (8 * 70.3), rel=0.1)           # pure conduction, q L2 / 8k: the air takes ~6 %
    assert st["rise_c"] < q * L * L / (8 * 70.3) and st["temp_c"] == pytest.approx(cans + st["rise_c"], abs=0.06)
    assert st["carries_a"] == pytest.approx(i * math.sqrt((60 - cans) / st["rise_c"]), rel=0.02)
    long_strip = i * i * rho / (w * t * 10 * (w + 2 * t))                           # the old balance, no conduction
    assert long_strip > 10 * st["rise_c"]                                          # 98 K against 2.4 K


# Molicel's own data sheets, typical discharge to 2.5 V at 23 C read off their rate graphs (+-30 mAh): mAh delivered and
# the volts at half the rated charge. P45B: Product Data Sheet INR-21700-P45B v1.2 (molicel.com), 15 mOhm DC, 70 g.
# P28A: Product Data Sheet INR-18650-P28A, 20 mOhm DC (10 A, 1 s), 46 g.
MAKER = {"P45B": (4500, 15, 70, [(4.5, 4580, 3.66), (10, 4560, 3.60), (20, 4540, 3.50), (30, 4520, 3.41), (45, 4440, 3.27)]),
         "P28A": (2800, 20, 46, [(2.8, 2730, 3.60), (10, 2726, 3.46), (20, 2775, 3.31), (30, 2726, 3.18)])}


@pytest.mark.parametrize("cell", MAKER)
def test_one_cell_delivers_the_makers_typical_capacity_within_four_percent(tmp_path, cell):
    """The rated capacity in is the data sheet's typical, and the model's delivered charge is within 4 % of the typical
    curve at every rate to the rating (it reads -1.8 to +3.1 %; the maker's own curves scatter about 2 %, the P28A's 20 A
    one delivering 1.7 % more than its 2.8 A one, and the reading is +-30 mAh). The maker's guaranteed minimums (P45B:
    4200, 4150, 4100 mAh at 4.5, 10, 20 A) are under it, as minimums are."""
    mah_in, r, g, rates = MAKER[cell]
    for amps, typ, _ in rates:
        s, _ = sized(tmp_path, series=1, parallel=1, continuous_a=amps, peak_a=amps, run_min=mah_in / 1000 / amps * 72,
                     cutoff_v=2.5, ambient_c=23, cell_capacity_mah=mah_in, cell_r_mohm=r, cell_g=g, cell_max_a=45)
        mah = amps * s["checks"]["run"]["cutoff_at_min"] / 60 * 1000
        assert abs(mah / typ - 1) < 0.04, (amps, mah, typ)
        assert cell != "P45B" or mah > {4.5: 4200, 10: 4150, 20: 4100}.get(amps, 0)


@pytest.mark.parametrize("cell", MAKER)
def test_the_sag_at_half_charge_against_the_makers_curves(cell):
    """Volts at half the rated charge: within 60 mV of the curve up to 10 A, and too high past it, more the higher the
    current (+150 mV at 45 A on the P45B, +244 mV at 30 A on the P28A): the Arrhenius law takes the resistance down
    faster as the cell warms than the makers' curves show. Recorded, not hidden; docs/validation.md."""
    from scotty.flight_sim import Pack
    mah_in, r, g, rates = MAKER[cell]
    area = {"P45B": 5439, "P28A": 4257}[cell] * 1e-6     # the bare can's side, m2
    errs = []
    for amps, _, v_half in rates:
        b = Pack(dict(cell="li-ion", series=1, parallel=1, ah=mah_in / 1000, r_cell=r / 1000, cell_g=g, temp_c=23.0, air_w_k=10 * area))
        for _ in range(round(mah_in / 2000 / amps * 3600)):
            v = b.voltage(amps, 1.0)
        errs.append(v - v_half)
        if amps <= 10:
            assert abs(v - v_half) < 0.08, (amps, v, v_half)
    assert errs == sorted(errs) and 0.1 < errs[-1] < 0.3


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
    assert p["strips"]["mass_g"] == pytest.approx(strips * 8890e-6, rel=1e-3)            # Nickel 200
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


# Measured surface temperature rise of single cells and one pouch module in still air, discharged at constant current
# to the cut-off from the ambient: (cell, chemistry, series, Ah, g, mOhm or None for Scotty's estimate, ambient C,
# cut-off V, the outer area in mm2, [(A, measured K)]). The areas are the bare can's side and ends or the pouch's faces.
MEASURED = [
    ("Samsung INR18650-25R: Powar & Patil, JJMIE 19(3) 2025, doi 10.59038/jjmie/190303", "li-ion", 1, 2.5, 45, None, 25.7, 2.5, 4257,
     [(5, 16.8), (7.5, 20.2)]),
    ("Samsung NMC 21700 4 Ah: Buidin & Mariasiu, Batteries 8, 291 (2022), Table 2 at the cut-off", "li-ion", 1, 4.0, 70, None, 23, 2.5, 5439,
     [(8, 20.3), (12, 29.6)]),
    ("Panasonic NCA 18650 3.1 Ah: same paper", "li-ion", 1, 3.1, 46, None, 23, 2.5, 4257, [(6.2, 32.4), (9.3, 49.7)]),
    ("KeepPower 18650 2.6 Ah: same paper", "li-ion", 1, 2.6, 46, None, 23, 2.5, 4257, [(5.2, 19.1), (7.8, 30.7)]),
    ("Power-Xtra PX105080 5.2 Ah pouch: Ozdemir et al., MHMT'24, doi 10.11159/enfht24.346", "lipo", 1, 5.2, 69.5, 41, 25, 2.75, 10000,
     [(5.2, 14.0)]),
    ("EiG ePLB-C020 20 Ah pouches, 4S, 7 mm gaps: Vehicles 1, 8 (2019), mean of 8 thermocouples", "lipo", 4, 20.0, 364, 3, 25, 2.5, 217224,
     [(40, 10.8), (60, 17.0), (80, 21.9)]),
]


@pytest.mark.parametrize("case", MEASURED, ids=[m[0].split(":")[0] for m in MEASURED])
def test_the_temperature_rise_against_measured_cells(case):
    """At 2C and over, the rise from the pack's surface to still air (h 10 W/m2 K) is 0.5 to 1.1 x the measured one
    (-49 to +6 %); with the old fixed 0.5 W/K a lone cell read 76 to 91 % low and the 4S module 37 to 46 % high. At 1C it
    still reads 43 to 65 % low (reversible, entropic heat is left out: docs/validation.md)."""
    from scotty.flight_sim import Pack, R_AH
    _, chem, S, ah, g, r, amb, cut, area, points = case
    for amps, measured in points:
        b = Pack(dict(cell=chem, series=S, parallel=1, ah=ah, r_cell=r / 1000 if r else R_AH[chem] / ah, cell_g=g,
                      temp_c=amb, air_w_k=10 * area * 1e-6))
        hot = amb
        while b.voltage(amps, 1.0) / S >= cut and b.soc > 0:
            hot = max(hot, b.temp)
        assert 0.5 <= (hot - amb) / measured <= 1.1, (amps, hot - amb, measured)
