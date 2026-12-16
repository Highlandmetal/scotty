"""The control: the same order given to a model by itself, with no Scotty, so the weekly robot has something to be compared with.

  python alone.py DIR [--model claude-fable-5-2]      python alone.py DIR --brief-only

Same spec, clock, spend and grader as run.py. What is left out: Scotty (its tools, skills, code and caches), Highland's
research store, the lessons of earlier robots, and CHECKS.md, whose answers Scotty's solvers work out. What it has:
Claude Code's own shell, files and web search, KiCad, Blender, and DIR/env + DIR/calculix (public CAD, FEA and physics
packages). It is graded once, after it has finished, and never enters the weekly history or the lessons.
"""
import argparse
import re
import shutil
import subprocess
import time
from pathlib import Path

import run as W
from book import brief

HOME = Path.home()
PREFACE = """Python with build123d, MuJoCo, gmsh, scipy, trimesh, scikit-fem and matplotlib is at `{dir}/env/bin/python`, the CalculiX solver
at `{dir}/calculix/bin/ccx`, and Blender 4.2 at `{blender}`. Your shell has no network, so nothing more can be installed."""
# (what the weekly brief says, what it says here): only what needs Scotty, or its answers, changes
CHANGES = [
    ("with code that\ndoesn't use Scotty, once,", "with its own\ncode, once,"),
    ("keep going when `CHECKS.md` is empty: that only means the tables are met.", "keep going when the tables are met."),
    ("(`search_knowledge`, `search_papers`, `read_paper`, web search)", "(web search)"),
    ("(Scotty's `motor` model, in still air: it sits in a closed housing)", "(in still air: it sits in a closed housing)"),
    ("in Scotty's format (each part held", "in the format of `FORMAT.md` (each part held"),
    ("stator and rotor match Scotty's\n  motor model (`outer_diameter_mm`, `stack_mm`)", "stator and rotor match\n  the motor you worked out"),
    ("It passes `check_machining` without a\nfail, its `corner_radius` rule aside (that one takes the radius round a pocket's floor for a deep corner).",
     "It can be machined as drawn: no walls\ntoo thin, holes too deep or pockets a cutter can't reach."),
    (" `compute_frame` does that (style `side` for limbs,\npelvis and torso, `plate` for feet and palms): give it every load the table lists, a knock from the side, the cables\n"
     "that pass, and the heat each actuator puts in. It is for the parts you have to make anyway; change what it gives where the robot needs it.", ""),
    ("has its `needs` and `options` in `design.json`, the nearest parts on sale among them, and `make_or_buy` says which. Buy what\ndoes",
     "is set against the nearest parts on sale, in `REPORT.md`. Buy what\ndoes"),
    ("`design.json` (Scotty's format), with:", "`design.json` (in the format of `FORMAT.md`), with:"),
    ("{\"motor\": {the motor model's spec}", "{\"motor\": {its spec, see `FORMAT.md`}"),
    ("- `robot`: `{\"model\": \"robot.xml\", \"motors\": {...}}` for `robot_check`.", "- `robot`: `{\"model\": \"robot.xml\", \"motors\": {\"<joint>\": {\"continuous_Nm\", \"peak_Nm\", \"max_speed_rad_s\"}, ...}}`."),
    ("crashes in this sandbox on any board; its\nanswer, rule by rule, comes in `CHECKS.md`.", "crashes in this sandbox on any board."),
    ("your files and works the numbers out again with Scotty: the motors", "your files and works the numbers out again with its own programs: the motors"),
    ("as failed. While you work, the same checks run beside you on a copy of this folder and their answers land in `CHECKS.md`,\na few minutes behind, with each joint's torque from the simulated squat: "
     "read it between steps rather than running\neverything yourself, and fix the worst line first. Let it read your last edit before you finish.",
     "as failed. It runs once, after you have finished: nothing checks your work before then but you."),
]
MOTOR = """## The motor's spec

`actuators.<size>.motor` is what the motor is asked for. The grader sizes a motor to it by its own method, in still air:

| Field | Unit | Range | Meaning |
|---|---|---|---|
| `power_w` | W | 10 to 5000 | continuous shaft power at the design speed |
| `rpm` | rpm | 500 to 40000 | design speed |
| `volts` | V | 3 to 50.4 | supply |
| `throttle` | | 0.3 to 0.95 | share of the supply the design point uses (0.85 leaves battery sag and the leads) |
| `max_diameter_mm`, `max_length_mm` | mm | 12 to 250, 8 to 250 | the room it has |
| `magnet_grade` | | 35 to 52 | NdFeB grade number |
| `magnet_max_c` | C | 80 to 200 | the grade's working limit |
"""


def form() -> str:
    """The weekly design format, less the fields and sections only Scotty's own tools use."""
    t = (W.SCOTTY / "skills/engineering-design/design-format.md").read_text()
    t = t[:t.index("## Compass, tolerances, centre of mass")]
    tools = r"check_machining|build_cad|make_drawing|add_shop_quote|screen_makers|compass|turbojet|antenna|radio|`rf`|magnet|quotes|make_or_buy|maker_group|drop estimate"
    t = "\n".join(x for x in t.splitlines() if not (x.startswith("|") and re.search(tools, x)))
    t = t.replace("| `fastener`", "| `cad` | made parts: the STEP file, relative to this one |\n| `fastener`", 1)
    t = t.replace(" Scotty keeps it hollow", " it stays hollow").replace("for `heat_check`", "for the heat check")
    return t.rstrip() + "\n\n" + MOTOR


def order(d: Path, minutes: int) -> str:
    t = (W.HERE / "brief.md").read_text()
    for a, b in CHANGES:
        if t.count(a) != 1:
            raise SystemExit(f"brief.md has changed, {t.count(a)} of: {a}")
        t = t.replace(a, b)
    t = brief(t, version="1", minutes=minutes, library="", lessons="This is the first version: nothing has been learned yet.\n\n" + PREFACE.format(dir=d, blender=W.BLENDER),
              kicad=W.KICAD / "MacOS/kicad-cli", kicad_python=W.KPY)
    if left := [x for x in t.splitlines() + form().splitlines() if re.search(r"scotty|highland|CHECKS\.md|robot_check|check_machining|compute_frame|make_or_buy", x, re.I)]:
        raise SystemExit("still in the order: " + "\n".join(left))
    return t


def closed():
    """Everywhere Scotty, its robots or this owner's notes are."""
    at = [*HOME.glob("scotty*"), *HOME.glob("highland*"), HOME / ".cache/scotty", HOME / ".cache/uv", HOME / "Library/CloudStorage", HOME / "Desktop", HOME / "Documents",
          HOME / "Downloads", *(HOME / ".claude" / x for x in ("projects", "skills", "plugins", "commands", "CLAUDE.md", "history.jsonl", "file-history"))]
    return [p for p in at if p.exists()]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("dir", type=Path)
    p.add_argument("--model", default="claude-fable-5-2")
    p.add_argument("--effort", default=W.EFFORT)
    p.add_argument("--minutes", type=int, default=180)
    p.add_argument("--usd", type=float, default=80)
    p.add_argument("--brief-only", action="store_true")
    a = p.parse_args()
    d = a.dir.expanduser().resolve()
    text = order(d, a.minutes)
    (d / "brief.md").write_text(text)
    if a.brief_only:
        return print(form())
    (d / "robot").mkdir()                                         # a second run never lands on a first one
    (d / "robot/FORMAT.md").write_text(form())
    W.OFF += ["WebFetch(domain:highlandmetal.ca)", "WebFetch(domain:www.highlandmetal.ca)"]
    W.say(f"{a.model} alone: designing, up to {a.minutes} minutes and ${a.usd:g}")
    rc = W.claude(text, d / "robot", d / "run.jsonl", a.minutes + 5, a.usd, closed(), None, a.model, a.effort, web=True)
    t = W.timing(d / "run.jsonl")
    W.save(d / "timing.json", t | dict(model=a.model))
    W.say(f"{t['minutes']} minutes, {t['calls']} tool calls, {t['failed']} failed, ${t['cost_usd']}, ended: {t['ended']} ({rc})")
    shutil.copytree(d / "robot", d / "as_delivered", symlinks=True)
    g = W.graded(d)
    W.say(f"{g['total']} of 100", g["skills"])
    W.pictures(d)


if __name__ == "__main__":
    main()
