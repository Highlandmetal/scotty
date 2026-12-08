"""The drop estimate against hand calculations, on made-up boxes (no Blender: the assembly's part boxes are given)."""
import math

from scotty import drop

V = math.sqrt(2 * 9.81 * 2.0)


def box(lo, hi):
    return dict(at=[(a + b) / 2 for a, b in zip(lo, hi)], lo=list(lo), hi=list(hi))


def test_flat_drop_and_a_weak_bond():
    """A 400 g plate with a 100 g lid bonded on top (10 N), flat on its belly from 2 m at 100 N/mm: F = v sqrt(k m),
    1,401 N, 286 g everywhere; the lid pulls 280 N on a 10 N bond."""
    d = dict(requirements=dict(drop=dict(k_n_mm=dict(face=100))),
             parts=[dict(id="plate", mass_g=400, root=True),
                    dict(id="lid", mass_g=100, held_by=[dict(to="plate", how="bond", strength_n=10)])])
    asm = dict(parts=dict(plate=box((0, 0, 0), (100, 100, 10)), lid=box((25, 25, 10), (75, 75, 20))))
    r = drop.estimate(d, asm)
    belly = next(h for h in r["hits"] if h["way"] == "-z")
    assert belly["force_n"] == round(V * math.sqrt(100e3 * 0.5)) == 1401 and belly["g_cg"] == 286, belly
    assert [f["code"] for f in r["findings"]] == ["joint_breaks", "drop_stiffness_assumed"], r["findings"]
    assert r["joints"][0]["sf"] <= 0.04, r["joints"]


def test_edge_hit_lets_the_body_turn():
    """A 1 kg bar 200 x 20 x 20 on its end's lower edge: the contact feels m_eff = 1 / (1/m + (r x n)^2 / Iyy) = 0.454 kg,
    so 3,269 N at 600 N/mm."""
    d = dict(parts=[dict(id="bar", mass_g=1000, root=True)])
    r = drop.estimate(d, dict(parts=dict(bar=box((-100, -10, -10), (100, 10, 10)))))
    edge = next(h for h in r["hits"] if h["way"] == "-x -z")
    m_eff = 1 / (1 + (0.1 - 0.01) ** 2 / 2 / (1 / 12 * (0.2 ** 2 + 0.02 ** 2)))
    assert abs(m_eff - 0.4539) < 1e-3 and abs(edge["force_n"] - V * math.sqrt(600e3 * m_eff)) <= 1, edge
