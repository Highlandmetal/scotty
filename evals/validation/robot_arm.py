"""robot_check (MuJoCo inverse dynamics) against the closed-form dynamics of the two-link planar elbow arm in a vertical
plane (Spong, Hutchinson & Vidyasagar, Robot Modeling and Control, 2006, sec. 7.4.2: inertia d11, d12, d22, the
Coriolis and centripetal term h = -m2 l1 lc2 sin q2, gravity phi1, phi2), with slender-rod links (I = m l^2 / 12):
  link 1: 2 kg, 0.5 m, centre at 0.25 m; link 2: 1 kg, 0.4 m, centre at 0.2 m; no payload;
  the move: both joints at once, -30 to 60 degrees and 90 to -45 degrees in 0.8 s, still at both ends (the cubic
  3 s^2 - 2 s^3 that a clamped spline through two waypoints is), so inertia, Coriolis and gravity all count;
  holding: the arm stretched level, (m1 lc1 + m2 l1) g + m2 lc2 g at the shoulder, m2 lc2 g at the elbow.
The reference is evaluated on 200,001 points of the same cubic; the tool samples 2000.
"""
import json
import math
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from common import err_pct, save  # noqa: E402

from scotty import server  # noqa: E402

G = 9.81
m1, l1, c1, m2, l2, c2 = 2.0, 0.5, 0.25, 1.0, 0.4, 0.2
I1, I2 = m1 * l1 ** 2 / 12, m2 * l2 ** 2 / 12
Q0, Q1, T = np.radians([-30, 90]), np.radians([60, -45]), 0.8

# the hinges turn about -y, so a positive angle lifts the link from +x toward +z (Spong's x-y plane is this x-z)
ARM = f"""<mujoco><compiler angle="radian" inertiafromgeom="false"/><option gravity="0 0 -{G}"/>
<worldbody><body name="base">
 <body name="l1"><joint name="j1" axis="0 -1 0"/>
  <inertial pos="{c1} 0 0" mass="{m1}" diaginertia="1e-9 {I1} {I1}"/>
  <body name="l2" pos="{l1} 0 0"><joint name="j2" axis="0 -1 0"/>
   <inertial pos="{c2} 0 0" mass="{m2}" diaginertia="1e-9 {I2} {I2}"/>
   <site name="tool" pos="{l2} 0 0"/></body></body></body></worldbody></mujoco>"""


def spong(q, qd, qdd):
    s2, k2 = math.sin(q[1]), math.cos(q[1])
    d11 = m1 * c1 ** 2 + m2 * (l1 ** 2 + c2 ** 2 + 2 * l1 * c2 * k2) + I1 + I2
    d12 = m2 * (c2 ** 2 + l1 * c2 * k2) + I2
    d22 = m2 * c2 ** 2 + I2
    h = -m2 * l1 * c2 * s2
    p1 = (m1 * c1 + m2 * l1) * G * math.cos(q[0]) + m2 * c2 * G * math.cos(q[0] + q[1])
    p2 = m2 * c2 * G * math.cos(q[0] + q[1])
    return (d11 * qdd[0] + d12 * qdd[1] + 2 * h * qd[0] * qd[1] + h * qd[1] ** 2 + p1,
            d12 * qdd[0] + d22 * qdd[1] - h * qd[0] ** 2 + p2)


def reference(n=200_001):
    s = np.linspace(0, 1, n)
    dq = Q1 - Q0
    q = Q0 + np.outer(3 * s ** 2 - 2 * s ** 3, dq)
    qd = np.outer((6 * s - 6 * s ** 2) / T, dq)
    qdd = np.outer((6 - 12 * s) / T ** 2, dq)
    tau = np.array([spong(*x) for x in zip(q, qd, qdd)])
    return np.abs(tau).max(0), np.sqrt((tau ** 2).mean(0)), np.abs(qd).max(0)


def main():
    t0 = time.time()
    d = Path(tempfile.mkdtemp())
    (d / "arm.xml").write_text(ARM)
    traj = dict(times_s=[0, T], waypoints=[list(np.degrees(Q0)), list(np.degrees(Q1))], joints=["j1", "j2"])
    (d / "d.json").write_text(json.dumps(dict(name="arm", parts=[], robot=dict(model="arm.xml", end_effector="tool", trajectory=traj))))
    r = server.robot_check(str(d / "d.json"))
    assert "error" not in r, r
    j = {x["name"]: x for x in r["joints"]}
    peak, rms, speed = reference()
    rows = []
    add = lambda q, want, got: rows.append(dict(quantity=q, published=round(float(want), 4), scotty=got, error_pct=err_pct(got, want)))
    add("shoulder holding torque, stretched level (N m)", (m1 * c1 + m2 * l1) * G + m2 * c2 * G, j["j1"]["hold"])
    add("elbow holding torque, stretched level (N m)", m2 * c2 * G, j["j2"]["hold"])
    for k, name in enumerate(("shoulder", "elbow")):
        jj = j[f"j{k + 1}"]
        add(f"{name}: peak torque along the move (N m)", peak[k], jj["move_peak"])
        add(f"{name}: RMS torque along the move (N m)", rms[k], jj["move_rms"])
        add(f"{name}: peak speed (rad/s)", speed[k], jj["move_speed"])
    add("reach, shoulder to tool (mm)", 1000 * (l1 + l2), r["reach"]["max_mm"])
    save("robot_arm", rows, t0)


if __name__ == "__main__":
    main()
