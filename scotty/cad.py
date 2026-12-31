"""Make and edit CAD from a build123d script, and draw a part for the machinist.

build(): the agent writes a build123d script that sets `parts = {id: shape}` (it may read `params`, a dict of the
values to change); it runs here, on this computer, in a separate process with a time limit, cwd and TMPDIR in the
output folder, a bare environment, and a guard (a Python audit hook) that refuses sockets, starting programs, ctypes
and writes outside the output folder. The OS holds the same (no network, writes only in the output folder) with
sandbox-exec on macOS and with Landlock and seccomp on Linux (fence.py), where RLIMIT_AS also caps memory. Each part
goes to cad/<id>.step and stl/<id>.stl, and into design.json (mass from its volume and material's density).

draw(): a part's STEP onto an A3 sheet, third angle: front, top, right (hidden lines dashed, OpenCascade's hidden line
removal through build123d's Drawing) and an iso view; overall sizes, hole callouts, datum features A, B, C on the
largest flat faces, flatness on A and position on each hole pattern (basic dimensions locating the holes from the part's
edges), and a title block. SVG, PDF and PNG.

Both run in a Python of their own (~/.cache/scotty/cad, made once with uv: build123d and matplotlib, pinned), JSON in
on stdin, JSON out on the last line of stdout.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PKGS = ["build123d==0.14.0", "matplotlib==3.11.2", "fast-simplification==0.2.0"]   # the last thins a field part's mesh
PY = "3.12"
ENV = Path(os.environ.get("SCOTTY_CAD_ENV") or Path.home() / ".cache" / "scotty" / "cad")
GENERAL = "ISO 2768-mK"


def python() -> Path:
    """The CAD Python, made the first time (needs the network once)."""
    want = " ".join([PY, *PKGS])
    # Another Scotty here (an older one in another app) may want other packages: its environment, maybe in use, is left
    # as it is and this one gets its own beside it.
    own = ENV.with_name(f"{ENV.name}-{hashlib.sha256(want.encode()).hexdigest()[:8]}")
    for env in (ENV, own):
        py, stamp = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python"), env / "pkgs.txt"
        if py.exists() and stamp.exists() and stamp.read_text() == want:
            return py
        if not env.exists():
            break
    uv = shutil.which("uv")
    if not uv:
        raise RuntimeError("uv is not installed: see https://docs.astral.sh/uv/ (it fetches build123d)")
    from .offline import missing, on
    try:
        subprocess.run([uv, "venv", "--quiet", "--clear", "--python", PY, str(env)], check=True, capture_output=True, text=True,
                       timeout=600, stdin=subprocess.DEVNULL)
        subprocess.run([uv, "pip", "install", "--quiet", "--python", str(py), *PKGS], check=True, capture_output=True, text=True,
                       timeout=1800, stdin=subprocess.DEVNULL)
    except subprocess.CalledProcessError as e:
        said = (e.stderr or "").strip()[-800:] or f"exit {e.returncode}"
        raise RuntimeError(missing(f"build123d (Python {PY})") if on() else f"uv could not fetch build123d ({said})") from None
    except subprocess.TimeoutExpired:
        raise RuntimeError("uv took over half an hour fetching build123d: is the network slow or down?") from None
    stamp.write_text(want)
    return py


def jail(cmd: list[str], out: Path, tmpfile: bool = False) -> tuple[list[str], str]:
    """The command fenced at the OS level where this computer allows it (writes only in out, which must be there, and no
    network), and what fences it. For anything that runs a script or reads a file from elsewhere. tmpfile: it
    calls C's tmpfile() (fence.py)."""
    out = Path(out).resolve()
    if sys.platform == "darwin" and shutil.which("sandbox-exec"):
        # out goes in as a parameter, never into the profile's text: a quote in a folder name would rewrite the rules
        # and Scotty's own folder (the Highland sign-in) can't be read: the script's output goes to the model
        from .highland import CONFIG
        prof = ('(version 1)(allow default)(deny network*)(deny file-write*)'
                '(allow file-write* (subpath (param "OUT")) (literal "/dev/null") (literal "/dev/dtracehelper"))'
                '(deny file-read* (subpath (param "KEYS")))')
        return ["sandbox-exec", "-D", f"OUT={out}", "-D", f"KEYS={CONFIG.expanduser().resolve()}", "-p", prof, *cmd], \
            "sandbox-exec (no network, writes only in out_dir, Scotty's sign-in unreadable)"
    if sys.platform.startswith("linux"):
        from . import fence
        v = fence.abi()
        where = "out_dir, or to a file already in /tmp" if tmpfile else "out_dir"
        held = [*(["seccomp (no network)"] if fence.NET else []), *([f"Landlock (writes only in {where})"] if v else [])]
        if held:
            open_ = [*([] if fence.NET else ["the network"]), *([] if v else ["writes (needs kernel 5.13 or later, with Landlock on)"]),
                     *(["emptying a file elsewhere (needs kernel 6.2)"] if v in (1, 2) else [])]
            return [sys.executable, "-I", fence.__file__, *(["--tmpfile"] if tmpfile else []), str(out), "--", *cmd], \
                " + ".join(held) + (f"; NOT held by the OS: {', '.join(open_)}" if open_ else "")
    return cmd, "no OS sandbox here"


def read_with(cmd, timeout, env=None):
    """A program that only reads a CAD file and prints (the Node readers), fenced: its result, as subprocess.run's."""
    with tempfile.TemporaryDirectory() as d:
        return subprocess.run(jail(cmd, Path(d))[0], capture_output=True, text=True, timeout=timeout, env=env, stdin=subprocess.DEVNULL)


def threads():
    return min(4, int(os.environ.get("SCOTTY_CORES") or os.cpu_count() or 1))        # a sweep's worker gets its share




def stuck(err: str) -> str:
    """faulthandler's timeout dump as ': at file:line < file:line ...', deepest first; '' when none."""
    at = re.findall(r'File "([^"]+)", line (\d+)', err.split("Timeout (")[-1]) if "Timeout (" in err else []
    return ": at " + " < ".join(f"{Path(f).name}:{n}" for f, n in at[:8]) if at else ""


PART_ID = r"\w[\w.-]{0,99}"                     # it names files: cad/<id>.step
PRINT_MAX = 50 << 20                              # what a script may print before it is stopped


def child(job: dict, out: Path, timeout_s: float) -> dict:
    from .cfd import stop
    cmd = [str(python()), "-I", "-B", __file__]
    out.mkdir(parents=True, exist_ok=True)
    cmd, how = jail(cmd, out)
    if job["do"] == "build":
        how += " + audit hook (sockets, programs and writes outside out_dir refused in Python: for mistakes, not a sandbox)"
    tmp = Path(tempfile.mkdtemp(prefix=".scotty-tmp-", dir=out))   # its own, never a .tmp the user already keeps there
    env = {"PATH": os.environ.get("PATH", ""), "TMPDIR": str(tmp), "TEMP": str(tmp), "TMP": str(tmp),
           "MPLCONFIGDIR": str(tmp), "HOME": str(tmp)}         # the user's keys and tokens stay out of it
    # one part needs few threads; one per core of a 128-core rented host, each with its own malloc arena, meets RLIMIT_AS
    env.update(dict.fromkeys(("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"), str(threads())), MALLOC_ARENA_MAX="2")
    job = dict(job, dump_s=max(1.0, timeout_s - 2))           # the child prints where it is just before it is stopped
    if os.name == "nt":
        env["SYSTEMROOT"] = os.environ.get("SYSTEMROOT", "")
        env["USERPROFILE"] = str(tmp)                          # Path.home() there reads this, not HOME
    # what it prints goes to files, capped, and only the last MB is read: printing forever can't fill memory or the disk
    with tempfile.TemporaryFile() as fo, tempfile.TemporaryFile() as fe:
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=fo, stderr=fe, text=True, cwd=out,
                             env=env, start_new_session=os.name != "nt")
        end = time.monotonic() + timeout_s
        try:
            try:
                p.stdin.write(json.dumps(job))
                p.stdin.close()
            except OSError:                                # it stopped before reading: what it printed says why
                pass
            while p.poll() is None:
                late = time.monotonic() > end
                if late or os.fstat(fo.fileno()).st_size + os.fstat(fe.fileno()).st_size > PRINT_MAX:
                    stop(p)                                # the whole group, anything it started too
                    p.wait()
                    return {"error": f"the script ran past {timeout_s:g} s and was stopped (timeout_s){stuck(_tail(fe))}"
                            if late else f"the script printed over {PRINT_MAX >> 20} MB and was stopped", "sandbox": how}
                time.sleep(0.05)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        so, se = _tail(fo), _tail(fe)
    lines = so.strip().splitlines()
    if not lines or not lines[-1].startswith("{"):
        return {"error": (se or so).strip()[-2000:] or f"the build stopped (exit {p.returncode})", "sandbox": how}
    res = json.loads(lines[-1])
    if len(lines) > 1:
        res["printed"] = "\n".join(lines[:-1])[-2000:]
    return dict(res, sandbox=how)


def _tail(f, n=1 << 20) -> str:
    f.seek(max(0, f.seek(0, 2) - n))
    return f.read().decode("utf-8", "replace")


def name_materials(step: Path, mats: dict) -> int:
    """Write each part's material into a STEP file, as the 'material property' of its product (the AP214 form CAD
    programs read): mats is {product name: (material name, density g/cm3)}. Returns how many products it marked."""
    t = step.read_text(encoding="latin-1")
    ctx = re.search(r"#(\d+)\s*=\s*\(\s*GEOMETRIC_REPRESENTATION_CONTEXT", t)
    name = {m[1]: m[2].replace("''", "'") for m in re.finditer(r"#(\d+)\s*=\s*PRODUCT\s*\(\s*'((?:[^']|'')*)'", t)}
    of = {m[1]: m[2] for m in re.finditer(r"#(\d+)\s*=\s*PRODUCT_DEFINITION_FORMATION\w*\s*\(\s*'[^']*'\s*,\s*'[^']*'\s*,\s*#(\d+)", t)}
    n, add = max(map(int, re.findall(r"^#(\d+)", t, re.M)), default=0), []
    for m in re.finditer(r"#(\d+)\s*=\s*PRODUCT_DEFINITION\s*\(\s*'[^']*'\s*,\s*'[^']*'\s*,\s*#(\d+)", t):
        mat = mats.get(name.get(of.get(m[2])))
        if not (mat and ctx):
            continue
        q = "'" + mat[0].replace("'", "''") + "'"
        add += [f"#{n + 1} = PROPERTY_DEFINITION('material property','material name',#{m[1]});",
                f"#{n + 2} = PROPERTY_DEFINITION_REPRESENTATION(#{n + 1},#{n + 3});",
                f"#{n + 3} = REPRESENTATION('material name',(#{n + 4}),#{ctx[1]});",
                f"#{n + 4} = DESCRIPTIVE_REPRESENTATION_ITEM({q},'');",
                f"#{n + 5} = PROPERTY_DEFINITION('material property','density',#{m[1]});",
                f"#{n + 6} = PROPERTY_DEFINITION_REPRESENTATION(#{n + 5},#{n + 7});",
                f"#{n + 7} = REPRESENTATION('density',(#{n + 8}),#{ctx[1]});",
                f"#{n + 8} = MEASURE_REPRESENTATION_ITEM('density',POSITIVE_RATIO_MEASURE({mat[1]:.6g}),#{n + 9});",
                f"#{n + 9} = DERIVED_UNIT((#{n + 10},#{n + 12}));",                       # g/cm3
                f"#{n + 10} = DERIVED_UNIT_ELEMENT(#{n + 11},1.);",
                f"#{n + 11} = ( MASS_UNIT() NAMED_UNIT(*) SI_UNIT($,.GRAM.) );",
                f"#{n + 12} = DERIVED_UNIT_ELEMENT(#{n + 13},-3.);",
                f"#{n + 13} = ( LENGTH_UNIT() NAMED_UNIT(*) SI_UNIT(.CENTI.,.METRE.) );"]
        n += 13
    if add:
        at = t.rindex("ENDSEC;")
        step.write_text(t[:at] + "\n".join(add) + "\n" + t[at:], encoding="latin-1")
    return len(add) // 13


def build(script_path: str, out_dir: str = "", params: dict | None = None, material=None, timeout_s: float = 120,
          memory_mb: int = 4096) -> dict:
    from .step_import import density
    script = Path(script_path).expanduser().resolve()
    if not script.is_file():
        return {"error": f"no script at {script}"}
    out = Path(out_dir).expanduser().resolve() if out_dir else script.parent / script.stem
    home = Path.home().resolve()
    inside = out.relative_to(home).parts if out.is_relative_to(home) else None
    # the script may write anywhere in out_dir: never the home folder, a folder above it, or one of its settings folders
    # (~/.ssh, ~/.config, ~/Library), where a file written is a program run at the next login
    if home.is_relative_to(out) or (inside and (inside[0].startswith(".") or inside[0] == "Library") and inside[:2] != (".cache", "scotty")):
        return {"error": f"out_dir {out} is the home folder or a settings folder: name a folder of the project"}
    out.mkdir(parents=True, exist_ok=True)
    out = out.resolve()
    mats = material if isinstance(material, dict) else {"*": material} if material not in (None, "") else {}
    if bad := next((d for d in map(density, mats.values()) if isinstance(d, str)), None):
        return {"error": bad}
    try:
        res = child(dict(do="build", script=str(script), out=str(out), params=params or {}, memory_mb=memory_mb,
                         whole=f"{script.stem}.step"), out, timeout_s)
    except RuntimeError as e:                              # python() says what went wrong
        return {"error": f"the CAD Python could not be made: {e}"}
    if "error" in res:
        return res
    for s in res.get("parts") or []:                       # the script owns the child, so it could print this line itself
        if not (isinstance(s, dict) and isinstance(s.get("id"), str) and re.fullmatch(PART_ID, s["id"]) and all(
                isinstance(s.get(k), str) and (out / s[k]).resolve().is_relative_to(out) for k in ("step", "stl"))):
            return {"error": f"the build returned a part that breaks the rules: {json.dumps(s)[:300]} (ids are letters, "
                             "digits, _ . - and its files stay in out_dir)", "sandbox": res.get("sandbox")}
    dj = out / "design.json"
    design = json.loads(dj.read_bytes()) if dj.exists() else dict(name=script.stem, parts=[])
    have = {p["id"]: p for p in design.setdefault("parts", [])}
    notes, named = [], {}                                  # named: what each part's STEP file says it is made of
    for s in res["parts"]:
        p = have.get(s["id"])
        if p is None:
            p = have[s["id"]] = dict(id=s["id"], kind="made")
            design["parts"].append(p)
        key = next((k for k in (s["id"], "*") if k in mats), None)
        m = mats[key] if key else p.get("material")
        p.update(mesh=s["stl"], volume_mm3=s["volume_mm3"], script=str(script), params=params or {})
        if s["step"]:
            p["cad"] = s["step"]
        else:
            p.pop("cad", None)
        if s.get("form") == "mesh":                        # a field part (scotty/fields.py): the mesh is the part
            p.update(form="mesh", mesh_3mf=s["mesh_3mf"])
        else:
            p.pop("form", None), p.pop("mesh_3mf", None)
        if isinstance(m, str):
            p["material"] = m
        d = density(m) if m is not None else "no material"
        if isinstance(d, str):
            notes.append(f"{s['id']}: no mass ({d})")
        else:
            p["mass_g"] = s["mass_g"] = round(s["volume_mm3"] * d * 1e-6, 3)     # kg/m3 = 1e-6 g/mm3
            if m is not None and not isinstance(m, str):
                p["density_kg_m3"] = d
            if isinstance(m, str):
                named[s["id"]] = (m, d * 1e-3)
                if s["step"]:
                    name_materials(out / s["step"], {s["id"]: named[s["id"]]})
    if res.pop("whole", None):                             # every part the script made, in one file, named the same way
        name_materials(out / f"{script.stem}.step", named)
        design["cad"] = res["whole"] = f"{script.stem}.step"
    dj.write_text(json.dumps(design, indent=1))
    meshes = [s for s in res["parts"] if s.get("form") == "mesh"]
    if meshes:
        notes.append("a field part is a mesh: print the 3MF (or the STL, the same triangles)")
    if any(s["step"] for s in meshes):
        notes.append("its STEP is the outside only, solid where the lattice and channels are: for make_drawing and for fitting "
                     "it in an assembly, not for printing, stress, heat or weight")
    if any(not s["step"] for s in meshes):
        notes.append("a field part with no outside solid has no STEP file: make_drawing and the STEP tools do not take it")
    notes.append("next: make_drawing for each made part; to change a size, run build_cad again with params")
    return dict(res, design=str(dj), out_dir=str(out), notes=res.get("notes", []) + notes)


def draw(step: str, design_path: str = "", part: str = "", out_dir: str = "", timeout_s: float = 300) -> dict:
    step_p = Path(step).expanduser().resolve()
    if not step_p.is_file():
        return {"error": f"no STEP at {step_p}"}
    pid = part or step_p.stem
    d, p = {}, {}
    if design_path:
        dp = Path(design_path).expanduser()
        if not dp.is_file():
            return {"error": f"no design at {dp}"}
        d = json.loads(dp.read_bytes())
        p = next((x for x in d.get("parts", []) if x.get("id") == pid), {})
    tol = p.get("tolerance_class") or d.get("requirements", {}).get("tolerance_class") or GENERAL
    stack = [x["tol"] for s in d.get("stacks", []) for x in s.get("dims", []) if x.get("part") == pid and x.get("tol")]
    out = Path(out_dir).expanduser().resolve() if out_dir else step_p.parent.parent / "drawings"
    out.mkdir(parents=True, exist_ok=True)
    job = dict(do="draw", step=str(step_p), out=str(out), part=pid, name=p.get("name") or pid,
               material=p.get("material") or "(material not given)", mass_g=p.get("mass_g"), tolerance_class=tol,
               stack_tol=min(stack) if stack else None, design=d.get("name", ""),
               mesh=Path(p["mesh_3mf"]).name if p.get("form") == "mesh" and p.get("mesh_3mf") else "")
    try:
        return child(job, out, timeout_s)
    except RuntimeError as e:                              # python() says what went wrong
        return {"error": f"the CAD Python could not be made: {e}"}


# ---------------------------------------------------------------------------- below: run in the CAD Python only
def done(res):
    sys.stdout.write("\n" + json.dumps(res) + "\n")
    sys.stdout.flush()
    os._exit(0)                                          # no atexit or OCP teardown can print after it


def guard(out: str):
    """Refuse, from here on, what the script has no business doing. Audit hooks can't be removed once added; they
    are a fence for mistakes and stray code, not for code written to escape (the OS sandbox is that, where there is
    one): a script can still find a way, through OpenCascade's own writers for one."""
    real, decode, sep, null = os.path.realpath, os.fsdecode, os.sep, os.devnull   # its own: a script can replace os's
    out = real(out)

    def inside(p) -> bool:
        try:
            r = real(decode(p))
        except (TypeError, ValueError):
            return False
        return r == out or r.startswith(out + sep) or r == null

    writes = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC
    paths = {"os.remove", "os.rmdir", "os.mkdir", "os.truncate", "os.chmod", "os.chown", "os.utime", "shutil.rmtree",
             "os.symlink", "os.link", "os.rename", "shutil.copyfile", "shutil.move"}
    banned = ("socket.", "subprocess.", "os.system", "os.exec", "os.posix_spawn", "os.spawn", "os.fork", "os.forkpty",
              "os.kill", "ctypes.", "pty.", "webbrowser.", "urllib.Request", "http.client.connect",
              "gc.get_")                                 # how a script would reach into this hook and rewrite it

    def hook(ev, args):
        if ev == "open":
            f, mode, flags = args
            if isinstance(f, (str, bytes, os.PathLike)) and ((isinstance(mode, str) and any(c in mode for c in "wax+"))
                                                             or (flags or 0) & writes) and not inside(f):
                raise PermissionError(f"build_cad: writing {os.fsdecode(f)} is outside the output folder")
        elif ev in paths:
            for a in args[:2]:
                if isinstance(a, (str, bytes, os.PathLike)) and not inside(a):
                    raise PermissionError(f"build_cad: {ev} on {os.fsdecode(a)} is outside the output folder")
        elif ev.startswith(banned):
            raise PermissionError(f"build_cad: {ev} is not allowed in a CAD script (no network, no programs)")
    sys.addaudithook(hook)


def inside_only(write, out):
    """write(shape, file, ...), refused when the file is outside out."""
    import functools

    @functools.wraps(write)
    def checked(*a, **k):
        for f in [*a, *k.values()]:
            if isinstance(f, (str, bytes, os.PathLike)) and not Path(os.fsdecode(f)).resolve().is_relative_to(os.path.realpath(out)):
                raise PermissionError(f"build_cad: writing {os.fsdecode(f)} is outside the output folder")
        return write(*a, **k)
    return checked


def where(e: BaseException, script: str) -> dict:
    import traceback
    if isinstance(e, SyntaxError) and e.filename == script:
        return dict(line=e.lineno, code=(e.text or "").strip())
    frames = [f for f in traceback.extract_tb(e.__traceback__) if f.filename == script]
    return dict(line=frames[-1].lineno, code=(frames[-1].line or "").strip()) if frames else {}


def run_build(job):
    import build123d as bd
    from OCP.OSD import OSD_ThreadPool
    OSD_ThreadPool.DefaultPool_s(int(os.environ["OMP_NUM_THREADS"]))                # OCCT's own pool is one thread per core unless made first
    out, script = Path(job["out"]), job["script"]
    if sys.platform.startswith("linux"):
        import resource
        mapped = int(open("/proc/self/statm").read().split()[0]) * resource.getpagesize()   # OCP maps a lot already
        cap = mapped + (job["memory_mb"] << 20)
        resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
    import importlib.util
    spec = importlib.util.spec_from_file_location("fields", Path(__file__).with_name("fields.py"))
    fields = sys.modules["fields"] = importlib.util.module_from_spec(spec)   # a script's `import fields`: field parts
    spec.loader.exec_module(fields)
    guard(job["out"])
    # OpenCascade writes its files itself, past Python's audit hook: build123d's exporters check the path first
    for name in [n for n in dir(bd) if n.startswith("export_")]:
        setattr(bd, name, inside_only(getattr(bd, name), job["out"]))
    g = {"__name__": "__main__", "__file__": script, "params": dict(job["params"])}
    try:
        src = open(script, encoding="utf-8").read()
        exec(compile(src, script, "exec"), g)
        parts = g.get("parts")
        if parts is None:
            raise NameError("the script must set parts = {id: shape} (a build123d Part or Solid each, or a fields.Mesh)")
        parts = parts if isinstance(parts, dict) else {"part": parts}
    except BaseException as e:                           # SystemExit and MemoryError too: the caller gets them
        done(dict(error=f"{type(e).__name__}: {e}", **where(e, script)))
    (out / "cad").mkdir(exist_ok=True)
    (out / "stl").mkdir(exist_ok=True)
    res, kids = [], []
    for pid, s in parts.items():
        if not (isinstance(pid, str) and re.fullmatch(PART_ID, pid)):
            done(dict(error=f"part id {pid!r}: letters, digits, _ . - only (it names the part's files)"))
        if isinstance(s, fields.Mesh):                   # a field part: a closed mesh, with no STEP form
            if not (len(s.tris) and s.closed() and s.volume > 0):
                done(dict(error=f"part {pid!r} is not a closed surface with its inside in: check the field it was meshed from"))
            s.write_stl(out / "stl" / f"{pid}.stl")
            (out / "3mf").mkdir(exist_ok=True)
            s.write_3mf(out / "3mf" / f"{pid}.3mf")
            lo, hi = s.box
            step = ""
            if s.outside is not None:                    # the part's outside as a solid: what a STEP can hold of it
                k = getattr(s.outside, "part", s.outside)
                if not isinstance(k, bd.Shape) or not k.solids() or not all(x.is_valid for x in k.solids()):
                    done(dict(error=f"part {pid!r}: its outside is not a valid solid (give a build123d Part or Solid)"))
                k = copy.copy(k)
                k.label = pid
                kids.append(k)
                bd.export_step(k, out / "cad" / f"{pid}.step")
                step = f"cad/{pid}.step"
            res.append(dict(id=pid, step=step, form="mesh", stl=f"stl/{pid}.stl", mesh_3mf=f"3mf/{pid}.3mf",
                            volume_mm3=round(s.volume, 3), triangles=len(s.tris),
                            box_mm=[[round(v, 3) for v in lo], [round(v, 3) for v in hi]],
                            size_mm=[round(v, 3) for v in hi - lo]))
            continue
        s = getattr(s, "part", s)                        # a BuildPart context
        if not isinstance(s, bd.Shape) or not s.solids():
            done(dict(error=f"part {pid!r} is not a solid (a {type(s).__name__}): give a build123d Part or Solid"))
        if not all(x.is_valid for x in s.solids()):
            done(dict(error=f"part {pid!r} is not a valid solid (OpenCascade): check its booleans and fillets"))
        if len(s.solids()) > 1:
            res.append(dict(note=f"part {pid!r} holds {len(s.solids())} separate solids"))
        k = copy.copy(s)                                 # the script's own shape keeps its label
        k.label = pid                                    # the file names its product after the part
        kids.append(k)
        bd.export_step(k, out / "cad" / f"{pid}.step")
        bd.export_stl(s, out / "stl" / f"{pid}.stl", tolerance=0.01, angular_tolerance=0.1)
        b = s.bounding_box()
        res.append(dict(id=pid, step=f"cad/{pid}.step", stl=f"stl/{pid}.stl", volume_mm3=round(s.volume, 3),
                        box_mm=[[round(v, 3) for v in b.min], [round(v, 3) for v in b.max]],
                        size_mm=[round(v, 3) for v in b.size]))
    if len(kids) > 1:                                    # and the parts together, where they sit, each under its name
        bd.export_step(bd.Compound(label=Path(job["whole"]).stem, children=kids), out / job["whole"])
    facts = g.get("facts")                               # what the script measured on its own shapes, for a model's checks
    try:
        facts = json.loads(json.dumps(facts)) if isinstance(facts, dict) else None
    except (TypeError, ValueError):
        facts = None
    done(dict(parts=[r for r in res if "id" in r], notes=[r["note"] for r in res if "note" in r],
              params=job["params"], whole=len(kids) > 1, **({"facts": facts} if facts else {})))


# ISO 2768-1 linear (±) and ISO 2768-2 straightness and flatness, by the size's range
LIN_TO = (3, 6, 30, 120, 400, 1000, 2000, 4000)
LIN = {"f": (.05, .05, .1, .15, .2, .3, .5, .5), "m": (.1, .1, .2, .3, .5, .8, 1.2, 2),
       "c": (.2, .3, .5, .8, 1.2, 2, 3, 4), "v": (.5, .5, 1, 1.5, 2.5, 4, 6, 8)}
FLAT_TO = (10, 30, 100, 300, 1000, 3000)
FLAT = {"H": (.02, .05, .1, .2, .3, .4), "K": (.05, .1, .2, .4, .6, .8), "L": (.1, .2, .4, .8, 1.2, 1.6)}


def general(cls: str, size: float, table, to) -> float:
    import re
    m = re.search(r"2768-?\s*([fmcv])([HKL])?", cls or "")
    row = table[(m.group(1) if table is LIN else (m.group(2) or "K")) if m else ("m" if table is LIN else "K")]
    return next((t for lim, t in zip(to, row) if size <= lim), row[-1])


def holes(s):
    """Full round holes: concave cylindrical faces (facing their axis) grouped by axis and radius, a group split where
    the faces leave a gap along the axis (holes from opposite sides, a pin's two lugs), each with its centre (on its
    axis, at its open end), axis, diameter, depth (None: through)."""
    import math
    from build123d import GeomType, Vector
    groups = {}
    for f in s.faces():
        if f.geom_type != GeomType.CYLINDER:
            continue
        ax = f.axis_of_rotation
        d = Vector(ax.direction).normalized()
        if next(c for c in (d.X, d.Y, d.Z) if abs(c) > 1e-9) < 0:
            d = -d
        o = Vector(ax.position)
        foot = o - d * o.dot(d)
        key = (round(f.radius, 3), *(round(v, 3) for v in (d.X, d.Y, d.Z)), *(round(v, 2) for v in (foot.X, foot.Y, foot.Z)))
        q = f.position_at(0.5, 0.5)
        to_axis = foot + d * (q - foot).dot(d) - q
        if f.normal_at(0.5, 0.5).dot(to_axis) <= 0:
            continue                                     # convex: a boss, a pin or the part's outside
        ts = [(Vector(v) - foot).dot(d) for v in f.vertices()]
        groups.setdefault(key, []).append(dict(r=f.radius, d=d, foot=foot, area=f.area, lo=min(ts), hi=max(ts)))
    runs = []
    for faces in groups.values():
        faces.sort(key=lambda g: g["lo"])
        for i, g in enumerate(faces):
            if i and g["lo"] <= runs[-1]["hi"] + 1e-3:
                runs[-1]["area"] += g["area"]
                runs[-1]["hi"] = max(runs[-1]["hi"], g["hi"])
            else:
                runs.append(g)
    out = []
    for g in runs:
        L = g["hi"] - g["lo"]
        if L <= 1e-6 or g["area"] < 0.95 * 2 * math.pi * g["r"] * L:
            continue                                     # part of a round (a fillet), not a whole bore
        eps = max(0.05, 0.01 * L)
        lo_open = not s.is_inside(g["foot"] + g["d"] * (g["lo"] - eps))
        hi_open = not s.is_inside(g["foot"] + g["d"] * (g["hi"] + eps))
        top = g["hi"] if hi_open else g["lo"]
        c = g["foot"] + g["d"] * top
        out.append(dict(dia=2 * g["r"], axis=(g["d"].X, g["d"].Y, g["d"].Z), at=(c.X, c.Y, c.Z),
                        depth=None if lo_open and hi_open else L))
    return out


def planes(s):
    from build123d import GeomType
    out = []
    for f in s.faces():
        if f.geom_type == GeomType.PLANE:
            n = f.normal_at(f.center())
            out.append(dict(area=f.area, n=(n.X, n.Y, n.Z), c=tuple(f.center()), size=max(f.bounding_box().size)))
    return sorted(out, key=lambda x: -x["area"])


def run_draw(job):
    import math
    import matplotlib
    matplotlib.use("agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Circle, Polygon, Rectangle
    from build123d import Drawing, GeomType, Vector, import_step

    shape = import_step(job["step"])
    solids = shape.solids()
    if not solids:
        done({"error": "the STEP holds no solid"})
    s = solids[0] if len(solids) == 1 else shape
    notes = [] if len(solids) == 1 else [f"the STEP holds {len(solids)} solids: drawn together (assembly drawings are not made yet)"]
    bb = s.bounding_box()
    lo, hi = Vector(bb.min), Vector(bb.max)
    W, D, H = hi.X - lo.X, hi.Y - lo.Y, hi.Z - lo.Z
    cls = job["tolerance_class"]
    lin = general(cls, max(W, D, H), LIN, LIN_TO)
    stack = job.get("stack_tol")
    fmt = lambda x: f"{x:.2f}".rstrip("0").rstrip(".")
    near = lambda a, b: abs(a - b) < 1e-6

    # the views: look from, up; sheet x and y are the model's u = p.x, v = p.y in each
    VIEWS = {"front": ((0, -1, 0), (0, 0, 1)), "top": ((0, 0, 1), (0, 1, 0)), "right": ((1, 0, 0), (0, 0, 1)),
             "iso": ((1, -1, 1), (0, 0, 1))}
    corners = [Vector(x, y, z) for x in (lo.X, hi.X) for y in (lo.Y, hi.Y) for z in (lo.Z, hi.Z)]
    V = {}
    for k, (frm, up) in VIEWS.items():
        d = Vector(frm).normalized()
        x = Vector(up).normalized().cross(d).normalized()
        y = d.cross(x)
        us, vs = [c.dot(x) for c in corners], [c.dot(y) for c in corners]
        V[k] = dict(d=d, x=x, y=y, u0=min(us), v0=min(vs), w=max(us) - min(us), h=max(vs) - min(vs), frm=frm, up=up)

    # datums: the largest flat face, then the largest square to it, then the largest square to both
    datums = []
    for name in "ABC":
        f = next((f for f in planes(s) if all(near(Vector(*f["n"]).dot(Vector(*g["n"])), 0) for g in datums)), None)
        if f:
            datums.append(dict(f, name=name))
    if len(datums) < 3:
        notes.append(f"only {len(datums)} datum faces found (flat faces square to each other): set the rest by hand")
    names = [d["name"] for d in datums]

    # hole patterns (same size, axis and depth), each in the view it shows round in
    pats = {}
    for h in holes(s):
        key = (round(h["dia"], 3), tuple(round(abs(c), 3) for c in h["axis"]), None if h["depth"] is None else round(h["depth"], 2))
        pats.setdefault(key, []).append(h)
    shown = []
    for (dia, axis, depth), group in pats.items():
        k = next((k for k in ("top", "front", "right") if near(abs(V[k]["d"].dot(Vector(*axis))), 1)), None)
        if k is None:
            notes.append(f"{len(group)}× Ø{fmt(dia)} holes on a slanted axis: not called out")
        else:
            shown.append((k, dia, depth, group))

    def spots(k, group):
        v = V[k]
        return (sorted({round(Vector(*h["at"]).dot(v["x"]), 3) for h in group}),
                sorted({round(Vector(*h["at"]).dot(v["y"]), 3) for h in group}))

    MAXD = 6                                             # basic dimensions a pattern gets each way
    nh = {k: 0 for k in V}                               # stacked horizontal dims per view (front: below, top: above)
    nv = {k: 0 for k in V}                               # stacked vertical dims (front, top: left; right: right)
    # baseline sizes: each flat face's step along x, y and z from the datum square to that axis (else the part's
    # lowest face): the overall sizes are the last of each
    steps = {}
    for i, axis in enumerate(("x", "y", "z")):
        e = Vector(*[float(j == i) for j in range(3)])
        dt = next((dt for dt in datums if near(abs(Vector(*dt["n"]).dot(e)), 1)), None)
        o = Vector(*dt["c"]).dot(e) if dt else (lo.X, lo.Y, lo.Z)[i]
        at = {round(Vector(*f["c"]).dot(e), 2) for f in planes(s) if near(abs(Vector(*f["n"]).dot(e)), 1)}
        at |= {round((lo.X, lo.Y, lo.Z)[i], 2), round((hi.X, hi.Y, hi.Z)[i], 2)}
        far = sorted((a for a in at if abs(a - o) > 1e-3), key=lambda a: abs(a - o))
        steps[axis] = (o, far if len(far) <= 8 else far[:7] + far[-1:])      # the farthest always: where the part ends
    nh["front"], nv["front"], nv["top"] = len(steps["x"][1]), len(steps["z"][1]), len(steps["y"][1])
    for k, _, _, group in shown:
        us, vs = spots(k, group)
        nh[k] += min(len(us), MAXD)
        nv[k] += min(len(vs), MAXD)
    callouts_in = {k: sum(1 for x in shown if x[0] == k) for k in V}

    # the sheet: A3 landscape in mm, the title block bottom right, iso in the top right
    SW, SH, M, TB_H = 420, 297, 10, 46
    step = 8
    left = 12 + step * max(nv["front"], nv["top"])
    below = 12 + step * nh["front"]
    above = 12 + step * nh["top"]
    rgt = 12 + step * nv["right"]
    gapx = 45 + 75 * (callouts_in["front"] > 0)
    gapy = 30
    fit = min((SW - 2 * M - left - gapx - rgt) / max(W + D, 1e-6),
              (SH - 2 * M - TB_H - 8 - below - gapy - above) / max(H + D, 1e-6))
    SCALES = (10, 5, 2, 1, 0.5, 0.2, 0.1, 0.05, 0.02, 0.01, 0.005)
    pick = lambda f: next((x for x in SCALES if x <= f), SCALES[-1])
    say = lambda f: f"{f:g}:1" if f >= 1 else f"1:{1 / f:g}"
    sc = pick(fit)
    fx, fy = M + left, M + TB_H + 8 + below
    org = {"front": (fx, fy), "top": (fx, fy + sc * H + gapy), "right": (fx + sc * W + gapx, fy)}
    ix0 = fx + sc * W + (85 if callouts_in["top"] else 25)
    iy0 = fy + sc * H + gapy
    iw, ih = SW - M - 8 - ix0, SH - M - 12 - iy0
    isc = pick(min(sc, iw / max(V["iso"]["w"], 1e-6), ih / max(V["iso"]["h"], 1e-6)))
    org["iso"] = (ix0 + (iw - isc * V["iso"]["w"]) / 2, iy0 + 6 + (ih - isc * V["iso"]["h"]) / 2)
    scl = dict(front=sc, top=sc, right=sc, iso=isc)
    if iw < 40 or ih < 40:
        notes.append("little room left for the iso view: it is small")

    def P(k, p):
        """A model point onto the sheet in view k."""
        v, p = V[k], Vector(*p)
        return org[k][0] + scl[k] * (p.dot(v["x"]) - v["u0"]), org[k][1] + scl[k] * (p.dot(v["y"]) - v["v0"])

    def box_of(k):
        x0, y0 = org[k]
        return x0, y0, x0 + scl[k] * V[k]["w"], y0 + scl[k] * V[k]["h"]

    fig = plt.figure(figsize=(SW / 25.4, SH / 25.4))
    ax = fig.add_axes((0, 0, 1, 1))
    ax.set_xlim(0, SW)
    ax.set_ylim(0, SH)
    ax.set_aspect("equal")
    ax.axis("off")
    PT = 72 / 25.4                                       # points a mm
    THICK, THIN, TXT = 0.5 * PT, 0.25 * PT, 3.5 * PT     # ISO 128 line widths, 3.5 mm lettering
    ax.add_patch(Rectangle((M, M), SW - 2 * M, SH - 2 * M, fill=False, lw=0.7 * PT))
    line = lambda xs, ys, **kw: ax.plot(xs, ys, lw=kw.pop("lw", THIN), color="k", **kw)[0]

    drawn = {}
    for k in VIEWS:
        v, (ox, oy), f = V[k], org[k], scl[k]
        dw = Drawing(s, look_at=(0, 0, 0), look_from=v["frm"], look_up=v["up"], with_hidden=k != "iso")
        drawn[k] = {}
        for kind, edges, style in (("visible", dw.visible_lines, dict(lw=THICK, ls="-")),
                                   ("hidden", dw.hidden_lines, dict(lw=THIN, ls=(0, (3 * PT / THIN, 1.5 * PT / THIN))))):
            n = 0
            for e in edges.edges():
                pts = [e @ 0, e @ 1] if e.geom_type == GeomType.LINE else [e @ (i / 48) for i in range(49)]
                line([ox + f * (q.X - v["u0"]) for q in pts], [oy + f * (q.Y - v["v0"]) for q in pts],
                     solid_capstyle="round", **style).set_gid(f"{kind}-{k}-{n}")
                n += 1
            drawn[k][kind] = n
    t = ax.text(org["iso"][0] + isc * V["iso"]["w"] / 2, org["iso"][1] - 5, f"ISO VIEW  {say(isc)}", ha="center",
                va="top", fontsize=TXT * 0.8, color="0.3")
    t.set_gid("view-iso")

    dims = []

    def arrow(a, b, both=True):
        ax.annotate("", xy=b, xytext=a, arrowprops=dict(arrowstyle=f"{'<' if both else ''}|-|>,head_length=0.9,head_width=0.3"
                                                        if both else "-|>,head_length=0.9,head_width=0.3",
                                                        lw=THIN, color="k", shrinkA=0, shrinkB=0))

    def boxed(t):
        t.set_bbox(dict(boxstyle="square,pad=0.25", fc="w", ec="k", lw=THIN))

    def dim(a, b, at, text, vertical, basic=False):
        """A size between sheet points a and b; its line at x = at (vertical) or y = at; extension lines to it."""
        i = 0 if vertical else 1
        for p in (a, b):
            sgn = 1 if at > p[i] else -1
            ext = (p[i] + sgn * 1.5, at + sgn * 2)
            line(ext, (p[1], p[1])) if vertical else line((p[0], p[0]), ext)
        ends = ((at, a[1]), (at, b[1])) if vertical else ((a[0], at), (b[0], at))
        arrow(*ends)
        mid = (ends[0][0] + ends[1][0]) / 2, (ends[0][1] + ends[1][1]) / 2
        span = abs(ends[1][1 if vertical else 0] - ends[0][1 if vertical else 0])
        if span < 2.6 * len(text) + 8:                   # too short for its text: the text past the far end
            far = max(ends, key=lambda q: q[1 if vertical else 0])
            mid = (far[0], far[1] + 3 + 1.3 * len(text)) if vertical else (far[0] + 3 + 1.3 * len(text), far[1])
        t = ax.text(mid[0] - (1 if vertical else 0), mid[1] + (0 if vertical else 1), text, ha="center",
                    va="bottom", rotation=90 if vertical else 0, rotation_mode="anchor", fontsize=TXT)
        if basic:
            boxed(t)
        t.set_gid(f"dim-{len(dims) + 1}")
        dims.append(text)

    # baseline sizes: x below the front, z left of it, y left of the top view
    for axis, k, vertical in (("x", "front", False), ("z", "front", True), ("y", "top", True)):
        o, ats = steps[axis]
        e = Vector(*[float(a == axis) for a in "xyz"])
        x0, y0, x1, y1 = box_of(k)
        for n, a in enumerate(ats, 1):
            pa, pb = P(k, e * o + lo - e * e.dot(lo)), P(k, e * a + lo - e * e.dot(lo))
            if vertical:
                dim((x0, pa[1]), (x0, pb[1]), x0 - 4 - step * n, fmt(abs(a - o)), True)
            else:
                dim((pa[0], y0), (pb[0], y0), y0 - 4 - step * n, fmt(abs(a - o)), False)

    # where each datum lies in each view it is seen edge-on in: ("u" or "v", the sheet coordinate)
    def seen(dt, k):
        n = Vector(*dt["n"])
        if not near(V[k]["d"].dot(n), 0):
            return None
        px, py = P(k, dt["c"])
        return ("u", px) if near(abs(n.dot(V[k]["x"])), 1) else ("v", py) if near(abs(n.dot(V[k]["y"])), 1) else None

    # holes: a callout with its position frame right of the view, and basic sizes locating them from the datums
    nfcf = [0]

    def fcf(x, y, sym, tol, refs, kind, mmc=False):
        """A feature control frame, its lower left corner at (x, y): symbol | tolerance | datums. Returns its width."""
        h, cw = 7, 8
        xs = [x, x + cw, x + cw + 7 + 2.2 * len(tol) + (5 if mmc else 0)]
        for _ in refs:
            xs.append(xs[-1] + cw)
        for a, b in zip(xs, xs[1:]):
            ax.add_patch(Rectangle((a, y), b - a, h, fill=False, lw=THIN, ec="k"))
        cx, cy = x + cw / 2, y + h / 2
        if sym == "position":                            # (no font draws ⌖: drawn)
            ax.add_patch(Circle((cx, cy), 2, fill=False, lw=THIN, ec="k"))
            line([cx - 3, cx + 3], [cy, cy])
            line([cx, cx], [cy - 3, cy + 3])
        else:
            ax.text(cx, cy, "⏥", ha="center", va="center", fontsize=TXT)
        t = ax.text(xs[1] + 2, cy, tol, ha="left", va="center", fontsize=TXT)
        if mmc:
            ax.add_patch(Circle((xs[2] - 3.5, cy), 1.9, fill=False, lw=THIN, ec="k"))
            ax.text(xs[2] - 3.5, cy, "M", ha="center", va="center", fontsize=TXT * 0.6)
        for i, r in enumerate(refs):
            ax.text(xs[2 + i] + cw / 2, cy, r, ha="center", va="center", fontsize=TXT)
        nfcf[0] += 1
        t.set_gid(f"fcf-{kind}-{nfcf[0]}")
        return xs[-1] - x

    fcfs, callouts = [], []
    pos_tol = round(2 * (stack if stack else lin), 3)    # ± on a location as a diametral zone
    hstack = {k: len(steps["x"][1]) if k == "front" else 0 for k in V}
    vstack = {k: len(steps["z" if k == "front" else "y"][1]) if k in ("front", "top") else 0 for k in V}
    ncall = {k: 0 for k in V}
    for k, dia, depth, group in shown:
        x0, y0, x1, y1 = box_of(k)
        txt = (f"{len(group)}× " if len(group) > 1 else "") + f"Ø{fmt(dia)} " + ("THRU" if depth is None else f"↧ {fmt(depth)}")
        h0 = max(group, key=lambda h: (round(P(k, h["at"])[0], 3), P(k, h["at"])[1]))   # the rightmost hole
        cx, cy = P(k, h0["at"])
        r = scl[k] * dia / 2
        kx, ky = x1 + 8, y1 - 6 - 22 * ncall[k]
        ncall[k] += 1
        a = math.atan2(ky - cy, kx - cx)
        arrow((kx, ky), (cx + r * math.cos(a), cy + r * math.sin(a)), both=False)
        line([kx, kx + 4], [ky, ky])
        t = ax.text(kx + 5, ky, txt, ha="left", va="center", fontsize=TXT)
        t.set_gid(f"hole-{len(callouts) + 1}")
        callouts.append(txt)
        fcf(kx + 5, ky - 12, "position", f"Ø{fmt(pos_tol)}", names, "position", mmc=True)
        fcfs.append(dict(kind="position", on=txt, tol_mm=pos_tol, datums=names))
        # the origin each way: a datum seen edge-on here (B, C, then A), else the view's edge
        ou = next((at for dt in datums[1:] + datums[:1] if (w := seen(dt, k)) and w[0] == "u" for at in [w[1]]), x0)
        ov = next((at for dt in datums[1:] + datums[:1] if (w := seen(dt, k)) and w[0] == "v" for at in [w[1]]), y0)
        us, vs = spots(k, group)
        hy = y0 if k != "top" else y1                    # horizontal sizes below the view (above the top view)
        for u in us[:MAXD]:
            hstack[k] += 1
            px = org[k][0] + scl[k] * (u - V[k]["u0"])
            at = hy - 4 - step * hstack[k] if k != "top" else hy + 4 + step * hstack[k]
            dim((ou, hy), (px, hy), at, fmt(abs(px - ou) / scl[k]), False, basic=True)
        vx = x0 if k != "right" else x1
        for v_ in vs[:MAXD]:
            vstack[k] += 1
            py = org[k][1] + scl[k] * (v_ - V[k]["v0"])
            at = vx - 4 - step * vstack[k] if k != "right" else vx + 4 + step * vstack[k]
            dim((vx, ov), (vx, py), at, fmt(abs(py - ov) / scl[k]), True, basic=True)
        if len(us) > MAXD or len(vs) > MAXD:
            notes.append(f"{txt}: more hole positions than are dimensioned: the model defines the rest")

    # datum feature symbols: on the face's line carried out past the view, away from the dimensions; flatness on A
    # in a frame the A symbol hangs from
    for dt in datums:
        k, w = next(((k, w) for k in ("front", "top", "right") if (w := seen(dt, k))), (None, None))
        if not k:
            notes.append(f"datum {dt['name']}: its face is seen edge-on in no view: add it by hand")
            continue
        x0, y0, x1, y1 = box_of(k)
        n = Vector(*dt["n"])
        if w[0] == "v":                                  # a level line: carried out to the right
            sx = x1 + 4 if k != "right" else x1 + 4 + step * vstack["right"]
            tx, ty = sx + 10, w[1]
            line([x1 + 1.5, tx + 4], [ty, ty])
            dx, dy = 0, (1 if n.dot(V[k]["y"]) > 0 else -1)
        else:                                            # an upright line: carried up (down under the top view)
            up = 1 if k != "top" else -1
            ty = (y1 + 4) if up > 0 else (y0 - 4)
            tx = w[1]
            ty = ty + up * 6
            line([tx, tx], [(y1 if up > 0 else y0) + up * 1.5, ty + up * 4])
            dx, dy = (1 if n.dot(V[k]["x"]) > 0 else -1), 0
        tri = 2.2
        ax.add_patch(Polygon([(tx - dy * tri, ty - dx * tri), (tx + dy * tri, ty + dx * tri),
                              (tx + dx * tri * 1.7, ty + dy * tri * 1.7)], closed=True, fc="k", ec="k", lw=THIN))
        bx, by = tx + dx * 10, ty + dy * 10
        line([tx, bx], [ty, by])
        t = ax.text(bx + dx * 3.2, by + dy * 3.2, dt["name"], ha="center", va="center", fontsize=TXT, fontweight="bold")
        boxed(t)
        t.set_gid(f"datum-{dt['name']}")
        if dt["name"] == "A":
            flat = general(cls, dt["size"], FLAT, FLAT_TO)
            flat = min(flat, stack) if stack else flat
            # the frame beside the letter, joined to it
            fcf(bx + dx * 3.2 + 4, by + dy * 3.2 - 3.5, "flatness", fmt(flat), [], "flatness")
            fcfs.append(dict(kind="flatness", on="A", tol_mm=flat))

    # notes and the title block
    ax.text(M + 4, M + TB_H - 2, "\n".join([
        "NOTES",
        "1. Dimensions in mm. Third angle projection. " + ("The model (STEP) is master." if not job.get("mesh") else
                                                           f"Outside only: the inside is in the print file, {job['mesh']}."),
        f"2. General tolerances {cls} unless noted (±{fmt(lin)} at this size).",
        "3. Boxed dimensions are basic: the position frame holds them.",
        "4. Break sharp edges 0.2-0.5 mm. Remove burrs.",
        "5. GD&T per ISO 1101 / ASME Y14.5. Datums and tolerances are a starting",
        "    point Scotty proposed: an engineer checks them before release."]),
        ha="left", va="top", fontsize=TXT * 0.75, linespacing=1.35)
    tbx = SW - M - 180
    mass = f"{job['mass_g']:g} g" if job.get("mass_g") is not None else "-"
    rows = [("PART", job["name"]), ("MATERIAL", job["material"]), ("MASS", mass), ("UNITS", "mm"), ("SCALE", say(sc)),
            ("TOLERANCE", cls), ("PROJECTION", "third angle"), ("DESIGN", job.get("design") or "-"),
            ("DRAWN", "Scotty (check before release)"), ("SHEET", "A3, 1 of 1")]
    rh = TB_H / 5
    for i, (kk, vv) in enumerate(rows):
        col, row = divmod(i, 5)
        x, y = tbx + col * 90, M + TB_H - (row + 1) * rh
        ax.add_patch(Rectangle((x, y), 90, rh, fill=False, lw=THIN))
        ax.text(x + 1.5, y + rh - 1.2, kk, ha="left", va="top", fontsize=TXT * 0.45, color="0.35")
        ax.text(x + 1.5, y + 1.6, str(vv)[:40], ha="left", va="bottom", fontsize=TXT * (1.0 if kk == "PART" else 0.75),
                fontweight="bold" if kk == "PART" else "normal").set_gid(f"title-{kk.lower()}")
    ax.add_patch(Rectangle((tbx, M), 180, TB_H, fill=False, lw=0.7 * PT))

    base = Path(job["out"]) / job["part"]
    matplotlib.rcParams["svg.fonttype"] = "none"         # text stays text: searchable, and the tests read it
    matplotlib.rcParams["pdf.fonttype"] = 42
    files = {}
    for ext, kw in (("svg", {}), ("pdf", {}), ("png", dict(dpi=150))):
        fig.savefig(f"{base}.{ext}", **kw)
        files[ext] = f"{base}.{ext}"
    done(dict(files=files, scale=say(sc), views=drawn, dimensions=dims, holes=callouts,
              datums=[dict(name=d["name"], normal=[round(c, 3) + 0.0 for c in d["n"]], area_mm2=round(d["area"], 1))
                      for d in datums],
              fcfs=fcfs, general_tolerance=cls, tolerance_from="the design's stacks for this part" if stack else cls,
              notes=notes + ["look at the PNG before sending it: the layout is automatic, a crowded part needs a hand"]))


def main():
    job = json.load(sys.stdin)
    if job.get("dump_s"):
        import faulthandler
        faulthandler.dump_traceback_later(job["dump_s"])     # to stderr, which child() reads on a timeout
    try:
        (run_build if job["do"] == "build" else run_draw)(job)
    except BaseException as e:
        import traceback
        done({"error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc()[-1500:]})


if __name__ == "__main__":
    main()
