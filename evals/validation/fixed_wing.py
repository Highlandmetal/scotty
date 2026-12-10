"""fixed_wing (AeroSandbox vortex lattice, then JSBSim) on a textbook 2 m trainer: its neutral point against the hand
formula h_n = h_ac + V_H (a_t / a_w)(1 - d eps / d alpha), a = 2 pi AR / (AR + 2), d eps / d alpha = 2 a_w / (pi AR)
(Etkin & Reid, Dynamics of Flight, 3rd ed. 1996, ch. 2); and JSBSim flying the same numbers against the linear model's
phugoid period. The hand formula is itself approximate (lifting-line slopes, the tail's downwash at the wing's
trailing vortex), so a few % of chord is the expected disagreement, not a model error. The trainer is
evals/test_fixed_wing.py's. Panels: the tool's default vortex-lattice spacing.
"""
import math
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import from_tests, save  # noqa: E402

from_tests()
from test_fixed_wing import trainer  # noqa: E402

from scotty import server  # noqa: E402


def main():
    t0 = time.time()
    r = server.fixed_wing(trainer(Path(tempfile.mkdtemp())))
    assert "error" not in r, r
    aw, at = 2 * math.pi * 8 / 10, 2 * math.pi * 4 / 6
    hn = 0.25 + 0.1024 * 0.8275 / (0.5 * 0.25) * at / aw * (1 - 2 * aw / (math.pi * 8))
    got = 0.25 + r["static"]["margin_pct_mac"] / 100
    j = r["jsbsim_check"]
    lin = next(t for t in r["trim"] if t["speed_ms"] == j["speed_ms"])["modes"]["phugoid"]["period_s"]
    rows = [dict(quantity="neutral point (fraction of the chord)", published=round(hn, 4), scotty=round(got, 4),
                 error_pct=None, difference_chord_pct=round(100 * (got - hn), 2)),
            dict(quantity="phugoid period, JSBSim against the linear model (s)", published=lin, scotty=j["doublet"]["phugoid_period_s"],
                 error_pct=round(100 * (j["doublet"]["phugoid_period_s"] / lin - 1), 2))]
    save("fixed_wing", rows, t0, jsbsim=j)


if __name__ == "__main__":
    main()
