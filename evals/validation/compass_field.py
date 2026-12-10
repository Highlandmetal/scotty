"""compass_field (Magpylib) against closed forms: the field on the axis of a 5 x 2 mm N52 disc (Br 1.4 T) 10 mm from
the compass, B = Br/2 [(L/2 + z)/sqrt(R^2 + (L/2 + z)^2) - (z - L/2)/sqrt(R^2 + (z - L/2)^2)] (Furlani, Permanent Magnet
and Electromechanical Devices, 2001), turned three ways; the same disc 200 mm off against its dipole, 2 (mu0/4 pi) m / r^3
with m = Br V / mu0; a straight 30 A lead 40 mm away against Biot-Savart for a finite segment. Magpylib's closed-form
fields: there is no mesh. The designs are evals/test_magnets.py's.
"""
import json
import math
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import err_pct, from_tests, save  # noqa: E402

from_tests()
from test_magnets import GPS, disc_on_axis  # noqa: E402

from scotty import server  # noqa: E402


def run(parts=(), leads=()):
    tmp = Path(tempfile.mkdtemp())
    (tmp / "d.json").write_text(json.dumps(dict(name="m", parts=list(parts), leads=list(leads), devices=GPS)))
    r = server.compass_field(str(tmp / "d.json"))
    assert "error" not in r, r
    return r["compasses"][0]


def main():
    t0 = time.time()
    want = disc_on_axis(1.4, 5, 2, 10)
    rows = []
    for axis, at in (([0, 0, 1], [0, 0, -10]), ([1, 0, 0], [-10, 0, 0]), ([0, -1, 0], [0, 10, 0])):
        got = run([dict(id="mag", at=at, magnet=dict(shape="disc", dim_mm=[5, 2], axis=axis))])["offset_ut"]
        rows.append(dict(quantity=f"disc on its axis, pointing {axis} (uT)", published=round(want, 1), scotty=got, error_pct=err_pct(got, want)))
    V = math.pi * 2.5e-3 ** 2 * 2e-3
    dip = 2e-7 * (1.4 * V / (4e-7 * math.pi)) / 0.2 ** 3 * 1e6
    got = run([dict(id="hall", at=[0, 0, -200], moves=True, magnet=dict(shape="disc", dim_mm=[5, 2]))])["swing_ut"]
    rows.append(dict(quantity="disc 200 mm off against its dipole (uT)", published=round(dip, 4), scotty=got, error_pct=err_pct(got, dip)))
    # a 600 mm segment, 40 mm off its middle: B = mu0 I / (4 pi d) (2 sin(theta)), sin(theta) = 300 / hypot(300, 40)
    bs = 1e-7 * 30 / 0.04 * 2 * 300 / math.hypot(300, 40) * 1e6
    got = run(leads=[dict(id="bat", amps=30, pts=[[0, -300, -40], [0, 300, -40]])])["swing_ut"]
    rows.append(dict(quantity="30 A lead, 600 mm long, 40 mm away (uT)", published=round(bs, 2), scotty=got, error_pct=err_pct(got, bs)))
    save("compass_field", rows, t0)


if __name__ == "__main__":
    main()
