"""Any simulation on Highland's computers, one way for all: the tool's name, its arguments and the files they name, packed
into a case; the same tool run on the machine; its answer and the files it wrote unpacked into a run folder beside
the design.

On this computer (start): a run goes out only through cfd.send_out, after highland.may_rent (the user's setting, or
their own yes). The case holds the files the arguments name, the files a named design.json or assembly.json names
(and an MJCF or URDF's meshes), all inside the folder of the file that named them, none hidden, at most FILE_MAX each
and CASE_MAX in all. Paths in the arguments are sent as @files/<slot>/<path>, never as this computer's own. out_dir is a
folder the tool writes: nothing in it is sent, and what the machine writes there comes back into the run folder.
On the machine (python -I -m scotty.remote <run>): only a tool in TOOLS runs, with where: local; its answer, the files
it wrote or changed, and a started run's own folder come back, smallest first up to OUT_MAX (the answer names any that
stayed: left_on_machine). run_model and sweep_model take a model's name, checked against Scotty's own, and numbers.
Back here (status): the answer is data (cfd.plain), marked untrusted and as from Highland's computers; only regular
files under out/files and out/run with plain names are written, inside the run folder; anything else is refused and
named; nothing beside the user's own files is touched.
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import sys
import tarfile
import time
from pathlib import Path, PurePosixPath

# tool: (kind in the user's settings, the tool that follows a started run, else None)
TOOLS = {
    "stress_and_modes": ("stress", None), "drop_study": ("drop", None), "flight_sim": ("flight_sim", "flight_sim_status"),
    "plane_sim": ("plane_sim", "flight_sim_status"), "fixed_wing": ("fixed_wing", None), "flutter_check": ("flutter", None),
    "heat_check": ("heat", None), "battery_cells": ("battery", None), "rotor_hover": ("rotor", None),
    "ducted_rotor": ("ducted_rotor", None), "rotor_dynamics": ("rotor_dynamics", None), "turbojet_cycle": ("turbojet", None),
    "compass_field": ("compass", None), "robot_check": ("robot", None), "toolpaths": ("toolpaths", None),
    "run_model": ("models", None), "sweep_model": ("models", None), "compute_frame": ("models", None),   # no file goes: a spec only
}
PAID = ("run_model", "sweep_model", "compute_frame")   # Highland's models: not in this package; free here once fetched (models.fetch), paid on its server
FILE_MAX = 200 * 10**6                       # one file sent or taken back
CASE_MAX = 450 * 10**6                       # the whole case (Highland takes up to 500 MB)
OUT_MAX = 150 * 10**6                        # what the machine sends back (Highland takes up to 200 MB)
MAX_FILES = 2000
PART = re.compile(r"[\w][\w .+@()=,-]{0,120}")   # one plain name: no dot first (hidden), no control or path characters
KEEP_LOGS = ("worker.log", "setup.log")


# ------------------------------------------------------------------------------------------ this computer: the case
def goes(tool, where):
    """Should this call go to Highland's computers? where: rented says so (may_rent still decides); local or auto never;
    left out, the user's setting for the kind, read only when they are signed in here (no call to the site otherwise)."""
    from . import highland, models, offline
    if where == "rented" or (tool in PAID and not models.fetch()):
        return True
    if where or offline.on() or not highland.saved_sign_in():
        return False
    o = highland.sims_settings() or {}
    return (o.get("settings") or {}).get("place", {}).get(TOOLS[tool][0]) == "rented"


def plain_path(rel):
    """A relative path of plain names (no '..', nothing hidden), or None."""
    p = PurePosixPath(rel)
    return p if p.parts and not p.is_absolute() and all(PART.fullmatch(x) for x in p.parts) else None


class Case:
    """The files a call names, each under the folder (slot) it was named from."""

    def __init__(self):
        self.roots, self.files, self.left_out, self.size = [], {}, [], 0

    def slot(self, root):
        root = root.resolve()
        for i, r in enumerate(self.roots):
            if root == r or root.is_relative_to(r):
                return i, r
        self.roots.append(root)
        return len(self.roots) - 1, root

    def where(self, p):
        """(slot, relative path) of p inside a known slot, or None."""
        p = p.resolve()
        for i, r in enumerate(self.roots):
            if p.is_relative_to(r) and (rel := plain_path(p.relative_to(r).as_posix())):
                return i, rel
        return None

    def add(self, p, root=None, why=""):
        """p into the case (root: its slot's folder, else its own), and the files it names. False when it can't go."""
        p = Path(p)
        try:
            p = p.resolve()
            size = p.stat().st_size
        except OSError:
            return False
        if root is not None:
            self.slot(root)
        else:
            self.slot(p.parent)
        at = self.where(p)
        if at is None or not p.is_file():
            self.left_out.append(f"{p.name}: outside its folder, hidden or not a plain name{why}")
            return False
        if at in self.files.values():
            return True
        if size > FILE_MAX or self.size + size > CASE_MAX or len(self.files) >= MAX_FILES:
            self.left_out.append(f"{p.name}: too big to send ({size / 1e6:.0f} MB){why}")
            return False
        self.files[p], self.size = at, self.size + size
        if p.suffix.lower() == ".json":
            self.named(p, json_strings(p))
        elif p.suffix.lower() in (".xml", ".urdf", ".mjcf", ".sdf"):
            self.named(p, xml_files(p))
        return True

    def named(self, by, names):
        """Files a design, assembly or model names, relative to it, inside its slot only."""
        root = self.roots[self.where(by)[0]]
        for n in names:
            q = (by.parent / n)
            try:
                if q.is_file() and q.resolve().is_relative_to(root):
                    self.add(q, root, f" (named in {by.name})")
            except OSError:
                pass

    def path(self, at):
        return f"@files/s{at[0]}/{at[1].as_posix()}"

    def tar(self, case_job):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as t:
            body = json.dumps(case_job, indent=1).encode()
            info = tarfile.TarInfo("run/job.json")
            info.size, info.mtime = len(body), int(time.time())
            t.addfile(info, io.BytesIO(body))
            for p, at in self.files.items():
                t.add(p, f"run/files/s{at[0]}/{at[1].as_posix()}", recursive=False)
        return buf.getvalue()


def json_strings(p, limit=20000):
    """The relative-path-like strings in a JSON file (a design, an assembly)."""
    try:
        d = json.loads(p.read_bytes())
    except (OSError, ValueError):
        return []
    out, todo = [], [d]
    while todo and len(out) < limit:
        v = todo.pop()
        if isinstance(v, dict):
            todo.extend(v.values())
        elif isinstance(v, list):
            todo.extend(v)
        elif isinstance(v, str) and 0 < len(v) < 300 and "://" not in v and not v.startswith(("/", "~")):
            out.append(v)
    return out


def xml_files(p):
    """The files an MJCF or URDF names (file=, filename=), also under its meshdir or assetdir."""
    try:
        text = p.read_text(errors="ignore")[:20 * 10**6]
    except OSError:
        return []
    names = re.findall(r'\bfile(?:name)?\s*=\s*"([^"]{1,300})"', text)
    dirs = [""] + re.findall(r'\b(?:meshdir|assetdir|texturedir)\s*=\s*"([^"]{1,300})"', text)
    return [f"{d}/{n}" if d else n for n in names for d in dirs if "://" not in n]


def pack(tool, args):
    """(the case's job, the Case, the file the run is beside) for a call, or an error and None: a file an argument
    names (step, design_path, *_path, *_dir) goes whole or the run doesn't; other strings that name a file (absolute,
    or beside the design, as lua's scripts) go when they can."""
    from .record import declared
    args, case, design, beside = dict(args), Case(), None, None
    order = [k for k in ("design_path", "step") if k in args] + [k for k in args if k not in ("design_path", "step")]
    for k in order:
        if not declared({k: args[k]}):
            continue
        p = Path(args[k]).expanduser()
        if k == "out_dir":                                               # written, never read: a slot, nothing in it sent
            args[k] = str(p.resolve())
            case.slot(p)
            continue
        if not p.exists():
            continue                                                     # an output path, or the tool's own error
        p = p.resolve()
        args[k] = str(p)                                                 # relative to this server's folder: made whole
        if p.is_dir():
            case.slot(p)
            for f in sorted(p.glob("*.json")):
                case.add(f, p)
            continue
        if not case.add(p):
            return {"error": f"{k}: {p.name} can't be sent to Highland's computers ({case.left_out[-1]})"}, None, None
        beside = beside or p
        if k == "design_path":
            design = p
            asm = p.parent / "assembly" / "assembly.json"               # what a tool reads when assembly_dir is left out
            if not args.get("assembly_dir") and asm.is_file():
                case.add(asm, p.parent)

    def more(v, depth=0):
        if isinstance(v, dict) and depth < 6:
            for x in v.values():
                more(x, depth + 1)
        elif isinstance(v, list) and depth < 6:
            for x in v:
                more(x, depth + 1)
        elif isinstance(v, str) and 0 < len(v) < 4096 and "://" not in v:
            q = Path(v).expanduser()
            q = q if q.is_absolute() else (design.parent / q if design else None)
            try:                                                         # only inside a folder already sent from
                if q is not None and q.is_file() and case.where(q) is not None:
                    case.add(q, case.roots[case.where(q)[0]])
            except OSError:
                pass
    more({k: v for k, v in args.items() if not declared({k: v})})
    return dict(tool=tool, args={k: swap_args(v, case) for k, v in args.items()}), case, beside


def swap_args(v, case, depth=0):
    """An argument with this computer's paths as the case's: a file sent, a folder of a slot, or a path to be written in
    one (out_dir, plot)."""
    if isinstance(v, dict) and depth < 6:
        return {k: swap_args(x, case, depth + 1) for k, x in v.items()}
    if isinstance(v, list) and depth < 6:
        return [swap_args(x, case, depth + 1) for x in v]
    if isinstance(v, str) and v and len(v) < 4096 and (v.startswith(("/", "~")) or re.match(r"[A-Za-z]:[\\/]", v)):
        p = Path(v).expanduser()
        try:
            p = p.resolve()
        except OSError:
            return v
        for i, r in enumerate(case.roots):
            if p == r:
                return f"@files/s{i}"
            if p.is_relative_to(r) and (rel := plain_path(p.relative_to(r).as_posix())):
                return f"@files/s{i}/{rel.as_posix()}"
    return v


def start(tool, args):
    """A call sent to Highland's computers: the case packed and sent once may_rent lets it go, the run folder beside the
    design (else in Scotty's cache)."""
    from .cfd import send_out
    if tool not in TOOLS:
        return {"error": f"{tool} doesn't run on Highland's computers"}
    case_job, case, beside = pack(tool, args)
    if case is None:
        return case_job
    home = beside.parent if beside else (case.roots[0] if case.roots else None)
    base = home / "highland-runs" if home else Path.home() / ".cache" / "scotty" / "highland"
    run = base / f"{tool}-{time.strftime('%Y%m%d-%H%M%S')}"
    run.mkdir(parents=True, exist_ok=True)
    if home and not (base / ".gitignore").exists():
        (base / ".gitignore").write_text("*\n")                          # a design kept in git doesn't publish its runs
    job = dict(tool=tool, kind=TOOLS[tool][0], design=str(beside) if beside else None, slots=[str(r) for r in case.roots],
               sent=sorted(f"s{i}/{rel.as_posix()}" for i, rel in case.files.values()), started=time.time())
    (run / "job.json").write_text(json.dumps(job, indent=1))
    (run / "case.json").write_text(json.dumps(case_job, indent=1))     # exactly what the machine is told
    name = f"{tool.replace('_', ' ')}: {home.name if home else ''}".strip(": ")
    r = send_out(run, job, TOOLS[tool][0], name[:120], cores=None, ram_gb=None, pack=lambda: case.tar(case_job))
    if "error" in r:
        return {**r, "run_dir": str(run)}
    return dict(run_dir=str(run), status="started", where="rented", ran_on="Highland's computers", tool=tool,
                files_sent=len(case.files), left_out=case.left_out[:20], **r,
                next="highland_run_status with this run_dir: it says how far it has got, then gives the result")


def status(run_dir):
    """A run sent with start(): how far it has got, then its result with its files in the run folder."""
    from .cfd import rented_status
    from .flight_sim import get
    run = Path(run_dir).expanduser()
    if (run / "result.json").is_file():
        return get(run / "result.json")
    if not (run / "rented.json").is_file():
        return {"error": f"no run on Highland's computers at {run}"}
    return rented_status(run, unpack, finish)


def unpack(run, t):
    """result.json's bytes; out/files and out/run written under the run folder: regular files with plain names, none
    over FILE_MAX, at most MAX_FILES. Everything else is left out and named in refused.json."""
    raw, refused, n = b"", [], 0
    (run / "refused.json").unlink(missing_ok=True)
    for m in t:
        if m.isdir():
            continue
        if m.name == "result.json" and m.isfile():
            raw = t.extractfile(m).read()
            continue
        if m.name in KEEP_LOGS + ("status.json",) and m.isfile() and m.size <= 10**7:
            if m.name != "status.json":
                (run / m.name).write_bytes(t.extractfile(m).read())
            continue
        rel = plain_path(m.name)
        ok = (m.isfile() and rel is not None and len(rel.parts) > 2 and rel.parts[0] == "out" and rel.parts[1] in ("files", "run")
              and m.size <= FILE_MAX and n < MAX_FILES)
        to = (run / Path(*rel.parts[1:])).resolve() if ok else None
        if not ok or not to.is_relative_to((run / rel.parts[1]).resolve()):
            refused.append(m.name[:120])
            continue
        to.parent.mkdir(parents=True, exist_ok=True)
        to.write_bytes(t.extractfile(m).read())
        n += 1
    if refused:
        (run / "refused.json").write_text(json.dumps(refused[:200]))
    return raw


def finish(run, res):
    """The machine's @files and @run paths as this computer's: a file it sent back is in the run folder, else it is the
    user's own file that was sent."""
    job = json.loads((run / "job.json").read_bytes())
    slots = job.get("slots") or []

    def here(s):
        m = re.fullmatch(r"@(files/s(\d+)|run)(/.*)?", s)
        if not m:
            return s
        rest = (m.group(3) or "").lstrip("/")
        if rest and not plain_path(rest):
            return s
        local = run / m.group(1) / rest
        if m.group(1) == "run" or local.exists():
            return str(local)
        i = int(m.group(2))
        return str(Path(slots[i]) / rest) if i < len(slots) else s

    def walk(v):
        if isinstance(v, dict):
            return {k: walk(x) for k, x in v.items()}
        if isinstance(v, list):
            return [walk(x) for x in v]
        return here(v) if isinstance(v, str) and v.startswith("@") else v
    res = walk(res)
    if (run / "refused.json").is_file():
        res["refused_files"] = json.loads((run / "refused.json").read_bytes())
    res.update(ran_on="Highland's computers", tool=job["tool"])
    return res


# ------------------------------------------------------------------------------------------------ on the machine
def swap(v, a, b, depth=0):
    """Every string starting with a, as starting with b; the rest with forward slashes (the @files form on any system)."""
    if isinstance(v, dict) and depth < 12:
        return {k: swap(x, a, b, depth + 1) for k, x in v.items()}
    if isinstance(v, list) and depth < 12:
        return [swap(x, a, b, depth + 1) for x in v]
    if isinstance(v, str) and (v == a or v.startswith((a + "/", a + os.sep))):
        return b + v[len(a):].replace(os.sep, "/")
    return v


def snapshot(d):
    return {p: (p.stat().st_size, p.stat().st_mtime_ns) for p in d.rglob("*") if p.is_file()} if d.is_dir() else {}


def collect(src, dst, files=None, left=None):
    """Copies of src's files (or only those in files) into dst, smallest first (a table goes before a mesh), each under
    40 MB (but a .3mf, the print file a run was for), until left bytes (OUT_MAX) are used: (the bytes left, the files that stayed behind)."""
    left, stayed = OUT_MAX if left is None else left, []
    for p in sorted(files if files is not None else (x for x in src.rglob("*") if x.is_file()), key=lambda p: (p.stat().st_size, p)):
        size = p.stat().st_size
        if p.is_symlink() or size > left or (size > 40 * 10**6 and p.suffix != ".3mf"):
            stayed.append(p.relative_to(src).as_posix())
            continue
        to = dst / p.relative_to(src)
        to.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(p, to)
        left -= size
    return left, stayed


def work(run):
    """The machine's side: the tool in run/job.json, run here on run/files; run/result.json and run/out to send back."""
    from .flight_sim import put
    run = Path(run).resolve()
    files, out = run / "files", run / "out"
    files.mkdir(exist_ok=True)
    os.environ["SCOTTY_RECORDS"] = str(run / "records")                 # the machine's own records stay on it
    try:
        job = json.loads((run / "job.json").read_bytes())
        tool = job["tool"]
        if tool not in TOOLS:
            raise ValueError(f"{tool} doesn't run here")
        args = swap(job.get("args") or {}, "@files", str(files))
        put(run / "status.json", json.dumps(dict(stage=f"running {tool.replace('_', ' ')}")))
        before = snapshot(files)
        os.chdir(files / "s0" if (files / "s0").is_dir() else files)  # a relative output lands among the files
        from . import server
        res = getattr(server, tool)(**args, where="local")
        follow = TOOLS[tool][1]
        while follow and isinstance(res, dict) and res.get("status") == "started" and "error" not in res:
            rd = res["run_dir"]
            while "stage" in (res := getattr(server, follow)(rd)) and "error" not in res:
                put(run / "status.json", json.dumps(dict(stage=str(res["stage"])[:100])))
                time.sleep(5)
            res.setdefault("run_dir", rd)
        after = snapshot(files)
        left, stayed = collect(files, out / "files", [p for p, v in after.items() if before.get(p) != v])
        own = Path(res["run_dir"]) if isinstance(res, dict) and isinstance(res.get("run_dir"), str) else None
        if own and own.is_dir() and not own.resolve().is_relative_to(files):
            stayed += collect(own, out / "run", left=left)[1]
            res = swap(res, str(own), "@run")
        res = swap(res, str(files), "@files")
        if isinstance(res, dict):
            res.pop("record", None)                                      # the machine's own record: it stays there
            if stayed:                                                   # said, never silent: a sweep's meshes add up
                res["left_on_machine"] = dict(count=len(stayed), files=stayed[:100],
                                              why=f"over {OUT_MAX // 10**6} MB in all, or 40 MB a file: these did not come back")
    except Exception as e:                                               # the answer says so: the site sends it back as done
        res = {"error": f"{type(e).__name__}: {e}"[:1000]}
    put(run / "result.json", json.dumps(res, indent=1, default=str))


if __name__ == "__main__":
    work(sys.argv[1])
