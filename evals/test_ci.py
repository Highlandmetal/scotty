"""Every test file runs somewhere in CI: 23 of them had been written and never named in a workflow (Dec 2026)."""
from pathlib import Path

import pytest

HERE = Path(__file__).parent
FLOWS = HERE.parent / ".github" / "workflows"


@pytest.mark.skipif(not FLOWS.is_dir(), reason="no workflows beside this copy")
def test_every_test_file_is_in_a_workflow():
    named = "".join(p.read_text(encoding="utf-8") for p in FLOWS.glob("*.yml"))
    assert not [p.name for p in sorted(HERE.glob("test_*.py")) if f"evals/{p.name}" not in named]
