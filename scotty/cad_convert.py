"""Rhino (.3dm), ACIS (.sat, .smt) and Inventor (.ipt) files to STEP, on this computer: the readers in scotty/convert
(Highland's, the ones highlandmetal.ca runs) on full OpenCascade (opencascade.js, LGPL-2.1) and rhino3dm (MIT), fetched
once with npm into ~/.cache/scotty/convert. Needs Node.js. Nothing is uploaded.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

KINDS = (".3dm", ".sat", ".smt", ".ipt")
KERNELS = ["opencascade.js@2.0.0-beta.b5ff984", "rhino3dm@8.35.0"]      # the builds highlandmetal.ca vendors
HOME = Path(os.environ.get("SCOTTY_CONVERT_KERNELS") or Path.home() / ".cache" / "scotty" / "convert")
RUNNER = Path(__file__).with_name("convert") / "to_step.mjs"


def kernels() -> Path:
    """The kernels' node_modules, fetched the first time (about 65 MB)."""
    nm = HOME / "node_modules"
    if not (nm / "opencascade.js" / "dist" / "opencascade.full.wasm").is_file() or not (nm / "rhino3dm" / "rhino3dm.wasm").is_file():
        from .offline import missing, on
        if on():
            raise FileNotFoundError(missing("The CAD converters' kernels"))
        npm = shutil.which("npm")
        if not npm:
            raise FileNotFoundError("npm was not found: install Node.js from nodejs.org")
        HOME.mkdir(parents=True, exist_ok=True)
        subprocess.run([npm, "install", "--prefix", str(HOME), "--no-save", "--ignore-scripts", "--no-audit", "--no-fund", *KERNELS],
                       check=True, capture_output=True, timeout=1200, stdin=subprocess.DEVNULL)
    return nm


def to_step(path, out=None) -> dict:
    """One file to STEP (mm): {step, counts, unit, closed, notes} or {error}. out defaults to the file's name + .step."""
    src = Path(path).resolve()
    if src.suffix.lower() not in KINDS:
        return {"error": f"{src.suffix or src.name}: the converters read {', '.join(KINDS)}"}
    if not src.is_file():
        return {"error": f"no file at {src}"}
    node = shutil.which("node")
    if not node:
        return {"error": "node was not found: install Node.js from nodejs.org"}
    try:
        nm = kernels()
    except (OSError, subprocess.SubprocessError) as e:
        return {"error": str(e)}
    dst = Path(out).resolve() if out else src.with_suffix(".step")
    from .cad import jail
    if not dst.parent.is_dir() or not os.access(dst.parent, os.W_OK):
        return {"error": f"{dst.parent} can't be written: give another place for the STEP"}
    with tempfile.TemporaryDirectory(prefix=".scotty-tmp-", dir=dst.parent) as d:      # all the converter may write in
        got = Path(d) / "out.step"
        r = subprocess.run(jail([node, "--max-old-space-size=4096", str(RUNNER), str(src), str(got)], Path(d))[0], capture_output=True,
                           text=True, timeout=1800, env=dict(os.environ, SCOTTY_CONVERT_KERNELS=str(nm)), stdin=subprocess.DEVNULL)
        lines = r.stdout.strip().splitlines()
        if not lines:
            return {"error": (r.stderr or "the converter stopped without an answer").strip()[-1500:]}
        res = json.loads(lines[-1])
        if "error" not in res:
            os.replace(got, dst)
            res["step"] = str(dst)
    if "error" in res:
        res["error"] = {"no-geometry": "no surfaces could be built from it", "not-ipt": "it is not an Inventor part",
                        "no-solid": "the Inventor file holds no solid", "unsupported": "not a kind the converters read"}.get(res["error"], res["error"])
    return res
