"""fatigue_check: Shigley's worked examples (evals/validation/fatigue_shigley.py holds them as a golden), stresses taken
from stress_and_modes results and run records, a spectrum built from vibration_check's orders, and its findings."""
import json
import math

from scotty import fatigue, server

K = fatigue.KPSI
FEA = dict(peak_away_MPa=dict(von_mises=40.0), solids=[dict(id=2, peak_away_MPa=dict(von_mises=10.0))])
VIB = dict(orders={"1P": 1, "2P": 2, "blade pass": 2, "blade pass x2": 4}, bands={"hover": [8500, 11500]}, full_rpm=20000)


def test_shigley_ex_6_10_gerber_goodman_langer():
    s = 8 / (math.pi / 4 * 1.5 ** 2) * K
    p = server.fatigue_check([dict(id="bar", material=dict(uts_MPa=100 * K, yield_MPa=84 * K), surface="machined",
                                   loading="axial", Kf=1.85, alt=s, mean=s)], reliability=0.5)["parts"][0]
    assert math.isclose(p["Se_MPa"] / K, 33.9, rel_tol=2e-3)
    assert math.isclose(p["gerber_sf"], 3.66, rel_tol=3e-3) and math.isclose(p["yield_sf"], 5.01, rel_tol=2e-3)
    assert p["goodman_sf"] < p["gerber_sf"]                    # Goodman is the more cautious line
    assert p["life_cycles"] is None                            # under a steel's endurance limit: no crack


def test_stress_from_results_records_and_the_table(tmp_path):
    rec = tmp_path / "rec.json"
    rec.write_text(json.dumps(dict(result=FEA)))
    r = server.fatigue_check([dict(id="arm", material="6061-T6", alt=FEA, mean=str(rec), mean_scale=0.5, hz=100),
                              dict(id="clip", material="PETG", alt=FEA, solid=2)])
    arm, clip = r["parts"]
    assert arm["alt_MPa"] == 40 and arm["mean_MPa"] == 20 and clip["alt_MPa"] == 10
    assert arm["endurance_MPa"] == 96.5 and arm["endurance_cycles"] == 5e8 and arm["marin"]["ke"] == 0.8139
    assert arm["life_cycles"] and arm["life_hours"] == round(arm["life_cycles"] / 100 / 3600, 2)   # aluminium: no limit
    assert "gerber_sf" in arm and "gerber_sf" not in clip and clip["endurance_from"].startswith("est")
    assert clip["marin"]["ka"] == 1 and "record" in r


def test_miner_over_vibration_orders_and_findings():
    spec = [dict(name="hover", order="blade pass", hours=100), dict(name="sprints", order="blade pass", throttle="full",
                                                                      hours=5, alt_scale=2)]
    r = fatigue.check([dict(id="arm", material="6061-T6", alt=60, mean=10)], spec, VIB, life_hours_required=1000)
    m = r["parts"][0]["miner"]
    assert m["blocks"][0]["hz"] == round(2 * 10000 / 60, 2) and m["blocks"][0]["cycles"] == round(100 * 3600 * 2 * 10000 / 60)
    assert m["blocks"][1]["hz"] == round(2 * 20000 / 60, 2)
    assert math.isclose(m["damage"], sum(b["damage"] for b in m["blocks"]), rel_tol=1e-4)
    assert math.isclose(m["life_hours"], 105 / m["damage"], abs_tol=0.06)
    assert any(f["code"] in ("fatigue_life_short", "fatigue_spectrum_fails") for f in r["findings"])
    y = fatigue.check([dict(id="x", material="PLA", alt=40, mean=20)])
    assert {f["code"] for f in y["findings"]} >= {"fatigue_yields"}


def test_bad_input_is_an_error_not_a_crash():
    assert "error" in fatigue.check([dict(id="a", material="unobtainium", alt=1)])
    assert "error" in fatigue.check([dict(id="a", material="PLA", alt=1, surface="sanded")])
    assert "error" in fatigue.check([dict(id="a", material="PLA")])
    assert "error" in fatigue.check([dict(id="a", material="PLA", alt=1)], [dict(order="1P", hours=1)])


def test_a_printed_metal_is_judged_on_its_as_printed_skin():
    life = lambda **kw: server.fatigue_check([dict(id="p", alt=30, material="AlSi10Mg", **kw)], reliability=0.5)["parts"][0]["Se_MPa"]
    assert life() == life(surface="as-printed") > life(surface="as-forged")          # the measured figure has the skin in it already
    assert fatigue.endurance(dict(name="x", kind="metal", uts_MPa=1000, prints={}))[0] == 500
    assert fatigue.endurance(dict(name="x", kind="metal", uts_MPa=1000, prints=dict(wall=1)))[0] == 130
