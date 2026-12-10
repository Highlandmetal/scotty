"""The validation cases (evals/validation/*.py) as goldens: each is re-run through its own main() and every value it
scores must land within a tolerance of what docs/validation.md records in evals/validation/results/<case>.json. Cases
that took under 30 s run with the suite; the rest are marked nightly (pytest -m nightly), as they need OpenFOAM, SU2,
openEMS or an hour. A golden that moves on purpose is re-recorded by running the case's script."""
import importlib.util
import json
import math
import shutil
from pathlib import Path

import pytest

HERE = Path(__file__).parent / "validation"
CASES = {p.stem: json.loads(p.read_text()) for p in sorted((HERE / "results").glob("*.json"))}
REL = 0.02                                       # 2 %: solver and platform noise, well under any error the docs report


def case_params():
    for name, golden in CASES.items():
        marks = [pytest.mark.nightly] if golden["runtime_s"] > 30 else []
        marks.append(pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not installed"))
        yield pytest.param(name, golden, marks=marks, id=name)


@pytest.mark.parametrize("name, golden", case_params())
def test_validation_case_holds_its_golden(name, golden, monkeypatch):
    spec = importlib.util.spec_from_file_location(f"vv_{name}", HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    got = {}
    monkeypatch.setattr(mod, "save", lambda case, rows, t0, **extra: got.update({r["quantity"]: r["scotty"] for r in rows}))
    mod.main()
    for row in golden["rows"]:
        want, have = row["scotty"], got.get(row["quantity"])
        if not isinstance(want, (int, float)):
            continue
        assert have is not None, f"{name}: no '{row['quantity']}' any more"
        assert math.isclose(have, want, rel_tol=REL, abs_tol=1e-3 * max(abs(want), 1e-9) + 1e-9), (name, row["quantity"], have, want)
