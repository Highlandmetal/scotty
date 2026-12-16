"""The weekly humanoid's grader, timing and prediction (evals/weekly): a plain sound robot of boxes scores well where it
is sound, each fault put into it costs the skill it belongs to, and nothing at all scores nothing."""
import json
import shutil
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent / "weekly"))
import grade as W  # noqa: E402
import inside as I  # noqa: E402
import run as R  # noqa: E402
import speed as S  # noqa: E402
from book import brief  # noqa: E402
from scotty import cad  # noqa: E402

needs_uv = pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not installed")

MOTORS = dict(leg=({"power_w": 900, "rpm": 3500, "volts": 48, "airflow_m_s": 5}, 70), arm=({"power_w": 250, "rpm": 4000, "volts": 48}, 80),
              hand=({"power_w": 15, "rpm": 8000, "volts": 12}, 60))
LEG = ("hip", "knee", "ankle")


def size_of(j):
    n = j.split("_", 1)[1]
    return "leg" if n.startswith(LEG) or j == "waist_yaw" else "arm" if n.startswith(("shoulder", "elbow", "wrist")) or j.startswith("neck") else "hand"


def toy():
    """(design, robot.xml): a 1.7 m robot of boxes and capsules, 37 joints, about 55 kg."""
    parts, joints = [dict(id="pelvis", root=True, kind="made", material="6061-T6", process="CNC", mass_g=3000, box=[120, 120, 60], pos=[0, 0, 950])], {}

    def act(j, pos, to, kg):
        joints[j] = pos
        parts.append(dict(id=f"act_{j}", kind="made", material="6061-T6", process="CNC", mass_g=kg * 1000, heat_W=1, ratings=dict(temp_c=110),
                          box=[70, 70, 60] if kg > 0.2 else [12, 12, 30], pos=pos, held_by=[dict(to=to, how="screw", count=6, W_K=3)]))

    xml = []

    def body(name, pos, mass, joint=None, axis="0 1 0", geom=""):
        xml.append(f'<body name="{name}" pos="{pos}">' + (f'<joint name="{joint}" axis="{axis}" range="{"-150 150" if "knee" in joint else "-60 60"}"/>' if joint else "")
                   + f'<inertial pos="0 0 0" mass="{mass}" diaginertia="{mass * 4e-3} {mass * 4e-3} {mass * 4e-3}"/>{geom}')

    body("pelvis", "0 0 0.95", 3.0)
    xml.append("<freejoint/>")
    for s, y in (("l", 1), ("r", -1)):
        body(f"{s}_h1", f"0 {0.1 * y} 0", 1.5, f"{s}_hip_yaw", "0 0 1")
        body(f"{s}_h2", "0 0 0", 1.5, f"{s}_hip_roll", "1 0 0")
        body(f"{s}_thigh", "0 0 0", 1.5, f"{s}_hip_pitch", "0 -1 0")
        body(f"{s}_shin", "0 0 -0.43", 1.5, f"{s}_knee", "0 1 0")
        body(f"{s}_a1", "0 0 -0.43", 1.5, f"{s}_ankle_pitch", "0 -1 0")
        body(f"{s}_foot", "0 0 0", 1.5, f"{s}_ankle_roll", "1 0 0", '<geom type="box" size="0.12 0.05 0.02" pos="0.03 0 -0.07"/>')
        xml.append("</body>" * 6)
        for j, z in zip(("hip_yaw", "hip_roll", "hip_pitch", "knee", "ankle_pitch", "ankle_roll"), (950, 880, 810, 520, 190, 90)):
            act(f"{s}_{j}", [0, 100 * y, z], "pelvis", 1.5)
    body("torso", "0 0 0.1", 1.5 + 8 + 1.5, "waist_yaw", "0 0 1")
    act("waist_yaw", [0, 0, 1050], "pelvis", 1.5)
    parts.append(dict(id="battery", kind="bought", maker="Molicel", url="https://x", price=1, checked="2026-12-01", mass_g=4800, heat_W=5, ratings=dict(temp_c=60),
                      box=[150, 200, 150], pos=[0, 0, 1200], held_by=[dict(to="pelvis", how="screw", count=8)]))
    parts.append(dict(id="computer", kind="bought", maker="X", url="https://x", price=1, checked="2026-12-01", mass_g=1000, heat_W=40, ratings=dict(temp_c=85),
                      box=[120, 160, 60], pos=[0, 0, 1330], held_by=[dict(to="pelvis", how="screw", count=8)]))
    for s, y in (("l", 1), ("r", -1)):
        body(f"{s}_s1", f"0 {0.2 * y} 0.4", 0.7, f"{s}_shoulder_pitch", "0 -1 0")
        body(f"{s}_s2", "0 0 0", 0.7, f"{s}_shoulder_roll", "1 0 0")
        body(f"{s}_s3", "0 0 0", 0.7, f"{s}_shoulder_yaw", "0 0 1")
        body(f"{s}_e", "0 0 -0.28", 0.7, f"{s}_elbow", "0 -1 0")
        body(f"{s}_w", "0 0 -0.25", 0.7, f"{s}_wrist_roll", "0 0 1", f'<site name="{s}_hand" pos="0 0 -0.08"/>')
        for k, f in enumerate(("thumb_turn", "thumb", "index", "middle", "ring", "little")):
            body(f"{s}_{f}_b", f"{0.02 * k - 0.05} 0 -0.1", 0.05, f"{s}_{f}", "0 1 0")
            xml.append("</body>")
            act(f"{s}_{f}", [20 * k - 50, 200 * y, 800], "pelvis", 0.05)
        xml.append("</body>" * 5)
        for j, z in zip(("shoulder_pitch", "shoulder_roll", "shoulder_yaw", "elbow", "wrist_roll"), (1450, 1380, 1310, 1170, 920)):
            act(f"{s}_{j}", [0, 200 * y, z], "pelvis", 0.7)
    for k, j in enumerate(("neck_yaw", "neck_pitch")):
        body(j + "_b", "0 0 0.25" if not k else "0 0 0.1", 0.7, j, "0 0 1" if not k else "0 1 0")
        act(j, [0, 0, 1500 + 160 * k], "pelvis", 0.7)
    xml.append("</body>" * 4)
    dev = {"battery": {"pins": {"P": dict(kind="power", volts=48, max_leads=99)}}, "computer": {"pins": {"P": dict(kind="power", volts=48), **{f"H{k}": dict(kind="can_h", max_leads=99) for k in range(6)}}}}
    leads = [dict(id="pc", **{"from": "battery.P", "to": "computer.P"}, pts=[[0, 0, 1280], [0, 0, 1300]])]
    for i, (j, p) in enumerate(joints.items()):
        dev[f"act_{j}"] = {"pins": {"P": dict(kind="power", volts=48), "H": "can_h"}}
        leads += [dict(id=f"p{i}", **{"from": "battery.P", "to": f"act_{j}.P"}, pts=[[i, 0, 1200], [p[0] + 200 + i, p[1], p[2]]], ties=[]),
                  dict(id=f"h{i}", **{"from": f"computer.H{i % 6}", "to": f"act_{j}.H"}, pts=[[i, 5, 1330], [p[0] + 200 + i, p[1] + 5, p[2]]], ties=[])]
    d = dict(name="toy", requirements=dict(mass_limit_g=75000, max_free_span_mm=5000), parts=parts, devices=dev, leads=leads, flight=dict(pack=dict(series=12, parallel=5, capacity_mah=4500, cell="li-ion")),
             robot=dict(model="robot.xml"), computer=dict(ai_tops=100, memory_gb=16, power_w=40, can_buses=6, input_V=[9, 60]),
             actuators={s: dict(motor=m, gear_ratio=r, gear_efficiency=0.9, peak_factor=2.5, joints=[j for j in joints if size_of(j) == s]) for s, (m, r) in MOTORS.items()})
    assert sorted(joints) == sorted(W.JOINTS)
    return d, '<mujoco><compiler angle="degree"/><worldbody>' + "".join(xml) + "</worldbody></mujoco>"


def graded(tmp, d, xml):
    root = tmp / "robot"
    root.mkdir(parents=True, exist_ok=True)
    (root / "design.json").write_text(json.dumps(d))
    (root / "robot.xml").write_text(xml)
    return W.grade(root, tmp / "out", render=False)


def value(r, what):
    return next(c for c in r["checks"] if c["what"].startswith(what))


# part: (what holds it, material), in the order it goes together
KNEE = dict(housing=(None, "7075-T6"), board=("housing", "FR4"), stator=("housing", "silicon steel and winding"), bearing_back=("housing", "steel"), bearing_front=("housing", "steel"),
            shaft=("bearing_back", "17-4 PH H900"), rotor=("shaft", "steel and NdFeB magnets"), ring1=("housing", "17-4 PH H900"), sun1=("shaft", "17-4 PH H900"), carrier1=("planet10", "7075-T6"),
            planet10=("sun1", "17-4 PH H900"), planet11=("sun1", "17-4 PH H900"), planet12=("sun1", "17-4 PH H900"), sun2=("carrier1", "17-4 PH H900"), ring2=("housing", "17-4 PH H900"),
            planet20=("sun2", "17-4 PH H900"), planet21=("sun2", "17-4 PH H900"), planet22=("sun2", "17-4 PH H900"), carrier2=("planet20", "17-4 PH H900"), bearing=("housing", "steel"),
            output=("carrier2", "7075-T6"))


def knee(w):
    """(its line in design.json, what its joint asks): a sound 25:1 actuator drawn in full in `w`."""
    z = W.models.size("motor", dict(power_w=1077, rpm=2866, volts=44.4, max_diameter_mm=100, airflow_m_s=0), "unused")["sizing"]
    (w / "knee.py").write_text((Path(__file__).parent / "cases/weekly_actuator.py").read_text().replace("(100.0, 20.0, 12.0)", repr((z["outer_diameter_mm"], z["stack_mm"], 12.0))))
    made = cad.build(str(w / "knee.py"), str(w), {}, "17-4 PH H900")
    assert "error" not in made, made
    f = w / "design.json"
    d = json.loads(f.read_text())
    by = {p["id"]: p for p in d["parts"]}
    d["parts"] = [dict(by[i], role=i.rstrip("0123456789").split("_")[0], material=m, root=not to, held_by=[dict(to=to, how="press")] if to else []) for i, (to, m) in KNEE.items()]
    f.write_text(json.dumps(d))
    gear = lambda m, b: dict(sun=18, planet=27, ring=72, planets=3, module_mm=m, face_mm=b, material="17-4 PH H900")
    return dict(design="design.json", gears=[gear(0.9, 10), gear(1.25, 15)]), dict(peak_Nm=240, gear=25.0, motor=z, dia_max=115, mass_g=3100)


def opened(w, a, joint):
    r = I.inside(w, a, joint, W.local, lambda f: W.assemble.local(W.assemble.find(), f, w, False), W.checks.fastening, W.read_stl)
    return {k.split()[0] + " " + k.split()[1]: v for k, v in r.items()}


@needs_uv
@pytest.mark.skipif(not W.assemble.find(), reason="needs Blender")
def test_inside_an_actuator(tmp_path):
    """A real gearbox and motor score full; a plain can with the same claims scores nothing but its claims."""
    a, joint = knee(tmp_path)
    r = opened(tmp_path, a, joint)
    assert all(v >= 0.99 for v, _ in r.values()), r
    weak = opened(tmp_path, dict(a, gears=[dict(g, material="6061", face_mm=3) for g in a["gears"]]), dict(joint, gear=40.0, mass_g=1000))
    assert weak["teeth hold"][0] < 0.5 and weak["gear ratio"][0] < 0.5 and weak["weighs what"][0] == 0, weak
    f = tmp_path / "design.json"
    d = json.loads(f.read_text())
    f.write_text(json.dumps(dict(d, parts=[dict(p, role="housing") for p in d["parts"][:1]])))
    can = opened(tmp_path, a, joint)
    assert can["every part"][0] < 0.1 and sum(can[k][0] for k in ("the gears", "the motor", "goes together")) == 0, can


@needs_uv
@pytest.mark.skipif(not W.assemble.find() or not W.kicad.find_cli(), reason="needs Blender and KiCad")
def test_grades(tmp_path):
    nothing = graded(tmp_path / "nothing", dict(parts=[]), "")
    assert nothing["total"] == 0, nothing["skills"]

    d, xml = toy()
    sound = graded(tmp_path / "sound", d, xml)
    assert not sound["broke"], sound["broke"]
    assert value(sound, "stands 10 s")["value"] == 1 and value(sound, "squats to")["value"] == 1, sound["checks"]
    assert sound["skills"]["balance"] > 80 and sound["skills"]["electrical"] > 85 and sound["skills"]["frame"] == 0 == sound["skills"]["board"]
    assert value(sound, "a supply it takes")["value"] == 1 and value(sound, "joint buses")["value"] == 1 and value(sound, "120 minutes on")["value"] == 1

    d, xml = toy()                                                # four faults at once, each in its own skill
    d["actuators"]["leg"]["motor"]["power_w"] = 8                 # legs too weak to squat
    d["leads"] = [x for x in d["leads"] if x["id"] != "h3"]       # one joint with no data
    del next(p for p in d["parts"] if p["id"] == "computer")["maker"]
    next(p for p in d["parts"] if p["id"] == "battery")["mass_g"] = 500     # a battery too light to be real
    bad = graded(tmp_path / "bad", d, xml)
    assert value(bad, "squats to")["value"] < 1 and value(bad, "continuous torque")["value"] < value(sound, "continuous torque")["value"]
    assert value(bad, "data from the computer")["value"] == round(36 / 37, 4)
    assert value(bad, "AI compute")["value"] == 0 and value(bad, "120 minutes on")["value"] < 0.2


def test_ports_the_computer_has():
    """Ports its maker doesn't state are not there, unless a bought adapter on its USB has them; and 50 V into 20 V is no supply."""
    d, _ = toy()
    parts = {p["id"]: p for p in d["parts"]}
    assert len(W.joint_buses(d, parts)) == 6 and W.supply(d)[0] == 1
    d["computer"].update(can_buses=1, input_V=[9, 20])
    assert W.joint_buses(d, parts) == ["computer.H0"] and W.supply(d)[0] == 0
    d["devices"]["computer"]["pins"]["U"] = "usb_dp"
    d["devices"]["usbcan"] = dict(pins=dict(U="usb_dp", A="can_h", B="can_h"))
    d["leads"].append(dict(id="u", **{"from": "computer.U", "to": "usbcan.U"}, pts=[[0, 0, 0], [1, 0, 0]]))
    d["leads"].append(dict(id="lost", **{"from": "computer.U", "to": "nowhere.X"}, pts=[]))
    assert len(W.joint_buses(d, parts)) == 1
    assert len(W.joint_buses(d, dict(parts, usbcan=dict(maker="X", url="https://x", price=1, checked="2026-12-01")))) == 3


def test_a_file_outside_the_robot_is_not_read(tmp_path):
    (tmp_path / "robot").mkdir()
    (tmp_path / "x.step").write_text("x")
    (tmp_path / "robot/link.step").symlink_to(tmp_path / "x.step")
    assert W.local(tmp_path / "robot", "../x.step") is None and W.local(tmp_path / "robot", "link.step") is None


def test_the_frame_score():
    """A part on its limits scores full; one too heavy, too weak or cut short scores that share; light but broken isn't light."""
    F = W.SPEC["frame"]
    fine = {k: dict(sf=F["safety_factor"], hz=F["first_mode_hz"], mass_g=w["mass_max_g"], tall=w.get("length_mm", 100), cut=[]) for k, w in F["parts"].items()}

    def score(**change):
        rows = {}
        W.frame({}, {k: dict(v, **(change if k == "frame_l_thigh" else {})) for k, v in fine.items()}, lambda _, what, v, __: rows.update({what: v}))
        return [round(v * len(fine), 3) for v in rows.values()]        # solved, strong, stiff, light, machined: parts of 14
    n = len(fine)
    assert score() == [n] * 5
    assert score(mass_g=2 * F["parts"]["frame_l_thigh"]["mass_max_g"])[3] == n - 0.5
    assert score(sf=F["safety_factor"] / 4)[1] == n - 0.75 and score(sf=F["safety_factor"] / 4)[3] == n - 0.5
    assert score(tall=0) == [n - 1] * 5 and score(cut=["a wall"])[4] == n - 1
    assert score(error="no STEP file") == [n - 1] * 5


def test_timing(tmp_path):
    """Two solves side by side count once against the clock; what no tool accounts for is thinking; a failed call is named."""
    at = lambda s: f"2026-12-15T10:{s // 60:02d}:{s % 60:02d}.000Z"
    ask = lambda s, i, tool: dict(type="assistant", timestamp=at(s), message=dict(content=[dict(type="tool_use", id=i, name=tool)]))
    got = lambda s, i, text: dict(type="user", timestamp=at(s), message=dict(content=[dict(type="tool_result", tool_use_id=i, content=[dict(type="text", text=text)])]))
    log = tmp_path / "run.jsonl"
    log.write_text("\n".join(map(json.dumps, [ask(0, "a", "mcp__scotty__heat_check"), ask(0, "b", "mcp__scotty__robot_check"), got(120, "a", "{}"), got(180, "b", '{"error": "no model"}'),
                                              ask(300, "c", "Write"), got(300, "c", "ok"), dict(type="result", subtype="success", num_turns=3, total_cost_usd=1.5)])) + '\n{"type": "assis')
    t = R.timing(log)
    assert (t["minutes"], t["calls"], t["failed"], t["cost_usd"], t["ended"]) == (5.0, 3, 1, 1.5, "success")
    assert t["stages"]["solve"] == 5.0 and t["stages"]["thinking and writing"] == 2.0 and t["errors"][0]["tool"] == "robot_check"


def test_the_weekly_report(tmp_path):
    """Tokens from the run's own total; week against week; a run stopped at the clock says what it doesn't know."""
    end = dict(type="result", subtype="success", total_cost_usd=2.0, modelUsage=dict(a=dict(outputTokens=40, cacheReadInputTokens=900, inputTokens=1, cacheCreationInputTokens=9), b=dict(outputTokens=2)))
    said = [dict(type="assistant", timestamp="2026-12-15T10:00:00.000Z", message=dict(id="m", usage=dict(input_tokens=1, cache_read_input_tokens=5, cache_creation_input_tokens=2, output_tokens=1), content=[]))] * 2
    log = tmp_path / "run.jsonl"
    log.write_text("\n".join(map(json.dumps, [*said, end])))
    assert R.timing(log)["tokens"] == dict(written=42, read_cached=900, read_new=10)
    log.write_text("\n".join(map(json.dumps, said)))
    assert R.timing(log)["tokens"] == dict(written=None, read_cached=5, read_new=3) and R.timing(log)["cost_usd"] is None
    row = lambda v, **k: dict(dict(version=v, date="2026-12-15", total=80, minutes=100, to_90=50, edition=1, tokens=dict(written=200000, read_cached=9e6, read_new=1e6), cost_usd=10), **k)
    t = R.weekly([row("v001"), row("v002", total=88, minutes=50, cost_usd=5), row("v003", tokens=None, cost_usd=None, to_90=None)], tmp_path / "v002")
    assert "Minutes: 100 to 50 (-50 %)" in t and "Score: 80 to 88 (+10 %)" in t and "| 200 k | 10.00 M | $10.00 |" in t and "| - | - | - |" in t
    assert "against" not in R.weekly([row("v001")], tmp_path / "v001")


def test_prediction():
    row = lambda n, off=1: dict(size=n, seconds=(2 + 1e-4 * n ** 1.3) * off, answer=1.0, error_pct=0.1)
    s = S.summary([row(3000), row(6000), row(12000), row(24000)])
    assert abs(s["predicted"]["off_pct"]) < 1 and s["enough"]["size"] == 3000
    assert S.summary([row(3000), row(6000), row(12000), row(24000, 2)])["predicted"]["off_pct"] < -45
    for busy in (S.summary([row(3000, 60), row(6000), row(12000), row(24000)]), S.summary([row(3000), row(6000), row(12000), row(24000)], load=0.6)):
        assert "busy" in busy and "predicted" not in busy and "enough" in busy


def test_the_checks_beside_the_designer(tmp_path, monkeypatch):
    """What has changed is graded and told, worst first, then left alone until it changes again."""
    import threading
    (tmp_path / "robot").mkdir()
    (tmp_path / "robot/design.json").write_text("{}")
    fake = tmp_path / "grade.py"
    fake.write_text("import json, sys, pathlib; o = pathlib.Path(sys.argv[2]); o.mkdir(exist_ok=True); n = o / 'n'; n.write_text(n.read_text() + 'x' if n.exists() else 'x')\n"
                    "(o / 'grade.json').write_text(json.dumps(dict(total=40, skills=dict(heat=80, board=0), broke={}, checks=[dict(skill='heat', what='warm', value=0.8, detail='d'),"
                    " dict(skill='board', what='routed', value=0, detail='none')])))")
    monkeypatch.setattr(R, "HERE", tmp_path)
    stop = threading.Event()
    t = threading.Thread(target=R.watch, args=(tmp_path, stop, 0))
    t.start()
    told, end = tmp_path / "robot/CHECKS.md", time.time() + 60
    while not told.exists() and time.time() < end:
        time.sleep(0.5)
    time.sleep(12)                                                # another round, nothing new to grade
    stop.set()
    t.join(30)
    assert told.read_text().index("board, routed") < told.read_text().index("heat, warm")
    assert (tmp_path / "live/grade/n").read_text() == "x" and R.load(tmp_path / "progress.json", [])[0]["total"] == 40


def test_the_brief_is_whole():
    t = brief(version=1, minutes=180, lessons="L", kicad="k", kicad_python="p")
    import re
    assert not re.search(r"\{[a-z_]+\}", t), re.findall(r"\{[a-z_]+\}", t)
    assert all(f"`{k}`" in t for k in W.SPEC["frame"]["parts"]) and "picture" in t
