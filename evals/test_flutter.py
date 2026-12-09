"""flutter: the Goland wing against its published 137 m/s, a fit to given frequencies, and a weak wing flagged."""
import json

from scotty import flutter

C, L = 1828.8, 6096.0
GOLAND = dict(name="goland", sections=[[0, 0, 0, C, 0], [0, L, 0, C, 0]],
              structure=dict(EI_Nm2=9.77e6, GJ_Nm2=0.987e6, mass_kg_m=35.71, ea_frac=0.33, cg_frac=0.43,
                             r_cg_frac=(8.64 / 35.71) ** 0.5 / (C / 1000)))


def run(tmp_path, surfaces, **kw):
    (tmp_path / "d.json").write_text(json.dumps(dict(flight=dict(surfaces=surfaces))))
    return flutter.run(dict(design=str(tmp_path / "d.json"), **kw))


def test_goland(tmp_path):
    r = run(tmp_path, [GOLAND], rho=1.02)
    g = r["surfaces"]["goland"]
    assert abs(g["flutter_ms"] / 137.0 - 1) < 0.03, g
    assert abs(g["mass_kg"] - 35.71 * 6.096) < 0.5


def test_fits_frequencies(tmp_path):
    st = dict(GOLAND["structure"])
    del st["EI_Nm2"], st["GJ_Nm2"]
    r = run(tmp_path, [dict(GOLAND, structure=dict(st, f_bend_Hz=2.0, f_tors_Hz=6.0, root=dict(k_flap_Nm_rad=5e7, k_pitch_Nm_rad=5e6)))])
    g = r["surfaces"]["goland"]
    assert abs(g["bend_Hz"] - 2.0) < 0.02 and abs(g["torsion_Hz"] - 6.0) < 0.06, g
    assert g["fitted_to_frequencies"] == ["EI", "GJ"]


def test_flags_a_weak_wing(tmp_path):
    weak = dict(GOLAND, structure=dict(GOLAND["structure"], GJ_Nm2=0.2e6))
    r = run(tmp_path, [weak], v_max_ms=120)
    ids = {f["id"]: f["severity"] for f in r["findings"]}
    assert ids.get("goland_flutters") == "safety", r
    assert r["surfaces"]["goland"]["flutter_ms"] < 120
    assert "error" in run(tmp_path, [dict(GOLAND, structure=dict(mass_kg=10))])
