"""rotor_hover against measured props: the UIUC Propeller Data Site (Brandt, Deters, Selig), geometry and static tests.

APC Thin Electric 10x5: m-selig.ae.illinois.edu/props/volume-1/data/apce_10x5_geom.txt and apce_10x5_static_pg0819.txt
DA4002 5x3.75 (printed): m-selig.ae.illinois.edu/props/volume-2/data/da4002_5x3.75_geom.txt and _static_1121md.txt
Neither states its airfoil; Clark-Y is assumed. The bounds are the spread first measured (APC: thrust +4 %, power -9 %;
DA4002: thrust -12 %, power -18 %), so they guard against the model getting worse, not prove it right.
"""
import math
import shutil

import pytest

from scotty import server

needs_uv = pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not installed")

APC_10x5 = """0.15 0.130 32.76  0.20 0.149 37.19  0.25 0.173 33.54  0.30 0.189 29.25  0.35 0.197 25.64  0.40 0.201 22.54
0.45 0.200 20.27  0.50 0.194 18.46  0.55 0.186 17.05  0.60 0.174 15.97  0.65 0.160 14.87  0.70 0.145 14.09  0.75 0.128 13.39
0.80 0.112 12.84  0.85 0.096 12.25  0.90 0.081 11.37  0.95 0.061 10.19  1.00 0.041 8.99"""
DA4002_5x375 = """0.15 0.1253 41.466  0.20 0.1121 44.054  0.25 0.1384 40.139  0.30 0.1594 36.430  0.35 0.1705 33.121
0.40 0.1760 30.108  0.45 0.1780 27.726  0.50 0.1783 25.858  0.55 0.1778 24.093  0.60 0.1788 22.396  0.65 0.1801 20.921
0.70 0.1797 19.817  0.75 0.1804 18.933  0.80 0.1810 18.173  0.85 0.1796 17.534  0.90 0.1793 16.840  0.95 0.1555 14.427
1.00 0.0226 15.523"""


def stations(table, d_mm):
    v = [float(x) for x in table.split()]
    return [[v[i] * d_mm / 2, v[i + 1] * d_mm / 2, v[i + 2]] for i in range(0, len(v), 3)]


@needs_uv
@pytest.mark.parametrize("name, table, d_mm, measured, ct_tol, cp_tol", [
    ("APC 10x5", APC_10x5, 254, {3093: (0.0937, 0.0371), 5025: (0.0964, 0.0369), 6708: (0.0994, 0.0379)}, 0.06, 0.12),
    ("DA4002 5x3.75", DA4002_5x375, 127, {3060: (0.1225, 0.0934), 4967: (0.1248, 0.0905), 6913: (0.1296, 0.0893)}, 0.14, 0.21),
])
def test_static_thrust_and_power_against_measured_props(name, table, d_mm, measured, ct_tol, cp_tol):
    r = server.rotor_hover(d_mm, stations(table, d_mm), blades=2, airfoil="clarky", rpm=list(measured))
    assert "error" not in r, r
    for row in r["curve"]:
        ct, cp = measured[row["rpm"]]
        assert abs(row["ct"] / ct - 1) < ct_tol and abs(row["cp"] / cp - 1) < cp_tol, (name, row, ct, cp)


@needs_uv
def test_hover_and_its_noise():
    """The hover lifts what was asked; four rotors are 6 dB over one; ten times as far is 20 dB quieter."""
    r = server.rotor_hover(254, stations(APC_10x5, 254), airfoil="clarky", thrust_g=300, rotors=4, noise_at_m=[1, 10])
    h, n = r["hover"], r["noise"]
    assert abs(h["thrust_g"] - 300) < 0.5 and 0.5 < h["fm"] < 0.85 and 3000 < h["rpm"] < 7000, h
    assert abs(n["1 m"]["all_rotors_dBA"] - n["1 m"]["dBA"] - 10 * math.log10(4)) < 0.11, n
    assert abs(n["1 m"]["dBA"] - n["10 m"]["dBA"] - 20) < 0.2, n
    assert any("bench" in x for x in r["notes"]), r["notes"]
