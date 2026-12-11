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
    r = run(tmp_path, [GOLAND], rho=1.02, sound_ms=0, aero="strip")      # incompressible 2D strips, as published
    g = r["surfaces"]["goland"]
    assert abs(g["flutter_ms"] / 137.0 - 1) < 0.01, g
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


def plane(tmp_path, mass_kg, box_mm, at_mm=300, surfaces=(GOLAND, TAIL), aero="strip"):
    """A wing on a body (one part, a box), by default the Goland wing with a rigid tailplane 5 m aft."""
    (tmp_path / "d.json").write_text(json.dumps(dict(parts=[dict(id="body", box=box_mm, mass_g=mass_kg * 1000)],
                                                     flight=dict(surfaces=list(surfaces)))))
    (tmp_path / "assembly").mkdir(exist_ok=True)
    lo, hi = [at_mm - box_mm[0] / 2, -box_mm[1] / 2, -box_mm[2] / 2], [at_mm + box_mm[0] / 2, box_mm[1] / 2, box_mm[2] / 2]
    (tmp_path / "assembly" / "assembly.json").write_text(json.dumps(dict(parts=dict(body=dict(at=[at_mm, 0, 0], lo=lo, hi=hi)))))
    return flutter.run(dict(design=str(tmp_path / "d.json"), rho=1.02, free=True, v_dive_ms=150, sound_ms=0, aero=aero))


def test_state_space_on_goland():
    g = flutter.strips(GOLAND["sections"], GOLAND["structure"], lifting=False)
    M, K, sets, bref, _ = flutter.model([dict(g=g, flex=True, x=0 * g["s"], y=g["s"])], None)
    (v, f), dv = flutter.onset(M, K, sets, 1.02, np.linspace(20, 200, 91))
    assert abs(v / 137.0 - 1) < 0.02 and abs(f - 10.7) < 0.3 and dv is None, (v, f, dv)


def test_free_on_a_heavy_body_is_clamped(tmp_path):
    r = plane(tmp_path, 1e7, [10000, 10000, 10000])
    for case in ("symmetric", "antisymmetric"):
        assert abs(r["free"][case]["flutter_ms"] / 137.0 - 1) < 0.02, r["free"]
    assert r["free"]["fins_left_out"] == [] and any("free in heave" in n for n in r["notes"])


def test_lifting_surface_free_matches_clamped(tmp_path):
    """The modified strip analysis in both forms: the time domain (Jones's lags) on a heavy body agrees with the clamped
    V-g (exact C(k)), and the finite wing's lift relief puts the Goland wing past its 2D strip-theory 137 m/s."""
    r = plane(tmp_path, 1e7, [10000, 10000, 10000], aero="lifting_surface")
    v = r["surfaces"]["goland"]["flutter_ms"]
    assert 150 < v < 200 and abs(r["free"]["symmetric"]["flutter_ms"] / v - 1) < 0.02, (v, r["free"])


def test_free_fits_given_frequencies(tmp_path):
    """free uses the EI and GJ fitted to f_bend_Hz and f_tors_Hz, as clamped does (it took them unscaled, so a wing given
    by its tap-test frequencies diverged at 2 m/s)."""
    g = flutter.surface(GOLAND["sections"], GOLAND["structure"], 1.02, sound=None, lifting=False)
    st = {k: v for k, v in GOLAND["structure"].items() if k not in ("EI_Nm2", "GJ_Nm2")}
    r = plane(tmp_path, 1e7, [10000, 10000, 10000], surfaces=(dict(GOLAND, structure=dict(st, f_bend_Hz=g["bend_Hz"], f_tors_Hz=g["torsion_Hz"])), TAIL))
    assert abs(r["free"]["symmetric"]["flutter_ms"] / 137.9 - 1) < 0.01 and not r["free"]["symmetric"]["still_root_grows_ms"], r["free"]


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


def test_theodorsen_is_exact():
    """C(k) against scipy.special.hankel2's H1 / (H1 + i H0), computed once and written down here."""
    want = {0.05: 0.9090089974773355 - 0.13064438969385625j, 0.1: 0.831924104965276 - 0.17230222873419498j,
            0.5: 0.5979360642501321 - 0.15070950316263532j, 1.0: 0.539434871077794 - 0.10027290286410774j}
    got = flutter.theodorsen(np.array(list(want)))
    assert np.max(np.abs(got - np.array(list(want.values())))) < 1e-12, got


def test_crossing_read_between_samples():
    """The g = 0 crossing is interpolated: the Goland answer holds to 0.1 % whatever the strip count (the old first
    sample past g = 0 moved it by up to 1 %)."""
    v = []
    for n in (41, 61):
        g = flutter.strips(GOLAND["sections"], GOLAND["structure"], n)
        v.append(flutter.flutter(g["s"], g["b"], g["a"], g["m"], g["s_a"], g["i_a"], g["ei"], g["gj"], 1.02)[0])
    assert abs(v[0] / v[1] - 1) < 1e-3 and abs(v[1] / 137.0 - 1) < 0.01, v


def test_sweep_and_mach(tmp_path):
    """A swept wing (AGARD 445.6's planform, model 4's mass and frequencies; measured 116.9 m/s at Mach 0.338): strips
    normal to the elastic axis, the modified strip analysis. Swept back it reads within 10 % (2D strips: 17 % low, they
    overload the tip); swept forward the
    bending slope washes in, softening bending away from torsion, so it flutters later (a forward-swept wing's limit is
    divergence instead); compressibility lowers it a little."""
    import math
    cr, ct, span = 558.7, 368.2, 762.0
    tip = span + 0.25 * (cr - ct)
    st = dict(f_bend_Hz=9.80, f_tors_Hz=39.07, mass_kg=1.772, ea_frac=0.5, cg_frac=0.447, r_cg_frac=0.228)
    wing = lambda x: [dict(name="w", sections=[[0, 0, 0, cr, 0], [x, span, 0, ct, 0]], structure=st)]
    back = run(tmp_path, wing(-tip), rho=1.139, sound_ms=0)["surfaces"]["w"]
    fwd = run(tmp_path, wing(tip), rho=1.139, sound_ms=0)["surfaces"]["w"]
    comp = run(tmp_path, wing(-tip), rho=1.139, sound_ms=345.8)["surfaces"]["w"]
    assert abs(back["flutter_ms"] / 116.9 - 1) < 0.10 and abs(back["span_m"] - span / math.cos(math.radians(43.15)) / 1000) < 0.01, back
    assert (fwd["flutter_ms"] or 1e9) > back["flutter_ms"] > comp["flutter_ms"], (fwd, comp)
