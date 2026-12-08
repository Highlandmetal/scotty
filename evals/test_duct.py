"""ducted_rotor on DuctAPE's own example duct and centre body (github.com/byuflowlab/DuctAPE.jl, docs tutorial, MIT,
Copyright 2024 Judd Mehr), with a made-up three-blade rotor in it.

No measured hover data comes with a public duct geometry, so this checks the split momentum theory gives an ideal duct:
the blades carry 1/(2 sigma) of the thrust, sigma being the exit's area over the disc's (here 1.069), and the duct the
rest; and that the duct saves power against the same blades in the open (ideal 1/sqrt(2 sigma), 0.68, against an ideal
open rotor; the real open rotor loses more at its tips, so the real ratio may be lower). It needs Julia and DuctAPE (about 1 GB, 10-20 minutes the first time):
it runs when they are already fetched, or when SCOTTY_SLOW is set.
"""
import math
import os
import shutil

import pytest

from scotty import duct, server

needs_julia = pytest.mark.skipif(
    shutil.which("uv") is None or not ((duct.JULIA_ENV / "Manifest.toml").exists() or os.environ.get("SCOTTY_SLOW")),
    reason="Julia and DuctAPE are not fetched yet (set SCOTTY_SLOW to fetch them)")

DUCT = """304.466 158.439 294.972 158.441 281.13 158.423 266.505 158.365 251.898 158.254 237.332 158.088 222.751 157.864
208.123 157.586 193.399 157.258 178.507 156.897 163.49 156.523 148.679 156.177 134.222 155.902 120.0 155.721
106.044 155.585 92.531 155.498 79.836 155.546 67.995 155.792 57.025 156.294 46.983 157.103 37.937 158.256 29.956 159.771
23.11 161.648 17.419 163.862 12.842 166.404 9.324 169.289 6.854 172.546 5.484 176.154 5.242 180.005 6.112 184.067
8.09 188.086 11.135 192.004 15.227 195.79 20.339 199.393 26.403 202.735 33.312 205.736 40.949 208.332 49.193 210.487
57.935 212.174 67.113 213.39 76.647 214.136 86.499 214.421 96.61 214.255 106.95 213.649 117.508 212.618 128.38 211.153
139.859 209.267 151.644 207.051 163.586 204.547 175.647 201.771 187.807 198.746 200.02 195.49 212.269 192.017
224.549 188.335 236.794 184.47 249.026 180.416 261.206 176.188 273.301 171.796 285.24 167.27 296.44 162.842
304.542 159.526"""
HUB = """0.0 0.0 0.586 5.293 2.179 10.047 4.736 14.551 8.231 18.825 12.632 22.848 17.88 26.585 23.901 30.001 30.604 33.068
37.9 35.771 45.705 38.107 53.933 40.075 62.54 41.69 71.451 42.966 80.63 43.916 90.039 44.561 99.68 44.922 109.361 44.999
120.0 44.952 135.773 44.95 151.899 44.93 168.06 44.913 184.232 44.898 200.407 44.882 216.58 44.866 232.723 44.847
248.578 44.839 262.095 44.564 274.184 43.576 285.768 41.795 296.701 39.168 306.379 35.928"""
RTIP = 155.72081487373543
SIGMA = (158.439 ** 2 - 36.57 ** 2) / (RTIP ** 2 - 44.952 ** 2)   # duct exit (inner TE, hub there) over the disc: 1.069


def points(text):
    v = [float(x) for x in text.split()]
    return [v[i:i + 2] for i in range(0, len(v), 2)]


@needs_julia
def test_a_ducted_rotor_hovers_as_a_duct_should():
    """Made-up blades: 30 mm chord, 250 mm geometric pitch, from the hub (45 mm) to the tip."""
    st = [[r, 30.0, math.degrees(math.atan(250 / (2 * math.pi * r)))] for r in (45, 60, 75, 90, 105, 120, 135, 150, RTIP)]
    r = server.ducted_rotor(2 * RTIP, st, points(DUCT), points(HUB), 120.0, blades=3, airfoil="clarky", thrust_g=1500)
    h = r.get("hover")
    assert h, r
    assert h["converged"] and abs(h["thrust_g"] - 1500) < 2, h
    assert abs(h["rotor_g"] + h["duct_g"] + h["hub_g"] - h["thrust_g"]) < 2, h
    assert abs(h["rotor_g"] / h["thrust_g"] - 1 / (2 * SIGMA)) < 0.03, h    # 0.47 against 0.468
    assert 0.5 < h["power_vs_open"] < 0.8, h                                   # 0.61
    assert any("gap" in x for x in r["notes"]), r["notes"]


def test_stations_inside_the_hub_are_refused():
    """Checked before Julia starts."""
    st = [[20.0, 30.0, 40.0], [RTIP, 30.0, 15.0]]
    r = server.ducted_rotor(2 * RTIP, st, points(DUCT), points(HUB), 120.0, thrust_g=1500)
    assert "inside the hub" in r.get("error", ""), r
