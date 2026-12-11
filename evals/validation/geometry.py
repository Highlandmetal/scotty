"""The geometry tools against a part whose every number is known: a flanged tube, written here in build123d (an 80 x 80
x 8 mm flange with four Ø6.6 holes on a 60 mm square, a tube 40 mm outside, 30 mm bore, 60 mm above it, the bore
through both):
  build_cad: its volume, and its mass at 6061-T6's 2.70 g/cm3 (Aluminum Association, Aluminum Standards and Data);
  part_faces: the bore's radius and axis, the flange's top face area, its underside's outward normal;
  import_step: the STEP build_cad wrote, read back: its volume and box;
  make_drawing: the overall sizes it dimensions, the hole callout, and the general tolerances it applies against
  ISO 2768-1 class m (±0.3 mm for 30-120 mm, so the hole pattern's position Ø0.6) and ISO 2768-2 class K (flatness
  0.2 mm for 30-100 mm, the flange's 80 mm face).
Volume: 80^2 x 8 - 4 pi 3.3^2 x 8 + pi (20^2 - 15^2) x 60 - pi 15^2 x 8.
"""
import math
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import err_pct, save  # noqa: E402

from scotty import server  # noqa: E402

PART = """
from build123d import *
with BuildPart() as p:
    Box(80, 80, 8, align=(Align.CENTER, Align.CENTER, Align.MIN))
    Cylinder(20, 68, align=(Align.CENTER, Align.CENTER, Align.MIN))
    Cylinder(15, 68, align=(Align.CENTER, Align.CENTER, Align.MIN), mode=Mode.SUBTRACT)
    with Locations((0, 0, 8)):
        with GridLocations(60, 60, 2, 2):
            Hole(3.3)
parts = {"flange": p}
"""
VOLUME = 80 ** 2 * 8 - 4 * math.pi * 3.3 ** 2 * 8 + math.pi * (20 ** 2 - 15 ** 2) * 60 - math.pi * 15 ** 2 * 8
TOP = 80 ** 2 - math.pi * 20 ** 2 - 4 * math.pi * 3.3 ** 2


def main():
    t0 = time.time()
    d = Path(tempfile.mkdtemp())
    (d / "flange.py").write_text(PART)
    rows = []
    add = lambda q, want, got: rows.append(dict(quantity=q, published=want if isinstance(want, (str, list)) else round(want, 3),
                                                scotty=got, error_pct=err_pct(got, want) if isinstance(want, float | int) and want else None))

    r = server.build_cad(str(d / "flange.py"), str(d / "out"), material="6061-T6")
    assert "error" not in r, r
    p = r["parts"][0]
    add("build_cad: volume (mm3)", VOLUME, p["volume_mm3"])
    add("build_cad: mass at 2.70 g/cm3 (g)", VOLUME * 2.70e-3, p["mass_g"])
    step = d / "out" / "cad" / "flange.step"

    f = server.part_faces(str(step))["faces"]
    bore = [x for x in f if x["kind"] == "cylinder" and abs(x["radius_mm"] - 15) < 1]
    add("part_faces: the bore's radius (mm)", 15.0, bore[0]["radius_mm"] if bore else None)
    add("part_faces: the bore's axis", [0, 0, 1], [abs(a) for a in bore[0]["axis"]] if bore else None)
    top = next(x for x in f if x["kind"] == "plane" and abs(x["centre"][2] - 8) < 1e-6)
    add("part_faces: the flange's top face (mm2)", TOP, top["area_mm2"])
    under = next(x for x in f if x["kind"] == "plane" and abs(x["centre"][2]) < 1e-6)
    add("part_faces: the underside's outward normal", [0, 0, -1], [round(a) + 0 for a in under["normal"]])

    r = server.import_step(str(step), str(d / "imported"))
    assert "error" not in r, r
    add("import_step: volume (mm3)", VOLUME, r["parts"][0]["volume_mm3"])
    add("import_step: size (mm)", [80, 80, 68], [round(b - a, 3) for a, b in zip(*r["box_mm"])])

    r = server.make_drawing(str(step), str(d / "out" / "design.json"))
    assert "error" not in r, r
    root = ET.parse(d / "out" / "drawings" / "flange.svg").getroot()
    gs = list(root.iter("{http://www.w3.org/2000/svg}g"))
    text = lambda g: "".join(g.itertext()).strip()
    dims = {text(g) for g in gs if (g.get("id") or "").startswith("dim-")}
    add("make_drawing: overall sizes dimensioned (80, 68)", ["68", "80"], sorted(dims & {"80", "68"}))
    add("make_drawing: hole callout", "4× Ø6.6 THRU", next((text(g) for g in gs if (g.get("id") or "").startswith("hole-")), None))
    tol = {x["kind"]: x["tol_mm"] for x in r["fcfs"]}
    add("make_drawing: hole pattern position, ISO 2768-m at 60-80 mm (Ø mm)", 0.6, tol.get("position"))
    add("make_drawing: flatness on datum A, ISO 2768-K at 80 mm (mm)", 0.2, tol.get("flatness"))
    save("geometry", rows, t0)


if __name__ == "__main__":
    main()
