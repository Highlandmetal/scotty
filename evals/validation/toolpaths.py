"""toolpaths on evals/test_toolpaths.py's block (70 x 50 x 20 mm, R3 fillets on the top edges, a 30 x 20 x 10 mm pocket
with R4 corners, four Ø5 and one Ø3 through holes, and a blind Ø6 hole 11 mm deep with a 140 degree drill point),
against the part as drawn:
  the holes it finds to drill, against the six drawn;
  the blind hole's drilling depth, to its drill point's tip: 10 - 3 / tan(70 deg) above the part's base, -12.092 mm
  from the stock's top (the part's top is 1 mm under the stock's);
  the ball end mill's centre along the front top edge's R3 fillet: never nearer the fillet's axis than 3 + 3 mm;
  its own G-code read back and cut in a z-map at 0.1 mm: gouges, and the stock left on the part (tolerance 0.01 mm).
The z-map's sweep is checked against the tool placed point by point in evals/test_toolpaths.py (within 2 µm).
Cycle time and the speeds and feeds are not checked here: no measured run on a machine.
"""
import math
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import from_tests, save  # noqa: E402

from_tests()
from test_toolpaths import MAKE  # noqa: E402

from scotty import gcode, server  # noqa: E402


def main():
    t0 = time.time()
    d = Path(tempfile.mkdtemp())
    (d / "make.py").write_text(MAKE)
    subprocess.run(["uv", "run", "--no-project", "--quiet", "--with", "gmsh==4.15.2", "python", "-I", str(d / "make.py"),
                    str(d / "block.step")], check=True, capture_output=True)
    r = server.toolpaths(str(d / "block.step"), material="6061-T6", out_dir=str(d / "out"))
    assert "error" not in r, r
    text = Path(r["gcode"]).read_text()
    rows = []
    add = lambda q, want, got, diff=None: rows.append(dict(quantity=q, published=want, scotty=got, difference_mm=diff))
    add("holes to drill (diameter, through)", [[3.0, True], [5.0, True], [5.0, True], [5.0, True], [5.0, True], [6.0, False]],
        sorted([h["d"], h["through"]] for h in r["holes"]))
    tip = -(21 - (10 - 3 / math.tan(math.radians(70))))
    z = [float(x) for x in re.findall(r"G8[13] X13\. Y28\. Z(-?[\d.]+)", text)]
    add("blind Ø6 hole: drilled to (mm, stock's top = 0)", round(tip, 3), z[0] if z else None, round(z[0] - tip, 3) if z else None)
    m = gcode.parse(text, home_z=55)
    ball = next(t["n"] for t in r["tools"] if t["kind"] == "ball")
    near = [x["to"] for x in m if x["k"] == "feed" and x["tool"] == ball and 6 <= x["to"][0] <= 70 and 3 < x["to"][1] < 6]
    closest = min(math.hypot(y - 6, z + 7) for _, y, z in near)       # the fillet's axis: y 6, z -7 in the stock
    add("ball centre's least distance from the R3 fillet's axis (mm; 6 or more)", 6.0, round(closest, 4), round(closest - 6, 4))
    v = r["verification"]
    add("gouges in the z-map (cells)", 0, v["gouges"]["cells"])
    add("stock left on the part, 99th percentile (mm; under 0.01)", 0.01, v["stock_left"]["p99_mm"])
    add("stock left on the part, worst cell (mm)", 0.01, v["stock_left"]["max_mm"])
    save("toolpaths", rows, t0, cycle=r["cycle"], resolution_mm=v["resolution_mm"])


if __name__ == "__main__":
    main()
