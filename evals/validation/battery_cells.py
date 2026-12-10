"""battery_cells (PyBaMM SPMe with a lumped thermal model) against the makers' rated capacity at their rated
discharge, 0.2C to 2.5 V at 25 C:
  through the tool's entry point, a one-cell pack of its li-ion set (O'Regan et al. 2022's LG M50T,
  J. Electrochem. Soc. / Electrochim. Acta, as PyBaMM ships it) against the M50T's rated 5.0 Ah;
  Chen et al. 2020 (J. Electrochem. Soc. 167 080534, PyBaMM's Chen2020: the LG M50 they measured) against the M50's
  5.0 Ah (LG Chem product specification, 2016, 4.85 Ah minimum).
Rated capacity is a label, not a measured discharge curve, so this checks the cell sets and the tool's scaling, not the
voltage curve's shape. PyBaMM's time step and mesh are the tool's defaults.
"""
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import err_pct, save  # noqa: E402

from scotty import cells, server  # noqa: E402


def main():
    t0 = time.time()
    tmp = Path(tempfile.mkdtemp())
    (tmp / "d.json").write_text(json.dumps(dict(name="cell", flight=dict(pack=dict(series=1, capacity_mah=5000, cell="li-ion", cutoff_v=2.5)))))
    r = server.battery_cells(str(tmp / "d.json"), profile=[[0, 1.0]], ambient_c=[25])
    assert "error" not in r, r
    tool = r["ambients"][0]["pybamm"]["mah"] / 1000
    chen = cells.cells([dict(set="Chen2020", ambient_c=25, cutoff=2.5, current=1.0, t_max_s=7 * 3600, thermal="isothermal")])[0]
    assert "error" not in chen, chen
    rows = [dict(quantity="tool (O'Regan 2022 LG M50T), 0.2C to 2.5 V: capacity (Ah)", published=5.0, scotty=round(tool, 3), error_pct=err_pct(tool, 5.0)),
            dict(quantity="Chen 2020 LG M50, 0.2C to 2.5 V: capacity (Ah)", published=5.0, scotty=round(chen["ah"], 3), error_pct=err_pct(chen["ah"], 5.0))]
    save("battery_cells", rows, t0, tool_minutes=r["ambients"][0]["pybamm"]["minutes"], chen_minutes=chen["minutes"])


if __name__ == "__main__":
    main()
