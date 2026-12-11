"""Every tool Scotty registers is in docs/validation.md: its accuracy against a benchmark, or why it has none."""
import asyncio
import re
from pathlib import Path

from scotty import server


def test_every_tool_is_in_validation_md():
    doc = (Path(__file__).parents[1] / "docs" / "validation.md").read_text(encoding="utf-8")
    missing = [t.name for t in asyncio.run(server.mcp.list_tools()) if not re.search(rf"\b{t.name}\b", doc)]
    assert not missing, f"tools not in docs/validation.md: {missing}"
