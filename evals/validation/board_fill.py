"""check_board (courtyard fill) on a board drawn from published geometry: the Raspberry Pi HAT outline (65 x 56.5 mm,
3 mm corner radius, four 2.75 mm mounting holes at 3.5 mm in from the edges; Raspberry Pi, HAT+ specification and
hat-board-mechanical.pdf) populated with KiCad 10.0.6 library footprints, their courtyards copied from the library's
own .kicad_mod files: PinHeader_2x20_P2.54mm_Vertical (a rectangle), QFN-32-1EP_5x5mm_P0.5mm_EP3.45x3.45mm and
SOIC-8_3.9x4.9mm_P1.27mm (stepped outlines, as KiCad's IPC-7351 generator draws them) and R_0603_1608Metric.

The exact answer: each courtyard's own polygon area (shoelace) over the outline's true area, W H - (4 - pi) r^2. The
tool, by design, takes each courtyard's box and the outline's box (a shortcut it states), so this measures what that
costs on a real outline and real footprints, and on a part turned 45 degrees.
"""
import math
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import err_pct, save  # noqa: E402

from scotty import server  # noqa: E402

W, H, R, HOLE = 65.0, 56.5, 3.0, 2.75

RECT = lambda x0, y0, x1, y1: [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
COURTYARD = {
    "PinHeader_2x20": RECT(-1.77, -1.78, 4.32, 50.03),
    "R_0603": RECT(-1.48, -0.73, 1.48, 0.73),
    "SOIC-8": [(-3.7, -2.46), (-2.2, -2.46), (-2.2, -2.7), (2.2, -2.7), (2.2, -2.46), (3.7, -2.46), (3.7, 2.46),
               (2.2, 2.46), (2.2, 2.7), (-2.2, 2.7), (-2.2, 2.46), (-3.7, 2.46)],
    "QFN-32": [(-3.13, -2.13), (-2.75, -2.13), (-2.75, -2.75), (-2.13, -2.75), (-2.13, -3.13), (2.13, -3.13),
               (2.13, -2.75), (2.75, -2.75), (2.75, -2.13), (3.13, -2.13), (3.13, 2.13), (2.75, 2.13), (2.75, 2.75),
               (2.13, 2.75), (2.13, 3.13), (-2.13, 3.13), (-2.13, 2.75), (-2.75, 2.75), (-2.75, 2.13), (-3.13, 2.13)],
}

# (ref, footprint, side, x, y, rotation), made up: the header along the top edge, between the mounting holes
SQUARE = [("J1", "PinHeader_2x20", "F", 57.5, 3.0, -90), ("U1", "QFN-32", "F", 20, 25, 0),
          ("U2", "SOIC-8", "F", 40, 25, 0), ("U3", "SOIC-8", "F", 40, 40, 90)] + \
         [(f"R{i + 1}", "R_0603", "B", 10 + 4 * i, 45, 0) for i in range(10)]
TURNED = SQUARE[:3] + [("U3", "SOIC-8", "F", 40, 40, 45)]


def shoelace(p):
    return abs(sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(p, p[1:] + p[:1]))) / 2


def board(parts):
    r, s = R, []
    for a, b in (((r, 0), (W - r, 0)), ((W, r), (W, H - r)), ((W - r, H), (r, H)), ((0, H - r), (0, r))):
        s.append(f'(gr_line (start {a[0]} {a[1]}) (end {b[0]} {b[1]}) (layer "Edge.Cuts"))')
    m = r * (1 - math.sqrt(0.5))
    for (sx, sy), (mx, my), (ex, ey) in (((0, r), (m, m), (r, 0)), ((W - r, 0), (W - m, m), (W, r)),
                                          ((W, H - r), (W - m, H - m), (W - r, H)), ((r, H), (m, H - m), (0, H - r))):
        s.append(f'(gr_arc (start {sx} {sy}) (mid {mx:.4f} {my:.4f}) (end {ex} {ey}) (layer "Edge.Cuts"))')
    for x, y in ((3.5, 3.5), (61.5, 3.5), (3.5, 52.5), (61.5, 52.5)):
        s.append(f'(gr_circle (center {x} {y}) (end {x + HOLE / 2} {y}) (layer "Edge.Cuts"))')
    for ref, fp, side, x, y, rot in parts:
        p = COURTYARD[fp]
        lines = " ".join(f'(fp_line (start {a[0]} {a[1]}) (end {b[0]} {b[1]}) (layer "{side}.CrtYd"))' for a, b in zip(p, p[1:] + p[:1]))
        s.append(f'(footprint "lib:{fp}" (layer "{side}.Cu") (at {x} {y} {rot}) (property "Reference" "{ref}") {lines})')
    return "(kicad_pcb (version 20250101)\n  " + "\n  ".join(s) + ")\n"


def fill(parts, side, area):
    return 100 * sum(shoelace(COURTYARD[fp]) for _, fp, s, *_ in parts if s == side) / area


def main():
    t0 = time.time()
    area = W * H - (4 - math.pi) * R * R
    d = Path(tempfile.mkdtemp())
    rows = []
    for name, parts in (("parts square to the board", SQUARE), ("one SOIC-8 turned 45 degrees", TURNED)):
        (d / "hat.kicad_pcb").write_text(board(parts))
        r = server.check_board(str(d / "hat.kicad_pcb"))
        assert "error" not in r, r
        if parts is SQUARE:
            rows.append(dict(quantity="board area, HAT outline (mm2)", published=round(area, 2), scotty=r["board_mm2"],
                             error_pct=err_pct(r["board_mm2"], area)))
        for side, key in (("F", "top"), ("B", "bottom")):
            if parts is TURNED and side == "B":
                continue
            want, got = fill(parts, side, area), r["sides"][key]["fill_pct"]
            rows.append(dict(quantity=f"{key} fill, {name} (%)", published=round(want, 2), scotty=got,
                             error_pct=err_pct(got, want), difference_points=round(got - want, 2)))
    save("board_fill", rows, t0)


if __name__ == "__main__":
    main()
