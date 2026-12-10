"""Build dist/scotty.mcpb, Scotty for Claude Desktop: uv run mcpb/build.py

The bundle is this checkout's scotty/ package, pyproject.toml and uv.lock, run by the host's uv (server.type "uv",
manifest 0.4): Python and the dependencies (numpy, pydantic) are installed by Claude Desktop, so the user needs no
terminal, no git and no Python. mcpb/manifest.json gets the server's tools listed and must carry pyproject's version.
Check it with: npx @anthropic-ai/mcpb validate <unpacked>/manifest.json (this script does when npx is there)."""
import json
import shutil
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from pathlib import Path

import anyio

ROOT = Path(__file__).resolve().parents[1]


def tools():
    sys.path.insert(0, str(ROOT))
    from scotty import server
    return [dict(name=t.name, description=(t.description or "").split("\n\n")[0].replace("\n", " ")[:300])
            for t in anyio.run(server.mcp.list_tools)]


def build(out=ROOT / "dist" / "scotty.mcpb"):
    m = json.loads((ROOT / "mcpb" / "manifest.json").read_text())
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    if m["version"] != version:
        raise SystemExit(f"mcpb/manifest.json is {m['version']}, pyproject.toml {version}: make them the same")
    m["tools"] = tools()
    files = {"manifest.json": json.dumps(m, indent=2).encode()}
    for f in ["pyproject.toml", "uv.lock", "LICENSE", "README.md"]:
        files[f] = (ROOT / f).read_bytes()
    files["server/main.py"] = (ROOT / "mcpb" / "server" / "main.py").read_bytes()
    for f in sorted((ROOT / "scotty").rglob("*")):
        if f.is_file() and "__pycache__" not in f.parts and f.suffix != ".pyc":
            files[f.relative_to(ROOT).as_posix()] = f.read_bytes()
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0)), data, zipfile.ZIP_DEFLATED)   # the same bytes each build
    if shutil.which("npx"):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "manifest.json").write_bytes(files["manifest.json"])
            subprocess.run(["npx", "-y", "@anthropic-ai/mcpb@2", "validate", str(Path(d) / "manifest.json")], check=True)
    print(f"{out} ({out.stat().st_size // 1024} KB, {len(m['tools'])} tools, version {version})")
    return out


if __name__ == "__main__":
    build(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "dist" / "scotty.mcpb")
