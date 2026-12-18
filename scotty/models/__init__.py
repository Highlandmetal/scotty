"""Models: fixed code that turns a spec into geometry and its checks, with no language model in the loop once written.

The models are Highland's and are not in this package: catalog.json here names each one, its spec fields and its checks.
A signed-in user's Scotty fetches Highland's private package, highland_models, from the site (fetch()) and runs them here
for free; where: rented runs one on Highland's server, paid from the user's credit (server.py, remote.py). A model is a folder in it, holding three things:

  model.json    what it makes, its spec fields (name, unit, default, min, max, about), the checks it must pass and
                its numbers (name: where it sits in run()'s answer), which sweep.py tabulates and ranks by
  __init__.py   size(spec, out_dir) -> dict with "params" for the build script and a short "summary" (pure Python, the
                same spec always giving the same answer, no network; "materials" {part id: material or kg/m3} when the
                parts are not all the spec's material; "held" {part id: what design.json says of it, such as role, kind
                and held_by} for a model of an assembly), and check(spec, sized) -> dict with
                "checks" (the numbers) and "findings" (safety / function / improve, as check_design's)
  build.py      a build_cad script: it reads params and sets parts = {id: shape}; it may set facts = {name: number}
                measured on the shape it made, which an optional verify(spec, sized, facts) -> {"checks", "findings"}
                in __init__.py turns into checks after the build (heat_exchanger does)

run() validates the spec against the declared ranges (a value outside is refused with the range, never clamped), sizes,
builds through cad.build (so the script runs fenced, and STEP, STL and design.json are written as build_cad writes
them), then runs the model's checks. sweep.py runs a grid of specs. docs/models.md has the how-to.
"""
from __future__ import annotations

import hashlib
import importlib
import importlib.util
import io
import json
import math
import re
import shutil
import sys
import zipfile
from pathlib import Path

CODE = "highland_models"
# The copy the site gave this computer (fetch()): free to run here for a signed-in user, never in this open package.
FETCHED = Path.home() / ".cache" / "scotty" / "highland-models"
WHEEL_MAX = 50 * 10**6


def _fetched() -> Path | None:
    try:
        d = FETCHED / (FETCHED / "current").read_text().strip()
    except OSError:
        return None
    return d if re.fullmatch(r"[0-9a-f]{64}", d.name) and (d / CODE / "__init__.py").is_file() else None


def _catalog(root):
    return {d["name"]: d for d in ([json.loads(p.read_bytes()) for p in root.glob("*/model.json")] if root else
                                   json.loads((Path(__file__).parent / "catalog.json").read_bytes()))}


OWN = (s := importlib.util.find_spec(CODE)) is not None and s.origin is not None     # installed in this Python (Highland's own)
if not OWN and (_d := _fetched()):
    sys.path.insert(0, str(_d))
ROOT = Path(s.origin).parent if (s := importlib.util.find_spec(CODE)) and s.origin else None    # None: no models here
CATALOG = _catalog(ROOT)
LEVELS = ("safety", "function", "improve")
_checked = False


def fetch() -> bool:
    """Whether Highland's models are on this computer, fetched from the site once a session for a signed-in user (the
    newest copy; a copy already here is kept when the site can't be reached). Runs here are free; nothing is fetched
    while offline or not signed in, or where the package is installed in this Python."""
    global ROOT, CATALOG, _checked
    from .. import highland, offline
    if OWN or _checked or offline.on() or not highland.saved_sign_in():
        return ROOT is not None
    _checked = True
    try:
        o = highland.Site().call("GET", "/api/portal/models-package")
        sha, url = str(o["sha256"]), str(o["url"])
    except (highland.SiteError, OSError, ValueError, KeyError, TypeError):
        return ROOT is not None
    if not re.fullmatch(r"[0-9a-f]{64}", sha):
        return ROOT is not None
    d = FETCHED / sha
    if not (d / CODE / "__init__.py").is_file():
        try:
            data = highland.fetch(url, limit=WHEEL_MAX)
        except OSError:
            return ROOT is not None
        if not data or hashlib.sha256(data).hexdigest() != sha:
            return ROOT is not None                                  # not the file the site named: never run it
        tmp = FETCHED / (sha + ".part")
        shutil.rmtree(tmp, ignore_errors=True)
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for m in z.infolist():                                   # the package's own files only, inside its folder
                p = Path(m.filename)
                if m.is_dir() or p.is_absolute() or ".." in p.parts or p.parts[0] != CODE:
                    continue
                (tmp / p).parent.mkdir(parents=True, exist_ok=True)
                (tmp / p).write_bytes(z.read(m))
        shutil.rmtree(d, ignore_errors=True)
        tmp.rename(d)
    (FETCHED / "current").write_text(sha)
    for old in list(FETCHED.iterdir()):                              # older copies go
        if old.is_dir() and old.name != sha:
            shutil.rmtree(old, ignore_errors=True)
    sys.path[:] = [p for p in sys.path if not p.startswith(str(FETCHED))]
    sys.path.insert(0, str(d))
    for m in [m for m in sys.modules if m == CODE or m.startswith(CODE + ".")]:
        del sys.modules[m]                                           # a copy loaded before this session's check
    importlib.invalidate_caches()
    ROOT, CATALOG = d / CODE, _catalog(d / CODE)
    return True


def names() -> list[str]:
    return sorted(CATALOG)


def declaration(name: str) -> dict:
    return CATALOG[name]


def listing() -> dict:
    out = []
    for n in names():
        d = declaration(n)
        out.append(dict(model=n, makes=d["makes"], spec=d["spec"], checks=d["checks"], numbers=list(d["numbers"])))
    return dict(models=out, note="run_model(model, spec, out_dir) builds one: spec holds only the fields you want to "
                                 "change, the rest take their defaults. sweep_model tries a grid of specs and ranks them "
                                 "by one of the model's numbers. Free on this computer for a signed-in user (Scotty fetches "
                                 "Highland's models the first time); where: rented runs one on Highland's server, billed "
                                 "by the second from the user's credit, asked first")


def validate(decl: dict, spec: dict | None) -> tuple[dict, str | None]:
    """The spec with defaults filled in, or what is wrong with it. Nothing is clamped or guessed."""
    from ..fea import TABLE, find
    spec = spec or {}
    if not isinstance(spec, dict):
        return {}, "spec is an object of field: value"
    fields = {f["name"]: f for f in decl["spec"]}
    if extra := sorted(set(spec) - set(fields)):
        return {}, f"no spec field called {', '.join(map(repr, extra))}: the fields are {', '.join(fields)}"
    clean = {}
    for name, f in fields.items():
        v = spec.get(name, f["default"])
        if v is None:                                    # only a field whose default is null may be left out
            if f["default"] is not None:
                return {}, f"{name} needs a value"
        elif f.get("choices") == "materials":
            key = find(v) if isinstance(v, str) else None
            if key is None:
                return {}, f"{name}: no material called {v!r}: name one of {', '.join(TABLE)}"
            v = key
        elif isinstance(f.get("choices"), list):
            if v not in f["choices"]:
                return {}, f"{name}: no choice called {v!r}: name one of {', '.join(f['choices'])}"
        else:
            unit, rng = f.get("unit") or "", f"{f['min']:g} to {f['max']:g} {f.get('unit') or ''}".strip()
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                return {}, f"{name} is a number, {rng}: got {v!r}"
            if f.get("integer") and v != int(v):
                return {}, f"{name} is a whole number, {rng}: got {v:g}"
            if not f["min"] <= v <= f["max"]:
                return {}, f"{name} = {v:g} {unit}".strip() + f" is outside the allowed range, {rng}"
            v = int(v) if f.get("integer") else float(v)
        clean[name] = v
    return clean, None


def refused(model: str, spec: dict | None, out_dir: str) -> dict | None:
    """Why this call can't run, as an error, before anything is sized or sent to Highland's computers; else None."""
    if model not in names():                             # also what keeps a name from being a path
        return {"error": f"no model called {model!r}: the models are {', '.join(names())}"}
    if not out_dir or not isinstance(out_dir, str):
        return {"error": "out_dir is needed: the folder the model's CAD, design.json and records go in"}
    _, bad = validate(declaration(model), spec)
    return {"error": bad} if bad else None


def size(model: str, spec: dict | None, out_dir: str) -> dict:
    """The spec validated, sized and checked: all of run() but the geometry (params is what the build script reads)."""
    if no := refused(model, spec, out_dir):
        return no
    clean, _ = validate(declaration(model), spec)
    mod = importlib.import_module(f"{CODE}.{model}")
    sized = mod.size(clean, out_dir)
    if "error" in sized:
        return sized
    res = mod.check(clean, sized)
    findings = sorted(res["findings"], key=lambda f: LEVELS.index(f["level"]))
    return dict(model=model, spec=clean, sizing=sized["summary"], params=sized["params"], checks=res["checks"],
                findings=findings, passed=not any(f["level"] in ("safety", "function") for f in findings),
                notes=res.get("notes", []), materials=sized.get("materials"), held=sized.get("held"),
                timeout_s=sized.get("timeout_s"), memory_mb=sized.get("memory_mb"))


def build(s: dict, out_dir: str) -> dict:
    """size()'s answer built through cad.build: run()'s answer."""
    from .. import cad
    # a model of several materials names each part's, from size() or in params (a material, or a density in kg/m3)
    built = cad.build(str(ROOT / s["model"] / "build.py"), out_dir, s["params"],
                      s.get("materials") or s["params"].get("materials") or s["spec"].get("material"),
                      timeout_s=s.get("timeout_s") or 120, memory_mb=s.get("memory_mb") or 4096,
                      modules=[ROOT / m for m in importlib.import_module(CODE).MODULES])
    if "error" in built:
        return built
    if s.get("held"):                                    # what holds each part, for check_design and assemble_in_blender
        f = Path(built["design"])
        d = json.loads(f.read_bytes())
        d["parts"] = [{**p, **s["held"].get(p["id"], {})} for p in d["parts"]]
        for p in d["parts"][1:]:                         # the build's sizes once, not in each of fifty parts
            p.pop("params", None)
        f.write_text(json.dumps(d, indent=1))
    mod = importlib.import_module(f"{CODE}.{s['model']}")
    if hasattr(mod, "verify"):                           # a model that measures its built shape: build.py's facts
        seen = mod.verify(s["spec"], s, built.get("facts") or {})
        s = dict(s, checks={**s["checks"], **seen["checks"]},
                 findings=sorted(s["findings"] + seen["findings"], key=lambda f: LEVELS.index(f["level"])))
        s["passed"] = not any(f["level"] in ("safety", "function") for f in s["findings"])
    return dict(model=s["model"], spec=s["spec"], sizing=s["sizing"], parts=built["parts"],
                mass_g=round(sum(p.get("mass_g") or 0 for p in built["parts"]), 3), checks=s["checks"],
                findings=s["findings"], passed=s["passed"],
                notes=s["notes"] + [n for n in built["notes"] if not n.startswith("next:")],
                sandbox=built["sandbox"], design=built["design"], out_dir=built["out_dir"])


def run(model: str, spec: dict | None, out_dir: str) -> dict:
    s = size(model, spec, out_dir)
    return s if "error" in s else build(s, out_dir)
