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
    for arg, want in (("--help", "scotty login"), ("--version", metadata.version("scotty"))):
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
    assert asyncio.run(go()).version == metadata.version("scotty")
