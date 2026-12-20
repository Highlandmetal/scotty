"""Hard-fail DFM gates: overhang, machining, missing STEP, and local bolt-hole / concentration stress."""
import json
import math
import struct
from pathlib import Path

import numpy as np
import pytest

from scotty import fea, machining, print_dfm

CASES = Path(__file__).parent / "cases" / "machining"


def stl(path, tris):
    tris = np.asarray(tris, float)
    path.write_bytes(b"\0" * 80 + struct.pack("<I", len(tris)) + b"".join(
        struct.pack("<12fH", 0, 0, 0, *a, *b, *c, 0) for a, b, c in tris))


def box(lo, hi):
    x0, y0, z0 = lo
    x1, y1, z1 = hi
    p = np.array([[x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0],
                  [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]])
    faces = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
             (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]
    return [p[list(f)] for f in faces]


def test_a_cube_on_the_plate_has_no_overhang(tmp_path):
    stl(tmp_path / "cube.stl", box((0, 0, 0), (10, 10, 10)))
    r = print_dfm.check_mesh(tmp_path / "cube.stl", "lpbf")
    assert not any(f["code"] == "print_overhang" for f in r["findings"]), r


def test_a_ceiling_overhang_fails_the_part(tmp_path):
    """A cap on a stem: the cap's underside is a 0 deg ceiling, under the 45 deg self-supporting angle."""
    tris = box((0, 0, 0), (20, 20, 4)) + box((0, 0, 4), (8, 20, 12)) + box((0, 0, 12), (20, 20, 16))
    stl(tmp_path / "tee.stl", tris)
    r = print_dfm.check_mesh(tmp_path / "tee.stl", "lpbf")
    hit = next(f for f in r["findings"] if f["code"] == "print_overhang")
    assert hit["level"] == "function" and r["measured"]["worst_overhang_deg"] < 45, r
    assert not r["passed"]


def test_the_overhang_limit_is_configurable(tmp_path):
    tris = box((0, 0, 0), (20, 20, 4)) + box((0, 0, 4), (8, 20, 12)) + box((0, 0, 12), (20, 20, 16))
    stl(tmp_path / "tee.stl", tris)
    r = print_dfm.check_mesh(tmp_path / "tee.stl", "lpbf", limits=dict(overhang_deg=0))
    assert not any(f["code"] == "print_overhang" for f in r["findings"]), r


def test_a_thin_printed_wall_fails(tmp_path):
    stl(tmp_path / "skin.stl", box((0, 0, 0), (20, 20, 0.2)))
    r = print_dfm.check_mesh(tmp_path / "skin.stl", "lpbf")
    hit = next(f for f in r["findings"] if f["code"] == "print_thin_wall")
    assert hit["level"] == "function" and r["measured"]["wall_mm"] < 0.4, r


def test_a_sealed_hollow_traps_powder(tmp_path):
    outer = box((0, 0, 0), (20, 20, 20))
    inner = [t[::-1] for t in box((6, 6, 6), (14, 14, 14))]          # cavity, faces pointing in
    stl(tmp_path / "hollow.stl", outer + inner)
    r = print_dfm.check_mesh(tmp_path / "hollow.stl", "lpbf")
    hit = next(f for f in r["findings"] if f["code"] == "print_trapped_powder")
    assert hit["level"] == "function" and r["measured"]["voids"]["trapped_voxels"] > 0, r


def test_fdm_does_not_fail_on_trapped_powder(tmp_path):
    outer = box((0, 0, 0), (20, 20, 20))
    inner = [t[::-1] for t in box((6, 6, 6), (14, 14, 14))]
    stl(tmp_path / "hollow.stl", outer + inner)
    r = print_dfm.check_mesh(tmp_path / "hollow.stl", "fdm")
    assert not any(f["code"] == "print_trapped_powder" for f in r["findings"]), r


@pytest.mark.skipif(__import__("shutil").which("node") is None, reason="needs Node")
def test_machining_thin_wall_still_fails():
    r = machining.check_model(CASES / "thin-wall.step", "Aluminum 6061 T6")
    wall = next(f for f in r["findings"] if f["rule"] == "thin_wall")
    assert wall["level"] == "fail"


def test_a_made_part_with_no_step_fails_rather_than_being_skipped(tmp_path):
    stl(tmp_path / "grown.stl", box((0, 0, 0), (10, 10, 10)))
    (tmp_path / "design.json").write_text(json.dumps(dict(parts=[
        dict(id="grown", kind="made", material="AlSi10Mg", process="LPBF", mesh="grown.stl")])))
    r = machining.check_design(tmp_path / "design.json")
    miss = next(f for f in r["findings"] if f["code"] == "dfm_no_step")
    assert miss["level"] == "function" and miss["where"] == "grown", r
    assert "grown" not in r["parts"]


def test_local_peak_over_yield_fails_even_when_the_average_passes():
    """A hole's concentration: peak 80 MPa, average 20 MPa, yield 50 MPa. Bulk would pass; the gate uses the peak."""
    out = dict(peak_MPa=dict(von_mises=80, at=[0, 5, 0], on_a_fixed_face=False),
               peak_away_MPa=dict(von_mises=80, at=[0, 5, 0]),
               peak_local_MPa=dict(von_mises=80, at=[0, 5, 0]),
               mean_away_MPa=20, safety_factor=50 / 80, material=dict(yield_MPa=50, name="given"))
    fea.judge_stress(out)
    hit = next(f for f in out["findings"] if f["code"] == "local_over_yield")
    assert hit["level"] == "function" and "average" in hit["msg"] and not out["passed"], out
    ok = dict(peak_MPa=dict(von_mises=20, at=[0, 0, 0], on_a_fixed_face=False),
              peak_away_MPa=dict(von_mises=20, at=[0, 0, 0]),
              peak_local_MPa=dict(von_mises=20, at=[0, 0, 0]),
              mean_away_MPa=10, safety_factor=2.5, material=dict(yield_MPa=50))
    fea.judge_stress(ok)
    assert ok["passed"] and not ok["findings"]


def _subdivide(tris, n):
    tris = np.asarray(tris, float)
    for _ in range(n):
        a, b, c = tris[:, 0], tris[:, 1], tris[:, 2]
        ab, bc, ca = (a + b) / 2, (b + c) / 2, (c + a) / 2
        tris = np.concatenate([np.stack([a, ab, ca], 1), np.stack([ab, b, bc], 1),
                               np.stack([ca, bc, c], 1), np.stack([ab, bc, ca], 1)])
    return tris


def test_check_mesh_finishes_quickly_on_a_large_mesh(tmp_path):
    tris = _subdivide(box((0, 0, 0), (20, 20, 20)), 7)          # 12 * 4^7 = 196608 triangles
    assert len(tris) >= 100_000
    stl(tmp_path / "big.stl", tris)
    t0 = __import__("time").time()
    r = print_dfm.check_mesh(tmp_path / "big.stl", "lpbf")
    assert time_ok(t0), r
    assert "error" not in r


def time_ok(t0, limit=8.0):
    return __import__("time").time() - t0 < limit


def test_a_short_self_bridging_roof_passes(tmp_path):
    """A 4 mm channel roof is under the 5 mm LPBF bridge limit: local facets under 45 deg do not fail the part."""
    tris = (box((0, 0, 0), (12, 12, 2)) + box((0, 0, 2), (4, 12, 8))
            + box((8, 0, 2), (12, 12, 8)) + box((4, 0, 8), (8, 12, 10)))
    stl(tmp_path / "arch.stl", tris)
    r = print_dfm.check_mesh(tmp_path / "arch.stl", "lpbf")
    assert not any(f["code"] == "print_overhang" for f in r["findings"]), r


def test_a_long_unsupported_ceiling_still_fails(tmp_path):
    tris = box((0, 0, 0), (20, 20, 4)) + box((0, 0, 4), (8, 20, 12)) + box((0, 0, 12), (20, 20, 16))
    stl(tmp_path / "tee.stl", tris)
    r = print_dfm.check_mesh(tmp_path / "tee.stl", "lpbf")
    assert any(f["code"] == "print_overhang" and f["level"] == "function" for f in r["findings"]), r


def test_a_mesh_only_additive_part_is_checked_as_printed_not_as_missing_step(tmp_path):
    stl(tmp_path / "core.stl", box((0, 0, 0), (10, 10, 10)))
    (tmp_path / "design.json").write_text(json.dumps(dict(parts=[
        dict(id="core", kind="made", material="AlSi10Mg", process="SLM", form="mesh", mesh="core.stl", cad="", step="")])))
    r = machining.check_design(tmp_path / "design.json")
    assert not any(f["code"] == "dfm_no_step" for f in r["findings"]), r
    assert "core" in r["parts"]


def test_a_machined_part_missing_step_still_hard_fails(tmp_path):
    stl(tmp_path / "bracket.stl", box((0, 0, 0), (10, 10, 10)))
    (tmp_path / "design.json").write_text(json.dumps(dict(parts=[
        dict(id="bracket", kind="made", material="6061", process="CNC", mesh="bracket.stl")])))
    r = machining.check_design(tmp_path / "design.json")
    miss = next(f for f in r["findings"] if f["code"] == "dfm_no_step")
    assert miss["level"] == "function" and miss["where"] == "bracket", r


def test_a_bolt_under_yield_fails():
    out = dict(peak_MPa=dict(von_mises=10, at=[0, 0, 0], on_a_fixed_face=False),
               peak_away_MPa=dict(von_mises=10, at=[0, 0, 0]),
               peak_local_MPa=dict(von_mises=10, at=[0, 0, 0]),
               mean_away_MPa=5, safety_factor=5, material=dict(yield_MPa=50),
               bolts=[dict(size="M4", at=[15, 15, 5], safety_factor=0.8)])
    fea.judge_stress(out)
    assert any(f["code"] == "bolt_over_yield" and f["level"] == "function" for f in out["findings"]), out
