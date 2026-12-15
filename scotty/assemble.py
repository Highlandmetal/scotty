"""Blender assembly, wherever Blender is: the user's own install, Blender's portable Linux build fetched once
(~/.cache/scotty/blender, for a VM or an offline bundle), or Highland's computers when the user would rather not
install it (their settings: where assemble runs, auto, local or rented; paid from their Highland credit).

On Highland's computers: python -m scotty.assemble setup (fetches Blender), then python -m scotty.assemble run.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

SCRIPT = Path(__file__).with_name("blender_assemble.py")
VERSION = "4.5.17"                                  # Blender 4.5 LTS
SHA = "b7d09d1aa7c346fed1e56390e815dbf1589d47324734fbad9e2007fe75ca0b8d"   # blender-4.5.17-linux-x64.tar.xz
URL = f"https://download.blender.org/release/Blender{VERSION.rsplit('.', 1)[0]}/blender-{VERSION}-linux-x64.tar.xz"
HOME = Path.home() / ".cache" / "scotty" / "blender"
PORTABLE = HOME / f"blender-{VERSION}-linux-x64" / "blender"


def find():
    for c in (os.environ.get("SCOTTY_BLENDER"), shutil.which("blender"), str(PORTABLE),
              "/Applications/Blender.app/Contents/MacOS/Blender",
              r"C:\Program Files\Blender Foundation\Blender\blender.exe"):
        if c and Path(c).exists():
            return c
    return None


def fetch():
    """Blender's portable Linux x86-64 build, checked against its published sha256 and unpacked once (about 380 MB)."""
    if PORTABLE.is_file():
        return str(PORTABLE)
    from .offline import missing, on
    if on():
        raise RuntimeError(missing("Blender"))
    if not (sys.platform.startswith("linux") and platform.machine().lower() in ("x86_64", "amd64")):
        raise RuntimeError("Blender's portable build is for x86-64 Linux: on this computer install Blender from blender.org")
    import urllib.request
    HOME.mkdir(parents=True, exist_ok=True)
    part = HOME / (Path(URL).name + ".part")
    h = hashlib.sha256()
    with urllib.request.urlopen(urllib.request.Request(URL, headers={"User-Agent": "scotty"}), timeout=120) as r, open(part, "wb") as f:
        while b := r.read(1 << 20):
            h.update(b)
            f.write(b)
    if h.hexdigest() != SHA:
        part.unlink()
        raise RuntimeError(f"{URL} is not the build Scotty was checked on (its sha256 differs)")
    with tarfile.open(part, "r:xz") as t:
        t.extractall(HOME, filter="data") if hasattr(tarfile, "data_filter") else t.extractall(HOME)
    part.unlink()
    return str(PORTABLE)


def local(blender, design, out, render=True):
    """Blender on this computer, headless: the assembly report with its pictures' paths."""
    result = out / "assembly.json"
    result.unlink(missing_ok=True)                     # a crash must not hand back the last run's answer
    cmd = [blender, "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(SCRIPT), "--",
           str(design), str(out)] + ([] if render else ["--no-render"])
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800, stdin=subprocess.DEVNULL)
    if r.returncode or not result.exists():
        return dict(error="Blender did not finish", log=(r.stdout + r.stderr)[-2000:])
    res = json.loads(result.read_bytes())
    res["images"] = [str(out / i) for i in res["images"]]
    return res


def where(pref):
    """local or rented, and why: the tool's own where, else the user's setting for assemble. Auto (Ask me) is this
    computer: files go out only when the call or the setting says rented."""
    from .highland import sims_settings
    s = (sims_settings() or {}).get("settings", {}).get("place", {})     # {} when not signed in, or offline
    pref = pref or s.get("assemble") or "auto"
    if pref == "rented":
        return "rented", "Blender on Highland's computers, as asked (paid from the simulation credit)"
    return "local", "Blender on this computer"


def files_of(d):
    """Every file the design names (meshes), relative to its folder."""
    out = []
    for p in d.get("parts", []):
        m = p.get("mesh")
        out += [m] if isinstance(m, str) else list(m or [])
    return out


def start(design, out, render=True, where_=""):
    """Assemble locally (the result now) or send it out (a run folder to poll with status)."""
    place, why = where(where_)
    if place == "local":
        blender = find()
        if not blender:
            from .cfd import ASK
            return dict(error="Blender was not found. Install it from blender.org, set SCOTTY_BLENDER to its path, or "
                              + ASK + ". The user can also set assemble to Highland's computers at highlandmetal.ca/dashboard#sims")
        return local(blender, design, out, render)
    from .cfd import send_out
    out.mkdir(parents=True, exist_ok=True)
    (out / "assembly.json").unlink(missing_ok=True)
    (out / "result.json").unlink(missing_ok=True)
    geo = out / "geometry"
    if geo.exists() and not (geo / "design.json").is_file():   # only a folder an earlier call made is cleared
        return dict(error=f"{geo} is there already and is not from an earlier assembly: name another out_dir")
    shutil.rmtree(geo, ignore_errors=True)
    geo.mkdir(parents=True)                             # a design of boxes only has no meshes to put in it
    shutil.copyfile(design, geo / "design.json")          # first: it marks the folder as ours if a mesh below is refused
    d = json.loads(design.read_bytes())
    for f in files_of(d):
        src, to = (design.parent / f).resolve(), (geo / f).resolve()
        if not to.is_relative_to(geo.resolve()) or not src.is_relative_to(design.parent.resolve()) or (design.parent / f).is_symlink():
            return dict(error=f"the mesh {f} is outside the design's folder or a link: put the file itself in to send it out")
        to.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, to)
    job = dict(design=str(design), render=render)
    (out / "job.json").write_text(json.dumps(job))
    r = send_out(out, job, kind="assemble", name=f"{design.parent.name} assembly", cores=4, ram_gb=16)
    if "error" in r:
        return r
    return dict(r, run_dir=str(out), where="rented", why=why, next="call assemble_status with run_dir until it is done")


def status(run_dir):
    """An assembly on Highland's computers: progress, then the report (assembly.json written beside it for the
    sims)."""
    from .cfd import rented_status
    run = Path(run_dir).resolve()
    if (run / "assembly.json").is_file() and not (run / "rented.json").is_file():
        res = json.loads((run / "assembly.json").read_bytes())
    else:
        res = rented_status(run)
        if "error" in res or "findings" not in res:
            return res
        (run / "rented.json").unlink()                 # fetched: from now on the local copy answers
        (run / "assembly.json").write_text(json.dumps({k: res[k] for k in ("findings", "steps", "cg", "parts", "images", "untrusted") if k in res}, indent=1))
    res["images"] = [str(run / Path(i).name) for i in res.get("images", [])]
    return res


# ----------------------------------------------------------------------- the side that runs on Highland's computers
def work(run):
    run = Path(run).resolve()
    (run / "status.json").write_text(json.dumps(dict(stage="assembling")))
    job = json.loads((run / "job.json").read_bytes())
    res = local(find() or fetch(), run / "geometry" / "design.json", run, job.get("render", True))
    if "error" in res:
        (run / "status.json").write_text(json.dumps(dict(stage="failed", error=res["error"], log=res.get("log"))))
        return 1
    res["images"] = [Path(i).name for i in res["images"]]
    (run / "result.json").write_text(json.dumps(res, indent=1))
    (run / "status.json").write_text(json.dumps(dict(stage="done")))
    return 0


if __name__ == "__main__":
    if sys.argv[1:] == ["setup"]:
        print(fetch())
        sys.exit(0)
    sys.exit(work(sys.argv[1]))
