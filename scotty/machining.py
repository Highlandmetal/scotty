"""Machined parts checked the way a machinist checks them before cutting: Highland's quote-page design checks (thin
walls, hole depth, reach and setups, sharp inside corners, tapped holes, the stock it comes from), run on the part's
STEP or IGES file on this computer. Nothing is uploaded.

Needs Node. OpenCascade's reader (occt-import-js, LGPL-2.1) is installed from npm into Scotty's cache on first use,
or set SCOTTY_OCCT to a folder that holds its .js and .wasm.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from . import fea

RUNNER = Path(__file__).with_name("dfm") / "check.mjs"
OCCT = "occt-import-js@0.0.23"                         # the version highlandmetal.ca reads uploads with
CACHE = Path(os.environ.get("SCOTTY_CACHE") or Path.home() / ".cache" / "scotty" / "occt")   # kept: the offline bundle copies ~/.cache/scotty
READS = (".step", ".stp", ".iges", ".igs")
LEVEL = {"fail": "function", "warn": "improve"}


def reader():
    """OpenCascade's reader: (its .js, its .wasm)."""
    folder = os.environ.get("SCOTTY_OCCT")
    if folder:
        f = sorted(Path(folder).glob("occt-import-js*.js")), sorted(Path(folder).glob("occt-import-js*.wasm"))
        if not (f[0] and f[1]):
            raise FileNotFoundError(f"SCOTTY_OCCT={folder} holds no occt-import-js .js and .wasm")
        return f[0][0], f[1][0]
    dist = CACHE / "node_modules" / "occt-import-js" / "dist"
    if not (dist / "occt-import-js.wasm").exists():
        if os.environ.get("SCOTTY_OFFLINE", "") not in ("", "0"):
            raise FileNotFoundError("The OpenCascade reader is not fetched and Scotty is offline (SCOTTY_OFFLINE): run `scotty prefetch` on a connected machine (docs/offline.md)")
        npm = shutil.which("npm")
        if not npm:
            raise FileNotFoundError("npm was not found: install Node.js from nodejs.org")
        subprocess.run([npm, "install", "--prefix", str(CACHE), "--no-save", "--ignore-scripts", "--no-audit", "--no-fund", OCCT],
                       check=True, capture_output=True, timeout=600, stdin=subprocess.DEVNULL)
    return dist / "occt-import-js.js", dist / "occt-import-js.wasm"


def check_model(path, material=""):
    """One STEP or IGES file: its size, holes, setups, stock and the findings (rule, level pass/warn/fail, title, value,
    limit, why, fix, points in the file's mm)."""
    node = shutil.which("node")
    if not node:
        raise FileNotFoundError("node was not found: install Node.js from nodejs.org")
    if Path(path).suffix.lower() not in READS:
        raise ValueError(f"{path}: the checks read STEP or IGES (a mesh has no faces or holes to measure)")
    js, wasm = reader()
    r = subprocess.run([node, str(RUNNER), str(js), str(wasm), str(path), material or ""], capture_output=True, text=True, timeout=600, stdin=subprocess.DEVNULL)
    if r.returncode:
        raise RuntimeError(f"{path} was not read: {r.stderr.strip()[-500:]}")
    res = json.loads(r.stdout)
    if k := fea.find(material):                         # the machinist's note from materials.json
        res["material_notes"] = dict(material=k, machinability=fea.TABLE[k]["machinability"])
    return res


def check_design(design_path):
    """Every made part with a `cad` file: its results, and its warnings and failures as Scotty findings."""
    d = json.loads(Path(design_path).read_text())
    parts, findings = {}, []
    for p in d.get("parts", []):
        cad = p.get("cad")
        if p.get("kind") == "bought" or not cad:
            continue
        try:
            res = check_model(Path(design_path).parent / cad, p.get("material", ""))
        except (OSError, ValueError, RuntimeError) as e:
            findings.append(dict(code="dfm_unread", level="improve", where=p["id"], msg=str(e)))
            continue
        parts[p["id"]] = res
        for f in res["findings"]:
            if f["level"] in LEVEL:
                lim = f" (limit {f['limit']} {f.get('unit') or ''})".rstrip() if f.get("limit") is not None else ""
                findings.append(dict(code=f"dfm_{f['rule']}", level=LEVEL[f["level"]], where=p["id"],
                                     msg=f"{f['title']}{lim}. {f.get('fix') or ''}".strip(), points=f.get("points", [])))
    return dict(parts=parts, findings=findings)
