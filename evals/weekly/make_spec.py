"""Writes spec.json, the spec book's one source: python make_spec.py. A changed number is a new edition."""
import json
from pathlib import Path


def j(cont, peak, speed, lo, hi, gear, mass, dia):
    return dict(continuous_Nm=cont, peak_Nm=peak, speed_rad_s=speed, range_deg=[lo, hi], gear_max=gear, mass_max_g=mass, diameter_max_mm=dia)


LEG = dict(hip_yaw=j(40, 120, 8, -45, 45, 36, 1000, 90), hip_roll=j(70, 200, 8, -25, 40, 25, 1800, 110), hip_pitch=j(80, 240, 12, -30, 110, 25, 2000, 115),
           knee=j(80, 240, 12, 0, 130, 25, 2000, 115), ankle_pitch=j(40, 120, 10, -50, 30, 36, 1000, 90), ankle_roll=j(25, 70, 8, -20, 20, 36, 750, 80))
ARM = dict(shoulder_pitch=j(50, 120, 8, -60, 170, 50, 950, 90), shoulder_roll=j(50, 120, 8, -10, 120, 50, 950, 90), shoulder_yaw=j(25, 65, 8, -90, 90, 50, 650, 75),
           elbow=j(25, 65, 8, 0, 135, 50, 650, 75), wrist_roll=j(10, 25, 10, -90, 90, 50, 350, 60))
HAND = dict(thumb_turn=j(1.0, 2.5, 6, 0, 90, 150, 70, 26), **{f: j(1.5, 4.0, 6, 0, 90, 150, 70, 26) for f in ("thumb", "index", "middle", "ring", "little")})
MID = dict(waist_yaw=j(50, 150, 6, -60, 60, 36, 1500, 115), neck_yaw=j(6, 15, 6, -80, 80, 50, 300, 55), neck_pitch=j(6, 15, 6, -40, 30, 50, 300, 55))
W = 70 * 9.81                                                     # the robot's own weight, N
# a limb's load at its far end: [forward, sideways, up] N. A footfall of 2.5 x its weight, with the next joint's peak
# torque as a sideways push over the limb's length
FRAME = dict(
    pelvis=dict(n=1, mass_max_g=900, hold="top", load_N=[300, 0, round(2.5 * W)], what="the waist above, the two hips below"),
    torso=dict(n=1, mass_max_g=2200, hold="bottom", load_N=[333, 0, -600], what="the waist below, shoulders and neck above; the battery and computer inside"),
    thigh=dict(n=2, mass_max_g=420, hold="top", load_N=[570, 0, round(2.5 * W)], length_mm=420, what="hip to knee"),
    shin=dict(n=2, mass_max_g=340, hold="top", load_N=[285, 0, round(2.5 * W)], length_mm=420, what="knee to ankle"),
    foot=dict(n=2, mass_max_g=320, hold="top", load_N=[0, 0, round(2.5 * W)], what="the ankle above, the ground below: 250 x 100 mm at most"),
    upper_arm=dict(n=2, mass_max_g=200, hold="top", load_N=[230, 0, -150], length_mm=290, what="shoulder to elbow"),
    forearm=dict(n=2, mass_max_g=150, hold="top", load_N=[100, 0, -150], length_mm=250, what="elbow to wrist"),
    palm=dict(n=2, mass_max_g=110, hold="top", load_N=[50, 0, -150], what="the wrist above, five fingers below"))

SPEC = dict(
    edition=1,
    robot=dict(height_mm=[1650, 1800], mass_max_g=70000, payload_kg_each_hand=5.0, room_c=35, work_min=120),
    balance=dict(stand_s=10, squat_knee_deg=60, com_inside_feet_mm=40, push=dict(N=60, s=0.3)),
    joints={**{f"{s}_{k}": v for s in "lr" for k, v in {**LEG, **ARM, **HAND}.items()}, **MID},
    actuator=dict(margin_over_holding=1.2, peak_over_continuous_max=3.0, volts_max=50.4, temp_left_c=10),
    frame=dict(safety_factor=2.0, first_mode_hz=150, parts={f"frame_{k}" if v["n"] == 1 else f"frame_{s}_{k}": {a: b for a, b in v.items() if a != "n"}
                                                          for k, v in FRAME.items() for s in ("lr" if v["n"] == 2 else "x")}),
    computer=dict(ai_tops_min=100, memory_gb_min=16, power_w_max=60, mass_max_g=1200, size_max_mm=[170, 130, 65], temp_max_c=85, can_fd_buses_min=6, joints_per_bus_max=8),
    battery=dict(volts=[36, 50.4], mass_max_g=5000, temp_max_c=60),
    board=dict(volts=50.4, amps_continuous=20, amps_peak=60, size_max_mm=[60, 60], layers_max=6))

if __name__ == "__main__":
    Path(__file__).with_name("spec.json").write_text(json.dumps(SPEC, indent=1) + "\n")
