"""fmea and requirements_report on a small made-up design: rows from the checks' findings and the unchecked parts,
ranked by RPN, the engineer's edits kept; each requirement against the record that proves it, and a stale record
not counted."""
import json
import os
from pathlib import Path

from scotty import server
from scotty.record import sha


def design(tmp_path, **extra):
    d = dict(name="pod", requirements=dict({"for": "survey crews", "must_keep": ["tilt"], "mass_limit_g": 50, "cost_limit": 100,
                                            "drop": {"height_m": 2}, "noise_dB": 60}),
             devices=dict(servo=dict(needs=[], pins=dict(SIG="pwm"))),        # wired elsewhere: this file is about the FMEA
              parts=[dict(id="frame", kind="made", root=True, material="PETG", process="printed", mass_g=30),
                    dict(id="servo", kind="bought", features=["tilt"], maker="m", url="https://x", price=20,
                         checked="2026-12-01", mass_g=30, held_by=[dict(to="frame", how="screw", count=2)])], **extra)
    p = tmp_path / "design.json"
    p.write_text(json.dumps(d))
    return p


def test_fmea_ranks_findings_and_unchecked_parts(tmp_path):
    p = design(tmp_path)
    vib = dict(tool="vibration_check", findings=[dict(level="function", text="mode 1 meets blade pass in the hover band")])
    r = server.fmea(str(p), [vib])
    rows = {x["id"]: x for x in r["rows"]}
    assert {"mass:over_mass", "frame:breaks", "servo:screws_loosen", "servo:in_service", "design:finding"} <= set(rows)
    assert all(x["RPN"] == x["S"] * x["O"] * x["D"] and 1 <= min(x["S"], x["O"], x["D"]) <= max(x["S"], x["O"], x["D"]) <= 10
               for x in r["rows"])
    assert [x["RPN"] for x in r["rows"]] == sorted((x["RPN"] for x in r["rows"]), reverse=True)
    assert rows["servo:screws_loosen"]["S"] == 8               # it carries a must_keep feature
    assert "edit" in r["note"] and r["table"].count("\n") == len(r["rows"]) + 1
    p.write_text(json.dumps(dict(json.loads(p.read_text()), fmea={"servo:screws_loosen": dict(D=2, action="Loctite 243")})))
    e = {x["id"]: x for x in server.fmea(str(p))["rows"]}["servo:screws_loosen"]
    assert e["edited"] and e["D"] == 2 and e["RPN"] == 8 * 4 * 2 and e["action"] == "Loctite 243"


def test_requirements_against_their_records(tmp_path):
    p = design(tmp_path)
    recs = Path(os.environ["SCOTTY_RECORDS"])
    r = server.requirements_report(str(p))
    st = {x["requirement"]: x["status"] for x in r["requirements"]}
    assert st == {"must_keep: tilt": "pass", "mass_limit_g": "fail", "cost_limit": "pass", "drop": "unproven",
                  "noise_dB": "unproven"}
    assert r["for"] == "survey crews" and r["summary"] == dict(dict.fromkeys(("pass", "fail", "unproven"), 0), **{"pass": 2, "fail": 1, "unproven": 2})
    rec = server.check_design(str(p))["record"]
    drop = recs / "29991231T000000.000000Z-drop_study-abcdef.json"      # sorts last: the newest
    drop.write_text(json.dumps(dict(tool="drop_study", inputs_sha256={str(p.resolve()): sha(p)},
                                    result=dict(findings=[dict(code="joint_breaks", level="function", where="servo>frame",
                                                               msg="servo on frame: 300 N against 200 N")]))))
    rows = {x["requirement"]: x for x in server.requirements_report(str(p))["requirements"]}
    assert rows["mass_limit_g"]["record"] == Path(rec).name and rows["drop"]["status"] == "fail"
    assert rows["drop"]["record"] == drop.name and "300 N" in rows["drop"]["evidence"]
    p.write_text(p.read_text().replace('"mass_g": 30}', '"mass_g": 10}', 1))               # the design moves on
    rows = {x["requirement"]: x for x in server.requirements_report(str(p))["requirements"]}
    assert rows["drop"]["status"] == "unproven" and "changed" in rows["drop"]["evidence"]
    assert rows["mass_limit_g"]["status"] == "pass"           # check_design is run again on the new design
