"""What earlier sweeps of a model found, kept on this computer, so the next search of the same model starts from it.

One JSON line a variant (the whole spec, pass or fail, the model's numbers) in ~/.local/share/scotty/sweeps/, a file for
each version of the model's own code: a changed model may give other numbers, so it starts afresh. SCOTTY_SWEEPS names
another folder, or off. Nothing here is sent anywhere. It only steers which variants are tried: every number a sweep
answers with is computed in that sweep.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import os
from collections import deque
from pathlib import Path

from . import ROOT, checks_built, declaration, names, validate

LAST = 20_000             # variants read back, the newest
NOT_RUN = ("not run:", "the worker process stopped")          # these say nothing about the design


def code(model: str) -> str:
    """The model's own code and the material table, as a short hash."""
    # shortcut: solvers the model shares (rotor.py) are not hashed: add them if one of those ever changes a model's
    # numbers enough to mislead the guesses
    h = hashlib.sha256()
    for f in [*sorted(p for p in (ROOT / model).rglob("*") if p.is_file() and "__pycache__" not in p.parts), ROOT.parent / "materials.json"]:
        h.update(f.read_bytes())
    return h.hexdigest()[:12]


def file(model: str, version: str | None = None) -> Path | None:
    """The file for a model (or, with its version given, for anything else searched: scotty/search.py's scripts)."""
    v = os.environ.get("SCOTTY_SWEEPS", "").strip()
    if v.lower() in ("off", "0", "no", "false"):
        return None
    folder = Path(v).expanduser() if v else Path.home() / ".local" / "share" / "scotty" / "sweeps"
    return folder / f"{model}-{version or code(model)}.jsonl"


def append(f: Path | None, rows: list[dict]) -> None:
    """Rows added to the file. One that can't be written never stops a run."""
    try:
        if rows and f:
            f.parent.mkdir(parents=True, exist_ok=True)
            with open(os.open(f, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600), "a") as out:
                out.write("".join(json.dumps(r) + "\n" for r in rows))
    except OSError:
        pass


def last(f: Path | None):
    """The file's newest rows; a line cut short by a full disk is passed over."""
    try:
        with open(f or os.devnull) as lines:
            for line in deque(lines, LAST):
                try:
                    if isinstance(r := json.loads(line), dict):
                        yield r
                except ValueError:
                    continue
    except OSError:
        return


def keep(model: str, decl: dict, spec: dict | None, vary: dict, rows: list[dict]) -> None:
    """A sweep's rows added to the model's file. A file that can't be written never stops a sweep."""
    out, unproven = [], checks_built(model)
    for r in rows:
        if r["worst"].startswith(NOT_RUN) or unproven and r["result"] == "pass" and not r.get("built"):
            continue
        clean, bad = validate(decl, {**(spec or {}), **{k: r[k] for k in vary}})
        if not bad:
            out.append(dict(spec=clean, ok=r["result"] == "pass", numbers={k: r.get(k) for k in decl["numbers"]}))
    append(file(model), out)


def keep_rented(run: Path, res: dict) -> None:
    """The table of a sweep that ran on Highland's computers, kept as one from here, if the same model code ran there. The
    table is data from another machine: a value outside the model's ranges, or not a number, is left out."""
    def number(v):
        try:
            return x if math.isfinite(x := float(v)) else None
        except ValueError:
            return None
    try:
        args = json.loads((run / "case.json").read_bytes())["args"]
        model, vary = args["model"], args["vary"]
        if model not in names() or res.get("model_code") != code(model):
            return
        with open(res["csv"], newline="") as f:
            table = list(csv.DictReader(f))[:LAST]
        decl = declaration(model)
        rows = [{**{k: number(r.get(k) or "") for k in decl["numbers"]},
                 **{k: r[k] if (x := number(r[k])) is None else x for k in vary}, "result": r["result"], "worst": r["worst"],
                 "built": r.get("built")} for r in table]
        keep(model, decl, args.get("spec"), vary, rows)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return


def recall(model: str, decl: dict, spec: dict | None, axes: dict, number: str, sign: int) -> tuple[dict, list[dict]]:
    """(the fields this sweep holds fixed, the earlier variants comparable with it as sweep.propose's observations).
    Comparable: the same fields left to the model, since a field it picks itself has no value to learn from."""
    clean, _ = validate(decl, {**(spec or {}), **{k: v[0] for k, v in axes.items()}})
    job, out = {k: v for k, v in clean.items() if k not in axes and v is not None}, []
    for r in last(file(model)):
        try:
            y = r["numbers"].get(number)
            if {k for k, v in r["spec"].items() if v is not None} == {*job, *axes} and not (r["ok"] and y is None):
                out.append(dict(combo=r["spec"], refused=not r["ok"], y=sign * y if r["ok"] else None))
        except (KeyError, TypeError, AttributeError):
            continue
    return job, out
