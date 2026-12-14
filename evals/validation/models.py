"""run_model and sweep_model on Highland's computers against the same calls on this computer: every number each model
gives at its default spec, its part files, and a six-variant propeller sweep with one variant built. The reference is
this computer's own answer, not a published value: this checks the rented machine, not the models (docs/models.md
has their checks against real parts). Run through rented.py; run directly, both sides are this computer.
"""
import math
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import save  # noqa: E402

from scotty import models, server  # noqa: E402
from scotty.models import sweep  # noqa: E402

SKIP = ("seconds", "runtime_s", "minutes", "cost_cad")               # they differ from run to run by nature


def numbers(v, pre=""):
    """Every number in an answer, by its path."""
    if isinstance(v, dict):
        for k, x in v.items():
            if k not in SKIP:
                yield from numbers(x, f"{pre}.{k}" if pre else str(k))
    elif isinstance(v, list):
        for i, x in enumerate(v):
            yield from numbers(x, f"{pre}[{i}]")
    elif isinstance(v, (int, float)) and not isinstance(v, bool):
        yield pre, v


def files(answer):
    """The CAD and mesh files under an answer's out_dir: {path inside it: size in bytes}. On Highland's computers the
    answer's out_dir is the run folder the files came back into."""
    base = Path(str(answer.get("out_dir") or ""))
    return {p.relative_to(base).as_posix(): p.stat().st_size for p in (base.rglob("*") if base.is_dir() else ())
            if p.suffix.lower() in (".step", ".stl") and "highland-runs" not in p.relative_to(base).parts}


def whole_stl(p):
    """A binary STL is all there when its size is the header's 84 bytes and 50 a triangle. Its size is no test against
    this computer's: OCCT meshes a curved blade into more triangles on Linux (the propeller's STL is 7.5 % bigger there)."""
    with open(p, "rb") as f:
        f.seek(80)
        return p.stat().st_size == 84 + 50 * int.from_bytes(f.read(4), "little")


def compare(name, here, there):
    assert "error" not in there, there
    a, b = dict(numbers(here)), dict(numbers(there))
    off = sorted(k for k in a if k not in b or not math.isclose(a[k], b[k], rel_tol=1e-6, abs_tol=1e-9))
    fa, fb = files(here), files(there)
    whole = sorted(k for k in fa if fb.get(k, 0) and (whole_stl(Path(str(there.get("out_dir") or "")) / k) if k.endswith(".stl")
                                                       else abs(fb[k] - fa[k]) <= 0.02 * fa[k]))
    return [dict(quantity=f"{name}: numbers that differ from this computer's run, of {len(a)}", published=0, scotty=len(off),
                 error_pct=None, differ=off[:20]),
            dict(quantity=f"{name}: part files back whole (STEP within 2 % of this computer's size, STL complete), of {len(fa)}", published=len(fa),
                 scotty=len(whole), error_pct=None, files={k: [fa[k], fb.get(k, 0)] for k in fa})]


def main():
    t0, tmp, rows = time.time(), Path(tempfile.mkdtemp()), []
    for m in ("propeller", "pack", "heatsink", "motor"):
        t = time.time()
        here = models.run(m, None, str(tmp / f"{m}-here"))
        assert "error" not in here, here
        there = server.run_model(m, out_dir=str(tmp / f"{m}-there"))
        rows += compare(m, here, there)
        rows[-1]["seconds"] = round(time.time() - t, 1)
        print(rows[-2], rows[-1], flush=True)
    vary = dict(diameter_mm=[200, 254, 300], blades=[2, 3])
    here = sweep.run("propeller", None, vary, str(tmp / "sweep-here"), "min power_w", 1)
    assert "error" not in here, here
    there = server.sweep_model("propeller", vary=vary, out_dir=str(tmp / "sweep-there"), objective="min power_w", build=1)
    rows += compare("propeller sweep, 6 variants, 1 built", here, there)
    bad = [r["quantity"] for r in rows if r["published"] != r["scotty"]]
    save("models", rows, t0, differs=bad)
    assert not bad, bad


if __name__ == "__main__":
    main()
