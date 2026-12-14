"""check_machining (Highland's design checks, run here) against the sizes the parts are drawn to. The parts are built
here with gmsh's OpenCascade kernel, so every answer is known exactly:
  a 40 x 30 x 20 mm cup, 3 mm floor, walls 0.5, 1 and 2 mm: the thinnest wall, and the stock removed,
  1 - V_part / V_stock with the 46 x 36 x 26 mm stock the check picks (3 mm round the part);
  the 2 mm cup with sharp pocket corners and with R3 corners: its inside corners a round cutter cannot make (the four
  vertical ones, then none; the four floor-to-wall edges are cut square by a flat end mill);
  a 40 x 30 x 20 block with a blind Ø6 hole 15 deep, a blind Ø3 hole 18 deep (6 x its diameter) and a Ø4 hole through
  its 40 mm length: each hole's diameter and depth, and the deepest over its diameter (the through hole, 10).
This checks the geometry the checks read, not the judgement in them (where a limit like 0.8 mm sits).
"""
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import err_pct, gmsh_step, save  # noqa: E402

from scotty import server  # noqa: E402


def cup(t, r=0):
    pocket = (f"occ.extrude([(2, occ.addRectangle({t}, {t}, 3, {40 - 2 * t}, {30 - 2 * t}, roundedRadius={r}))], 0, 0, 18)" if r
              else f"[(3, occ.addBox({t}, {t}, 3, {40 - 2 * t}, {30 - 2 * t}, 18))]")
    return f"b = occ.addBox(0, 0, 0, 40, 30, 20)\nocc.cut([(3, b)], [x for x in {pocket} if x[0] == 3])\n"


HOLES = """b = occ.addBox(0, 0, 0, 40, 30, 20)
occ.cut([(3, b)], [(3, occ.addCylinder(10, 15, 5, 0, 0, 16, 3)), (3, occ.addCylinder(30, 20, 2, 0, 0, 19, 1.5)),
                   (3, occ.addCylinder(-1, 5, 10, 42, 0, 0, 2))])
"""


def check(d, name, body):
    r = server.check_machining(gmsh_step(body, d / f"{name}.step"), "Aluminum 6061 T6")
    assert "error" not in r, r
    return r, {f["rule"]: f for f in r["findings"]}


def main():
    t0 = time.time()
    d = Path(tempfile.mkdtemp())
    rows = []
    add = lambda q, want, got: rows.append(dict(quantity=q, published=want, scotty=got,
                                                error_pct=err_pct(got, want) if want else None))
    for t in (0.5, 1, 2):
        r, f = check(d, f"cup{t}", cup(t))
        add(f"cup, {t} mm walls: thinnest wall (mm)", t, f["thin_wall"]["value"])
        if t == 1:
            want = 100 * (1 - (40 * 30 * 20 - 38 * 28 * 17) / (46 * 36 * 26))
            add("cup, 1 mm walls: stock removed (%)", round(want, 1), r["stock"]["removal"])
        if t == 2:
            add("cup, sharp pocket: inside corners a round cutter cannot make", 4, f["sharp_corner"]["value"])
    r, f = check(d, "cup_r3", cup(2, 3))
    add("cup, R3 pocket corners: inside corners a round cutter cannot make", 0, f.get("sharp_corner", {}).get("value", 0))
    r, f = check(d, "holes", HOLES)
    holes = sorted(r["holes"], key=lambda h: h["d"])
    for (dia, depth), h in zip(((3, 18), (4, 40), (6, 15)), holes):
        add(f"block: Ø{dia} hole's diameter (mm)", dia, h["d"])
        add(f"block: Ø{dia} hole's depth (mm)", depth, h["len"])
    add("block: deepest hole over its diameter (the Ø4, 40 / 4)", 10.0, f["hole_depth"]["value"] if "hole_depth" in f else None)
    save("machining", rows, t0, holes=r["holes"])


if __name__ == "__main__":
    main()
