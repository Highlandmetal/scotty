"""drop_estimate (one rigid body, one contact spring a hit) against closed forms for an undamped spring contact
(Goldsmith, Impact, 1960; Stronge, Impact Mechanics, 2000), on drop_study's own bodies so the two tools can be read
side by side:
  a 700 g box flat on its belly from 2 m at 2000 N/mm: v sqrt(K m);
  a 1 kg bar 200 x 20 x 20 mm on its end's lower edge at 45 degrees, 600 N/mm, frictionless: v sqrt(K m_eff),
  m_eff = 1 / (n . W n), W = 1/m + [r]x^T I^-1 [r]x the bar's inverse inertia at the contact;
  the bar's end's acceleration in its hardest edge hit: F/m + alpha x r, alpha = I^-1 (r x F);
  the same hit with friction 0.3, sliding through it (as drop_study's case): sqrt(1 + mu^2) v sqrt(K / (W_nn - mu |W_tn|)).
The estimate has no friction term by design, so the last row says what that leaves out.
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
from test_drop import V, box  # noqa: E402

from scotty import server  # noqa: E402

G = 9.81


def estimate(parts, where, k):
    tmp = Path(tempfile.mkdtemp())
    (tmp / "assembly").mkdir()
    (tmp / "design.json").write_text(json.dumps(dict(name="t", parts=parts, requirements=dict(drop=dict(height_m=2.0, k_n_mm=k)))))
    (tmp / "assembly" / "assembly.json").write_text(json.dumps(dict(parts=where)))
    r = server.drop_estimate(str(tmp / "design.json"))
    assert "error" not in r, r
    return r


def main():
    t0 = time.time()
    rows = []
    add = lambda q, want, got: rows.append(dict(quantity=q, published=round(want, 1), scotty=got, error_pct=err_pct(got, want)))

    r = estimate([dict(id="body", mass_g=700, root=True)], dict(body=box((-50, -30, -20), (50, 30, 20))), dict(face=2000))
    add("flat hit, peak force (N)", V * math.sqrt(2e6 * 0.7), next(h for h in r["hits"] if h["way"] == "-z")["force_n"])

    # the bar on its -x end's lower edge, falling along (-1, 0, -1) / sqrt 2: contact at r = (-0.1, 0, -0.01) from the centre
    m, inertia = 1.0, np.diag([0.02 ** 2 + 0.02 ** 2, 0.2 ** 2 + 0.02 ** 2, 0.2 ** 2 + 0.02 ** 2]) / 12
    c = np.array([-0.1, 0, -0.01])
    cx = np.array([[0, -c[2], c[1]], [c[2], 0, -c[0]], [-c[1], c[0], 0]])
    w = np.eye(3) / m - cx @ np.linalg.inv(inertia) @ cx
    n, t = np.array([-1, 0, -1]) / math.sqrt(2), np.array([1, 0, -1]) / math.sqrt(2)
    f = V * math.sqrt(6e5 / (n @ w @ n))
    r = estimate([dict(id="bar", mass_g=1000, root=True)], dict(bar=box((-100, -10, -10), (100, 10, 10))), dict(edge=600))
    edge = next(h for h in r["hits"] if h["way"] == "-x -z")
    add("edge hit at 45 degrees, frictionless, peak force (N)", f, edge["force_n"])
    # the marker's peak over the 12 edge hits (faces and corners made soft so an edge hit decides): the closed form
    # for the hit the tool names, the contact on that edge's middle
    r = estimate([dict(id="bar", mass_g=1000, root=True), dict(id="tip", mass_g=0.001)],
                 dict(bar=box((-100, -10, -10), (100, 10, 10)), tip=box((99.9, -0.1, -0.1), (100, 0.1, 0.1))),
                 dict(edge=600, face=1e-6, corner=1e-6))
    way = r["peak_g"]["tip"]["way"]
    sgn = {a: (1 if f"+{a}" in way else -1 if f"-{a}" in way else 0) for a in "xyz"}
    nn = np.array([sgn["x"], sgn["y"], sgn["z"]]) / math.sqrt(2)
    cc = np.array([0.1 * sgn["x"], 0.01 * sgn["y"], 0.01 * sgn["z"]])
    ccx = np.array([[0, -cc[2], cc[1]], [cc[2], 0, -cc[0]], [-cc[1], cc[0], 0]])
    ff = V * math.sqrt(6e5 / (nn @ (np.eye(3) / m - ccx @ np.linalg.inv(inertia) @ ccx) @ nn))
    alpha = np.linalg.solve(inertia, np.cross(cc, -ff * nn))
    want_g = np.linalg.norm(-ff * nn / m + np.cross(alpha, np.array([0.09995, 0, 0]))) / G
    add(f"edge hits: the bar end's peak acceleration ({way}, the hit on its own end) (g)", want_g, r["peak_g"]["tip"]["g"])
    mu = 0.3
    slide = math.sqrt(1 + mu * mu) * V * math.sqrt(6e5 / (n @ w @ n - mu * abs(t @ w @ n)))
    add("the 45 degree edge hit with friction 0.3, sliding (drop_study's case; not in the estimate) (N)", slide, edge["force_n"])
    save("drop_estimate", rows, t0)


if __name__ == "__main__":
    main()
