"""Every model over its whole declared spec range, not only its defaults: the 14 Dec audit's computational-engineering
suite. A model that declares a range answers every spec in it, with a sizing it stands behind or a refusal that says
why; it never crashes, never returns a number that is not one, and gives the same answer twice. What it builds is a
closed solid whose mesh holds the solid's volume, for specs drawn from the range as well as the default.

SCOTTY_SPACE sets how many specs a model is sized at (60 here; the rented suite asks for 1000).
The built grid is nightly: a build is seconds, and the propeller's sizing 4 s a spec."""
import json
import math
import os
import random
import shutil
from collections import Counter
from pathlib import Path

import numpy as np
import pytest

from scotty import models
from scotty.drop_sim import read_stl

N = int(os.environ.get("SCOTTY_SPACE", 60))
needs_uv = pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not installed")


def draw(decl, rng):
    """One spec from the declared ranges: log-uniform where the range is positive (ranges span decades), each optional
    field and each choice left at its default."""
    s = {}
    for f in decl["spec"]:
        if f["default"] is None or "choices" in f:
            continue
        v = math.exp(rng.uniform(math.log(f["min"]), math.log(f["max"]))) if f["min"] > 0 else rng.uniform(f["min"], f["max"])
        s[f["name"]] = int(round(v)) if f.get("integer") else v
    return s


GLANCE = {"robot_motor": dict(effort="glance", drive="none")}     # its search solves fields, 20 s a spec at the least; no board on sale takes 6 V


def not_numbers(o, at=""):
    if isinstance(o, float) and not math.isfinite(o):
        yield at
    elif isinstance(o, dict):
        for k, v in o.items():
            yield from not_numbers(v, f"{at}.{k}")
    elif isinstance(o, (list, tuple)):
        for i, v in enumerate(o):
            yield from not_numbers(v, f"{at}[{i}]")


def open_edges(stl):
    """Edges of the mesh not shared by exactly two triangles (0 for a closed solid), and the mesh's volume."""
    t = read_stl(stl)
    e = Counter(tuple(sorted((tuple(a), tuple(b)))) for a, b in
                np.round(np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]]), 4).tolist())
    return sum(1 for n in e.values() if n != 2), float(np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])).sum() / 6)


def closed(out, r):
    assert "error" not in r, r
    assert r["mass_g"] == pytest.approx(sum(p.get("mass_g") or 0 for p in r["parts"]), abs=0.01)
    for p in r["parts"]:
        bad, vol = open_edges(Path(out) / p["stl"])
        assert bad == 0, f"{r['model']} {p['id']}: {bad} open edges in its mesh at {r['spec']}"
        assert vol == pytest.approx(p["volume_mm3"], rel=0.05), f"{r['model']} {p['id']} at {r['spec']}"


@pytest.mark.parametrize("model", models.names())
def test_every_spec_in_the_declared_range_is_sized_or_refused_with_a_reason(model, tmp_path):
    decl, rng = models.declaration(model), random.Random(71)
    seen = Counter()
    for _ in range(max(4, N // {"propeller": 15, "actuator": 3, "robot_motor": 60}.get(model, 1))):     # rotor_hover 4 s, a train search 1 s, a field search 20 s
        spec = draw(decl, rng) | GLANCE.get(model, {})
        r = models.size(model, spec, str(tmp_path))                      # raising here is the failure
        if "error" in r:
            assert len(r["error"]) > 20, (spec, r)                       # says what is wrong, not just no
            seen["refused"] += 1
            continue
        assert not list(not_numbers(dict(checks=r["checks"], params=r["params"]))), (spec, list(not_numbers(r)))
        assert r["passed"] == (not any(f["level"] in ("safety", "function") for f in r["findings"])), spec
        assert all(f.get("code") and f.get("msg") for f in r["findings"]), r["findings"]
        again = models.size(model, spec, str(tmp_path))
        assert json.dumps(again, sort_keys=True, default=str) == json.dumps(r, sort_keys=True, default=str), spec
        seen["passed" if r["passed"] else "flagged"] += 1
    assert seen["passed"], f"{model}: no spec in {sum(seen.values())} drawn from its own range passes: {dict(seen)}"


@needs_uv
def test_a_three_blade_propeller_is_a_closed_solid(tmp_path):
    """Until 14 Dec every 3-blade propeller's mesh was open at its tips (356 edges): only 2 blades were ever built."""
    closed(tmp_path, models.run("propeller", {"blades": 3, "diameter_mm": 340}, str(tmp_path)))


@needs_uv
@pytest.mark.nightly
@pytest.mark.parametrize("model", models.names())
def test_what_is_built_across_the_range_is_closed_and_holds_its_volume(model, tmp_path):
    decl, rng, built = models.declaration(model), random.Random(1971), 0
    want = max(4, N // 15)
    for i in range(40 * want):
        s = models.size(model, draw(decl, rng) | GLANCE.get(model, {}), str(tmp_path))
        if "error" in s or not s["passed"]:
            continue
        out = tmp_path / str(built)
        closed(out, models.build(s, str(out)))
        built += 1
        if built == want:
            return
    pytest.fail(f"{model}: only {built} of {want} passing specs found to build")
