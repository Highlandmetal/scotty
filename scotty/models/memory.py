"""What earlier sweeps of a model found, kept on this computer, so the next search of the same model starts from it.

One JSON line a variant (the whole spec, pass or fail, the model's numbers) in ~/.local/share/scotty/sweeps/, a file for
each version of the model's own code: a changed model may give other numbers, so it starts afresh. SCOTTY_SWEEPS names
another folder, or off. Nothing here is sent anywhere. It only steers which variants are tried: every number a sweep
answers with is computed in that sweep.
"""
from __future__ import annotations

import hashlib
import json
import os
from collections import deque
from pathlib import Path

from . import ROOT, validate

LAST = 20_000             # variants read back, the newest
NOT_RUN = ("not run:", "the worker process stopped")          # these say nothing about the design


def file(model: str) -> Path | None:
    v = os.environ.get("SCOTTY_SWEEPS", "").strip()
    if v.lower() in ("off", "0", "no", "false"):
        return None
    # shortcut: only the model's folder and the material table are hashed, not solvers it shares (rotor.py): add them if
    # one of those ever changes a model's numbers enough to mislead the guesses
    code = hashlib.sha256()
    for f in [*sorted(p for p in (ROOT / model).rglob("*") if p.is_file() and "__pycache__" not in p.parts), ROOT.parent / "materials.json"]:
        code.update(f.read_bytes())
    folder = Path(v).expanduser() if v else Path.home() / ".local" / "share" / "scotty" / "sweeps"
    return folder / f"{model}-{code.hexdigest()[:12]}.jsonl"


def keep(model: str, decl: dict, spec: dict | None, vary: dict, rows: list[dict]) -> None:
    """A sweep's rows added to the model's file. A file that can't be written never stops a sweep."""
    lines = []
    for r in rows:
        if r["worst"].startswith(NOT_RUN):
            continue
        clean, bad = validate(decl, {**(spec or {}), **{k: r[k] for k in vary}})
        if not bad:
            lines.append(json.dumps(dict(spec=clean, ok=r["result"] == "pass", numbers={k: r.get(k) for k in decl["numbers"]})))
    try:
        if lines and (f := file(model)):
            f.parent.mkdir(parents=True, exist_ok=True)
            with open(os.open(f, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600), "a") as out:
                out.write("\n".join(lines) + "\n")
    except OSError:
        pass


def recall(model: str, decl: dict, spec: dict | None, axes: dict, number: str, sign: int) -> tuple[dict, list[dict]]:
    """(the fields this sweep holds fixed, the earlier variants comparable with it as sweep.propose's observations).
    Comparable: the same fields left to the model, since a field it picks itself has no value to learn from."""
    clean, _ = validate(decl, {**(spec or {}), **{k: v[0] for k, v in axes.items()}})
    job, out = {k: v for k, v in clean.items() if k not in axes and v is not None}, []
    try:
        with open(file(model) or os.devnull) as f:
            for line in deque(f, LAST):
                try:
                    r = json.loads(line)
                    y = r["numbers"].get(number)
                    if {k for k, v in r["spec"].items() if v is not None} == {*job, *axes} and not (r["ok"] and y is None):
                        out.append(dict(combo=r["spec"], refused=not r["ok"], y=sign * y if r["ok"] else None))
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue                             # a line cut short by a full disk
    except OSError:
        pass
    return job, out
