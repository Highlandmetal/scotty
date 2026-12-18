"""Part cost against published worked examples, and on the manifold block. Run: uv run python evals/test_part_cost.py"""
import re
import struct
import tempfile
import zipfile
from pathlib import Path

from scotty.part_cost import GBP, cost, cheapest

PS = {"PS": (1.59, 0.09, 218, 27, 77, 1.12)}            # BDK's high-impact polystyrene row
HDPE = {"HDPE": (0.95, 0.11, 232, 27, 52, 0.9)}         # BDK's high-density polyethylene row
BLOCK = Path("~/scotty-fields-out/manifold-block/v2/3mf/manifold_block.3mf").expanduser()


def stl_from_3mf(src, dst):
    """The 3MF's first mesh as a binary STL (normals left zero)."""
    z = zipfile.ZipFile(src)
    x = z.read(next(n for n in z.namelist() if n.endswith(".model"))).decode()
    v = [tuple(map(float, m)) for m in re.findall(r'<vertex x="([^"]+)" y="([^"]+)" z="([^"]+)"', x)]
    t = [tuple(map(int, m)) for m in re.findall(r'<triangle v1="(\d+)" v2="(\d+)" v3="(\d+)"', x)]
    dst.write_bytes(b"\0" * 80 + struct.pack("<I", len(t)) + b"".join(struct.pack("<12fH", 0, 0, 0, *v[a], *v[b], *v[c], 0) for a, b, c in t))


def test_cooling_time_bdk():
    """MIT 2.810 2015 quiz 1 solutions, BDK eq. 8.5: polystyrene, 2.1 mm wall: 4.965 ln(764/157) = 7.9 s."""
    r = cost(dict(vol_cm3=10, bbox_mm=[50, 50, 10], wall_max_mm=2.1, surface_patches=2), "injection", 1, "PS", rates=dict(polymers=PS))
    assert abs(r["breakdown"]["cooling_s"] - 7.9) < 0.05, r["breakdown"]


def test_press_time_umich():
    """umich's blow-moulded HDPE cone, 1/8 in wall: press time $0.31 a part from its short form 131 h^2/alpha. BDK's full
    formula, used here, gives 17 % more for HDPE's temperatures; that gap is the spread."""
    r = cost(dict(vol_cm3=80.5, bbox_mm=[76.2, 76.2, 127], wall_max_mm=3.175, surface_patches=2), "injection", 1, "HDPE",
             rates=dict(polymers=HDPE))
    assert abs(r["breakdown"]["press"] / 0.31 - 1) < 0.2, r["breakdown"]


def test_lpbf_baumers_2012():
    """Baumers et al. 2012: 85 parts of 17-4PH on an EOSINT M270, 0.02 mm layers, 52 mm high, 19.78 % of a 225 x 225 x 52 mm
    cuboid. Their estimator: 354,806 s; measured 388,031 s; C_Build 3,218.87 GBP at 26.64 GBP/h and 78.81 GBP/kg. Their
    estimator is 8.56 % under the measured time, and their 19.07 GBP of energy is not counted here: within 10 %."""
    v = 0.1978 * 225 * 225 * 52 / 1000 / 85
    rates = dict(plate_mm=(225, 225, 325), alloys={"17-4PH": ("17-4 PH H900", 1 / 0.625, 0.02, 78.81 * GBP)}, machine_h=26.64 * GBP,
                 operator_h=0, pc_h=0, cut_m2=0, waste=0)
    r = cost(dict(vol_cm3=v, bbox_mm=[45, 13.2, 52]), "lpbf", 85, "17-4PH", rates=rates)
    b = r["breakdown"]
    assert b["parts_a_build"] == 85 and abs(b["build_hours"] * 3600 / 354_806 - 1) < 0.01, b
    assert abs(r["per_unit_at_qty"] * 85 / GBP / 3218.87 - 1) < 0.10, r


def test_sls_baumers_2015():
    """Baumers, Tuck, Hague 2015, EOSINT P100 and PA2200: one 29.48 cm3 part $274.08; 55 at full height $26.42 each. A full
    build here keeps the single build's warm-up and cool-down (449.93 min); theirs used the full one's (664.92 min), 6 %
    of its cost: within 7 %."""
    part = dict(vol_cm3=29.48, bbox_mm=[52, 210, 30])
    one, full = cost(part, "sls", 1, "PA12"), cost(part, "sls", 55, "PA12")
    assert abs(one["per_unit_at_qty"] / 274.08 - 1) < 0.01, one
    assert full["breakdown"]["parts_a_build"] == 55 and abs(full["per_unit_at_qty"] / 26.42 - 1) < 0.07, full


def test_manifold_block():
    """The manifold block, 117 g in AlSi10Mg: only printing makes its closed channels; a full plate is cheaper a part."""
    part = dict(vol_cm3=43.89, bbox_mm=[99.2, 99.2, 40.8], area_cm2=748.33, wall_min_mm=0.5, closed_channels=True)
    if BLOCK.exists():                                   # measured from the built block where it is on this computer
        from scotty.quotes import stl_facts
        with tempfile.TemporaryDirectory() as d:
            stl_from_3mf(BLOCK, Path(d) / "block.stl")
            part.update(stl_facts(Path(d) / "block.stl"))
        assert abs(part["vol_cm3"] - 43.89) < 0.5, part
    one, many = cost(part, "lpbf", 1, "AlSi10Mg"), cost(part, "lpbf", 1000, "AlSi10Mg")
    assert abs(one["breakdown"]["mass_g"] - 117) < 1.5 and one["est"], one
    assert many["per_unit_at_qty"] < one["per_unit_at_qty"]
    c = cheapest(part, 100, ["AlSi10Mg", "A380", "ABS", "6061"])
    assert [r["process"] for r in c["ranked"]] == ["lpbf"] and {r["process"] for r in c["cannot"]} == {"injection", "die_cast", "cnc"}, c
    assert cost(part, "lpbf", 1, "CuCrZr")["missing"] == ["powder price"]


if __name__ == "__main__":
    for t in (test_cooling_time_bdk, test_press_time_umich, test_lpbf_baumers_2012, test_sls_baumers_2015, test_manifold_block):
        t()
    print("ok")
