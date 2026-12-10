"""The tools reach their modules: fixed_wing, flight_sim and plane_sim are named like their modules and flight_margins
takes a flight argument (robot_check a robot one), which once hid the module and broke the tool (AttributeError) for every caller."""
from scotty import server


def test_tools_named_like_their_modules_reach_them(tmp_path):
    missing = str(tmp_path / "none.json")
    for r in (server.fixed_wing(missing), server.flight_margins(missing), server.flight_margins(missing, flight={}),
              server.flight_sim(missing), server.plane_sim(missing), server.flight_sim_status(str(tmp_path)),
              server.robot_check(missing), server.robot_check(missing, robot={"model": "x.xml"})):
        assert isinstance(r, dict) and "error" in r, r
