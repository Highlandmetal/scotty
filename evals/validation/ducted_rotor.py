"""ducted_rotor (DuctAPE panel method coupled to blade elements) on DuctAPE's own example duct and centre body
(github.com/byuflowlab/DuctAPE.jl, its tutorial; MIT) with made-up three-blade rotor, against ideal momentum theory for a
ducted rotor (as in Pereira, Hover and Wind-Tunnel Testing of Shrouded Rotors, PhD thesis, Univ. of Maryland, 2008;
not re-checked here): the blades carry 1 / (2 sigma) of the thrust, sigma the exit's area over the disc's (1.069 here). No measured
hover data comes with a public duct geometry, so this is a check against theory only, and the power saving is given
for reading, not scored. The geometry is evals/test_duct.py's. Panels: the tool's defaults.
"""
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import err_pct, from_tests, save  # noqa: E402

from_tests()
from test_duct import DUCT, HUB, RTIP, SIGMA, points  # noqa: E402

from scotty import server  # noqa: E402


def main():
    t0 = time.time()
    st = [[r, 30.0, math.degrees(math.atan(250 / (2 * math.pi * r)))] for r in (45, 60, 75, 90, 105, 120, 135, 150, RTIP)]
    r = server.ducted_rotor(2 * RTIP, st, points(DUCT), points(HUB), 120.0, blades=3, airfoil="clarky", thrust_g=1500)
    h = r.get("hover")
    assert h, r
    share = h["rotor_g"] / h["thrust_g"]
    rows = [dict(quantity="blades' share of the thrust", published=round(1 / (2 * SIGMA), 4), scotty=round(share, 4),
                 error_pct=err_pct(share, 1 / (2 * SIGMA))),
            dict(quantity="power against the same blades open (ideal 1/sqrt(2 sigma); real open rotors lose more)",
                 published=round(1 / math.sqrt(2 * SIGMA), 3), scotty=h["power_vs_open"], error_pct=None)]
    save("ducted_rotor", rows, t0, hover=h)


if __name__ == "__main__":
    main()
