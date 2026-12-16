"""The weekly humanoid: a full-size robot designed from nothing, graded, learned from and put in the Lab.

  python run.py week              the whole of it: design, speed cases, grade, learn, pictures, the Lab
  python run.py after vNNN        the same from the grading on (a design that was made already)
  python run.py sweep             clear away the versions deleted in the Lab
  python run.py check             can it run here, and does the library answer? nothing is designed

Versions live in ~/scotty-weekly-runs/vNNN (SCOTTY_WEEKLY names another place). The design is made by Claude Code, on
this computer's own sign-in, with Scotty and brief.md and no help. It starts from LESSONS.md, what the versions before
it taught, and LIBRARY.md, what Highland's library answers about each part (no answers, no start: library.py); earlier
robots, this folder and both graders are closed to it. The second grader (../versus) measures it against the best real
robots without Scotty, once, at the end. A version's files go only when it was deleted in
the Lab; its scores and lessons stay.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from book import EDITION, brief

HERE = Path(__file__).resolve().parent
SCOTTY = HERE.parents[1]
RUNS = Path(os.environ.get("SCOTTY_WEEKLY", Path.home() / "scotty-weekly-runs")).expanduser()
KICAD = Path("/Applications/KiCad/KiCad.app/Contents")
KPY = KICAD / "Frameworks/Python.framework/Versions/Current/bin/python3"
BLENDER = Path("/Applications/Blender 4.2.app/Contents/MacOS/Blender")
MODEL, EFFORT = "claude-opus-5-5", "high"
# what a robot's designer has no use for, or that would reach someone else
OFF = ["Task", "Agent", "Workflow", "Artifact", "CronCreate", "CronDelete", "RemoteTrigger", "PushNotification", "SendMessage", "ListAgents",
       "DesignSync", "EnterWorktree", "ScheduleWakeup", *(f"mcp__scotty__{t}" for t in (
           "send_feedback", "contribute_knowledge", "my_contributions", "highland_sign_in", "highland_sign_out", "save_report_to_highland",
           "report_look_from_highland", "add_shop_quote", "log_test", "highland_run_status"))]
STAGES = dict(research=("WebSearch", "WebFetch", "search_knowledge", "search_papers", "read_paper", "find_open_pdf"),
              shape=("build_cad", "run_model", "sweep_model", "list_models", "make_drawing", "import_step", "part_faces", "show_model"),
              assembly=("assemble_in_blender", "assemble_status"),
              solve=("robot_check", "heat_check", "stress_and_modes", "battery_cells", "run_spice", "fatigue_check", "drop_study", "drop_estimate", "crush_check",
                     "vibration_check", "rotor_dynamics", "compass_field", "airflow"),
              check=("check_design", "check_board", "board_from_kicad", "check_machining", "requirements_report", "fmea", "screen_makers"),
              files=("Read", "Write", "Edit", "Glob", "Grep"), scripts=("Bash", "Monitor", "TaskOutput"))


LIB = ("search_knowledge", "search_papers", "read_paper")


def load(p, default):
    try:
        return json.loads(Path(p).read_bytes())
    except (OSError, ValueError):
        return default


def save(p, o):
    t = Path(p).with_suffix(".part")
    t.write_text(json.dumps(o, indent=1))
    t.replace(p)


def say(*a):
    print(time.strftime("%H:%M"), *a, flush=True)


# ------------------------------------------------------------------------------------------------ Claude, on its own
def settings(closed):
    """Claude's shell writes only in its own folder and has no network; `closed` folders can't be read at all."""
    return dict(sandbox=dict(enabled=True, autoAllowBashIfSandboxed=True, allowUnsandboxedCommands=False, failIfUnavailable=True,
                             network=dict(allowedDomains=[]), filesystem=dict(denyRead=[str(c) for c in closed])),
                permissions=dict(deny=[f"Read(/{c}/**)" for c in closed] + [f"Edit(/{c}/**)" for c in closed]))


def claude(prompt, cwd, log, minutes, usd, closed, scotty=None, model=MODEL, effort=EFFORT, web=False):
    """One headless run, its events in `log`; stopped at the clock or the spend. Its exit code (None: the clock)."""
    cfg = log.with_suffix(".settings.json")
    cfg.write_text(json.dumps(settings(closed)))
    mcp = dict(mcpServers=dict(scotty=dict(command=shutil.which("uv"), args=["run", "--frozen", "--project", str(scotty), "scotty"],
                                           env=dict(SCOTTY_USAGE="off"))) if scotty else {})
    cmd = [shutil.which("claude"), "-p", prompt, "--model", model, "--effort", effort, "--output-format", "stream-json", "--verbose",
           "--setting-sources", "", "--settings", str(cfg), "--strict-mcp-config", "--mcp-config", json.dumps(mcp), "--max-budget-usd", str(usd),
           "--allowedTools", ",".join(["Bash", "Read", "Glob", "Grep", f"Edit(/{cwd}/**)", f"Write(/{cwd}/**)"] + (["Skill", "WebSearch", "WebFetch", "mcp__scotty"] if scotty else ["WebSearch", "WebFetch"] if web else [])),
           "--disallowedTools", ",".join(OFF)] + (["--plugin-dir", str(scotty)] if scotty else [])
    env = dict(os.environ, SCOTTY_USAGE="off", CLAUDE_CODE_DISABLE_AUTO_MEMORY="1")
    for k in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT"):            # started from inside a Claude session: not a part of it
        env.pop(k, None)
    with open(log, "wb") as f, open(log.with_suffix(".err"), "wb") as e:
        p = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=f, stderr=e, env=env, start_new_session=True)
        try:
            return p.wait(timeout=minutes * 60)
        except subprocess.TimeoutExpired:
            return None
        finally:
            for s in (signal.SIGTERM, signal.SIGKILL):            # it, Scotty and whatever solver is still going
                try:
                    os.killpg(p.pid, s)
                except ProcessLookupError:
                    break
                time.sleep(3)


def tokens(end, seen) -> dict:
    """Tokens written (thinking with them), read again from the cache, and read new. A run stopped at the clock leaves no
    total: what it read is added up from its messages (`seen`), and what it wrote isn't known."""
    use = list((end.get("modelUsage") or {}).values())
    of = lambda k: sum(u.get(k) or 0 for u in use)
    if use:
        return dict(written=of("outputTokens"), read_cached=of("cacheReadInputTokens"), read_new=of("inputTokens") + of("cacheCreationInputTokens"))
    got = lambda k: sum(u.get(k) or 0 for u in seen.values())
    return dict(written=None, read_cached=got("cache_read_input_tokens"), read_new=got("input_tokens") + got("cache_creation_input_tokens"))


def timing(log: Path) -> dict:
    """Where the minutes went, from the run's events: each tool call from when Claude asked to when it was answered,
    what is left being Claude itself. Calls that ran side by side count once in the total."""
    t = lambda s: datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    stage = {n: k for k, v in STAGES.items() for n in v}
    asked, calls, first, last, end, seen = {}, [], None, None, {}, {}
    for line in log.read_text(errors="replace").splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue                                              # the line it was stopped in
        if e.get("type") == "result":
            end = e
        if e.get("type") not in ("assistant", "user") or not e.get("timestamp"):
            continue
        at = t(e["timestamp"])
        first, last = first if first is not None else at, at
        if e["type"] == "assistant" and e["message"].get("id"):
            seen[e["message"]["id"]] = e["message"].get("usage") or {}
        for c in e["message"]["content"] if isinstance(e["message"].get("content"), list) else []:
            if c.get("type") == "tool_use":
                asked[c["id"]] = (c["name"].replace("mcp__scotty__", ""), at)
            elif c.get("type") == "tool_result" and c.get("tool_use_id") in asked:
                name, t0 = asked.pop(c["tool_use_id"])
                body = c.get("content")
                body = "".join(x.get("text", "") for x in body if isinstance(x, dict)) if isinstance(body, list) else str(body or "")
                failed = bool(c.get("is_error")) or body.lstrip().startswith('{"error"') or '\n  "error":' in body[:400]
                calls.append(dict(tool=name, stage=stage.get(name, "other"), at=t0, s=at - t0, error=body.strip()[:300] if failed else None))
    if first is None:
        return dict(minutes=0, calls=0, failed=0, stages={}, slowest=[], errors=[])
    stages, busy, edge = {}, 0.0, first
    for c in sorted(calls, key=lambda c: c["at"]):
        stages[c["stage"]] = stages.get(c["stage"], 0) + c["s"]
        a, b = max(c["at"], edge), c["at"] + c["s"]
        busy, edge = busy + max(0, b - a), max(edge, b)
    stages["thinking and writing"] = last - first - busy
    mins = lambda s: round(s / 60, 1)
    bad = [c for c in calls if c["error"]]
    return dict(minutes=mins(last - first), calls=len(calls), failed=len(bad), library=[sum(c["tool"] in LIB for c in calls), sum(c["tool"] in LIB for c in bad)], turns=end.get("num_turns"), cost_usd=round(end["total_cost_usd"], 2) if end.get("total_cost_usd") else None, tokens=tokens(end, seen),
                ended=end.get("subtype") or "stopped at the clock", stages={k: mins(v) for k, v in sorted(stages.items(), key=lambda x: -x[1])},
                slowest=[dict(tool=c["tool"], minutes=mins(c["s"])) for c in sorted(calls, key=lambda c: -c["s"])[:10]],
                errors=[dict(tool=c["tool"], error=c["error"]) for c in bad[:40]])


# ------------------------------------------------------------------------------------------------ the steps
def checkout(into: Path) -> Path:
    """Scotty as everyone gets it: main, fresh from GitHub."""
    subprocess.run(["git", "clone", "-q", "--depth", "1", "https://github.com/Highlandmetal/scotty", str(into)], check=True, timeout=600)
    return into


def rent_off(scotty):
    """Never Highland's computers, or the credit on them: refuses to start when a kind of run is set to go there."""
    r = subprocess.run([shutil.which("uv"), "run", "--frozen", "--project", str(scotty), "python", "-c",
                        "import json; from scotty import highland; print(json.dumps((highland.sims_settings() or {}).get('settings', {}).get('place', {})))"],
                       capture_output=True, text=True, timeout=300)
    if r.returncode:
        raise SystemExit(f"Scotty doesn't start: {r.stderr[-500:]}")
    sent = [k for k, v in json.loads(r.stdout.splitlines()[-1]).items() if v == "rented"]
    if sent:
        raise SystemExit(f"{', '.join(sent)} runs on Highland's computers in your settings: set to Ask me first, or the robot spends credit")


def versions():
    return sorted(p for p in RUNS.glob("v[0-9][0-9][0-9]") if p.is_dir())


def history():
    return load(RUNS / "history.json", [])


def uv(*a, timeout, env=None, extra=()):
    return subprocess.run([shutil.which("uv"), "run", "--frozen", "--project", str(SCOTTY), *extra, "python", *map(str, a)], timeout=timeout,
                          env=dict(os.environ, **(env or {})), stdin=subprocess.DEVNULL).returncode


def told(g, minute) -> str:
    """The designer's copy of a grade: the checks still open, the one worth most points first."""
    n = {k: sum(c["skill"] == k for c in g["checks"]) for k in g["skills"]}
    left = sorted(((100 * (1 - c["value"]) / n[c["skill"]] / len(n), c) for c in g["checks"] if c["value"] < 0.999), key=lambda x: -x[0])
    return "\n".join([f"# Checks at minute {minute}: {g['total']} of 100", "", " | ".join(f"{k} {x:g}" for k, x in g["skills"].items()), "",
                      "From a copy of this folder as it was then. Points are what each line still has to give.", "",
                      *(f"- {p:.1f} points, {c['skill']}, {c['what']}: {c['detail']}" for p, c in left),
                      *(f"- BROKEN, {k}: {x}" for k, x in g["broke"].items()),
                      *(["", "Torque at each joint in the simulation, N m (holding its worst pose with the load; RMS over the squat):", "",
                         ", ".join(f"{j} {x['hold_Nm']:g} / {x['squat_rms_Nm']:g}" for j, x in t.items())] if (t := (g.get("numbers") or {}).get("torque")) else [])]) + "\n"


def watch(v: Path, stop: threading.Event, every=240):
    """The reality checks, beside the designer: grades a copy of its folder every few minutes it has changed, and leaves
    the answers in CHECKS.md. Keeps the score against the clock in progress.json."""
    robot, live, t0, was, last, kept = v / "robot", v / "live", time.time(), None, 0.0, []
    live.mkdir(exist_ok=True)
    while not stop.wait(10):
        try:
            now = sorted((str(p), p.stat().st_mtime) for p in robot.rglob("*") if p.is_file() and p.name != "CHECKS.md")
            if now == was or time.time() - last < every or not (robot / "design.json").is_file():
                continue
            was, last = now, time.time()
            minute = round((last - t0) / 60)
            shutil.rmtree(live / "robot", ignore_errors=True)
            shutil.copytree(robot, live / "robot", symlinks=True)
        except OSError:                                           # a file that went while it was being copied: next time
            was = None
            continue
        (live / "grade/grade.json").unlink(missing_ok=True)
        with open(live / "grade.log", "wb") as f:                 # the designer's own solvers come first
            p = subprocess.Popen(["nice", "-n", "10", shutil.which("uv"), "run", "--frozen", "--project", str(SCOTTY), "python", str(HERE / "grade.py"), str(live / "robot"),
                                  str(live / "grade"), "--no-render"], stdout=f, stderr=f, stdin=subprocess.DEVNULL, start_new_session=True)
            while p.poll() is None and not stop.wait(1) and time.time() - last < 1200:
                pass
            if p.poll() is None:
                os.killpg(p.pid, signal.SIGKILL)
                p.wait()
        g = load(live / "grade/grade.json", None)
        if g:
            kept.append(dict(minute=minute, total=g["total"], skills=g["skills"]))
            save(v / "progress.json", kept)
            t = v / "CHECKS.part"
            t.write_text(told(g, minute))
            t.replace(robot / "CHECKS.md")


def library(out: Path):
    """What Highland's library says about each part of the robot, or no start at all."""
    if uv(HERE / "library.py", out, timeout=3600):
        raise SystemExit("not started: Highland's library has to answer first")


def design(v: Path, scotty: Path, a):
    robot = v / "robot"
    robot.mkdir(parents=True)
    shutil.move(RUNS / "LIBRARY.md", robot / "LIBRARY.md")
    lessons = (RUNS / "LESSONS.md").read_text() if (RUNS / "LESSONS.md").is_file() else "This is the first version: nothing has been learned yet."
    text = brief(version=v.name[1:].lstrip("0"), minutes=a.minutes, lessons=lessons, kicad=KICAD / "MacOS/kicad-cli", kicad_python=KPY)
    (v / "brief.md").write_text(text)
    closed = [p for p in RUNS.iterdir() if p.is_dir() and p != v] + [HERE, HERE.parent / "versus", scotty / "evals", v / "live", RUNS / "history.json", Path.home() / "humanoid-fable"]
    say(f"{v.name}: designing, up to {a.minutes} minutes")
    stop = threading.Event()
    beside = threading.Thread(target=watch, args=(v, stop))
    beside.start()
    try:
        rc = claude(text, robot, v / "run.jsonl", a.minutes + 5, a.usd, closed, scotty, a.model, a.effort)
    finally:
        stop.set()
        beside.join()
    shutil.rmtree(v / "live", ignore_errors=True)
    t = timing(v / "run.jsonl")
    save(v / "timing.json", t)
    say(f"{v.name}: {t['minutes']} minutes, {t['calls']} tool calls, {t['failed']} failed, ended: {t['ended']} ({rc})")
    if not t["calls"]:
        raise SystemExit(f"nothing was designed: {(v / 'run.err').read_text()[-600:]}")


def graded(v: Path, render=True):
    rc = uv(HERE / "grade.py", v / "robot", v / "grade", *([] if render else ["--no-render"]), timeout=5400)
    g = load(v / "grade" / "grade.json", None)
    if rc or not g:
        raise SystemExit(f"{v.name} wasn't graded")
    return g


def versus(v: Path):
    """Against the best real robots, by the grader that uses none of Scotty. Its total, or None: it never stops the week."""
    try:
        subprocess.run(["bash", str(HERE.parent / "versus/run.sh"), v.name, str(v / "robot")], timeout=3 * 3600, stdin=subprocess.DEVNULL, capture_output=True)
    except subprocess.TimeoutExpired:
        pass
    f = RUNS / "versus" / f"{v.name}.json"
    if not f.is_file():
        say(f"{v.name}: not measured against the best robots, see {f.with_suffix('.log')}")
        return None
    shutil.copy(f, v / "versus.json")
    return load(f, {}).get("total")


def learn(v: Path, a):
    """A second run reads the grades and writes what the next designer should know, and what Scotty should fix."""
    d = v / "learn"
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir()
    for f, s in dict(grade=v / "grade/grade.json", timing=v / "timing.json", speed=v / "speed.json", progress=v / "progress.json", versus=v / "versus.json").items():
        if s.is_file():
            shutil.copy(s, d / f"{f}.json")
    save(d / "history.json", history())
    shutil.copytree(v / "robot", d / "robot", symlinks=True, ignore=shutil.ignore_patterns("*.stl", "*.step", "*.png", "*.blend"))
    old = RUNS / "LESSONS.md"
    (d / "LESSONS.md").write_text(old.read_text() if old.is_file() else "Nothing yet.\n")
    say(f"{v.name}: learning from it")
    claude((HERE / "learn.md").read_text(), d, v / "learn.jsonl", 20, 8, [HERE], model=a.model, effort=a.effort)
    new = (d / "LESSONS.md").read_text()
    if 200 < len(new) < 20000 and new.strip() != (old.read_text().strip() if old.is_file() else ""):
        shutil.copy(d / "LESSONS.md", old)
    else:
        say(f"{v.name}: no new lessons were written, the old ones stay")
    if (d / "FIXES.md").is_file():
        shutil.copy(d / "FIXES.md", v / "FIXES.md")
    shutil.rmtree(d / "robot", ignore_errors=True)


def pictures(v: Path):
    out = v / "renders"
    out.mkdir(exist_ok=True)
    try:
        r = subprocess.run([str(BLENDER),"--background", "--factory-startup", "--python-exit-code", "1", "--python", str(HERE / "render.py"), "--", str(v / "robot"), str(out)],
                           capture_output=True, text=True, timeout=3600, stdin=subprocess.DEVNULL)
        (v / "render.log").write_text((r.stdout + r.stderr)[-20000:])
        if r.returncode:
            say(f"{v.name}: the pictures failed, see render.log")
    except subprocess.TimeoutExpired as e:
        say(f"{v.name}: no pictures ({e})")


def site():
    return Path(os.environ.get("HIGHLAND_SITE", Path.home() / "highland-lab")).expanduser()


def lab(*a):
    """The site's script that puts a version in the Lab, or says which were deleted there. None when it can't."""
    r = subprocess.run([shutil.which("node"), str(site() / "scripts/lab-robot.mjs"), *map(str, a)], capture_output=True, text=True, timeout=1800, stdin=subprocess.DEVNULL)
    if r.returncode:
        say("the Lab:", (r.stderr or r.stdout).strip()[-400:])
        return None
    return json.loads(r.stdout.strip().splitlines()[-1])


def sweep():
    """Only a version the Lab says was deleted goes; a Lab that doesn't answer deletes nothing."""
    for name in (lab("gone") or {}).get("gone", []):
        v = RUNS / name
        if v.parent == RUNS and v in versions() and not v.is_symlink():
            for p in v.iterdir():
                if p.name not in ("grade", "timing.json", "speed.json", "progress.json", "FIXES.md", "learn"):
                    shutil.rmtree(p) if p.is_dir() and not p.is_symlink() else p.unlink()
            shutil.rmtree(v / "grade" / "assembly", ignore_errors=True)
            say(f"{name}: deleted in the Lab, its files are gone; its scores and lessons stay")


def weekly(h, v: Path) -> str:
    """Is it getting better, faster and cheaper: every version on one line, and this one against the last."""
    m = lambda n: "-" if n is None else f"{n / 1e6:.2f} M" if n >= 1e6 else f"{n / 1e3:.0f} k"
    s = lambda n, unit="": "-" if n is None else f"{n:g}{unit}"
    T = lambda x: x.get("tokens") or {}
    read = lambda x: (T(x).get("read_cached") or 0) + (T(x).get("read_new") or 0) or None
    rows = [f"| {x['version']} | {x['date']} | {x['total']:g} | {s(x.get('versus'))} | {'-' if not x.get('library') else '%d, %d' % tuple(x['library'])} | {s(x.get('edition'))} | {s(x.get('minutes'))} | {s(x.get('to_half'))} | {s(x.get('to_90'))} | {m(T(x).get('written'))} | {m(read(x))} | "
            f"{'-' if x.get('cost_usd') is None else '$%.2f' % x['cost_usd']} | {s(x.get('calls'))} | {s(x.get('failed'))} |" for x in h]
    out = ["# Weekly humanoid: better, faster, cheaper?", "", "| Version | Date | Score | Against the best real robots | Library: asked, failed | Designed to edition | Minutes | to 50 points | to 90 points | Tokens written | Tokens read | Cost at API prices | Tool calls | Failed |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|", *rows, "", "Scores are on the grader of each version's own edition; against the best real robots, 100 is their best published numbers (../versus/BENCH.md). Minutes, tokens and cost are the design alone; minutes to 50 and to 90 points are on the grader of",
           "that week, so compare them only between versions of the same edition."]
    k = next((i for i, x in enumerate(h) if x["version"] == v.name), None)
    if k:
        a, b = h[k - 1], h[k]
        pair = lambda name, p, q: f"- {name}: {p:g} to {q:g} ({100 * (q / p - 1):+.0f} %)" if p and q is not None else None
        out += ["", f"## {b['version']} against {a['version']}", "", *filter(None, [pair("Score", a["total"], b["total"]), pair("Against the best real robots", a.get("versus"), b.get("versus")), pair("Minutes", a.get("minutes"), b.get("minutes")), pair("Minutes to 90 points", a.get("to_90"), b.get("to_90")),
                pair("Tokens written", T(a).get("written"), T(b).get("written")), pair("Tokens read", read(a), read(b)), pair("Cost, $", a.get("cost_usd"), b.get("cost_usd"))])]
    stages = load(v / "timing.json", {}).get("stages") or {}
    if stages:
        out += ["", f"## Where {v.name}'s minutes went", "", "Calls side by side each count, so these can add up to more than the total.", "", *(f"- {n}: {x:g}" for n, x in stages.items() if x)]
    if (v / "learn.jsonl").is_file():
        x = timing(v / "learn.jsonl")
        out += ["", f"Learning from it took {x['minutes']:g} minutes" + (f" and ${x['cost_usd']:.2f}" if x.get("cost_usd") else "") + " on top."]
    return "\n".join(out) + "\n"


def after(v: Path, a, scotty="unknown"):
    if not (v / "speed.json").is_file():
        uv(HERE / "speed.py", v / "speed.json", timeout=7200, env=dict(SCOTTY_UNDER_TEST=str(v / "scotty" if (v / "scotty").is_dir() else SCOTTY)))
    say(f"{v.name}: grading")
    g = graded(v)
    h = [x for x in history() if x["version"] != v.name]
    for x in h:                                                   # a grader that changed grades this edition's again; an older edition keeps the grade it was given
        w = RUNS / x["version"]
        if x["grader"] != g["grader"] and x.get("edition") == EDITION and (w / "robot/design.json").is_file():
            say(f"{w.name}: graded again, the grader has changed")
            again = graded(w, render=False)
            x.update(grader=again["grader"], total=again["total"], skills=again["skills"])
    if (v / "run.jsonl").is_file():
        save(v / "timing.json", timing(v / "run.jsonl"))
    t, s = load(v / "timing.json", {}), load(v / "speed.json", {})
    to = lambda points: next((x["minute"] for x in load(v / "progress.json", []) if x["total"] >= points), None)
    was = next((x for x in h if x["version"] == v.name), {})
    h.append(dict(version=v.name, date=was.get("date") or time.strftime("%Y-%m-%d"), scotty=scotty, model=a.model, grader=g["grader"], total=g["total"], skills=g["skills"],
                  minutes=t.get("minutes"), to_half=to(50), to_90=to(90), edition=was.get("edition") or EDITION, versus=versus(v), library=t.get("library"), tokens=t.get("tokens"), calls=t.get("calls"), failed=t.get("failed"), cost_usd=t.get("cost_usd"),
                  solver_s={k: x.get("seconds") for k, x in s.items()}, predicted_off_pct={k: (x.get("predicted") or {}).get("off_pct") for k, x in s.items()}))
    save(RUNS / "history.json", sorted(h, key=lambda x: x["version"]))
    learn(v, a)
    pictures(v)
    save(v / "history.json", history())
    (v / "WEEKLY.md").write_text(weekly(history(), v))
    shutil.copy(v / "WEEKLY.md", RUNS / "WEEKLY.md")
    r = None if a.no_lab else lab("put", v)
    say(f"{v.name}: {g['total']} of 100", g["skills"], "in the Lab" if r else "not in the Lab")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("what", choices=("week", "after", "sweep", "check"))
    p.add_argument("version", nargs="?")
    p.add_argument("--minutes", type=int, default=180)
    p.add_argument("--usd", type=float, default=80, help="stop the design at this much, at API prices")
    p.add_argument("--model", default=MODEL)
    p.add_argument("--effort", default=EFFORT)
    p.add_argument("--scotty", help="test this checkout, not GitHub's main")
    p.add_argument("--no-lab", action="store_true")
    a = p.parse_args()
    RUNS.mkdir(exist_ok=True)
    missing = [n for n, ok in dict(claude=shutil.which("claude"), uv=shutil.which("uv"), node=shutil.which("node"), KiCad=(KICAD / "MacOS/kicad-cli").exists(),
                                   **{"Blender 4.2": BLENDER.exists()}).items() if not ok]
    if missing:
        raise SystemExit(f"not on this computer, or not on its PATH: {', '.join(missing)}")
    if a.what == "check":
        rent_off(SCOTTY)
        library(RUNS / "LIBRARY.md")
        print("ready:", RUNS, "| Lab:", "answers" if lab("gone") is not None else "doesn't answer")
        return
    if a.what == "sweep":
        return sweep()
    if a.what == "after":
        v = RUNS / str(a.version)
        if v not in versions():
            raise SystemExit(f"no version {a.version} in {RUNS}")
        return after(v, a, load(v / "scotty.json", {}).get("commit", "unknown"))
    if shutil.which("caffeinate"):                                # a Mac that sleeps stops the clock on nothing
        subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])
    if not a.no_lab:
        sweep()
    library(RUNS / "LIBRARY.md")
    n = max([int(v.name[1:]) for v in versions()] + [int(x["version"][1:]) for x in history()], default=0) + 1
    v = RUNS / f"v{n:03d}"
    v.mkdir()
    scotty = Path(a.scotty).expanduser().resolve() if a.scotty else checkout(v / "scotty")
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=scotty, capture_output=True, text=True).stdout.strip()
    save(v / "scotty.json", dict(commit=commit, path=str(scotty)))
    rent_off(scotty)
    design(v, scotty, a)
    after(v, a, commit)


if __name__ == "__main__":
    sys.exit(main())
