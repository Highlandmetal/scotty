"""fatigue_check against the worked examples of Budynas and Nisbett, Shigley's Mechanical Engineering Design, 10th ed.
(McGraw-Hill, 2015), ch. 6. The book works in kpsi for 6-2 and 6-10: the inputs are turned to MPa and the answers back.

- Ex. 6-2: 1050 HR steel, Sut 90 kpsi, polished rotating beam, f 0.86 read off Fig. 6-18: Se' 45 kpsi, a 133.1 kpsi,
  b -0.0785, the strength at 1e4 cycles 64.6 kpsi, and the life at 55 kpsi fully reversed, 77 500 cycles.
- Ex. 6-3: Sut 520 MPa, machined: ka 0.860.
- Ex. 6-4: a 32 mm shaft, Sut 690 MPa: kb 0.858 rotating, 0.954 not rotating (de = 0.370 d).
- Ex. 6-10: 1050 CD bar, 1.5 in, axial load 0 to 16 kip, Kf 1.85, machined: Se 33.9 kpsi, stresses 8.38 kpsi, Gerber
  nf 3.66 and Langer ny 5.01. The modified Goodman nf (3.02) is not printed in the example: it is worked by hand here from
  the same Se and stresses with Table 6-6's equation.
- Miner's rule over two blocks, against the same sum done by hand on the example's S-N line (verification).
"""
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import err_pct, save  # noqa: E402

from scotty import fatigue, server  # noqa: E402

K = fatigue.KPSI


def row(q, published, got, **x):
    return dict(quantity=q, published=published, scotty=got, error_pct=err_pct(got, published), **x)


def main():
    t0 = time.time()
    rows = []
    ex2 = server.fatigue_check([dict(id="ex6_2", material=dict(uts_MPa=90 * K, yield_MPa=50 * K, f=0.86), surface="polished",
                                     alt=55 * K)], reliability=0.5)["parts"][0]
    a, b = ex2["sn"]["a_MPa"], ex2["sn"]["b"]
    rows += [row("Ex. 6-2 Se' (kpsi)", 45.0, round(ex2["Se_MPa"] / K, 2)),
             row("Ex. 6-2 a (kpsi)", 133.1, round(a / K, 2)),
             row("Ex. 6-2 b", -0.0785, b),
             row("Ex. 6-2 strength at 1e4 cycles (kpsi)", 64.6, round(a * 1e4 ** b / K, 2)),
             row("Ex. 6-2 life at 55 kpsi (cycles)", 77500, ex2["life_cycles"])]
    rows.append(row("Ex. 6-3 ka", 0.860, fatigue.marin(dict(kind="metal", uts_MPa=520), dict(surface="machined"), 0.5)["ka"]))
    for rot, want in ((True, 0.858), (False, 0.954)):
        got = fatigue.marin(dict(kind="metal", uts_MPa=690), dict(diameter_mm=32, rotating=rot), 0.5)["kb"]
        rows.append(row(f"Ex. 6-4 kb, {'rotating' if rot else 'not rotating'}", want, got))
    s = 8 / (math.pi / 4 * 1.5 ** 2) * K                 # 8 kip mean and alternating on a 1.5 in bar, MPa
    ex10 = server.fatigue_check([dict(id="ex6_10", material=dict(uts_MPa=100 * K, yield_MPa=84 * K), surface="machined",
                                      loading="axial", Kf=1.85, alt=s, mean=s)], reliability=0.5)["parts"][0]
    se, sa = ex10["Se_MPa"] / K, ex10["alt_MPa"] / K
    rows += [row("Ex. 6-10 Se (kpsi)", 33.9, round(se, 2)),
             row("Ex. 6-10 stress amplitude and mean (kpsi)", 8.38, round(sa, 3)),
             row("Ex. 6-10 Gerber nf", 3.66, ex10["gerber_sf"]),
             row("Ex. 6-10 Langer ny", 5.01, ex10["yield_sf"]),
             row("Ex. 6-10 modified Goodman nf (by hand, Table 6-6)", round(1 / (8.38 / 33.9 + 8.38 / 100), 3), ex10["goodman_sf"])]
    # Miner: Ex. 6-2's line, 1e4 cycles at 55 kpsi then 1e5 at 50 kpsi, by hand: n1/N1 + n2/N2
    hand = sum(n / (S * K / a) ** (1 / b) for n, S in ((1e4, 55), (1e5, 50)))
    m = server.fatigue_check([dict(id="miner", material=dict(uts_MPa=90 * K, yield_MPa=50 * K, f=0.86), surface="polished",
                                   alt=55 * K)], reliability=0.5,
                             spectrum=[dict(name="high", cycles=1e4), dict(name="low", cycles=1e5, alt_scale=50 / 55)])
    rows.append(row("Miner's sum, two blocks on Ex. 6-2's line (by hand)", round(hand, 5), m["parts"][0]["miner"]["damage"]))
    save("fatigue_shigley", rows, t0, kind="textbook (Shigley 10th ed. ch. 6) and verification")


if __name__ == "__main__":
    main()
