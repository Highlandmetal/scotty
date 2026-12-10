"""Scotty in Claude Desktop (an MCP Bundle): the same stdio server as `scotty`, run by the host's uv from the bundle's
pyproject.toml."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # the bundle's own scotty/, if uv didn't install it

from scotty.server import main  # noqa: E402

main()
