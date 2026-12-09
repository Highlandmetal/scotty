"""Flight sim: ArduCopter's own firmware (SITL, through its JSON backend) flying the design: holding position in wind and
gusts, full stick into the wind, a lost radio, and a motor out.

Generalised from Highland's Scout (scripts/scout/sims11/sitl: physics.py, sitl.py, cases.py), where the same harness
showed the stock roll gains' limit cycle and flew the radio-loss return home. The physics, lockstep with the firmware at
1 kHz:
- a rigid body: mass, centre of mass and inertia from the placed parts (flight.model, as flight_margins has them)
- each rotor: thrust against command (1 - e) d + e d^2 (e the params' MOT_THST_EXPO) up to its thrust_N; a 1st-order lag
  on rotor speed (lag_s); torque kq_m a newton plus the rotor's own inertia when given; an in-plane H-force of 0.0075 T
  per m/s of edgewise air (est) and 1/25 less thrust per m/s of climb through the disc (est), each rotor's air including
  the body's rotation (which damps a spin)
- body drag: flight.cda_m2 [forward, side, vertical], else the assembly's box at Cd 1 (est, high)
- wind: a mean from wind_from_deg plus Dryden turbulence (MIL-F-8785C, low altitude, h 10 m)
- the ground: flat, no bounce or tip-over (shortcut)
- the pack: full voltage throughout, no battery failsafe (shortcut: until a pack model joins)
start() writes the run folder and starts this file's worker under uv (pymavlink). The first run builds ArduPilot
Copter-4.7.3's SITL into ~/.cache/scotty/ardupilot: on Linux x86-64 ArduPilot's own build (7 MB), elsewhere a clone
built here (1.4 GB; 2-3 minutes on a fast line and machine). status() reads the run.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

AP_TAG = "Copter-4.7.3"
AP_REPO = "https://github.com/ArduPilot/ardupilot.git"
# ArduPilot's own build of the same release for Linux x86-64 (7 MB): no clone or compile there
PREBUILT = f"https://firmware.ardupilot.org/Copter/stable-{AP_TAG.split('-')[1]}/SITL_x86_64_linux_gnu/arducopter"
COPTER_PARM = f"https://raw.githubusercontent.com/ArduPilot/ardupilot/{AP_TAG}/Tools/autotest/default_params/copter.parm"
CACHE = Path.home() / ".cache" / "scotty"
ROOT = CACHE / "flight"
PKGS = ["pymavlink==2.4.50", "numpy"]
BUILD_PKGS = ["empy==3.3.4", "pexpect", "future", "pymavlink==2.4.50", "dronecan", "lxml"]       # waf's own needs
G = 9.80665
CASES = ("wind", "rc_loss", "motor_out")
W20 = {"none": 0.0, "light": 15.0, "moderate": 30.0, "severe": 45.0}    # knots at 20 ft (MIL-F-8785C)
HOME = "-35.363262,149.165237,584,0"                                      # ArduPilot's own SITL field, facing north
# AP_MotorsMatrix.cpp (4.7.3), FRAME_TYPE 1 (X): FRAME_CLASS, and each output's angle (deg right of forward) and spin
FRAMES = {4: (1, [(45, "ccw"), (-135, "ccw"), (-45, "cw"), (135, "cw")]),
          6: (2, [(90, "cw"), (-90, "ccw"), (-30, "cw"), (150, "ccw"), (30, "ccw"), (-150, "cw")]),
          8: (3, [(22.5, "cw"), (-157.5, "cw"), (67.5, "ccw"), (157.5, "ccw"), (-22.5, "ccw"), (-112.5, "ccw"),
                  (-67.5, "cw"), (112.5, "cw")])}
# a real flight controller's params name its own sensors, ports and radio: SITL has its own, so those are left out
DROP = re.compile(r"^(INS_(?!GYRO_FILTER|ACCEL_FILTER|HNTCH|HNTC2)|COMPASS_|GPS|SERIAL|CAN_|BRD_|BATT|RNGFND|PRX|BARO|"
                  r"EK2_|AHRS_ORIENT|SIM_|STAT_|LOG_|NTF_|OSD|RC\d|RCMAP_|FLTMODE|SR\d|MNT|CAM|TERRAIN|FORMAT_VERSION)")


def trees():
    env = os.environ.get("SCOTTY_ARDUPILOT")
    return [Path(env)] if env else [CACHE / "ardupilot", Path.home() / "ardupilot", Path.home() / "src" / "ardupilot"]


def built():
    """An ArduPilot tree with a SITL arducopter built in it, or None."""
    return next((t for t in trees() if (t / "build" / "sitl" / "bin" / "arducopter").is_file()), None)


def prebuilt_here():
    import platform
    return sys.platform.startswith("linux") and platform.machine() in ("x86_64", "AMD64") and bool(shutil.which("curl"))


def start(spec: dict) -> dict:
    if os.name == "nt":
        return {"error": "flight_sim needs macOS or Linux: ArduPilot's SITL doesn't build on Windows itself (run Scotty in WSL)"}
    uv = shutil.which("uv")
    if not uv:
        return {"error": "uv is not installed: see https://docs.astral.sh/uv/ (it fetches pymavlink and ArduPilot's build tools)"}
    if not built() and not prebuilt_here() and not shutil.which("git"):
        return {"error": "git is needed to fetch ArduPilot (the first run builds it)"}
    p = plan(spec)
    if "error" in p:
        return p
    job = dict(p["job"], uv=uv, started=time.time())
    d = json.loads(Path(job["design"]).read_text())
    stem = re.sub(r"[^\w-]", "_", str(d.get("name") or Path(job["design"]).stem))
    run = Path(spec.get("run_dir") or ROOT / f"{stem}-{time.strftime('%Y%m%d-%H%M%S')}")
    (run / "params").mkdir(parents=True, exist_ok=True)
    for name, text in p["parm"].items():
        (run / "params" / f"{name}.parm").write_text(text)
    (run / "job.json").write_text(json.dumps(job, indent=1))
    cmd = [uv, "run", "--no-project", "--quiet"] + [a for k in PKGS for a in ("--with", k)] + ["python", "-I", __file__, str(run)]
    with open(run / "worker.log", "w") as log:
        pid = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
                               stdin=subprocess.DEVNULL).pid
    (run / "status.json").write_text(json.dumps(dict(pid=pid, stage="starting")))
    tree = built()
    return dict(run_dir=str(run), status="started", cases=job["cases"], rotors=len(job["outputs"]),
                thrust_to_weight=job["thrust_to_weight"], hover_throttle=job["hover_throttle"],
                ardupilot=str(tree) if tree else (f"not here yet: this run fetches ArduPilot's own {AP_TAG} build first (7 MB)"
                                                  if prebuilt_here() else
                                                  f"not built yet: this run builds {AP_TAG} first (1.4 GB, a few minutes)"),
                next="flight_sim_status with this run_dir: the three cases take a minute or two together")


def plan(spec: dict) -> dict:
    """Check the design and the params against ArduPilot's frame, and work out the job and its param files."""
    import numpy as np
    from . import flight
    design = Path(spec["design"]).resolve()
    asm = Path(spec.get("assembly_dir") or design.parent / "assembly") / "assembly.json"
    if not design.is_file():
        return {"error": f"no design file at {design}"}
    if not asm.is_file():
        return {"error": f"no assembly at {asm}: run assemble_in_blender first"}
    cases = spec.get("cases") or list(CASES)
    if bad := [c for c in cases if c not in CASES]:
        return {"error": f"cases: {bad}? Each one of {', '.join(CASES)}"}
    turb = spec.get("turbulence") or "light"
    if turb not in W20:
        return {"error": f"turbulence: one of {', '.join(W20)}"}
    wind = float(spec.get("wind_ms", 5.0))
    if not 0 <= wind <= 25:
        return {"error": "wind_ms: 0 to 25"}
    params = spec.get("params_path")
    if params and not Path(params).is_file():
        params = design.parent / params
        if not params.is_file():
            return {"error": f"no params file at {spec['params_path']}"}
    given = flight.read_params(params) if params else {}
    lua = [Path(p) if Path(p).is_absolute() else design.parent / p for p in spec.get("lua") or []]
    if miss := [str(p) for p in lua if not p.is_file()]:
        return {"error": f"no Lua script at {miss}"}
    d, a = json.loads(design.read_text()), json.loads(asm.read_text())
    try:
        md = flight.model(d, a, spec.get("flight"))
    except ValueError as e:
        return {"error": str(e)}
    n = len(md["rotors"])
    tw = sum(r["thrust"] for r in md["rotors"]) / (md["mass"] * G)
    if tw < 1.15:
        return {"error": f"thrust to weight {tw:.2f}: it can't climb away, so there is nothing to fly"}
    T = flight.hover(md)
    if (T < 0).any():
        return {"error": "the centre of mass sits outside what the rotors can balance (flight_margins: cant_balance)"}
    fc, ft = int(given.get("FRAME_CLASS", FRAMES.get(n, (0,))[0])), int(given.get("FRAME_TYPE", 1))
    if fc in (1, 2, 3) and ft == 1:
        if FRAMES.get(n, (None,))[0] != fc:
            return {"error": f"FRAME_CLASS {fc} is ArduPilot's {dict((v[0], k) for k, v in FRAMES.items())[fc]}-rotor X; "
                             f"the design has {n} rotors"}
        wrong = []
        for i, (r, (ang, spin)) in enumerate(zip(md["rotors"], FRAMES[n][1])):
            at = math.degrees(math.atan2(r["at"][1], r["at"][0]))
            if abs((at - ang + 180) % 360 - 180) >= 180 / n or r["spin"] != spin:
                wrong.append(f"{r['name']} (output {i + 1}: {at:.0f} deg {r['spin']}, ArduPilot's {ang:g} deg {spin})")
        if wrong:
            order = ", ".join(f"{i + 1} {ang:g} deg {s}" for i, (ang, s) in enumerate(FRAMES[n][1]))
            return {"error": f"flight.rotors go in ArduPilot's motor order (output, angle right of forward, spin): {order}. "
                             f"These don't fit: {'; '.join(wrong)}"}
    elif not given.get("FRAME_CLASS"):
        return {"error": f"no standard X frame for {n} rotors: set FRAME_CLASS and FRAME_TYPE in params_path"}
    elif fc == 15 and not lua:
        return {"error": "FRAME_CLASS 15 is a scripted frame: give lua, the script that sets its motors"}
    outputs = list(range(n))                                              # motor k on output k unless SERVOn_FUNCTION moves it
    for k, v in given.items():
        if (m := re.fullmatch(r"SERVO(\d+)_FUNCTION", k)) and 33 <= v <= 32 + n:
            outputs[int(v) - 33] = int(m.group(1)) - 1
    if max(outputs) > 15:
        return {"error": "a motor is on an output above 16: SITL's JSON backend carries 16"}
    expo = float(given.get("MOT_THST_EXPO", 0.65))
    hover = float(np.mean([flight.throttle(t / r["thrust"], expo) for t, r in zip(T, md["rotors"])]))
    fl = dict(d.get("flight") or {}, **(spec.get("flight") or {}))
    if fl.get("cda_m2"):
        cda, cda_from = [float(x) for x in fl["cda_m2"]], "flight.cda_m2"
    else:
        lo = np.min([p["lo"] for p in a["parts"].values() if "lo" in p], 0)
        hi = np.max([p["hi"] for p in a["parts"].values() if "hi" in p], 0)
        e = np.abs(md["R"]) @ (hi - lo) / 1000                            # the box's forward, right, down extents (m)
        cda, cda_from = [float(e[1] * e[2]), float(e[0] * e[2]), float(e[0] * e[1])], "the assembly's box at Cd 1 (est, high)"
    kept = {k: v for k, v in given.items() if not DROP.match(k)}
    parm = dict(
        defaults=(f"FRAME_CLASS,{fc}\nFRAME_TYPE,{ft}\nMOT_THST_HOVER,{hover:.3f}\n"            # before the user's: theirs win
                  "# undo copter.parm's SITL yaw tune: the firmware's defaults where the params set nothing\n"
                  "ATC_RAT_YAW_P,0.18\nATC_RAT_YAW_I,0.018\n"),
        user="".join(f"{k},{v:.10g}\n" for k, v in kept.items()),
        overlay=("BATT_MONITOR,0\nRNGFND1_TYPE,0\nPRX1_TYPE,0\nMOT_PWM_TYPE,0\nMOT_PWM_MIN,1000\nMOT_PWM_MAX,2000\n"  # SITL
                 "FLTMODE_CH,5\n" + "".join(f"FLTMODE{i},5\n" for i in range(1, 7)) + ("SCR_ENABLE,1\n" if lua else "")))
    job = dict(design=str(design), params=str(params) if params else None, cases=cases, wind_ms=wind, turbulence=turb,
               wind_from_deg=float(spec.get("wind_from_deg", 0.0)), hold_s=float(spec.get("hold_s", 60.0)),
               lua=[str(p) for p in lua],
               model=dict(mass=md["mass"], inertia=md["inertia"].tolist(), kq=md["kq"], tau=md["tau"],
                          j_rotor=md.get("j_rotor"), rpm_hover=md.get("rpm_hover"),
                          rotors=[dict(at=r["at"].tolist(), spin=r["spin"], thrust=r["thrust"], name=r["name"]) for r in md["rotors"]]),
               outputs=outputs, expo=expo, hover_throttle=round(hover, 3), cda_m2=cda, cda_from=cda_from,
               thrust_to_weight=round(tw, 2), frame=[fc, ft], left_out=sorted(set(given) - set(kept)))
    return dict(job=job, parm=parm)


def status(run_dir: str) -> dict:
    run = Path(run_dir)
    if (run / "result.json").is_file():
        return json.loads((run / "result.json").read_text())
    if not (run / "status.json").is_file():
        return {"error": f"no flight sim at {run}"}
    st = json.loads((run / "status.json").read_text())
    stage = json.loads((run / "stage.json").read_text()) if (run / "stage.json").is_file() else {}
    if stage.get("stage") == "failed":
        return {"error": stage.get("error"), "run_dir": str(run)}
    try:
        os.kill(st["pid"], 0)
    except OSError:
        log = (run / "worker.log").read_text(errors="ignore")[-1500:] if (run / "worker.log").is_file() else ""
        return {"error": f"the run stopped at '{stage.get('stage', 'starting')}' without a result", "log": log, "run_dir": str(run)}
    job = json.loads((run / "job.json").read_text())
    out = dict(run_dir=str(run), stage=stage.get("stage", "starting"), minutes=round((time.time() - job["started"]) / 60, 1))
    if (run / "build.log").is_file() and out["stage"] == "building ArduPilot":
        out["build_log"] = (run / "build.log").read_text(errors="ignore")[-400:]
    out["cases"] = {c: json.loads((run / c / "progress.json").read_text()) for c in job["cases"] if (run / c / "progress.json").is_file()}
    return out


# ---------------------------------------------------------------------------------------- below: the worker, under uv
def build(run, uv):
    """ArduPilot's SITL copter, once (kept in ~/.cache/scotty/ardupilot): on Linux x86-64 ArduPilot's own build of
    AP_TAG, elsewhere (or if that fails) a clone at AP_TAG built here."""
    tree = Path(os.environ.get("SCOTTY_ARDUPILOT") or CACHE / "ardupilot")
    with open(run / "build.log", "w") as log:
        def sh(*cmd, cwd=None, check=True):
            log.write("$ " + " ".join(map(str, cmd)) + "\n")
            log.flush()
            ok = not subprocess.run(list(map(str, cmd)), cwd=cwd, stdout=log, stderr=subprocess.STDOUT).returncode
            if check and not ok:
                raise RuntimeError(f"building ArduPilot failed at: {' '.join(map(str, cmd[:6]))} (see {run / 'build.log'})")
            return ok
        if prebuilt_here() and not (tree / "wscript").is_file():
            b, p = tree / "build" / "sitl" / "bin" / "arducopter", tree / "Tools" / "autotest" / "default_params" / "copter.parm"
            b.parent.mkdir(parents=True, exist_ok=True)
            p.parent.mkdir(parents=True, exist_ok=True)
            if sh("curl", "-fsSL", "-o", b, PREBUILT, check=False) and sh("curl", "-fsSL", "-o", p, COPTER_PARM, check=False):
                b.chmod(0o755)
                if sh(b, "--help", check=False):                         # it runs on this Linux
                    return tree
            b.unlink(missing_ok=True)
        if not (tree / "wscript").is_file():
            if tree == CACHE / "ardupilot":
                shutil.rmtree(tree, ignore_errors=True)                   # a half-finished clone of our own
            tree.parent.mkdir(parents=True, exist_ok=True)
            sh("git", "clone", "--depth", "1", "--branch", AP_TAG, "--recurse-submodules", "--shallow-submodules", AP_REPO, tree)
        if sys.platform == "darwin":                                     # macOS's linker rejects the packed struct's pointers
            h = tree / "libraries" / "AP_Common" / "AP_FWVersion.h"
            s = h.read_text()
            if "class PACKED AP_FWVersion {" in s and "HAL_BOARD_SITL\nclass AP_FWVersion" not in s:
                h.write_text(s.replace("class PACKED AP_FWVersion {", "#if CONFIG_HAL_BOARD == HAL_BOARD_SITL\nclass AP_FWVersion {\n"
                                       "#else\nclass PACKED AP_FWVersion {\n#endif", 1))
        py = [uv, "run", "--no-project", "--quiet"] + [a for p in BUILD_PKGS for a in ("--with", p)] + ["python"]
        sh(*py, "waf", "configure", "--board", "sitl", cwd=tree)
        sh(*py, "waf", "copter", cwd=tree)
    return tree


def stage(run, **kw):
    (run / "stage.json").write_text(json.dumps(kw))


def quat_to_R(q):
    import numpy as np
    w, x, y, z = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
                     [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
                     [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]])


def euler(q):
    w, x, y, z = q
    return (math.atan2(2 * (w * x + y * z), 1 - 2 * (x * x + y * y)), math.asin(max(-1.0, min(1.0, 2 * (w * y - z * x)))),
            math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z)))


def level_q(yaw):
    return [math.cos(yaw / 2), 0.0, 0.0, math.sin(yaw / 2)]


class Dryden:
    """Dryden gusts as filtered white noise (whoop gust.py): u first order, v and w (1 + sqrt3 T s) / (1 + T s)^2."""
    def __init__(self, level, V, seed=1, h=10.0):
        import numpy as np
        hf, w20 = h / 0.3048, W20[level] * 0.5144
        sw = 0.1 * w20
        su = sw / (0.177 + 0.000823 * hf) ** 0.4
        Lu = hf / (0.177 + 0.000823 * hf) ** 1.2 * 0.3048
        self.p = dict(su=su, sv=su, sw=sw, Lu=Lu, Lv=Lu, Lw=h)
        self.V, self.rng = max(V, 3.0), np.random.default_rng(seed)
        self.u, self.x = 0.0, {"v": np.zeros(2), "w": np.zeros(2)}

    def step(self, dt):
        import numpy as np
        p, V = self.p, self.V
        e = self.rng.standard_normal(3) / math.sqrt(dt)
        Tu = p["Lu"] / V
        self.u += dt * (-self.u + p["su"] * math.sqrt(2 * Tu) * e[0]) / Tu
        out = [self.u]
        for i, (k, s, L) in enumerate((("v", p["sv"], p["Lv"]), ("w", p["sw"], p["Lw"]))):
            T = L / V
            x = self.x[k]
            x1d, x2d = (s * math.sqrt(T) * e[1 + i] - x[0]) / T, (x[0] - x[1]) / T
            out.append(x[1] + math.sqrt(3) * T * x2d)
            x[0] += dt * x1d
            x[1] += dt * x2d
        return np.array(out)


def wind_fn(mean, level, from_deg, seed=1):
    """t -> the air's NED velocity: mean m/s from from_deg (0 north) plus Dryden gusts along, across and up."""
    import numpy as np
    dry = Dryden(level, mean, seed) if W20[level] else None
    a = math.radians(from_deg)
    u = np.array([-math.cos(a), -math.sin(a), 0.0])
    v = np.array([-u[1], u[0], 0.0])
    st = dict(t=None, w=mean * u)

    def fn(t):
        if dry and (st["t"] is None or t > st["t"] + 5e-4):
            g = dry.step(t - st["t"] if st["t"] is not None else 1e-3)
            st["w"], st["t"] = (mean + g[0]) * u + g[1] * v + np.array([0.0, 0.0, g[2]]), t
        return st["w"]
    return fn


class Body:
    """The design as a rigid body in FRD (forward, right, down) about its centre of mass, NED world, SI units."""
    def __init__(self, job, wind):
        import numpy as np
        m = job["model"]
        self.m, self.I = m["mass"], np.array(m["inertia"])
        self.r = np.array([r["at"] for r in m["rotors"]])
        self.spin = np.array([1.0 if r["spin"] == "ccw" else -1.0 for r in m["rotors"]])  # ccw drag yaws the body right
        self.tmax = np.array([r["thrust"] for r in m["rotors"]])
        self.out, self.e, self.tau, self.kq = job["outputs"], job["expo"], m["tau"], m["kq"]
        self.t_hover = m["mass"] * G / len(self.r)
        self.jw = (m["j_rotor"] or 0) * (m["rpm_hover"] or 0) * math.pi / 30 / math.sqrt(self.t_hover)  # rotor J * om per sqrt(T)
        self.cda, self.rho, self.wind = np.array(job["cda_m2"]), 1.225, wind
        self.t, self.pos, self.vel, self.om = 0.0, np.zeros(3), np.zeros(3), np.zeros(3)
        self.q = np.array([1.0, 0.0, 0.0, 0.0])
        self.w = np.zeros(len(self.r))                                    # sqrt(thrust): the rotor-speed proxy
        self.T = np.zeros(len(self.r))
        self.sf = np.array([0.0, 0.0, -G])
        self.on_ground, self.flying, self.crash, self.dead = True, False, None, None

    def step(self, pwm, dt):
        import numpy as np
        R = quat_to_R(self.q)
        v_b = R.T @ (self.vel - self.wind(self.t))
        d = np.clip((np.array([pwm[i] for i in self.out], float) - 1000.0) / 1000.0, 0.0, 1.0)
        target = np.sqrt(self.tmax * ((1 - self.e) * d + self.e * d * d))
        if self.dead is not None:
            target[self.dead] = 0.0
        w0 = self.w.copy()
        self.w += (target - self.w) * min(dt / self.tau, 1.0)
        va = v_b + np.cross(self.om, self.r)                             # each rotor's own way through the air (spin damps)
        self.T = self.w ** 2 * np.clip(1 + va[:, 2] / 25.0, 0.6, 1.2)
        Fi = np.column_stack([-0.0075 * self.T[:, None] * va[:, :2], -self.T])
        F, M = Fi.sum(0), np.cross(self.r, Fi).sum(0)
        M[2] += (self.spin * (self.kq * self.T + self.jw * (self.w - w0) / dt)).sum()
        F += -0.5 * self.rho * np.linalg.norm(v_b) * self.cda * v_b
        self.sf = F / self.m
        acc = R @ self.sf + np.array([0.0, 0.0, G])
        alpha = np.linalg.solve(self.I, M - np.cross(self.om, self.I @ self.om))
        self.vel = self.vel + acc * dt
        self.pos = self.pos + self.vel * dt
        self.om = self.om + alpha * dt
        wx, wy, wz = self.om
        Om = np.array([[0, -wx, -wy, -wz], [wx, 0, wz, -wy], [wy, -wz, 0, wx], [wz, wy, -wx, 0]])
        self.q = self.q + 0.5 * dt * Om @ self.q
        self.q /= np.linalg.norm(self.q)
        if self.pos[2] >= 0.0:                                            # the ground (NED z 0 = home)
            if self.flying and not self.on_ground and self.crash is None:
                speed, tilt = float(np.linalg.norm(self.vel)), self.tilt()
                if speed > 2.0 or tilt > 45:
                    self.crash = dict(t=round(self.t, 2), speed_ms=round(speed, 1), tilt_deg=round(tilt))
            self.on_ground, self.pos[2] = True, 0.0
            if acc[2] >= 0.0:                                             # not lifting off: it sits (shortcut: no tip-over)
                r, p, y = euler(self.q)
                self.vel[:], self.om[:] = 0.0, 0.0
                if abs(r) < 1.2 and abs(p) < 1.2:
                    self.q = np.array(level_q(y))
                self.sf = quat_to_R(self.q).T @ np.array([0.0, 0.0, -G])
            else:
                self.vel[2] = min(self.vel[2], 0.0)
        else:
            self.on_ground = False
        self.t += dt

    def tilt(self):
        return math.degrees(math.acos(max(-1.0, min(1.0, quat_to_R(self.q)[2, 2]))))

    def json(self, rc):
        out = dict(timestamp=round(self.t, 6), imu=dict(gyro=self.om.tolist(), accel_body=self.sf.tolist()),
                   position=self.pos.tolist(), velocity=self.vel.tolist(), quaternion=self.q.tolist())
        if rc is not None:
            out["rc"] = {f"rc_{i + 1}": int(v) for i, v in enumerate(rc)}
        return (json.dumps(out, separators=(",", ":")) + "\n").encode()


def free_instance():
    """A SITL instance number whose ports are free here, with its physics socket held."""
    for i in range(40):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.bind(("127.0.0.1", 9002 + 10 * i))
            for p in (5760, 5762, 5763):
                with socket.socket() as t:
                    t.bind(("127.0.0.1", p + 10 * i))
            return i, s
        except OSError:
            s.close()
    raise RuntimeError("no free SITL instance (ports 9002 and 5760 up)")


class Sitl:
    """arducopter --model JSON in the case's folder, stepped lockstep by Body on UDP; MAVLink on TCP for modes and arming."""
    MODES = dict(STABILIZE=0, ALT_HOLD=2, LOITER=5, RTL=6, LAND=9)

    def __init__(self, folder, tree, files, body, lua):
        from pymavlink import mavutil
        self.mavutil, self.dir, self.b = mavutil, folder, body
        (folder / "scripts").mkdir(parents=True, exist_ok=True)
        for p in lua:
            shutil.copy(p, folder / "scripts")
        self.inst, self.sock = free_instance()
        self.sock.settimeout(0.5)
        self.rc = [1500, 1500, 1000, 1500, 1000, 1000, 1000, 1000, 1000, 1000, 1000, 1000]
        self.rc_lost, self.events, self.log, self.texts = False, [], [], []
        self.mode, self.armed, self.stop = None, False, False
        self.lock = threading.Lock()
        self.out = open(folder / "arducopter.log", "w")
        self.proc = subprocess.Popen([str(tree / "build" / "sitl" / "bin" / "arducopter"), "--model", "JSON", "--speedup", "100",
                                      "--defaults", ",".join(map(str, files)), "--home", HOME, "--wipe", "-I", str(self.inst)],
                                     cwd=folder, stdout=self.out, stderr=subprocess.STDOUT)
        self.mav = None
        for _ in range(100):
            try:
                self.mav = mavutil.mavlink_connection(f"tcp:127.0.0.1:{5760 + 10 * self.inst}", source_system=255, autoreconnect=False)
                break
            except OSError:
                time.sleep(0.1)
        if not self.mav:
            raise RuntimeError("no MAVLink from SITL")
        self.th = threading.Thread(target=self._physics, daemon=True)
        self.th.start()

    def _physics(self):
        last, reply, n = None, None, 0
        while not self.stop:
            try:
                data, addr = self.sock.recvfrom(256)
            except socket.timeout:
                continue
            if len(data) < 40 or struct.unpack("<H", data[:2])[0] != 18458:
                continue
            fc = struct.unpack("<I", data[4:8])[0]
            pwm = struct.unpack("<16H", data[8:40])
            if fc == last and reply:
                self.sock.sendto(reply, addr)
                continue
            if last is not None and fc < last:
                continue
            last = fc
            self.b.step(pwm, 0.001)
            reply = self.b.json(None if self.rc_lost else self.rc)
            self.sock.sendto(reply, addr)
            n += 1
            if n % 20 == 0:                                               # 50 Hz
                b = self.b
                r, p, y = euler(b.q)
                self.log.append([b.t, *b.pos, *b.vel, math.degrees(r), math.degrees(p), math.degrees(y),
                                 *[math.degrees(x) for x in b.om], *b.wind(b.t), -1 if self.mode is None else self.mode,
                                 int(self.armed), *b.T, *[pwm[i] for i in b.out]])

    def command(self, cmd, *p):
        with self.lock:
            self.mav.mav.command_long_send(1, 1, cmd, 0, *(list(p) + [0] * (7 - len(p))))

    def set_mode(self, mode):
        self.command(self.mavutil.mavlink.MAV_CMD_DO_SET_MODE, 1, self.MODES[mode])

    def pump(self):
        while True:
            with self.lock:
                m = self.mav.recv_match(blocking=False)
            if m is None:
                return
            if m.get_type() == "HEARTBEAT" and m.get_srcSystem() == 1 and m.type != 6:
                self.mode, self.armed = m.custom_mode, bool(m.base_mode & 128)
            elif m.get_type() == "STATUSTEXT":
                self.texts.append((round(self.b.t, 2), m.text))

    def wait(self, t_sim, until=None, wall=900):
        t0, k = time.time(), 0
        while self.b.t < t_sim:
            self.pump()
            if until and until(self):
                return True
            if self.proc.poll() is not None:
                raise RuntimeError(f"SITL exited (see {self.dir / 'arducopter.log'})")
            if time.time() - t0 > wall:
                raise RuntimeError(f"no progress: sim time {self.b.t:.1f} s after {wall} s")
            k += 1
            if k % 250 == 0:
                (self.dir / "progress.json").write_text(json.dumps(dict(sim_s=round(self.b.t, 1), mode=self.mode, armed=self.armed)))
            time.sleep(0.002)
        return False

    def arm_in(self, mode, t_max=120.0):
        """Arm, retrying every 2 s of sim time (the EKF takes 20-40 s to settle)."""
        while self.b.t < t_max:
            if self.mode != self.MODES[mode]:
                self.set_mode(mode)
            self.command(self.mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM, 1)
            if self.wait(self.b.t + 2.0, until=lambda s: s.armed):
                return True
        return False

    def close(self):
        import numpy as np
        self.stop = True
        try:
            self.proc.terminate()
            self.proc.wait(5)
        except Exception:
            self.proc.kill()
        self.th.join(2)
        self.sock.close()
        self.out.close()
        n = len(self.b.r)
        cols = ("t n e d vn ve vd roll pitch yaw p q r wn we wd mode armed".split() + [f"T{i + 1}" for i in range(n)]
                + [f"pwm{i + 1}" for i in range(n)])
        arr = np.array(self.log) if self.log else np.zeros((0, len(cols)))
        np.savetxt(self.dir / "log.csv", arr, delimiter=",", header=",".join(cols), comments="", fmt="%.5g")
        return {c: arr[:, i] for i, c in enumerate(cols)}


def fly(args):
    try:
        return _fly(args)
    except Exception as e:                                               # one case failing must not lose the others
        return dict(case=args[2], error=f"{type(e).__name__}: {e}")


def _fly(args):
    """One case: arm in Loiter, climb to 20 m on the stick, settle, then the case. Returns its numbers."""
    import numpy as np
    run, tree, case = Path(args[0]), Path(args[1]), args[2]
    job = json.loads((run / "job.json").read_text())
    folder = run / case
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir()
    ap_parm = tree / "Tools" / "autotest" / "default_params" / "copter.parm"
    files = [ap_parm, run / "params" / "defaults.parm", run / "params" / "user.parm", run / "params" / "overlay.parm"]
    b = Body(job, wind_fn(job["wind_ms"], job["turbulence"], job["wind_from_deg"]))
    n = len(b.r)
    s = Sitl(folder, tree, files, b, job["lua"])
    out = dict(case=case)
    t_hold = t_mark = None
    try:
        if not s.arm_in("LOITER"):
            out["error"] = "did not arm: " + "; ".join(m for _, m in s.texts if "Arm" in m or "PreArm" in m)[-600:]
            return out
        t_arm = s.b.t
        s.rc[2] = 1900
        s.wait(t_arm + 1.0)
        b.flying = True
        s.wait(t_arm + 25.0, until=lambda x: -x.b.pos[2] > 19.0)
        s.rc[2] = 1500
        t_hold = s.b.t + 5.0
        s.wait(t_hold)
        if case == "wind":
            s.wait(t_hold + job["hold_s"], until=lambda x: x.b.crash)
            t_mark = s.b.t
            s.rc[1] = 1000                                                # full forward stick: north, into a north wind
            s.wait(t_mark + 25.0, until=lambda x: x.b.crash)
            s.rc[1] = 1500
            s.wait(s.b.t + 8.0, until=lambda x: x.b.crash)
        elif case == "rc_loss":
            s.rc[1] = 1000
            s.wait(s.b.t + 8.0, until=lambda x: x.b.crash)
            s.rc[1] = 1500
            s.wait(s.b.t + 1.0)                                           # the centred stick reaches the firmware first
            t_mark, s.rc_lost = s.b.t, True
            s.wait(t_mark + 150.0, until=lambda x: x.b.crash or (not x.armed and x.b.on_ground))
        else:
            t_mark = s.b.t
            b.dead = 0                                                    # output 1's motor stops
            s.wait(t_mark + 30.0, until=lambda x: x.b.crash or (not x.armed and x.b.on_ground))
        out.update(mode_end={v: k for k, v in Sitl.MODES.items()}.get(s.mode, s.mode), armed_end=s.armed)
    except RuntimeError as e:
        out["error"] = str(e)
    finally:
        log = s.close()
        keys = ("ailsafe", "Radio", "rash", "otor", "Land", "RTL", "Disarm", "Thrust", "Yaw", "imbalance")
        out["texts"] = [(t, m) for t, m in s.texts if any(k in m for k in keys)][:20]
        out["log"] = str(folder / "log.csv")
    out["crash"] = b.crash
    if t_hold is None or not len(log["t"]):
        return out
    tilt = np.hypot(log["roll"], log["pitch"])
    pw = np.vstack([log[f"pwm{i + 1}"] for i in range(n)])
    sat = lambda m: round(float((pw[:, m] >= 1950).any(0).mean()), 3)    # noqa: E731
    if case == "wind" and t_mark:
        h = (log["t"] >= t_hold) & (log["t"] < t_mark)
        dn, de = log["n"][h] - log["n"][h][0], log["e"][h] - log["e"][h][0]
        pos = np.hypot(dn, de)
        out["hold"] = dict(seconds=round(float(t_mark - t_hold)), pos_max_m=round(float(pos.max()), 2),
                           pos_rms_m=round(float(np.sqrt((pos ** 2).mean())), 2),
                           alt_err_max_m=round(float(np.abs(log["d"][h] - log["d"][h][0]).max()), 2),
                           tilt_max_deg=round(float(tilt[h].max()), 1), tilt_mean_deg=round(float(tilt[h].mean()), 1),
                           throttle_mean=round(float((pw[:, h].mean() - 1000) / 1000), 3), saturated_frac=sat(h))
        f = (log["t"] >= t_mark + 8.0) & (log["t"] < t_mark + 25.0)
        if f.any():
            out["forward"] = dict(ground_speed_ms=round(float(log["vn"][f].mean()), 2),
                                  airspeed_ms=round(float((log["vn"][f] - log["wn"][f]).mean()), 2),
                                  tilt_mean_deg=round(float(tilt[f].mean()), 1), tilt_max_deg=round(float(tilt[f].max()), 1),
                                  alt_drop_m=round(float((log["d"][f] - log["d"][h][0]).max()), 2), saturated_frac=sat(f))
    elif case == "rc_loss" and t_mark:
        a = log["t"] >= t_mark
        far = np.hypot(log["n"][a], log["e"][a])
        out["after_loss"] = dict(dist_at_loss_m=round(float(far[0]), 1), dist_end_m=round(float(far[-1]), 1),
                                 modes=sorted({{v: k for k, v in Sitl.MODES.items()}.get(int(m), int(m)) for m in log["mode"][a]}, key=str),
                                 landed=bool(b.on_ground and not s.armed and not b.crash),
                                 t_to_land_s=round(b.t - t_mark, 1) if b.on_ground and not s.armed else None)
    elif case == "motor_out" and t_mark:
        a = log["t"] >= t_mark
        out["after_motor_out"] = dict(yaw_rate_max_dps=round(float(np.abs(log["r"][a]).max())), tilt_max_deg=round(float(tilt[a].max()), 1),
                                      descent_max_ms=round(float(log["vd"][a].max()), 1),
                                      alt_lost_m=round(float((log["d"][a] - log["d"][a][0]).max()), 1),
                                      drift_m=round(float(np.hypot(log["n"][a][-1] - log["n"][a][0], log["e"][a][-1] - log["e"][a][0])), 1))
    return out


def report(job, outs):
    n = len(job["model"]["rotors"])
    by = {o["case"]: o for o in outs}
    find = []
    w = f"{job['wind_ms']:g} m/s and {job['turbulence']} turbulence"
    for o in outs:
        if o.get("error"):
            find.append(dict(code="sim_failed", level="function", where=o["case"], msg=o["error"]))
    o = by.get("wind", {})
    if o.get("crash"):
        find.append(dict(code="crashed", level="safety", where="wind", msg=f"it came down in {w}: {o['crash']}"))
    if h := o.get("hold"):
        if h["pos_max_m"] > 5 or h["saturated_frac"] > 0.05:
            find.append(dict(code="cant_hold", level="function", where="wind", msg=(
                f"holding in {w} it wandered {h['pos_max_m']} m with the motors pinned {h['saturated_frac']:.0%} of the time")))
        elif h["pos_max_m"] > 2 or h["tilt_max_deg"] > 30:
            find.append(dict(code="loose_hold", level="improve", where="wind", msg=(
                f"holding in {w}: {h['pos_max_m']} m off its spot at worst, {h['tilt_max_deg']} deg of tilt")))
    if (f := o.get("forward")) and f["ground_speed_ms"] < 1.0:
        find.append(dict(code="no_headway", level="function", where="wind", msg=(
            f"at full stick into {job['wind_ms']:g} m/s it makes {f['ground_speed_ms']} m/s over the ground")))
    if (o := by.get("rc_loss")) and not o.get("error"):
        a = o.get("after_loss") or {}
        if o.get("crash") or not a.get("landed") or a.get("dist_end_m", 99) > 5:
            find.append(dict(code="no_return", level="safety", where="rc_loss", msg=(
                f"with the radio lost {a.get('dist_at_loss_m')} m out it ended {a.get('dist_end_m')} m from home, "
                f"landed {a.get('landed')}, modes {a.get('modes')}, crash {o.get('crash')}: check FS_THR_ENABLE and RTL")))
    if (o := by.get("motor_out")) and not o.get("error") and n >= 6 and o.get("crash"):
        # ArduPilot's own MotorFail autotest expects only an octocopter to survive; a hex X spins up on its yaw
        find.append(dict(code="motor_out_crash", level="function" if n >= 8 else "improve", where="motor_out", msg=(
            f"it came down after output 1 stopped ({o['crash']}, yaw up to {o['after_motor_out']['yaw_rate_max_dps']} deg/s)"
            + (f": with {n} rotors it should fly on {n - 1}" if n >= 8 else
               ": ArduPilot only expects an octocopter to ride out a motor; a coaxial or octo layout, or motors canted "
               "a few degrees for yaw, would"))))
    notes = [f"ArduCopter {AP_TAG} SITL, the real firmware, with the user's params less a flight controller's own "
             f"sensors, ports and radio ({len(job['left_out'])} left out); thrust to weight {job['thrust_to_weight']}, "
             f"MOT_THST_HOVER {job['hover_throttle']}; drag from {job['cda_from']}",
             "est: the pack holds full voltage and there is no battery failsafe; the ground is flat with no tip-over; "
             "GPS, compass and baro are SITL's own (clean)"]
    if n == 4 and "motor_out" in by:
        notes.append("a quad can't fly on three motors: motor_out shows how it comes down, not whether it survives")
    return dict(cases=outs, findings=find, notes=notes, frame=job["frame"], wind=dict(ms=job["wind_ms"], turbulence=job["turbulence"],
                from_deg=job["wind_from_deg"]), params_left_out=job["left_out"])


def worker(run):
    from concurrent.futures import ProcessPoolExecutor
    job = json.loads((run / "job.json").read_text())
    try:
        tree = built()
        if not tree:
            stage(run, stage="building ArduPilot")
            tree = build(run, job["uv"])
        stage(run, stage="flying")
        with ProcessPoolExecutor(len(job["cases"])) as ex:
            outs = list(ex.map(fly, [(str(run), str(tree), c) for c in job["cases"]]))
        res = report(job, outs)
        res.update(run_dir=str(run), minutes=round((time.time() - job["started"]) / 60, 1))
        (run / "result.json").write_text(json.dumps(res, indent=1, default=float))
        stage(run, stage="done")
    except Exception as e:                                               # the status tool reports it
        stage(run, stage="failed", error=f"{type(e).__name__}: {e}")
        raise


if __name__ == "__main__":
    worker(Path(sys.argv[1]))
