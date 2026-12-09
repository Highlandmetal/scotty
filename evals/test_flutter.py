"""flutter: the Goland wing against its published 137 m/s, a fit to given frequencies, and a weak wing flagged."""
import json

import numpy as np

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


TAIL = dict(name="tail", sections=[[-5000, 0, 0, 1000, 0], [-5000, 2000, 0, 800, 0]])


def plane(tmp_path, mass_kg, box_mm, at_mm=300, surfaces=(GOLAND, TAIL)):
    """A wing on a body (one part, a box), by default the Goland wing with a rigid tailplane 5 m aft."""
    (tmp_path / "d.json").write_text(json.dumps(dict(parts=[dict(id="body", box=box_mm, mass_g=mass_kg * 1000)],
                                                     flight=dict(surfaces=list(surfaces)))))
    (tmp_path / "assembly").mkdir(exist_ok=True)
    lo, hi = [at_mm - box_mm[0] / 2, -box_mm[1] / 2, -box_mm[2] / 2], [at_mm + box_mm[0] / 2, box_mm[1] / 2, box_mm[2] / 2]
    (tmp_path / "assembly" / "assembly.json").write_text(json.dumps(dict(parts=dict(body=dict(at=[at_mm, 0, 0], lo=lo, hi=hi)))))
    return flutter.run(dict(design=str(tmp_path / "d.json"), rho=1.02, free=True, v_dive_ms=150))


def test_state_space_on_goland():
    g = flutter.strips(GOLAND["sections"], GOLAND["structure"])
    M, K, sets, bref, _ = flutter.model([dict(g=g, flex=True, x=0 * g["s"], y=g["s"])], None)
    (v, f), dv = flutter.onset(M, K, sets, 1.02, np.linspace(20, 200, 91))
    assert abs(v / 137.0 - 1) < 0.02 and abs(f - 10.7) < 0.3 and dv is None, (v, f, dv)


def test_free_on_a_heavy_body_is_clamped(tmp_path):
    r = plane(tmp_path, 1e7, [10000, 10000, 10000])
    for case in ("symmetric", "antisymmetric"):
        assert abs(r["free"][case]["flutter_ms"] / 137.0 - 1) < 0.02, r["free"]
    assert r["free"]["fins_left_out"] == [] and any("free in heave" in n for n in r["notes"])


def test_free_on_a_light_body(tmp_path):
    r = plane(tmp_path, 2000, [4000, 12000, 1000])
    assert r["free"]["symmetric"]["flutter_ms"] and r["free"]["antisymmetric"]["flutter_ms"], r["free"]
    print("Goland on a 2 t body:", r["free"], [f["id"] for f in r["findings"]])
    assert "error" in plane(tmp_path, 200, [400, 400, 400])                 # lighter than the wing itself
    (tmp_path / "assembly" / "assembly.json").unlink()
    assert "assemble_in_blender" in flutter.run(dict(design=str(tmp_path / "d.json"), free=True))["error"]


def test_body_freedom_flutter_of_a_flying_wing(tmp_path):
    """A soft flying wing: clamped, it holds to 261 m/s; free, its short period climbs into its 3 Hz bending (the
    flying-wing body-freedom flutter of the literature) far sooner, and sooner with less pitch inertia."""
    soft = dict(GOLAND, structure=dict(GOLAND["structure"], EI_Nm2=1.5e6, GJ_Nm2=2.0e6))
    r = {iy: plane(tmp_path, 1500, [(12 * iy / 1500) ** 0.5 * 1000, 7000, 100], -400, [soft]) for iy in (2000, 600)}         # 600 last: the files left are its
    clamped = r[600]["surfaces"]["goland"]
    c = r[600]["free"]["symmetric"]
    assert clamped["flutter_ms"] > 250 and c["flutter_ms"] < 0.5 * clamped["flutter_ms"], r[600]
    assert "body freedom" in c["kind"] and c["flutter_Hz"] < 1.2 * clamped["bend_Hz"]
    assert r[2000]["free"]["symmetric"]["flutter_ms"] > c["flutter_ms"]
    assert any(f["id"] == "free_symmetric_flutter" and f["severity"] == "safety" for f in
               flutter.run(dict(design=str(tmp_path / "d.json"), rho=1.02, free=True, v_max_ms=150))["findings"])
