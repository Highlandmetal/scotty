"""Robot check (MuJoCo): a two-link arm's holding torques against m g r, its reach against the link lengths, a
turntable move's torque and speed against the cubic's closed form, and a move into a post. Synthetic robots only."""
import json
import math

from scotty import robot as R

G = 9.81
HEAD = '<mujoco><compiler angle="radian" inertiafromgeom="false"/><option gravity="0 0 -9.81"/>'

# two links in the x-z plane, both hinges about y: 2 kg at 0.25 m on a 0.5 m link, 1 kg at 0.2 m on a 0.4 m link
ARM = HEAD + """<worldbody><body name="base">
 <body name="l1" pos="0 0 0.1"><joint name="j1" axis="0 1 0" range="-3.1 3.1"/>
  <inertial pos="0.25 0 0" mass="2" diaginertia="1e-6 1e-6 1e-6"/><geom type="capsule" fromto="0.05 0 0 0.45 0 0" size="0.01"/>
  <body name="l2" pos="0.5 0 0"><joint name="j2" axis="0 1 0" range="-2.5 2.5"/>
   <inertial pos="0.2 0 0" mass="1" diaginertia="1e-6 1e-6 1e-6"/><geom type="capsule" fromto="0.05 0 0 0.35 0 0" size="0.01"/>
   <site name="tool" pos="0.4 0 0"/></body></body></body></worldbody></mujoco>"""

# a turntable: 2 kg at 0.5 m about a vertical axis (gravity does nothing), a post in its way at 90 degrees
TABLE = HEAD + """<worldbody><body name="base"><geom type="box" size="0.05 0.05 0.02" pos="0 0 -0.1"/>
 <body name="arm"><joint name="turn" axis="0 0 1" range="-3.1 3.1"/>
  <inertial pos="0.5 0 0" mass="2" diaginertia="1e-6 1e-6 1e-6"/><geom type="sphere" size="0.03" pos="0.5 0 0"/></body></body>
 <body name="post" pos="0 0.5 0"><geom type="cylinder" size="0.02 0.1"/></body></worldbody></mujoco>"""


def run(tmp_path, xml, robot):
    (tmp_path / "bot.xml").write_text(xml)
    (tmp_path / "d.json").write_text(json.dumps(dict(name="r", parts=[], robot=dict(model="bot.xml", **robot))))
    r = R.run(dict(design=str(tmp_path / "d.json")))
    assert "error" not in r, r
    return r


def test_holding_torque_is_m_g_r_at_the_worst_pose_and_reach_is_the_links(tmp_path):
    """Stretched out level is the worst: j1 holds g (2 x 0.25 + 1 x 0.7 + 0.5 x 0.9) = 16.19 N m with a 0.5 kg payload
    at the tool, j2 g (1 x 0.2 + 0.5 x 0.4) = 3.92 N m. Reach from j1 to the tool: 0.9 m."""
    r = run(tmp_path, ARM, dict(end_effector="tool", payload_kg=0.5,
                                motors=dict(j1=dict(continuous_Nm=20, peak_Nm=60), j2=dict(continuous_Nm=3, peak_Nm=10))))
    j = {x["name"]: x for x in r["joints"]}
    assert abs(j["j1"]["hold"] / (G * (0.5 + 0.7 + 0.45)) - 1) < 0.005, j["j1"]
    assert abs(j["j2"]["hold"] / (G * 0.4) - 1) < 0.005, j["j2"]
    assert abs(j["j1"]["hold_pose"]["j2"]) < 5, j["j1"]                   # the elbow straight
    assert abs(r["reach"]["max_mm"] - 900) < 2, r["reach"]
    ids = {f["id"]: f["severity"] for f in r["findings"]}
    assert ids.get("j2_holding_torque") == "function", r["findings"]       # 3.9 over a 3 N m motor
    assert ids.get("j1_holding_torque_margin") == "improve", r["findings"]  # 19 % margin, under 20 %
    assert any(x.startswith("FAIL j2: holding torque") for x in r["checks"]), r["checks"]
    assert any(x.startswith("PASS j1: holding torque") for x in r["checks"]), r["checks"]


def test_a_move_needs_the_cubics_torque_and_speed_and_finds_the_post(tmp_path):
    """0 to 90 degrees in 1 s, still at both ends: the peak acceleration 6 theta / T^2 and the peak speed 1.5 theta / T,
    so the torque peaks at m r^2 x 6 theta / T^2 = 4.71 N m, RMS that over sqrt(3), and 2.36 rad/s. At 90 degrees
    the mass reaches the post."""
    th = math.pi / 2
    r = run(tmp_path, TABLE, dict(end_effector="arm", motors=dict(turn=dict(continuous_Nm=10, peak_Nm=20, max_speed_rad_s=2)),
                                  trajectory=dict(times_s=[0, 1], waypoints=[[0], [90]])))
    t = r["joints"][0]
    peak = 2 * 0.25 * 6 * th
    assert abs(t["move_peak"] / peak - 1) < 0.01, t
    assert abs(t["move_rms"] / (peak / math.sqrt(3)) - 1) < 0.01, t
    assert abs(t["move_speed"] / (1.5 * th) - 1) < 0.01, t
    assert abs(t["hold"]) < 1e-6, t                                        # a vertical axis holds nothing
    ids = {f["id"]: f["severity"] for f in r["findings"]}
    assert ids.get("turn_move_peak_speed") == "function", r["findings"]     # 2.36 over 2 rad/s
    assert ids.get("hits_arm_post") == "safety", r["findings"]


URDF = """<robot name="a"><link name="base"/><link name="l1"><inertial><origin xyz="0.25 0 0"/><mass value="2"/>
<inertia ixx="1e-6" iyy="1e-6" izz="1e-6" ixy="0" ixz="0" iyz="0"/></inertial></link>
<joint name="j1" type="revolute"><parent link="base"/><child link="l1"/><axis xyz="0 1 0"/>
<limit lower="-3" upper="3" effort="4" velocity="2"/></joint></robot>"""


def test_a_urdf_reads_and_its_effort_limit_is_the_peak(tmp_path):
    """2 kg at 0.25 m holds g x 0.5 = 4.9 N m, over the URDF's effort of 4: a safety finding without any motors given."""
    (tmp_path / "a.urdf").write_text(URDF)
    (tmp_path / "d.json").write_text(json.dumps(dict(name="r", parts=[], robot=dict(model="a.urdf"))))
    r = R.run(dict(design=str(tmp_path / "d.json")))
    j = r["joints"][0]
    assert abs(j["hold"] - G * 0.5) < 0.01 and j["rating"] == {"peak_Nm": 4.0} and j["peak_from_model"], j
    assert {f["id"]: f["severity"] for f in r["findings"]}.get("j1_holding_torque_against_peak") == "safety", r["findings"]


def test_a_spline_through_inner_waypoints_keeps_its_acceleration_continuous():
    ts, q, qd, qdd = R.spline([0, 1, 3], [[0.0], [1.0], [0.0]], 3001)
    assert abs(q[0, 0]) < 1e-12 and abs(q[1000, 0] - 1) < 1e-9 and abs(q[-1, 0]) < 1e-12
    assert abs(qd[0, 0]) < 1e-12 and abs(qd[-1, 0]) < 1e-12
    assert abs(qdd[999, 0] - qdd[1001, 0]) < 0.02, (qdd[999], qdd[1001])


def test_bad_input_is_refused_before_mujoco_runs(tmp_path):
    (tmp_path / "d.json").write_text(json.dumps(dict(name="r", parts=[])))
    assert "no robot block" in R.run(dict(design=str(tmp_path / "d.json")))["error"]
    (tmp_path / "bot.xml").write_text(TABLE)
    bad = dict(model="bot.xml", trajectory=dict(times_s=[0, 0], waypoints=[[0], [1]]))
    assert "rising" in R.run(dict(design=str(tmp_path / "d.json"), robot=bad))["error"]
    assert "above zero" in R.run(dict(design=str(tmp_path / "d.json"), robot=dict(model="bot.xml", motors=dict(turn=dict(peak_Nm=0)))))["error"]
    assert "no MJCF" in R.run(dict(design=str(tmp_path / "d.json"), robot=dict(model="nope.xml")))["error"]
