"""The frame engine: its elements against closed forms, its cable runs, what it refuses. Run: uv run python evals/test_frame.py"""
import json
import math
import shutil

import numpy as np
import pytest

from scotty import frame
from scotty.cfd import uv_python

LIMB = dict(id="limb", room_mm=[-16, 0, 16, 200], width_mm=32, mounts=[
    dict(id="top", pad_mm=[-16, 191, 16, 200], end="v+", holes=[dict(at=[u, 7], d=4) for u in (-9, 9)]),
    dict(id="foot", pad_mm=[-16, 0, 16, 9], end="v-")],
    cases=[dict(name="step", fixed=["top"], loads=dict(foot=[500, 1500, 0]))])
needs_uv = pytest.mark.skipif(not shutil.which("uv"), reason="uv")


def grow(**k):
    s, bad = frame.read({**LIMB, **k})
    assert not bad, bad
    return uv_python(shutil.which("uv"), frame.__file__, frame.PKGS, dict(s, share=0.4, k_W_mK=130), 300)


def test_plate_element_is_a_cantilever():
    n, L, b, t, E = 10, 100.0, 10.0, 2.0, 70e3                    # Poisson's ratio 0: a strip is a beam, P L^3 / 3 E I
    D = np.diag([1, 1, 0.5]) * E * t ** 3 / 12
    K, KE = np.zeros((6 * (n + 1),) * 2), frame.plate_element(L / n, b, D)
    for i in range(n):
        d = np.concatenate([3 * a + np.arange(3) for a in (2 * i, 2 * i + 2, 2 * i + 3, 2 * i + 1)])
        K[np.ix_(d, d)] += KE
    F = np.zeros(len(K))
    F[[-3, -6]] = 5
    w = np.linalg.solve(K[6:, 6:], F[6:])[-3]
    assert abs(w / (10 * L ** 3 / (3 * E * b * t ** 3 / 12)) - 1) < 0.005, w


@needs_uv
def test_heat_is_a_fin():
    """All metal, heat in at one end: the textbook fin with a closed tip. The end's pad is an average over 9 mm of 200."""
    W, k, h, Q = 32.0, 130e-3, 1e-5, 10.0
    s, _ = frame.read({**LIMB, "heat": [dict(mount="foot", W=Q)], "temp_max_C": 90, "floor_mm": W})
    got = uv_python(shutil.which("uv"), frame.__file__, frame.PKGS, dict(s, share=1.2, k_W_mK=130), 300)["heat"]
    m = math.sqrt(h * 2 * 32 / (k * 32 * W))                      # its two faces only, as the engine has it when nothing is pocketed
    rise = Q / (math.sqrt(h * 64 * k * 32 * W) * math.tanh(m * 200))
    assert abs((got["hottest_C"] - 25) / rise - 1) < 0.02, (got, rise)


@needs_uv
def test_cable_goes_round_the_bolts_and_the_shape_holds_together():
    got = grow(cables=[{"id": "leg", "from": [9, 0], "to": [0, 200], "d_mm": 6}])
    c = got["cables"][0]
    assert got["outline"] and c["clear"] and c["tightest_bend_mm"] >= 24 and c["length_mm"] < 1.15 * 200, {k: v for k, v in c.items() if k != "path_mm"}


def test_refuses():
    assert "style" in frame.read({**LIMB, "style": "shell"})[1]
    assert "temp_max_C" in frame.read({**LIMB, "heat": [dict(mount="foot", W=9)]})[1]
    assert "width_mm" in frame.read({**LIMB, "cables": [{"from": [0, 0], "to": [0, 200], "d_mm": 20}]})[1]
    assert "missing" in frame.read({})[1]


@needs_uv
def test_says_when_a_bolt_is_in_the_way():
    assert not grow(cables=[{"id": "leg", "from": [9, 0], "to": [9, 200], "d_mm": 6}])["cables"][0]["clear"]


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
