"""Offline: `scotty prefetch` fetches every solver once on a connected machine; then SCOTTY_OFFLINE=1 makes Scotty refuse
every network call (only this machine's own addresses), and uv, npm and Julia use only what is already fetched.

For controlled data the real guarantee is the network itself (a machine with no route out). This switch covers Scotty's
own Python (sockets, name lookups, UDP, proxies) and puts uv, npm and Julia in their offline modes; the solvers Scotty
starts as separate programs are not watched by it, which is why the network has to be closed too. See docs/offline.md.
"""
from __future__ import annotations

import ipaddress
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

ENV = dict(UV_OFFLINE="1", npm_config_offline="true", JULIA_PKG_OFFLINE="true", PYTHON_JULIAPKG_OFFLINE="yes",
           GIT_TERMINAL_PROMPT="0", NO_PROXY="*", no_proxy="*")
PROXIES = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "FTP_PROXY", "http_proxy", "https_proxy", "all_proxy", "ftp_proxy")


def on() -> bool:
    return os.environ.get("SCOTTY_OFFLINE", "") not in ("", "0")


def missing(what: str) -> str:
    return f"{what} is not on this computer and Scotty is offline (SCOTTY_OFFLINE): run `scotty prefetch` on a connected " \
           f"machine and copy its folders here (docs/offline.md)"


def local(host) -> bool:
    host = host.decode() if isinstance(host, bytes) else str(host)
    if host in ("localhost", "", "0.0.0.0", "::"):
        return True
    try:
        return ipaddress.ip_address(host.split("%")[0]).is_loopback
    except ValueError:
        return False


def guard():
    """In offline mode: the child programs' own offline switches, and no socket off this machine from this process."""
    if not on() or getattr(socket, "_scotty_offline", False):
        return
    for k in PROXIES:                                  # a proxy on localhost would carry traffic out
        os.environ.pop(k, None)
    os.environ.update(ENV)
    import urllib.request
    urllib.request.getproxies = dict                   # nor the system's proxy settings (macOS)
    gai, connect, connect_ex = socket.getaddrinfo, socket.socket.connect, socket.socket.connect_ex
    byname, byname_ex, sendto = socket.gethostbyname, socket.gethostbyname_ex, socket.socket.sendto

    def refuse(host):
        raise OSError(f"Scotty is offline (SCOTTY_OFFLINE): no network call to {host}")

    def getaddrinfo(host, *a, **k):
        return gai(host, *a, **k) if host is None or local(host) else refuse(host)

    def check(self, addr):
        if self.family in (socket.AF_INET, socket.AF_INET6) and not local(addr[0]):
            refuse(addr[0])

    socket.getaddrinfo = getaddrinfo
    socket.gethostbyname = lambda host: byname(host) if local(host) else refuse(host)
    socket.gethostbyname_ex = lambda host: byname_ex(host) if local(host) else refuse(host)

    def send_to(self, data, *a):
        addr = a[-1]
        if self.family in (socket.AF_INET, socket.AF_INET6) and not local(addr[0]):
            refuse(addr[0])
        return sendto(self, data, *a)
    socket.socket.sendto = send_to
    socket.socket.connect = lambda self, addr: (check(self, addr), connect(self, addr))[1]
    socket.socket.connect_ex = lambda self, addr: (check(self, addr), connect_ex(self, addr))[1]
    socket._scotty_offline = True


# ---------------------------------------------------------------------------------------------------- prefetch
def uv_sets():
    """Every package set a tool runs under uv: (python or None, packages)."""
    from . import cells, cooling, crush, drop_sim, duct, fea, fixed_wing, flight_sim, magnets, plane_sim, rocket, rotor, rotordyn, su2, turbojet
    return [(None, fea.PKGS), ("3.12", crush.PKGS), ("3.12", cells.PKGS), (None, fixed_wing.PKGS), (None, drop_sim.PKGS),
            (None, magnets.PKGS), (None, [rotor.NEURALFOIL]), (None, [duct.JULIACALL, rotor.NEURALFOIL]),
            (None, flight_sim.PKGS), (None, flight_sim.BUILD_PKGS), (None, plane_sim.PKGS), ("3.12", turbojet.PKGS), ("3.12", rocket.PKGS), ("3.12", cooling.PKGS),
            (rotordyn.PY, rotordyn.PKGS), ("3.12", su2.GMSH)]


def steps():
    """(name, what it fetches, a function that fetches it and returns a note)."""
    from . import assemble, cad_convert, cfd, crush, duct, fea, flight_sim, machining, rotor, su2
    uv = shutil.which("uv")

    def run(cmd, env=None, timeout=7200):
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
        if r.returncode:
            raise RuntimeError((r.stderr or r.stdout).strip()[-800:])
        return r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ""

    def uv_packages():
        if not uv:
            raise RuntimeError("uv is not installed: see https://docs.astral.sh/uv/")
        for py, pkgs in uv_sets():
            run([uv, "run", "--no-project", "--quiet"] + (["--python", py] if py else []) +
                [a for p in pkgs for a in ("--with", p)] + ["python", "-c", "pass"])
        return f"{len(uv_sets())} package sets in uv's cache ({run([uv, 'cache', 'dir'])})"

    def calculix():
        return run([uv, "run", "--no-project", "--quiet"] + [a for p in fea.PKGS for a in ("--with", p)] +
                   ["python", "-I", fea.__file__, "fetch"])

    def su2_cfd():
        exe, note = su2.su2_cfd()
        if not exe:
            raise RuntimeError(note)
        return note

    def ardupilot():
        return ", ".join(str(flight_sim.build(Path(tempfile.mkdtemp()), uv, v)) for v in ("copter", "plane"))

    def julia():
        run([uv, "run", "--no-project", "--quiet", "--with", duct.JULIACALL, "--with", rotor.NEURALFOIL, "python", "-I",
             duct.__file__, "fetch"],
            env=dict(os.environ, PYTHON_JULIAPKG_PROJECT=str(duct.JULIA_ENV)))
        return f"Julia and DuctAPE in {duct.JULIA_ENV}"

    def blender():
        return assemble.find() or assemble.fetch()

    def openfoam():
        of = cfd.openfoam()
        if not of:
            raise RuntimeError(cfd.INSTALL)
        return f"{of} (OpenFOAM is the user's own install)"

    def opencourant():
        return str(crush.opencourant())

    def openems():
        from . import antenna
        if antenna.openems_python():
            return "openEMS found"
        if antenna.setup():
            raise RuntimeError(antenna.INSTALL)
        return "openEMS built into ~/opt/openEMS"

    return [("uv", "Python packages: gmsh, MuJoCo, PyBaMM, pyCycle, ROSS, Magpylib, NeuralFoil, JSBSim, pymavlink", uv_packages),
            ("calculix", "CalculiX (stress and modes)", calculix),
            ("su2", f"SU2 {su2.VERSION} (compressible airflow)", su2_cfd),
            ("julia", "Julia and DuctAPE (ducted rotors)", julia),
            ("ardupilot", f"ArduPilot {flight_sim.AP_TAG} SITL (flight and plane sims)", ardupilot),
            ("occt", "OpenCascade reader (machining checks)", lambda: str(machining.reader()[0])),
            ("converters", "Full OpenCascade and rhino3dm (Rhino, ACIS and Inventor files to STEP)", lambda: str(cad_convert.kernels())),
            ("blender", f"Blender (this computer's, or {assemble.VERSION} portable on Linux)", blender),
            ("openfoam", "OpenFOAM (airflow): only checked", openfoam),
            ("opencourant", "OpenCourant (crush; x86-64 Linux)", opencourant),
            ("openems", "openEMS (antennas; built from source, about ten minutes; installs build tools with apt or brew, so only when named)", openems)]


NAMED_ONLY = {"openems"}   # changes the system (apt/brew), so never part of "everything"


def prefetch(argv) -> int:
    """scotty prefetch [name ...] | --list: fetch each solver (all but NAMED_ONLY by default) and say what worked."""
    if on():
        print("Scotty is offline (SCOTTY_OFFLINE): prefetch needs the network")
        return 1
    todo = steps()
    if "--list" in argv:
        for name, what, _ in todo:
            print(f"{name:12} {what}")
        return 0
    bad = [a for a in argv if a not in {n for n, _, _ in todo}]
    if bad:
        print(f"no such step: {', '.join(bad)} (scotty prefetch --list)")
        return 2
    report, failed = [], 0
    for name, what, fn in todo:
        if (argv and name not in argv) or (not argv and name in NAMED_ONLY):
            continue
        print(f"{name}: {what} ...", flush=True)
        try:
            report.append(dict(step=name, ok=True, note=str(fn())))
        except Exception as e:
            failed += 1
            report.append(dict(step=name, ok=False, note=str(e)[-800:]))
        print(f"  {'ok' if report[-1]['ok'] else 'FAILED'}: {report[-1]['note']}", flush=True)
    print(json.dumps(dict(folders=folders(), steps=report), indent=1))
    return 1 if failed else 0


def folders():
    """What to copy to an offline machine (same OS and CPU), beside Scotty itself."""
    out = [str(Path.home() / ".cache" / "scotty"), str(Path.home() / "opt" / "openEMS")]
    uv = shutil.which("uv")
    for k in ("cache", "python"):
        try:
            out.append(subprocess.run([uv, k, "dir"], capture_output=True, text=True, timeout=60).stdout.strip())
        except (OSError, TypeError, subprocess.SubprocessError):
            pass
    return [p for p in out if p and Path(p).exists()]


if __name__ == "__main__":
    sys.exit(prefetch(sys.argv[1:]))
