"""Run a SPICE netlist in ngspice (the Scout's power-rail sims): the netlist's .meas results, its errors and its log.

Write the netlist with its analyses (.tran, .ac, .op) and a .meas for every number the question needs; part models from
the maker, or built from the data sheet's numbers and said so.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path


# shortcut: the ngspice program only; KiCad's bundled libngspice (the Scout drives it by ctypes) is not used yet
def find_ngspice():
    for c in (os.environ.get("SCOTTY_NGSPICE"), shutil.which("ngspice"), "/opt/homebrew/bin/ngspice",
              "/usr/local/bin/ngspice", r"C:\Spice64\bin\ngspice_con.exe"):
        if c and Path(c).exists():
            return c
    return None


def run(netlist, timeout=600):
    ng = find_ngspice()
    if not ng:
        return dict(error="ngspice was not found: install it (brew install ngspice, apt install ngspice, or "
                          "ngspice.sourceforge.io), or set SCOTTY_NGSPICE")
    path = Path(netlist).resolve()
    names = [m.lower() for m in re.findall(r"^\s*\.meas(?:ure)?\s+\w+\s+(\w+)", path.read_text(), re.M | re.I)]
    r = subprocess.run([ng, "-b", str(path)], capture_output=True, text=True, timeout=timeout, cwd=path.parent)
    log = r.stdout + r.stderr
    got = {k.lower(): v for k, v in re.findall(r"^\s*(\w+)\s*=\s*([-+]?[\d.]+(?:[eE][-+]?\d+)?)", r.stdout, re.M)}
    measures = {n: float(got[n]) for n in names if n in got}
    errors = [ln.strip() for ln in log.splitlines() if re.search(r"\berror\b|failed", ln, re.I)]
    return dict(measures=measures, missing=[n for n in names if n not in got], errors=errors[:20],
                ok=r.returncode == 0 and not errors and len(measures) == len(names), log=log[-3000:])
