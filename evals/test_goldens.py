"""The validation cases (evals/validation/*.py) as goldens: each is re-run through its own main() and every value it
scores must land within a tolerance of what docs/validation.md records in evals/validation/results/<case>.json. Cases
that took under 30 s run with the suite; the rest are marked nightly (pytest -m nightly), as they need OpenFOAM, SU2,
openEMS or an hour. A golden that moves on purpose is re-recorded by running the case's script.

A golden is the same code on the same machine giving the same number. Where the mesher gives another machine another
mesh and the answer moves with it (docs/validation.md, "The same case on two machines"), the record holds that
machine's own rows under "machines" (common.save puts them there), and they are the ones compared on it."""
import importlib.util
import json
import math
import platform
import shutil
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).parent / "validation"
CASES = {p.stem: json.loads(p.read_text()) for p in sorted((HERE / "results").glob("*.json"))}
REL = 0.02                                       # 2 %: solver and platform noise, well under any error the docs report


def rows_here(golden, machine=None):
    """This machine's own rows where the record has them, else the record's."""
    machine = machine or f"{platform.system()} {platform.machine()}"
    return golden.get("machines", {}).get(machine, {}).get("rows") or golden["rows"]


def test_a_machine_with_its_own_rows_is_held_to_them():
    g = dict(rows=[dict(quantity="q", scotty=1.0)], machines={"Linux x86_64": dict(rows=[dict(quantity="q", scotty=1.1)])})
    assert rows_here(g, "Linux x86_64")[0]["scotty"] == 1.1 and rows_here(g, "Darwin arm64")[0]["scotty"] == 1.0
    assert rows_here(dict(rows=g["rows"]), "Linux x86_64")[0]["scotty"] == 1.0


def test_every_record_has_its_script():
    for name, golden in CASES.items():
        assert (HERE / f"{name.removesuffix('_transition') if golden.get('transition') else name}.py").is_file(), name


def case_params():
    for name, golden in CASES.items():
        marks = [pytest.mark.nightly] if golden["runtime_s"] > 30 else []
        marks.append(pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not installed"))
        yield pytest.param(name, golden, marks=marks, id=name)


@pytest.mark.parametrize("name, golden", case_params())
def test_validation_case_holds_its_golden(name, golden, monkeypatch):
    # airflow_sphere_transition is airflow_sphere.py run with `transition`: the record says so itself
    stem, args = (name.removesuffix("_transition"), ["transition"]) if golden.get("transition") else (name, [])
    spec = importlib.util.spec_from_file_location(f"vv_{name}", HERE / f"{stem}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    got = {}
    monkeypatch.setattr(mod, "save", lambda case, rows, t0, **extra: got.update({r["quantity"]: r["scotty"] for r in rows}))
    monkeypatch.setattr(sys, "argv", [str(HERE / f"{stem}.py"), *args])       # the case's own words, never pytest's
    mod.main()
    for row in rows_here(golden):
        want, have = row["scotty"], got.get(row["quantity"])
        if not isinstance(want, (int, float)):
            continue
        assert have is not None, f"{name}: no '{row['quantity']}' any more"
        assert math.isclose(have, want, rel_tol=REL, abs_tol=1e-3 * max(abs(want), 1e-9) + 1e-9), (name, row["quantity"], have, want)
