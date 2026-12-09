"""battery_cells (PyBaMM): Chen2020's LG M50 against its rated 5 Ah, the tool's own sets at a slow discharge, the cold
taking capacity away, and the tool on synthetic packs with flight_sim's Pack alongside.

The LG INR21700 M50's product specification (LG Chem, 2016): 5.0 Ah nominal at 0.2C to 2.5 V (4.85 Ah minimum),
charged to 4.2 V. Chen et al. 2020 (J. Electrochem. Soc. 167 080534) measured PyBaMM's Chen2020 set from it."""
import json

import pytest

from scotty import cells as C

LI = C.SETS["li-ion"]["upd"]
RUNS = [dict(set="Chen2020", ambient_c=25, cutoff=2.5, current=5.0, t_max_s=3 * 3600, thermal="isothermal"),     # 1C
        dict(set="Chen2020", ambient_c=25, cutoff=2.5, current=0.5, t_max_s=12 * 3600, thermal="isothermal"),    # 0.1C
        dict(set="ORegan2022", upd=LI, ambient_c=25, cutoff=2.5, current=0.5, t_max_s=12 * 3600, thermal="isothermal"),
        dict(set="Ecker2015", upd=C.SETS["lipo"]["upd"], ambient_c=25, cutoff=3.0, current=0.75, t_max_s=12 * 3600,
             thermal="isothermal")]
COLD = [dict(set=s, upd=C.SETS[c]["upd"], ambient_c=a, cutoff=C.SETS[c]["cutoff"], current=0.5 * C.SETS[c]["ah"],
             t_max_s=4 * 3600) for s, c in (("ORegan2022", "li-ion"), ("Ecker2015", "lipo")) for a in (25, 0, -20)]


@pytest.fixture(scope="module")
def runs():
    r = C.cells(RUNS + COLD)
    assert all("error" not in x for x in r), r
    return r


def test_chen2020_gives_the_m50s_rated_capacity(runs):
    """1C at 25 C to 2.5 V: 4.99 Ah against the rated 5.0; 0.1C: 5.13 (within 3 %)."""
    one, tenth = runs[0], runs[1]
    assert abs(one["ah"] / 5.0 - 1) < 0.03 and abs(one["minutes"] - 60) < 2, one
    assert abs(tenth["ah"] / 5.0 - 1) < 0.03 and tenth["ah"] > one["ah"], tenth


def test_the_tools_own_sets_hold_their_rated_capacity_slowly(runs):
    """0.1C: O'Regan 2022's M50T 4.90 Ah of 5 (to 2.5 V); Ecker 2015's Kokam pouch, built up to its 48 layers, 8.06 Ah
    to 3.0 V against its nominal 7.5 (the set holds 7 % more than the label)."""
    assert abs(runs[2]["ah"] / 5.0 - 1) < 0.05, runs[2]
    assert 0 < runs[3]["ah"] / 7.5 - 1 < 0.1, runs[3]


def test_cold_takes_capacity_away(runs):
    """0.5C to the cut-off: the M50T 3.98, 3.60, 2.92 Ah at 25, 0, -20 C (73 % at -20: flight_sim's Pack takes 75 %)."""
    for k in (4, 7):
        warm, zero, cold = (x["ah"] for x in runs[k:k + 3])
        assert warm > zero > cold and cold < 0.85 * warm, runs[k:k + 3]
        assert runs[k + 2]["sag_v"] > runs[k]["sag_v"], runs[k:k + 3]
    assert 0.6 < runs[6]["ah"] / runs[4]["ah"] < 0.85


def design(tmp_path, **pack):
    (tmp_path / "d.json").write_text(json.dumps(dict(name="cells", flight=dict(pack=pack), requirements=dict(flight_min=30))))
    return str(tmp_path / "d.json")


def test_a_li_ion_hover_against_flight_sims_pack(tmp_path):
    """6S2P of 5 Ah cells hovering at 250 W (about 1.2C): each ambient has both models, and their gap is reported."""
    r = C.run(dict(design=design(tmp_path, series=6, parallel=2, capacity_mah=5000, cell="li-ion", hover_W=250)))
    assert "error" not in r, r
    assert r["set"] == "ORegan2022" and [a["ambient_c"] for a in r["ambients"]] == [25, 0, -20]
    warm = r["ambients"][0]
    assert 25 < warm["pybamm"]["minutes"] < 50 and 25 < warm["pack_sim"]["minutes"] < 55, warm
    assert warm["pybamm"]["trace"][0][1] > 3.9 and warm["pybamm"]["peak_c"] > 25
    assert "minutes_pct" in warm["pack_vs_pybamm"]
    cold = r["ambients"][-1]
    assert cold["pybamm"]["minutes"] < warm["pybamm"]["minutes"] and cold["pack_sim"]["minutes"] < warm["pack_sim"]["minutes"]
    ids = {f["id"]: f["severity"] for f in r["findings"]}
    assert ids.get("cells_short_-20C") == "function", r["findings"]
    assert ids.get("pack_model_-20C") == "improve", r["findings"]


def test_a_lipo_profile_and_what_it_refuses(tmp_path):
    """4S 1300 mAh on a punch-out (15C) then cruise (4.6C) at 25 C; an M50 at 3C flags safety; bad input is refused."""
    d = design(tmp_path, series=4, capacity_mah=1300, cell="lipo")
    r = C.run(dict(design=d, profile=[[0, 20], [5, 20], [6, 6]], ambient_c=[25]))
    assert "error" not in r and r["set"] == "Ecker2015", r
    a = r["ambients"][0]
    assert a["pybamm"]["minutes"] and a["pack_sim"]["minutes"] and a["pybamm"]["sag_v"] > a["pack_sim"]["sag_v"], a
    assert any("no RC LiPo" in n for n in r["notes"])
    hot = C.run(dict(design=design(tmp_path, series=1, capacity_mah=5000, cell="li-ion"), profile=[[0, 15]],
                     ambient_c=[30]))                                       # an M50 at 3C on a 30 C day
    assert any(f["severity"] == "safety" for f in hot["findings"]), hot["findings"]
    assert "hover_W" in C.run(dict(design=d))["error"]
    assert "profile" in C.run(dict(design=d, profile=[[5, 1], [0, 1]]))["error"]
    assert "flight.pack" in C.run(dict(design=design(tmp_path, series=4)))["error"]
