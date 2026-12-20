"""Machined parts checked the way a machinist checks them before cutting: Highland's own design checks (thin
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
        from .offline import missing, on
        if on():
            raise FileNotFoundError(missing("The OpenCascade reader"))
        npm = shutil.which("npm")
        if not npm:
            raise FileNotFoundError("npm was not found: install Node.js from nodejs.org")
        subprocess.run([npm, "install", "--prefix", str(CACHE), "--no-save", "--ignore-scripts", "--no-audit", "--no-fund", OCCT],
                       check=True, capture_output=True, timeout=600, stdin=subprocess.DEVNULL)
    return dist / "occt-import-js.js", dist / "occt-import-js.wasm"


def check_model(path, material="", clear=()):
    """One STEP or IGES file: its size, holes, setups, stock and the findings (rule, level pass/warn/fail, title, value,
    limit, why, fix, points in the file's mm). clear: the diameters (mm) of holes a screw passes through, not threads."""
    node = shutil.which("node")
    if not node:
        raise FileNotFoundError("node was not found: install Node.js from nodejs.org")
    if Path(path).suffix.lower() not in READS:
        raise ValueError(f"{path}: the checks read STEP or IGES (a mesh has no faces or holes to measure)")
    js, wasm = reader()
    r = subprocess.run([node, str(RUNNER), str(js), str(wasm), str(path), material or "", ",".join(f"{c:g}" for c in clear)], capture_output=True, text=True, timeout=600, stdin=subprocess.DEVNULL)
    if r.returncode:
        raise RuntimeError(f"{path} was not read: {r.stderr.strip()[-500:]}")
    res = json.loads(r.stdout)
    res["make"] = simplest(res)
    if k := fea.find(material):                         # the machinist's note from materials.json
        res["material_notes"] = dict(material=k, machinability=fea.TABLE[k]["machinability"])
    return res


STOPS = ("closed", "voids", "thin_wall", "reach", "sharp_corner", "corner_radius", "hole_depth")      # what can rule a cutter out
SHEET_MM = 25                                           # thicker is sawn plate and a mill's job at most shops
PRINTS = ("print", "dmls", "slm", "lpbf", "sla", "sls", "fdm", "additive")


def simplest(res):
    """The simplest way to make a part by its shape, tried in order: cut flat from sheet, turned, milled (3 axis, then with
    the part or the head tilted), and printed only where no cutter makes it. (way, sides, why, what stops the cutter)."""
    stops = [f"{f['title']}" for f in res["findings"] if f["level"] == "fail" and f["rule"] in STOPS]
    sides, tilted, turn = res["setups"]["count"], res["setups"]["angled"], res.get("turn")
    if any(f["rule"] in ("closed", "bodies") and f["level"] != "pass" for f in res["findings"]):
        return dict(way="unknown", why="the file isn't one closed solid")
    if 0 < (res.get("sheet_mm") or 0) <= SHEET_MM and not tilted and not stops:
        return dict(way="sheet", sides=1, why=f"a flat profile {res['sheet_mm']:g} mm thick: laser, waterjet or router, one side")
    if turn and not stops:
        return dict(way="lathe", sides=2, why=f"round about {turn['axis']}, {turn['dia']:g} mm: turned from bar")
    if not stops:
        return dict(way="mill, tilted" if tilted else "mill", sides=sides, why=f"every face reached from {sides} side{'s' * (sides != 1)}" + (f" and {tilted} hole{'s' * (tilted != 1)} at an angle" if tilted else ""))
    return dict(way="print", why="a cutter can't make it as drawn", stopped_by=stops)


def short(f):
    """How far a finding is past its limit, as a share of the limit: 0 where either isn't a number."""
    try:
        v, lim = float(f["value"]), float(f["limit"])
        return round(abs(v - lim) / abs(lim), 3) if lim else 0.0
    except (KeyError, TypeError, ValueError):
        return 0.0


def _needs_step(p):
    """A made part that is cut or printed after growing: the machining checker reads STEP or IGES, never a mesh."""
    if p.get("kind") == "bought" or p.get("fastener"):
        return False
    said = f"{p.get('process', '')} {p.get('material', '')}".lower()
    return bool(p.get("cad") or p.get("mesh") or p.get("script") or any(w in said for w in PRINTS + ("cnc", "mill", "lathe", "machine", "rout")))


def check_design(design_path):
    """Every made part: machining checks on its STEP or IGES, print checks on its mesh. A made part with no STEP is a
    function fail, not a skip: grown and generated parts are checked the same way as drawn ones."""
    from . import print_dfm
    d = json.loads(Path(design_path).read_bytes())
    parts, findings = {}, []
    for p in d.get("parts", []):
        if p.get("kind") == "bought":
            continue
        cad = p.get("cad") or (p.get("step") or None) or None
        said = f"{p.get('process', '')}".lower()
        printed = any(w in said for w in PRINTS) or print_dfm.process_of(said)
        mesh_only = str(p.get("form") or "").lower() == "mesh"
        if not cad:
            if mesh_only:
                if p.get("mesh"):
                    pr = print_dfm.check_mesh(Path(design_path).parent / p["mesh"], p.get("process") or "slm",
                                              d.get("print"), build=p.get("build") or (d.get("print") or {}).get("build") or (0, 0, 1),
                                              where=p["id"])
                    parts[p["id"]] = dict(print={k: v for k, v in pr.items() if k != "findings"})
                    findings.extend(pr.get("findings") or [])
                else:
                    findings.append(dict(code="print_no_mesh", level="function", where=p["id"],
                                         msg="a mesh-only additive part with no mesh cannot be checked for print DFM"))
                continue
            if _needs_step(p) or printed or p.get("mesh"):
                findings.append(dict(code="dfm_no_step", level="function", where=p["id"],
                                     msg="no STEP or IGES: the machining checks read faces and holes from the solid, "
                                         "not from a mesh. Export the part as STEP (grown parts too) and run this again"))
            if printed and p.get("mesh"):
                pr = print_dfm.check_mesh(Path(design_path).parent / p["mesh"], p.get("process", "print"),
                                          d.get("print"), build=p.get("build") or (d.get("print") or {}).get("build") or (0, 0, 1),
                                          where=p["id"])
                findings.extend(pr.get("findings") or [])
            continue
        path = Path(design_path).parent / cad
        if path.suffix.lower() not in READS:
            findings.append(dict(code="dfm_no_step", level="function", where=p["id"],
                                 msg=f"{cad}: the checks read STEP or IGES (a mesh has no faces or holes to measure)"))
            if printed and p.get("mesh"):
                pr = print_dfm.check_mesh(Path(design_path).parent / p["mesh"], p.get("process", "print"),
                                          d.get("print"), where=p["id"])
                findings.extend(pr.get("findings") or [])
            continue
        try:
            res = check_model(path, p.get("material", ""), p.get("clear_holes_mm", ()))
        except (OSError, ValueError, RuntimeError) as e:
            findings.append(dict(code="dfm_unread", level="function", where=p["id"], msg=str(e)))
            continue
        parts[p["id"]] = res
        m = res["make"]
        metal = fea.find(p.get("material", "")) and fea.TABLE[fea.find(p["material"])].get("density", 0) > 1700      # kg/m3: carbon 1550, plastics under 1300
        if metal and m["way"] in ("sheet", "lathe", "mill") and any(w in said for w in PRINTS):
            findings.append(dict(code="simpler_way", level="improve", where=p["id"], msg=f"printed ({p['process']}), but {m['way']} makes it: {m['why']}"))
        elif m["way"] == "print" and said and not any(w in said for w in PRINTS + ("cast", "mould", "mold", "edm", "lay", "bent", "form")):
            findings.append(dict(code="cant_be_cut", level="function", where=p["id"], msg=f"said to be {p['process']}, but a cutter can't make it as drawn: " + "; ".join(m["stopped_by"])))
        for f in res["findings"]:
            if f["level"] in LEVEL:
                lim = f" (limit {f['limit']} {f.get('unit') or ''})".rstrip() if f.get("limit") is not None else ""
                findings.append(dict(code=f"dfm_{f['rule']}", level=LEVEL[f["level"]], where=p["id"],
                                     msg=f"{f['title']}{lim}. {f.get('fix') or ''}".strip(), points=f.get("points", []), size=short(f)))
        if printed and p.get("mesh"):
            pr = print_dfm.check_mesh(Path(design_path).parent / p["mesh"], p.get("process", "print"),
                                      d.get("print"), build=p.get("build") or (d.get("print") or {}).get("build") or (0, 0, 1),
                                      where=p["id"])
            parts[p["id"]]["print"] = {k: v for k, v in pr.items() if k != "findings"}
            findings.extend(pr.get("findings") or [])
    return dict(parts=parts, findings=findings)
