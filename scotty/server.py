"""The tool server (MCP, over stdio). Everything here runs on the user's machine and is free."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from . import checks, supply

mcp = MCPServer("scotty", title="Scotty, the engineering agent")
SCRIPT = Path(__file__).with_name("blender_assemble.py")


def find_blender():
    for c in (os.environ.get("SCOTTY_BLENDER"), shutil.which("blender"),
              "/Applications/Blender.app/Contents/MacOS/Blender",
              r"C:\Program Files\Blender Foundation\Blender\blender.exe"):
        if c and Path(c).exists():
            return c
    return None


@mcp.tool(annotations=ToolAnnotations(title="Check a design", read_only_hint=True))
def check_design(design_path: str) -> dict:
    """Check a design.json without geometry: every lead pin by pin and its route, what holds each part, the parts list
    (real parts, prices, stand-ins) and the requirements. Returns findings (safety, function, improve) and a scorecard.
    Run it after every change to the design."""
    d = checks.load(design_path)
    return dict(findings=checks.check(d), scorecard=checks.scorecard(d))


@mcp.tool(annotations=ToolAnnotations(title="Screen the makers", read_only_hint=True, open_world_hint=True))
def screen_makers(design_path: str, refresh: bool = False) -> dict:
    """Screen every bought part's maker (and its maker_group: parent, brands) against the US, Canadian, EU and UK
    sanctions and export lists, downloaded from the governments' own sites. A hit is a name match: read the listed
    party before acting. Run it before every order. Only public lists are downloaded; nothing about the design is sent."""
    return supply.screen_design(design_path, refresh)


@mcp.tool(annotations=ToolAnnotations(title="Assemble in Blender", read_only_hint=False, destructive_hint=False))
def assemble_in_blender(design_path: str, out_dir: str = "", render: bool = True) -> dict:
    """Build the design in Blender one part at a time, in the order the parts are listed, and report what floats,
    what passes through something else, and which bonds do not meet. Renders grey pictures (outside, inside, exploded)
    with faults in red. Look at the pictures before showing the design to anyone. Needs Blender installed."""
    blender = find_blender()
    if not blender:
        return dict(error="Blender was not found. Install it from blender.org, or set SCOTTY_BLENDER to its path.")
    design = Path(design_path).resolve()
    out = Path(out_dir).resolve() if out_dir else design.parent / "assembly"
    cmd = [blender, "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(SCRIPT), "--",
           str(design), str(out)]
    result = out / "assembly.json"
    result.unlink(missing_ok=True)                     # a crash must not hand back the last run's answer
    r = subprocess.run(cmd + ([] if render else ["--no-render"]), capture_output=True, text=True, timeout=1800)
    if r.returncode or not result.exists():
        return dict(error="Blender did not finish", log=(r.stdout + r.stderr)[-2000:])
    res = json.loads(result.read_text())
    res["images"] = [str(out / i) for i in res["images"]]
    return res


def main():
    mcp.run()


if __name__ == "__main__":
    main()
