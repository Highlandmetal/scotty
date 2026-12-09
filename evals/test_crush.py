"""crush_check (OpenCourant) against hand answers, on made-up bars and blocks. The runs need x86-64 Linux (OpenCourant's
builds and gmsh's wheels); elsewhere they skip and only the checks before a run are tested."""
import json
import math
import time

import pytest

from scotty import crush
from scotty.cfd import write_stl
from scotty.drop_sim import box_tris

linux = pytest.mark.skipif(crush.oc_arch() is None, reason="OpenCourant runs here on x86-64 Linux only")


def design(tmp_path, lo, hi, **part):
    write_stl(tmp_path / "part.stl", box_tris(lo, hi))
    parts = [dict(id="foot", mesh="part.stl", mass_g=10, **part)]
    if part.get("material") == "PLA":                                   # a PLA part holds the pack
        parts.append(dict(id="pack", mass_g=200, held_by=[dict(to="foot", strength_n=100)]))
    (tmp_path / "design.json").write_text(json.dumps(dict(name="t", parts=parts)))
    return str(tmp_path / "design.json")


def crushed(path, **spec):
    r = crush.start(dict(spec, design=path, part="foot", where="local", run_dir=f"{path}.{time.time_ns()}.run"))
    assert "error" not in r, r
    for _ in range(1200):
        s = crush.status(r["run_dir"])
        if "error" in s or "peak_force_n" in s:
            assert "error" not in s, s
            return s
        time.sleep(1)
    raise AssertionError(f"no result in 20 minutes: {s}")


def test_the_checks_before_a_run(tmp_path):
    """Materials by family, overrides, and the errors a run would hit."""
    assert crush.material("PETG-CF")["name"] == "PETG" and crush.material("TPU 95A")["E_MPa"] == 26
    assert crush.material("PLA", dict(yield_MPa=40))["yield_MPa"] == 40
    assert "no printed plastic" in crush.material("6061-T6")
    assert crush.material("resin", dict(E_MPa=1500, yield_MPa=30))["source"].startswith("given")
    p = design(tmp_path, (-5, -5, 0), (5, 5, 10), material="PETG")
    assert "part:" in crush.start(dict(design=p, part="nope"))["error"]
    assert "speed_ms" in crush.start(dict(design=p, part="foot", impact={}))["error"]
    assert "flat or edge" in crush.start(dict(design=p, part="foot", impact=dict(speed_ms=3, onto="wall")))["error"]


@linux
def test_an_elastic_bar_hits_at_rho_c_v(tmp_path):
    """A free 10 x 10 x 100 mm bar, elastic, end on at 5 m/s: it presses rho c v A (777 N) for 2 L / c (164 us) and
    leaves at the speed it came; energy in = out within a few %."""
    p = design(tmp_path, (-5, -5, 0), (5, 5, 100), material="PETG")
    r = crushed(p, impact=dict(speed_ms=5, mass_kg=0), material_overrides=dict(yield_MPa=1e5), mesh_mm=2.5)
    E, rho = 1900e6, 1270
    c = math.sqrt(E / rho)
    assert abs(r["mean_force_n"] / (rho * c * 5 * 1e-4) - 1) < 0.05, r
    assert abs(r["contact_ms"] / (2 * 0.1 / c * 1e3) - 1) < 0.05, r
    assert abs(r["energy_error_pct"]) < 3 and r["rebound_j"] > 0.9 * r["energy_in_j"], r


@linux
def test_a_soft_block_squashes_at_its_yield(tmp_path):
    """A 20 x 20 x 10 mm block of a perfectly plastic stand-in (yield 10 MPa, no cracking) under 0.5 kg at 5 m/s,
    its top 1 mm riding with the mass: squashed evenly on a frictionless floor its area grows as it shortens, so
    the plastic work W crushes the 9 mm below by H (1 - exp(-W / (yield A H))) at a force from yield x area up."""
    p = design(tmp_path, (-10, -10, 0), (10, 10, 10), material="PETG")
    r = crushed(p, impact=dict(speed_ms=5, mass_kg=0.5), mesh_mm=2, crush_limit_mm=1,
                material_overrides=dict(E_MPa=2000, yield_MPa=10, tangent_MPa=0, fail_strain=10))
    H, F = 9.0, 10 * 400
    assert abs(r["crush_mm"] / (H * (1 - math.exp(-r["plastic_j"] * 1e3 / (F * H)))) - 1) < 0.05, r
    assert F < r["mean_force_n"] < 1.2 * F and r["plastic_j"] > 0.95 * r["energy_in_j"], r
    assert abs(r["energy_error_pct"]) < 3 and not r["cracked"], r
    assert [f["code"] for f in r["findings"]] == ["crushes_too_far"] and r["k_n_mm"] > 0, r


@linux
def test_a_pla_rod_cracks_and_the_pack_it_holds_makes_it_safety(tmp_path):
    """A PLA rod at 60 m/s (a Taylor test) mushrooms and cracks; the part holds a pack, so the finding is safety."""
    p = design(tmp_path, (-5, -5, 0), (5, 5, 100), material="PLA")
    r = crushed(p, impact=dict(speed_ms=60, mass_kg=0), mesh_mm=2.5)
    assert r["cracked"] and r["elements_broken"] > 10, r
    assert [(f["code"], f["level"]) for f in r["findings"]] == [("part_cracks", "safety")], r


@linux
def test_tpu_on_a_kerb_is_softer_than_on_the_floor(tmp_path):
    """The same TPU block under 0.3 kg at 4 m/s: a 2 mm kerb across it presses less and crushes it further."""
    p = design(tmp_path, (-10, -10, 0), (10, 10, 10), material="TPU")
    flat = crushed(p, impact=dict(speed_ms=4, mass_kg=0.3), mesh_mm=2)
    edge = crushed(p, impact=dict(speed_ms=4, mass_kg=0.3, onto="edge"), mesh_mm=2)
    assert edge["peak_force_n"] < flat["peak_force_n"] and edge["crush_mm"] > flat["crush_mm"], (flat, edge)
    assert abs(flat["energy_error_pct"]) < 3 and abs(edge["energy_error_pct"]) < 3, (flat, edge)
    assert not flat["cracked"] and not edge["cracked"] and 0 < flat["k_n_mm"] and edge["k_n_mm"] < flat["k_n_mm"], (flat, edge)
