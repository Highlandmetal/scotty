"""rotor_dynamics (ROSS finite elements, about 40 Timoshenko elements on the shaft) against closed forms and a
textbook example:
  a Jeffcott rotor (a 10 kg disc mid-span on a massless 20 x 500 mm steel shaft, rigid bearings): critical speed
  sqrt(48 EI / L^3 / m), and its ISO 1940 G2.5 unbalance response at 1800 rpm, e r^2 / (1 - r^2);
  a uniform 20 x 400 mm steel shaft, pinned at its ends: first bending (pi / L)^2 sqrt(EI / rho A) (Euler-Bernoulli);
  Friswell, Penny, Garvey & Lees, Dynamics of Rotating Machines (Cambridge, 2010), Example 5.9.5, as ROSS's user
  guide builds it: natural frequencies at rest 834.32 and 2890.66 rpm (ROSS's documented values; the book itself was
  not checked here, so those are marked unverified in docs/validation.md).
The rotors are evals/test_rotor_dynamics.py's.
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
from test_rotor_dynamics import EI, W_J, D, jeffcott  # noqa: E402

from scotty import server  # noqa: E402


def run(rotor):
    tmp = Path(tempfile.mkdtemp())
    (tmp / "d.json").write_text(json.dumps(dict(name="r", parts=[])))
    r = server.rotor_dynamics(str(tmp / "d.json"), rotor=rotor)
    assert "error" not in r, r
    return r


def main():
    t0 = time.time()
    rows = []
    r = run(jeffcott([0, 1800]))
    want = W_J * 30 / math.pi
    got = min(c["rpm"] for c in r["criticals"] if c["whirl"] == "forward")
    rows.append(dict(quantity="Jeffcott critical speed (rpm)", published=round(want, 1), scotty=got, error_pct=err_pct(got, want)))
    w = 1800 * math.pi / 30
    x = 2.5e-3 / w * (w / W_J) ** 2 / (1 - (w / W_J) ** 2) * 1e6
    got = next(u for u in r["unbalance"]["where"] if u["at"] == "disc 1")["at_top_speed_um"]
    rows.append(dict(quantity="Jeffcott G2.5 unbalance response at 1800 rpm (um)", published=round(x, 2), scotty=got, error_pct=err_pct(got, x)))
    r = run(dict(shaft=[dict(L_mm=400, od_mm=20, material="steel")],
                 bearings=[dict(at_mm=0, type="rigid"), dict(at_mm=400, type="rigid")], speeds_rpm=[0, 1000]))
    want = (math.pi / 0.4) ** 2 * math.sqrt(EI / (7850 * math.pi * D ** 2 / 4)) / (2 * math.pi)
    rows.append(dict(quantity="pinned shaft, first bending (Hz)", published=round(want, 2), scotty=r["at_rest_hz"][0],
                     error_pct=err_pct(r["at_rest_hz"][0], want)))

    def disc(at, od):
        m = 7810 * math.pi / 4 * (od ** 2 - 0.05 ** 2) * 0.07
        return dict(at_mm=at, mass_kg=m, Ip=m / 8 * (od ** 2 + 0.05 ** 2), Id=m / 16 * (od ** 2 + 0.05 ** 2) + m * 0.07 ** 2 / 12)
    brg = lambda at: dict(at_mm=at, kxx=1e6, cxx=3e3)
    r = run(dict(shaft=[dict(L_mm=1500, od_mm=50, material=dict(E_GPa=211, density=7810, nu=211 / (2 * 81.2) - 1))],
                 discs=[disc(500, 0.28), disc(1000, 0.35)], bearings=[brg(0), brg(1500)], speeds_rpm=[500, 4000]))
    for k, want in enumerate((834.32, 2890.66)):
        got = round(r["at_rest_hz"][k] * 60, 2)
        rows.append(dict(quantity=f"Friswell 5.9.5, natural frequency {k + 1} at rest (rpm)", published=want, scotty=got,
                         error_pct=err_pct(got, want)))
    save("rotor_dynamics", rows, t0)


if __name__ == "__main__":
    main()
