"""The tools reach their modules: fixed_wing, flight_sim and plane_sim are named like their modules and flight_margins
takes a flight argument (robot_check a robot one), which once hid the module and broke the tool (AttributeError) for every caller."""
from scotty import server


def test_tools_named_like_their_modules_reach_them(tmp_path):
    missing = str(tmp_path / "none.json")
    for r in (server.fixed_wing(missing), server.flight_margins(missing), server.flight_margins(missing, flight={}),
              server.flight_sim(missing), server.plane_sim(missing), server.flight_sim_status(str(tmp_path)),
              server.robot_check(missing), server.robot_check(missing, robot={"model": "x.xml"})):
        assert isinstance(r, dict) and "error" in r, r


def test_help_and_version_print_and_exit():
    """`scotty --help` and `--version` answer and exit, rather than starting the server and waiting on stdin."""
    import subprocess
    import sys
    from importlib import metadata
    for arg, want in (("--help", "scotty login"), ("--version", metadata.version("highland-scotty"))):
        r = subprocess.run([sys.executable, "-c", "from scotty.server import main; main()", arg], stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=60)
        assert r.returncode == 0 and want in r.stdout, r


def test_the_server_says_its_version():
    import asyncio
    from importlib import metadata
    from mcp.client.client import Client

    async def go():
        async with Client(server.mcp) as c:
            return c.server_info
    assert asyncio.run(go()).version == metadata.version("highland-scotty")


def test_the_package_has_the_command_uvx_runs():
    """`uvx highland-scotty@latest` runs the command named as the package; `scotty` is the one people type."""
    from importlib import metadata
    mine = {e.name: e.value for e in metadata.distribution("highland-scotty").entry_points if e.group == "console_scripts"}
    assert mine == {"scotty": "scotty.server:main", "highland-scotty": "scotty.server:main"}


def test_the_tool_list_stays_small():
    """It goes with every message a user sends: no pydantic titles, and what many tools share is said once, in the
    server's instructions."""
    import asyncio
    import json
    tools = [t.model_dump(exclude_none=True, by_alias=True) for t in asyncio.run(server.mcp.list_tools())]
    assert sum(len(json.dumps(t)) for t in tools) < 100_000
    assert not [t["name"] for t in tools if '"title": "' in json.dumps(t["inputSchema"])]
    assert "spends nothing" in server.mcp.instructions and "run_dir" in server.mcp.instructions
