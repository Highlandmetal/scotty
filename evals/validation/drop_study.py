"""drop_study (MuJoCo rigid bodies) against closed forms for an undamped spring contact (Goldsmith, Impact, 1960):
  a 700 g box flat on a rigid floor at 2000 N/mm, from 2 m: peak force v sqrt(K m);
  a 1 kg bar landing on an edge at 45 deg, 600 N/mm, friction 0.3, sliding through the hit: sqrt(1 + mu^2) v sqrt(K m_eff),
  m_eff = 1 / (W_nn - mu |W_tn|) from the bar's inverse inertia at the contact (Stronge, Impact Mechanics, 2000);
  a 5 kg slab on turf whose soil yields at 0.5 MPa under its 100 x 60 mm face: 3,000 N.
The contact stiffness is an input, so this checks the solver and the contact law, not the stiffness a real part has
(crush_check or a drop test gives that). Time step: MuJoCo's, as the tool sets it. Designs: evals/test_drop_study.py's.
"""
import json
import math
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from common import err_pct, from_tests, save  # noqa: E402

from_tests()
from test_drop_study import V, box  # noqa: E402

from scotty import server  # noqa: E402


def study(parts, where, **kw):
    tmp = Path(tempfile.mkdtemp())
    (tmp / "assembly").mkdir()
    (tmp / "design.json").write_text(json.dumps(dict(name="t", parts=parts)))
    (tmp / "assembly" / "assembly.json").write_text(json.dumps(dict(parts=where)))
    r = server.drop_study(str(tmp / "design.json"), **kw)
    assert "error" not in r, r
    return r["runs"][0]["ground_n"]


def main():
    t0 = time.time()
    rows = []
    got = study([dict(id="body", mass_g=700, drop=dict(k_n_mm=2000, zeta=0))], dict(body=box((-50, -30, -20), (50, 30, 20))),
                grounds=["rigid"], attitudes=[dict(down=[0, 0, -1])])
    want = V * math.sqrt(2e6 * 0.7)
    rows.append(dict(quantity="flat hit, peak force (N)", published=round(want, 1), scotty=got, error_pct=err_pct(got, want)))
    inertia = np.diag([0.02 ** 2 + 0.02 ** 2, 0.2 ** 2 + 0.02 ** 2, 0.2 ** 2 + 0.02 ** 2]) / 12
    c = np.array([-0.1, 0, -0.01])
    cx = np.array([[0, -c[2], c[1]], [c[2], 0, -c[0]], [-c[1], c[0], 0]])
    w = np.eye(3) - cx @ np.linalg.inv(inertia) @ cx
    n, t = np.array([1, 0, 1]) / math.sqrt(2), np.array([1, 0, -1]) / math.sqrt(2)
    want = math.sqrt(1.09) * V * math.sqrt(6e5 / (n @ w @ n - 0.3 * abs(t @ w @ n)))
    got = study([dict(id="bar", mass_g=1000, drop=dict(k_n_mm=600, zeta=0))], dict(bar=box((-100, -10, -10), (100, 10, 10))),
                grounds=["rigid"], attitudes=[dict(down=[-1, 0, -1])])
    rows.append(dict(quantity="edge hit that turns and slides, peak force (N)", published=round(want, 1), scotty=got, error_pct=err_pct(got, want)))
    got = study([dict(id="slab", mass_g=5000, drop=dict(k_n_mm=2000, zeta=0))], dict(slab=box((-50, -30, -20), (50, 30, 20))),
                grounds=["turf"], attitudes=[dict(down=[0, 0, -1])])
    rows.append(dict(quantity="slab on turf, peak force (N)", published=3000.0, scotty=got, error_pct=err_pct(got, 3000)))
    save("drop_study", rows, t0)


if __name__ == "__main__":
    main()
