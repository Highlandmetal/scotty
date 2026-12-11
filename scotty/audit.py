"""Two audit tables built from what the checks already found: an FMEA (failure mode, effect, cause, severity, occurrence,
detection, RPN, action) and a requirements matrix (each requirement in design.json against the run record that proves
it). Neither runs a simulation; both read check_design live and the run records the other tools wrote.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import checks
from .record import CALIBRATION, folder, sha

# What a finding means if it happens, by its code's start: (failure mode, effect).
EFFECTS = (
    (("lead_", "leads_", "pin_", "link_", "bend_"), "a lead fails or is wired wrong", "a system loses power or signal: it may not start, or may fall out of the sky"),
    (("not_held", "not_anchored", "held_by", "floating", "fastener_misses", "bond_open"), "a part comes loose", "it rattles off, hits a prop or falls out"),
    (("rating_",), "a part runs past its rating", "it overheats, fails or burns in service"),
    (("compass_",), "the heading is wrong", "the drone flies off or circles instead of holding"),
    (("cg_out",), "the centre of mass is out", "unstable or out of control authority"),
    (("part_breaks", "joint_breaks", "drop_"), "it breaks in a drop", "the part or its mount breaks on landing or in a crash"),
    (("fatigue_",), "a fatigue crack", "it cracks after hours of running and breaks in use"),
    (("stack_",), "a fit does not lock, seat or clear", "a latch slips, a part binds or will not go in"),
    (("feature_dropped",), "a required feature is missing", "it no longer does what its users need"),
    (("over_mass", "over_cost"), "a limit is missed", "too heavy or too dear for its users or its rules"),
    (("placeholder", "no_mass", "no_source", "price_stale", "no_process", "not_drawn"), "a part is not real yet", "the real part may not fit, weigh or cost what is drawn"),
    (("radio_uncertified",), "an uncertified radio", "it cannot be sold or flown legally"),
    (("passes_through", "blocked_path", "lead_through_part"), "it cannot be assembled as drawn", "the build stops, or a part is forced"),
)
SEVERITY = {"safety": 9, "function": 7, "improve": 4}
OCCURRENCE = {"safety": 7, "function": 7, "improve": 4}        # a check found it in the design as drawn
NOTE = ("Every S, O and D is a suggestion from the finding's level and what was checked: the engineer edits them. Put "
        "the edits in design.json under fmea: {row id: {S, O, D, action, effect}} and they are kept on the next run.")


def effect(code, level):
    for starts, mode, eff in EFFECTS:
        if code.startswith(starts):
            return mode, eff
    return code.replace("_", " "), {"safety": "could hurt someone or destroy the build", "function": "will not work as drawn",
                                    "improve": "heavier, dearer or harder to make than it needs to be"}[level]


def results(given):
    """(tool, record id, result) for each result given as a dict or a run record's path."""
    for r in given or []:
        if isinstance(r, str):
            rec = json.loads(Path(r).expanduser().read_bytes())
            yield rec.get("tool", "?"), Path(r).name, rec.get("result", {})
        else:
            yield r.get("tool", "given"), r.get("record") and Path(r["record"]).name, r


def fmea(design_path, given=None) -> dict:
    d = checks.load(design_path)
    keep = set(d.get("requirements", {}).get("must_keep", []))
    vital = {p["id"] for p in d.get("parts", []) if keep & set(p.get("features", [])) or p.get("root")}
    found = [("check_design", None, f) for f in checks.check(d)]
    try:
        for tool, rid, res in results(given):
            found += [(tool, rid, f) for f in res.get("findings", []) if isinstance(f, dict)]
    except (OSError, ValueError) as e:
        return {"error": f"a result could not be read: {e}"}
    rows, seen = [], set()
    for tool, rid, f in found:
        level = f.get("level") if f.get("level") in SEVERITY else "function"
        code, where = f.get("code") or "finding", str(f.get("where") or "design")
        mode, eff = effect(code, level)
        s = min(10, SEVERITY[level] + (where in vital))
        rows.append(dict(id=f"{where}:{code}", item=where, failure_mode=mode, effect=eff, cause=f.get("msg") or f.get("text", ""),
                         S=s, O=OCCURRENCE[level], D=3, action=f.get("fix") or "fix what the finding names, then rerun " + tool,
                         source=tool, record=rid))
        seen.add(where)
    # Parts no finding names: the modes nobody has checked yet, scored as unknown (high D).
    for p in d.get("parts", []):
        i, s = p["id"], 8 if p["id"] in vital else 6
        if p.get("fastener") or i in seen:
            continue
        if p.get("kind") == "bought":
            rated = bool(p.get("ratings") and p.get("worst"))
            rows.append(dict(id=f"{i}:in_service", item=i, failure_mode="fails in service", effect="what it does stops",
                             cause="ratings against the worst it sees" + (" checked: none exceeded" if rated else " not given"),
                             S=s, O=3, D=3 if rated else 6, action="" if rated else "give its ratings and worst (check_design compares them)",
                             source="design", record=None))
        else:
            rows.append(dict(id=f"{i}:breaks", item=i, failure_mode="cracks or breaks under load", effect="what it holds comes loose or falls",
                             cause="no stress, drop or fatigue result names it", S=s, O=3, D=6,
                             action="stress_and_modes on its load cases, then fatigue_check and drop_study", source="design", record=None))
        if any(h.get("how") == "screw" for h in p.get("held_by", [])):
            rows.append(dict(id=f"{i}:screws_loosen", item=i, failure_mode="its screws back out", effect="the part comes loose in flight",
                             cause="vibration from the rotors", S=s, O=4, D=7, action="threadlocker or locking nuts, and a torque stripe",
                             source="design", record=None))
    edits = d.get("fmea", {})
    for r in rows:
        if r["id"] in edits:
            r.update({k: v for k, v in edits[r["id"]].items() if k in ("S", "O", "D", "action", "effect", "failure_mode")}, edited=True)
        r["RPN"] = r["S"] * r["O"] * r["D"]
    rows.sort(key=lambda r: (-r["RPN"], -r["S"]))
    table = ["| RPN | S | O | D | Item | Failure mode | Effect | Cause | Action |", "|---|---|---|---|---|---|---|---|---|"]
    table += [f"| {r['RPN']} | {r['S']} | {r['O']} | {r['D']} | {r['item']} | {r['failure_mode']} | {r['effect']} | "
              f"{r['cause'][:160]} | {r['action']} |" for r in rows]
    return dict(rows=rows, table="\n".join(table), note=NOTE)


# Which tool proves a requirement, and the finding codes that fail it.
PROOF = {
    "must_keep": (("check_design",), {"feature_dropped"}),
    "mass_limit_g": (("check_design",), {"over_mass"}),
    "cost_limit": (("check_design",), {"over_cost"}),
    "max_free_span_mm": (("check_design",), {"lead_unsupported"}),
    "cg_mm": (("assemble_in_blender",), {"cg_out"}),
    "hot_clear_mm": (("assemble_in_blender",), {"lead_near_hot"}),
    "drop": (("drop_study", "drop_estimate"), {"part_breaks", "joint_breaks"}),
    "compass_limit_ut": (("compass_field", "check_design"), {"compass_interference"}),
}


def requirements_report(design_path, records_dir="") -> dict:
    design = Path(design_path).expanduser().resolve()
    d = checks.load(design)
    req = d.get("requirements", {})
    now = sha(design)
    rdir = Path(records_dir).expanduser() if records_dir else folder({"design_path": str(design)})
    latest = {}                                          # tool -> (record name, fresh, result), newest wins
    for p in sorted(rdir.glob("*.json")) if rdir.is_dir() else []:
        if p.name == CALIBRATION:
            continue
        try:
            rec = json.loads(p.read_bytes())
        except (OSError, ValueError):
            continue
        h = (rec.get("inputs_sha256") or {}).get(str(design))
        if h is not None and isinstance(rec.get("result"), dict) and "error" not in rec["result"]:
            latest[rec.get("tool")] = (p.name, h == now, rec["result"])
    live = dict(findings=checks.check(d))
    rows = []
    items = [(f"must_keep: {f}", "must_keep", f, f) for f in req.get("must_keep", [])]
    items += [(k, k, v, None) for k, v in req.items() if k not in ("for", "must_keep")]
    for name, key, limit, where in items:
        if key not in PROOF:
            rows.append(dict(requirement=name, limit=limit, status="unproven", tool=None, record=None,
                             evidence="no Scotty check reads this: prove it by a test (log_test) or by hand"))
            continue
        tools, fail = PROOF[key]
        got = next(((t, *latest[t]) for t in tools if t in latest and latest[t][1]), None)
        if got is None and tools[0] == "check_design":
            got = ("check_design", "this report's record (check_design run now)", True, live)
        if got is None:
            stale = next((t for t in tools if t in latest), None)
            rows.append(dict(requirement=name, limit=limit, status="unproven", tool=tools[0],
                             record=stale and latest[stale][0],
                             evidence=f"the design changed since {stale}'s last record: run it again" if stale
                             else f"no record of {' or '.join(tools)} on this design: run it"))
            continue
        tool, rid, _, res = got
        bad = [f for f in res.get("findings", []) if isinstance(f, dict) and f.get("code") in fail
               and (where is None or f.get("where") == where)]
        rows.append(dict(requirement=name, limit=limit, status="fail" if bad else "pass", tool=tool, record=rid,
                         evidence="; ".join(f.get("msg", "") for f in bad) or f"{tool} found nothing against it"))
    count = {s: sum(r["status"] == s for r in rows) for s in ("pass", "fail", "unproven")}
    return {"design": str(design), "for": req.get("for"), "records": str(rdir), "requirements": rows, "summary": count,
            "note": "pass means the newest record of the proving tool on this exact design.json (same sha256) found "
                     "nothing against it; a check only proves what it models. Unproven is not a pass."}
