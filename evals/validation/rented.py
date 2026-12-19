"""The validation cases run on Highland's computers: one published case for each kind Highland rents, the rented
answer beside the published value, with what each cost. A plain script, never part of the test suite.

    uv run python evals/validation/rented.py --local heat compass_field     # the same cases here: checks this script, spends nothing
    uv run python evals/validation/rented.py --yes --cap 50                  # every case, cheapest first, on Highland's computers

The account must be signed in (scotty login) with simulation credit to cover a job's cap. --yes is the account
owner's own yes to spend up to --cap (CAD, the site's currency); without it only kinds the dashboard sets to
Highland's computers go. Before every job the spend so far is read from the site, and the run stops before a job
whose cap could pass --cap. Not signed in, or the site gives no balance: nothing is sent.
The machine runs the Scotty commit the site pins (SCOTTY_COMMIT in the site's api/_lib/sims.js): run this from a
checkout of that same commit, so the cases and the tools are the same on both sides. heat goes first as the smoke run;
models (run_model for each model and a small sweep_model against the same calls here) goes second.
"""
import argparse
import importlib
import json
import sys
import time
import traceback
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import common  # noqa: E402

from scotty import highland, remote, server  # noqa: E402

# (case script, the site's kind): the smoke run, the models, then cheapest first by the local run time. No published
# case yet: flight_sim, plane_sim, crush, assemble.
CASES = [("heat", "heat"), ("models", "models"), ("compass_field", "compass"), ("robot_arm", "robot"), ("fixed_wing", "fixed_wing"),
         ("turbojet", "turbojet"), ("rotor_hover", "rotor"), ("drop_study", "drop"), ("fea_cantilever", "stress"),
         ("flutter", "flutter"), ("battery_cells", "battery"), ("toolpaths", "toolpaths"), ("rotor_dynamics", "rotor_dynamics"),
         ("ducted_rotor", "ducted_rotor"), ("antenna", "antenna"), ("su2_sphere", "airflow_compressible"),
         ("airflow_sphere", "airflow")]
OWN = ("airflow", "airflow_compressible", "antenna_check", "crush_check", "assemble_in_blender")   # these poll by their own status tool


class Stop(Exception):
    """No further job may be sent."""


def spent_cents(o, credit0, since):
    """What this run has cost so far: the fall in the credit, or its own jobs' cost, whichever is more (a top-up
    mid-run must not hide spend)."""
    jobs = sum(int(j.get("cost_cents") or 0) for j in o.get("jobs") or [] if str(j.get("created_at") or "") >= since)
    return max(credit0 - int(o["credit_cents"]), jobs)


def budget(state, overview=highland.sims_settings):
    """Raise Stop unless one more job, at its cap, stays within the cap for the whole run. Fails closed."""
    o = overview()
    if not o or "credit_cents" not in o:
        raise Stop("not signed in to highlandmetal.ca (scotty login), or the site gave no balance: nothing sent")
    state.setdefault("credit0", int(o["credit_cents"]))
    state["spent"] = spent_cents(o, state["credit0"], state["since"])
    job_cap = int((o.get("settings") or {}).get("job_cap_cents") or 500)
    if state["spent"] + job_cap > state["cap"]:
        raise Stop(f"spent ${state['spent'] / 100:.2f} of ${state['cap'] / 100:.2f}: the next job may cost ${job_cap / 100:.2f}, so it stops here")
    if int(o["credit_cents"]) < job_cap:
        raise Stop(f"the credit is ${int(o['credit_cents']) / 100:.2f}, under one job's cap of ${job_cap / 100:.2f}: top up first")


def rented(name, orig, state, yes):
    def call(*a, **k):
        if state["local"]:
            return orig(*a, **{**k, "where": "local"})
        budget(state)
        r = orig(*a, **{**k, "where": "rented", "rented": yes})
        for _ in range(16):                              # the site's 4 at once and 20 an hour: wait, not a finding
            if "At most 4 runs at once" not in str(r.get("error", "")):
                break
            time.sleep(300)
            r = orig(*a, **{**k, "where": "rented", "rented": yes})
        state["runs"].append(dict(tool=name, run_dir=r.get("run_dir"), error=r.get("error")))
        while name not in OWN and "error" not in r and (r.get("status") == "started" or "stage" in r):
            time.sleep(15)
            r = server.highland_run_status(r["run_dir"])
        return r
    return call


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("cases", nargs="*", help="case scripts to run (default: all, cheapest first)")
    ap.add_argument("--local", action="store_true", help="run the cases on this computer: checks this script, spends nothing")
    ap.add_argument("--yes", action="store_true", help="the account owner's yes to spend up to --cap on Highland's computers")
    ap.add_argument("--cap", type=float, default=50.0, help="the most the whole run may cost, CAD (default 50)")
    ap.add_argument("--case-args", default="", help="words the case script reads, as on its own command line (airflow_sphere: transition fine)")
    a = ap.parse_args(argv)
    state = dict(local=a.local, cap=round(a.cap * 100), spent=0, runs=[], since=time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()))
    from mcp.server.elicitation import AcceptedElicitation   # Answer is a union alias: its accepted case is built directly
    yes = AcceptedElicitation(data=server.RentYes(rent=True)) if a.yes else None
    for name in (*remote.TOOLS, *OWN):
        setattr(server, name, rented(name, getattr(server, name), state, yes))
    common.RESULTS = HERE / "results" / ("rented-dryrun" if a.local else "rented")
    saved, save = {}, common.save
    common.save = lambda case, rows, t0, **extra: saved.setdefault(case, save(case, rows, t0, **extra))
    summary = []
    for script, kind in [c for c in CASES if not a.cases or c[0] in a.cases]:
        n, before, t0 = len(state["runs"]), set(saved), time.time()
        row = dict(case=script, kind=kind)
        try:
            sys.argv = [script, *a.case_args.split()]       # the case's own words, never this script's
            importlib.import_module(script).main()
            row.update(ok=True, rows=[r for c in set(saved) - before for r in saved[c]["rows"]])
        except Stop as e:
            print(f"stopped: {e}")
            summary.append(dict(row, ok=False, error=f"not run: {e}"))
            break
        except BaseException as e:                       # a case's assert, a tool's error: a finding, the next case still runs
            if isinstance(e, KeyboardInterrupt):
                raise
            row.update(ok=False, error=traceback.format_exception_only(type(e), e)[-1].strip()[:600])
        row.update(seconds=round(time.time() - t0), runs=state["runs"][n:])
        summary.append(row)
        print(json.dumps(row, default=str)[:400], flush=True)
    if not a.local:
        try:
            budget(state)                                # the last job's cost
        except Stop:
            pass
    common.RESULTS.mkdir(parents=True, exist_ok=True)
    out = dict(where="this computer" if a.local else "Highland's computers", cap_cad=a.cap, spent_cad=state["spent"] / 100,
               date=time.strftime("%Y-%m-%d"), cases=summary)
    (common.RESULTS / "summary.json").write_text(json.dumps(out, indent=1, default=str) + "\n")
    print(f"\n| case | kind | result | worst error | seconds |\n|---|---|---|---|---|")
    for s in summary:
        worst = max((abs(r["error_pct"]) for r in s.get("rows") or [] if isinstance(r.get("error_pct"), (int, float))), default=None)
        print(f"| {s['case']} | {s['kind']} | {'ran' if s['ok'] else s.get('error', '')[:80]} | {'' if worst is None else f'{worst} %'} | {s.get('seconds', '')} |")
    print(f"spent ${out['spent_cad']:.2f} CAD of ${a.cap:.2f}")
    return out


if __name__ == "__main__":
    main()
