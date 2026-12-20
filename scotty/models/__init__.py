"""Models: fixed code that turns a spec into geometry and its checks, with no language model in the loop once written.

A model is a folder here, scotty/models/<name>/, holding three things:

  model.json    what it makes, its spec fields (name, unit, default, min, max, about), the checks it must pass and
                its numbers (name: where it sits in run()'s answer), which sweep.py tabulates and ranks by
  __init__.py   size(spec, out_dir) -> dict with "params" for the build script and a short "summary" (pure Python, the
                same spec always giving the same answer, no network; "materials" {part id: material or kg/m3} when the
                parts are not all the spec's material; "held" {part id: what design.json says of it, such as role, kind
                and held_by} for a model of an assembly). size() may take a third argument, context, a
                knowledge.PreBuildContext asked before sizing: alloy DFM limits, cited numbers and correlations. A
                size() that does not name it is called as before. check(spec, sized) -> dict with
                "checks" (the numbers) and "findings" (safety / function / improve, as check_design's)
  build.py      a build_cad script: it reads params and sets parts = {id: shape}; it may set facts = {name: number}
                measured on the shape it made, which an optional verify(spec, sized, facts) -> {"checks", "findings"}
                in __init__.py turns into checks after the build (heat_exchanger does). verify() may take context the
                same way size() does. The sized dict also carries "prebuild" (the context as a dict) for a build that
                reads it from there.

run() validates the spec against the declared ranges (a value outside is refused with the range, never clamped), asks
the learning store and the local DFM table (knowledge.prebuild), sizes, builds through cad.build (so the script runs
fenced, and STEP, STL and design.json are written as build_cad writes them), then runs the model's checks. The store
is asked again only for a failure. sweep.py runs a grid of specs. docs/models.md has the how-to.
"""
from __future__ import annotations

import importlib
import inspect
import json
import math
from pathlib import Path

CONTEXT_NAMES = ("context", "prebuild", "priors")

ROOT = Path(__file__).parent
LEVELS = ("safety", "function", "improve")


def names() -> list[str]:
    return sorted(p.name for p in ROOT.iterdir() if (p / "model.json").is_file())


def declaration(name: str) -> dict:
    return json.loads((ROOT / name / "model.json").read_bytes())


def listing() -> dict:
    out = []
    for n in names():
        d = declaration(n)
        out.append(dict(model=n, makes=d["makes"], spec=d["spec"], checks=d["checks"], numbers=list(d["numbers"])))
    return dict(models=out, note="run_model(model, spec, out_dir) builds one: spec holds only the fields you want to "
                                 "change, the rest take their defaults. sweep_model tries a grid of specs and ranks them "
                                 "by one of the model's numbers")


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


def _wants_context(fn) -> str | None:
    """How fn takes the pre-build context: "context" or "prebuild" as a keyword, "positional", or None."""
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return None
    params = sig.parameters
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()) or "context" in params:
        return "context"
    if "prebuild" in params:
        return "prebuild"
    positional = [p for p in params.values()
                  if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)]
    if len(positional) >= 3 and positional[2].name in CONTEXT_NAMES:
        return "positional"
    if any(p.kind is inspect.Parameter.VAR_POSITIONAL for p in params.values()):
        return "positional"
    return None


def _call_size(fn, spec, out_dir, context):
    how = _wants_context(fn)
    if how == "context":
        return fn(spec, out_dir, context=context)
    if how == "prebuild":
        return fn(spec, out_dir, prebuild=context)
    if how == "positional":
        return fn(spec, out_dir, context)
    return fn(spec, out_dir)


def _call_check(fn, spec, sized, context):
    how = _wants_context(fn)
    if how == "context":
        return fn(spec, sized, context=context)
    if how == "prebuild":
        return fn(spec, sized, prebuild=context)
    if how == "positional":
        return fn(spec, sized, context)
    return fn(spec, sized)


def _call_verify(fn, spec, sized, facts, context):
    how = _wants_context(fn)
    if how == "context":
        return fn(spec, sized, facts, context=context)
    if how == "prebuild":
        return fn(spec, sized, facts, prebuild=context)
    if how == "positional":
        try:
            sig = inspect.signature(fn)
            positional = [p for p in sig.parameters.values()
                          if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)]
            if len(positional) >= 4 and positional[3].name in CONTEXT_NAMES:
                return fn(spec, sized, facts, context)
        except (TypeError, ValueError):
            pass
        if how == "positional":
            try:
                if any(p.kind is inspect.Parameter.VAR_POSITIONAL for p in inspect.signature(fn).parameters.values()):
                    return fn(spec, sized, facts, context)
            except (TypeError, ValueError):
                pass
    return fn(spec, sized, facts)


def _prebuild(model: str, spec: dict | None):
    from .. import knowledge
    return knowledge.prebuild(model, spec)


def size(model: str, spec: dict | None, out_dir: str) -> dict:
    """The spec validated, sized and checked: all of run() but the geometry (params is what the build script reads).
    The learning store is asked first; a size() or check() that accepts context is given it."""
    if no := refused(model, spec, out_dir):
        return no
    clean, _ = validate(declaration(model), spec)
    ctx = _prebuild(model, clean)
    pre = ctx.to_dict()
    mod = importlib.import_module(f"{__name__}.{model}")
    sized = _call_size(mod.size, clean, out_dir, ctx)
    if "error" in sized:
        return dict(sized, prebuild=pre)
    sized = dict(sized, prebuild=pre)                    # so check() and a later build() can read it without a new argument
    res = _call_check(mod.check, clean, sized, ctx)
    findings = sorted(res["findings"], key=lambda f: LEVELS.index(f["level"]))
    return dict(model=model, spec=clean, sizing=sized["summary"], params=sized["params"], checks=res["checks"],
                findings=findings, passed=not any(f["level"] in ("safety", "function") for f in findings),
                notes=res.get("notes", []), materials=sized.get("materials"), held=sized.get("held"),
                timeout_s=sized.get("timeout_s"), prebuild=pre)


def build(s: dict, out_dir: str) -> dict:
    """size()'s answer built through cad.build: run()'s answer."""
    from .. import cad
    # a model of several materials names each part's, from size() or in params (a material, or a density in kg/m3)
    built = cad.build(str(ROOT / s["model"] / "build.py"), out_dir, s["params"],
                      s.get("materials") or s["params"].get("materials") or s["spec"].get("material"),
                      timeout_s=s.get("timeout_s") or 120)
    if "error" in built:
        return dict(built, prebuild=s["prebuild"]) if s.get("prebuild") else built
    if s.get("held"):                                    # what holds each part, for check_design and assemble_in_blender
        f = Path(built["design"])
        d = json.loads(f.read_bytes())
        d["parts"] = [{**p, **s["held"].get(p["id"], {})} for p in d["parts"]]
        for p in d["parts"][1:]:                         # the build's sizes once, not in each of fifty parts
            p.pop("params", None)
        f.write_text(json.dumps(d, indent=1))
    mod = importlib.import_module(f"{__name__}.{s['model']}")
    ctx = None
    if s.get("prebuild"):
        from ..knowledge import PreBuildContext
        ctx = PreBuildContext.from_dict(s["prebuild"])
    if hasattr(mod, "verify"):                           # a model that measures its built shape: build.py's facts
        seen = _call_verify(mod.verify, s["spec"], s, built.get("facts") or {}, ctx)
        s = dict(s, checks={**s["checks"], **seen["checks"]},
                 findings=sorted(s["findings"] + seen["findings"], key=lambda f: LEVELS.index(f["level"])))
        s["passed"] = not any(f["level"] in ("safety", "function") for f in s["findings"])
    out = dict(model=s["model"], spec=s["spec"], sizing=s["sizing"], parts=built["parts"],
               mass_g=round(sum(p.get("mass_g") or 0 for p in built["parts"]), 3), checks=s["checks"],
               findings=s["findings"], passed=s["passed"],
               notes=s["notes"] + [n for n in built["notes"] if not n.startswith("next:")],
               sandbox=built["sandbox"], design=built["design"], out_dir=built["out_dir"])
    if s.get("prebuild"):
        out["prebuild"] = s["prebuild"]
    return out


def run(model: str, spec: dict | None, out_dir: str) -> dict:
    s = size(model, spec, out_dir)
    answer = s if "error" in s else build(s, out_dir)
    if s.get("prebuild") and isinstance(answer, dict) and "prebuild" not in answer:
        answer = dict(answer, prebuild=s["prebuild"])
    from .. import knowledge                     # citations on the answer; start-stage guidance reused from prebuild
    return knowledge.ground(answer, model, spec, prior=s.get("prebuild") if isinstance(s, dict) else None)
