"""Plane sim: ArduPlane's own firmware (SITL) flying the plane fixed_wing models: a hand launch and climb to a loiter,
the same in wind and gusts, a lost radio, an AUTO circuit and, with a pack, loitering until the battery failsafe acts.

Through flight_sim's JSON backend, not ArduPilot's own JSBSim one: SIM_JSBSim drives JSBSim's command-line program
over a socket (installed separately, with its own aircraft folder and script); here the jsbsim Python package that
fixed_wing already uses steps inside flight_sim's 1 kHz lockstep loop, so the wind, the radio, the pack, the ports and
the logs are flight_sim's own code. The physics:
- fixed_wing's model: mass, centre of mass and inertia from the placed parts; AeroSandbox's derivatives and drag
  polar; the JSBSim aircraft fixed_wing writes and checks against its linear model, here with the lift held at CLmax
  past the stall (no break, est)
- ailerons: strip theory on the lift slope over their span (the wing's aileron {chord_frac 0.25, span [0.55, 0.95] of
  the half span, max_deg 20}; those numbers, est, when not given), no adverse yaw; a rudder (a surface's rudder
  {chord_frac, max_deg 25}; none if not given): the vortex lattice with that surface turned; the elevator
  fixed_wing's, to elevator_max_deg
- the motor: thrust_N times the throttle, constant with speed (as fixed_wing), a 0.1 s lag (est); with flight.pack
  the thrust falls with the volts squared and the pack draws the larger of full_W x throttle^1.5 (static) and thrust x
  airspeed / 0.5 (prop and motor, est)
- wind: flight_sim's mean and Dryden gusts; the hand: held 1.5 m up, launch_deg nose up, pushed along the nose to
  launch_ms over 0.3 s
- the ground: touching it after the launch is a crash (no case lands)
The params: ArduPlane's own defaults; under the user's, from the model: the airspeeds, TRIM_THROTTLE and
PTCH_TRIM_DEG at cruise (without an airspeed sensor TECS reads pitch as a climb and adds throttle), TECS_CLMB_MAX,
TECS_SINK_MIN and TECS_RLL2THR (the turn's own drag), TKOFF_LVL_PITCH, WP_LOITER_RAD and TKOFF_THR_MINACC (hand
launch); over them what the sim needs: outputs 1 aileron, 2 elevator, 3 throttle, 4 rudder (the real one's mixing is
its own setup), no airspeed sensor unless flight.airspeed_sensor. status() is flight_sim's.
"""
from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

if __package__:
    from . import fixed_wing as FW, flight_sim as FS
else:                                                                     # the worker, run as a file under uv
    import importlib.util

    def _load(name):
        spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(f"{name}.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    FW, FS = _load("fixed_wing"), _load("flight_sim")

AP_TAG = FS.AP_TAG.replace("Copter", "Plane")                             # the same commit
PKGS = FS.PKGS + FW.PKGS
G, RHO, M_FT, N_LBF = FS.G, FW.RHO, FW.M_FT, FW.N_LBF
CASES = ("takeoff", "wind", "rc_loss", "mission", "battery")            # battery: with flight.pack
MODES = dict(MANUAL=0, CIRCLE=1, FBWA=5, CRUISE=7, AUTO=10, RTL=11, LOITER=12, TAKEOFF=13, GUIDED=15)
NAMES = {v: k for k, v in MODES.items()}
DROP = re.compile(r"^(SERVO\d|ARSPD)")                                    # the sim sets its own outputs and airspeed
TKOFF_ALT = 50.0                                                          # ArduPlane's default; the mission flies there too


def start(spec: dict) -> dict:
    from .cfd import new_run
    if sys.platform.startswith("win"):
        return {"error": "plane_sim needs macOS or Linux: ArduPilot's SITL doesn't build on Windows itself (run Scotty in WSL)"}
    uv = shutil.which("uv")
    if not uv:
        return {"error": "uv is not installed: see https://docs.astral.sh/uv/ (it fetches pymavlink, JSBSim and ArduPilot's build tools)"}
    if not FS.built("plane") and not FS.built() and not FS.prebuilt_here() and not shutil.which("git"):
        return {"error": "git is needed to fetch ArduPilot (the first run builds it)"}
    p = plan(spec)
    if "error" in p:
        return p
    job = dict(p["job"], uv=uv, started=time.time())
    stem = re.sub(r"[^\w-]", "_", str(json.loads(Path(job["design"]).read_bytes()).get("name") or Path(job["design"]).stem))
    run = Path(spec["run_dir"]) if spec.get("run_dir") else new_run(FS.ROOT, f"plane-{stem}")
    (run / "params").mkdir(parents=True, exist_ok=True)
    (run / "params" / "user.parm").write_text(p["user"])
    (run / "job.json").write_text(json.dumps(job, indent=1))
    cmd = [uv, "run", "--no-project", "--quiet"] + [a for k in PKGS for a in ("--with", k)] + ["python", "-I", __file__, str(run)]
    with open(run / "worker.log", "w") as log:
        pid = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, start_new_session=True, stdin=subprocess.DEVNULL).pid
    FS.put(run / "status.json", json.dumps(dict(pid=pid, stage="starting")))
    tree = FS.built("plane")
    return dict(run_dir=str(run), status="started", cases=job["cases"],
                ardupilot=str(tree) if tree else (f"not here yet: this run fetches ArduPilot's own {AP_TAG} build first (7 MB)"
                                                  if FS.prebuilt_here() else f"not built yet: this run builds {AP_TAG} first"),
                next="flight_sim_status with this run_dir: the cases take a few minutes together (the battery case longer)")


def plan(spec: dict) -> dict:
    """fixed_wing's job, the cases, the controls and the pack, checked; the user's params less what the sim sets."""
    from . import flight
    job = FW.job_of(spec)
    if "error" in job:
        return job
    design = Path(spec["design"]).resolve()
    fl = dict(json.loads(design.read_bytes()).get("flight") or {}, **(spec.get("flight") or {}))
    cases = spec.get("cases") or [c for c in CASES if c != "battery" or fl.get("pack")]
    if bad := [c for c in cases if c not in CASES]:
        return {"error": f"cases: {bad}? Each one of {', '.join(CASES)}"}
    turb = spec.get("turbulence") or "light"
    if turb not in FS.W20:
        return {"error": f"turbulence: one of {', '.join(FS.W20)}"}
    wind = float(spec.get("wind_ms", 5.0))
    if not 0 <= wind <= 25:
        return {"error": "wind_ms: 0 to 25"}
    surfs = fl.get("surfaces") or []
    a = dict(dict(chord_frac=0.25, span=[0.55, 0.95], max_deg=20.0), **(surfs[0].get("aileron") or {}))
    try:
        ok = 0 < float(a["chord_frac"]) <= 1 and 0 <= float(a["span"][0]) < float(a["span"][1]) <= 1
    except (TypeError, ValueError, IndexError, KeyError):
        ok = False
    if not ok:
        return {"error": "flight.surfaces[0].aileron: chord_frac 0 to 1, span [inner, outer] fractions of the half span"}
    rud = next(({"surface": k, "chord_frac": float(s["rudder"].get("chord_frac", 0.3)), "max_deg": float(s["rudder"].get("max_deg", 25.0))}
                for k, s in enumerate(surfs) if s.get("rudder") is not None), None)
    params = spec.get("params_path")
    if params and not Path(params).is_file():
        params = design.parent / params
        if not params.is_file():
            return {"error": f"no params file at {spec['params_path']}"}
    given = flight.read_params(params) if params else {}
    kept = {k: v for k, v in given.items() if not (FS.DROP.match(k) or DROP.match(k))}
    pack = None
    if pk := fl.get("pack"):
        cell = pk.get("cell", "lipo")
        if cell not in FS.OCV or not pk.get("series") or not pk.get("capacity_mah") or not pk.get("full_W"):
            return {"error": "flight.pack: series, capacity_mah (a cell's), cell (li-ion, lipo or lihv) and full_W (battery "
                             "power at full throttle, from the motor's data or a bench run)"}
        par, cap = int(pk.get("parallel", 1)), float(pk["capacity_mah"]) / 1000
        pack = dict(cell=cell, series=int(pk["series"]), parallel=par, ah=cap, temp_c=float(pk.get("temp_c", 25.0)),
                    charge=float(pk.get("charge", 1.0)), full_W=float(pk["full_W"]), avionics_W=float(pk.get("avionics_W", 3.0)),
                    r_cell=float(pk["r_cell_mohm"]) / 1000 if pk.get("r_cell_mohm") else FS.R_AH[cell] / cap,
                    cell_g=float(pk.get("cell_g", 70.0 if cell == "li-ion" else 25.0 * cap)),
                    v_full=int(pk["series"]) * FS.OCV[cell][-1])
        kept.setdefault("BATT_CAPACITY", round(par * cap * 1000))
    if "battery" in cases and not pack:
        return {"error": "the battery case needs flight.pack: {series, capacity_mah, cell li-ion|lipo|lihv, full_W}"}
    job = {k: v for k, v in job.items() if k not in ("cg", "R", "jsbsim", "speeds")}
    job.update(design=str(design), params=str(params) if params else None, cases=cases, wind_ms=wind, turbulence=turb,
               wind_from_deg=float(spec.get("wind_from_deg", 0.0)), hold_s=float(spec.get("hold_s", 120.0)),
               launch_ms=float(spec.get("launch_ms") or 0), launch_deg=float(spec.get("launch_deg", 10.0)),
               aileron=dict(surface=0, chord_frac=float(a["chord_frac"]), span=[float(x) for x in a["span"]],
                            max_deg=float(a["max_deg"]), given=bool(surfs[0].get("aileron"))),
               rudder=rud, pack=pack, airspeed_sensor=bool(fl.get("airspeed_sensor")), user=kept,
               left_out=sorted(set(given) - set(kept)))
    return dict(job=job, user="".join(f"{k},{v:.10g}\n" for k, v in kept.items()))


# ---------------------------------------------------------------------------------------- below: the worker, under uv
def model(run, job):
    """fixed_wing's derivatives plus the ailerons and rudder, the JSBSim aircraft, and the params the model gives."""
    import aerosandbox as asb
    import numpy as np
    D, ref, pol = FW.aero(job)
    if D["Cma"] >= 0:
        raise ValueError("it is unstable in pitch (static margin below 0): fixed_wing shows where the centre of mass must go")
    S, b, W = ref["S"], ref["b"], job["mass"] * G
    a, w = job["aileron"], job["surfaces"][job["aileron"]["surface"]]
    y, c = np.abs(np.array(w["xyz"])[:, 1]), np.array(w["chord"])
    ys = np.linspace(a["span"][0], a["span"][1], 41) * y.max()
    f = np.interp(ys, y, c) * ys
    D["Clda"] = 2 * D["CLa"] * FW.tau(a["chord_frac"]) * float(((f[1:] + f[:-1]) / 2 * np.diff(ys)).sum()) / (S * b)
    r = job["rudder"]
    if r:                                                                 # the fin turned 1 deg, its flap's share of that
        sc = lambda x: float(np.asarray(x).ravel()[0])                   # noqa: E731
        op, res = asb.OperatingPoint(velocity=20.0, alpha=0.0), dict(spanwise_resolution=10, chordwise_resolution=6)
        runs = [asb.VortexLatticeMethod(FW.airplane(dict(job, surfaces=[dict(s, elevator=1.0 if k == r["surface"] and on else None)
                                                                         for k, s in enumerate(job["surfaces"])]), float(on),
                                                    fuselage=False), op, **res).run() for on in (0, 1)]
        d = {k: (sc(runs[1][k]) - sc(runs[0][k])) * math.degrees(1) * FW.tau(r["chord_frac"]) for k in ("CY", "Cl", "Cn")}
        sg = 1.0 if d["Cn"] > 0 else -1.0                                 # + rudder yaws it right, as ArduPilot's servo
        D.update(CYdr=sg * d["CY"], Cldr=sg * d["Cl"], Cndr=sg * d["Cn"])
    D["CLmax"] = pol["clmax"]
    (run / "jsbsim" / "aircraft" / "scotty").mkdir(parents=True, exist_ok=True)
    (run / "jsbsim" / "aircraft" / "scotty" / "scotty.xml").write_text(FW.jsbsim_xml(job, D, ref, pol))
    vs = math.sqrt(2 * W / (RHO * S * pol["clmax"]))
    cl, cd = np.array(pol["cl"]), np.array(pol["cd"])
    k = int(np.argmax(np.where(cl > 0.1, cl / cd, 0)))
    cruise = max(math.sqrt(2 * W / (RHO * S * cl[k])), 1.5 * vs)
    tr = FW.trim(job, D, ref, pol, cruise)
    if tr["T"] >= job["thrust"]:
        raise ValueError(f"it can't hold level flight at {cruise:.1f} m/s: that needs {tr['T']:.1f} N of the {job['thrust']:g} N thrust_N")
    vmax = next((V for V in np.arange(cruise, 200.0, 0.5) if FW.trim(job, D, ref, pol, V)["T"] > job["thrust"]), 200.0)
    slow = FW.trim(job, D, ref, pol, 1.3 * vs)
    gam = math.degrees(math.asin(min(max((job["thrust"] - slow["T"]) / W, 0.0), 1.0)))
    climb = (job["thrust"] - tr["T"]) * cruise / W
    clmb, sink = round(min(5.0, max(0.5, 0.5 * climb)), 1), round(max(0.3, cruise * tr["CD"] / tr["CL"]), 1)
    turn = FW.trim(dict(job, mass=job["mass"] * math.sqrt(2)), D, ref, pol, cruise)["T"] - tr["T"]   # 45 deg: 1/cos^2 - 1 = 1
    parm = dict(AIRSPEED_STALL=round(vs, 1), AIRSPEED_MIN=max(5, math.ceil(1.3 * vs)), AIRSPEED_CRUISE=round(cruise, 1),
                AIRSPEED_MAX=round(max(min(0.9 * vmax, 3 * cruise), cruise + 2)), TRIM_THROTTLE=max(1, round(100 * tr["T"] / job["thrust"])), PTCH_TRIM_DEG=round(math.degrees(tr["alpha"]), 1),
                TECS_CLMB_MAX=clmb, TECS_SINK_MIN=sink, TECS_RLL2THR=round(turn / job["thrust"] * G * (clmb + sink), 1),
                TKOFF_LVL_PITCH=int(min(15, max(3, round(0.5 * gam + math.degrees(slow["alpha"]))))), TKOFF_THR_MINACC=15,
                WP_LOITER_RAD=int(max(60, round(cruise ** 2 / (G * math.tan(math.radians(30)))))))
    (run / "params" / "model.parm").write_text("".join(f"{k},{v:g}\n" for k, v in parm.items()))
    mdl = dict(stall_ms=vs, cruise_ms=cruise, max_ms=float(vmax), climb_ms=climb, climb_deg=gam, params=parm, clmax=pol["clmax"],
               derivatives={k: round(float(v), 4) for k, v in D.items() if k != "x_np"}, static_margin_pct=round(-100 * D["Cma"] / D["CLa"], 1),
               aileron_rad=math.radians(job["aileron"]["max_deg"]), elevator_rad=math.radians(job["elevator_max_deg"]),
               rudder_rad=math.radians(r["max_deg"]) if r else 0.0, launch_ms=job["launch_ms"] or round(1.25 * vs, 1))
    (run / "model.json").write_text(json.dumps(mdl, indent=1, default=float))
    over = ("SERVO1_FUNCTION,4\nSERVO2_FUNCTION,19\nSERVO3_FUNCTION,70\nSERVO4_FUNCTION,21\n"
            + "".join(f"SERVO{i}_MIN,1000\nSERVO{i}_MAX,2000\nSERVO{i}_TRIM,{1000 if i == 3 else 1500}\nSERVO{i}_REVERSED,0\n" for i in range(1, 5))
            + ("ARSPD_TYPE,100\nARSPD_USE,1\n" if job["airspeed_sensor"] else "ARSPD_TYPE,0\nARSPD_USE,0\n")
            + f"BATT_MONITOR,{4 if job['pack'] else 0}\nFLTMODE_CH,8\n" + "".join(f"FLTMODE{i},0\n" for i in range(1, 7))
            + "".join(f"RC{i}_MIN,1000\nRC{i}_MAX,2000\nRC{i}_TRIM,{1000 if i == 3 else 1500}\n" for i in range(1, 9))
            + "INS_GYR_CAL,0\n" + "".join(f"INS_ACC{n}{k}_{x},{v}\n" for n in ("", "2") for k, v in (("OFFS", 0.001), ("SCAL", 1.001))
                                           for x in "XYZ"))   # SITL's own: calibrated, as models/plane.parm
    (run / "params" / "overlay.parm").write_text(over)
    return mdl


def q_of(r, p, y):
    cr, sr, cp, sp, cy, sy = math.cos(r / 2), math.sin(r / 2), math.cos(p / 2), math.sin(p / 2), math.cos(y / 2), math.sin(y / 2)
    return [cr * cp * cy + sr * sp * sy, sr * cp * cy - cr * sp * sy, cr * sp * cy + sr * cp * sy, cr * cp * sy - sr * sp * cy]


class Plane:
    """The design as JSBSim flies it, in flight_sim's frames (NED from home, FRD body, SI); in the hand until launch()."""
    def __init__(self, job, mdl, wind, root):
        import numpy as np
        self.job, self.mdl, self.wind, self.root = job, mdl, wind, root
        self.q = np.array(q_of(0.0, math.radians(job["launch_deg"]), 0.0))
        self.t, self.pos, self.vel, self.om = 0.0, np.array([0.0, 0.0, -1.5]), np.zeros(3), np.zeros(3)
        self.sf = FS.quat_to_R(self.q).T @ np.array([0.0, 0.0, -G])
        p0, z3 = self.pos.copy(), np.zeros(3)
        self.held, self.release = (lambda t: (p0, z3, z3)), None
        self.fdm, self.crash, self.flying = None, None, False
        self.thr = self.airspeed = self.alpha = self.cl = 0.0
        self.ctl = np.zeros(3)
        pk = job.get("pack")
        self.pack = FS.Pack(pk) if pk else None
        self.volt, self.amps, self.mah = (pk["v_full"] if pk else 0.0), 0.0, 0.0

    def launch(self, t0, push=0.3):
        """The hand pushes it along its nose to launch_ms over push seconds from t0, then lets go."""
        import numpy as np
        th = math.radians(self.job["launch_deg"])
        d, p0, z3 = np.array([math.cos(th), 0.0, -math.sin(th)]), self.pos.copy(), np.zeros(3)
        a = self.mdl["launch_ms"] / push

        def hand(t):
            tau = min(max(t - t0, 0.0), push)
            return p0 + 0.5 * a * tau * tau * d, a * tau * d, (a * d if t0 <= t < t0 + push else z3)
        self.held, self.release = hand, t0 + push

    def _start(self):
        import jsbsim
        f = jsbsim.FGFDMExec(str(self.root), None)
        f.set_debug_level(0)
        f.load_model("scotty")
        f.set_dt(0.001)
        r, p, y = FS.euler(self.q)
        uvw = FS.quat_to_R(self.q).T @ self.vel / M_FT                   # over the ground, as JSBSim's ic takes it
        for k, x in (("ic/h-agl-ft", -self.pos[2] / M_FT), ("ic/phi-rad", r), ("ic/theta-rad", p), ("ic/psi-true-rad", y),
                     ("ic/u-fps", uvw[0]), ("ic/v-fps", uvw[1]), ("ic/w-fps", uvw[2])):
            f[k] = float(x)
        f.run_ic()
        self.ne0 = self.pos[:2].copy()                                   # where it left the hand: JSBSim's start
        return f

    def step(self, pwm, dt):
        import numpy as np
        g = np.array([0.0, 0.0, G])
        self.ctl = np.clip((np.array([pwm[0], pwm[1], pwm[3]], float) - 1500.0) / 500.0, -1.0, 1.0)
        self.thr += (min(max((pwm[2] - 1000.0) / 1000.0, 0.0), 1.0) - self.thr) * min(dt / 0.1, 1.0)
        sag = (self.volt / self.pack.p["v_full"]) ** 2 if self.pack else 1.0   # thrust_N is at a full pack
        if self.pack:
            pk = self.pack.p
            T = self.job["thrust"] * self.thr * sag                       # the larger of static and cruise power (est)
            self.amps = (max(pk["full_W"] * self.thr ** 1.5, T * self.airspeed / 0.5) + pk["avionics_W"]) / max(self.volt, 1.0)
            self.volt = self.pack.voltage(self.amps, dt)
            self.mah += self.amps * dt / 3.6
        if self.held and self.release is not None and self.t >= self.release:
            self.held, self.flying = None, True
        if self.held:
            self.pos, self.vel, acc = (np.array(x, float) for x in self.held(self.t))
            self.sf = FS.quat_to_R(self.q).T @ (acc - g)
        elif self.crash is None:
            if self.fdm is None:
                self.fdm = self._start()
            f = self.fdm
            w = self.wind(self.t) / M_FT
            f["atmosphere/wind-north-fps"], f["atmosphere/wind-east-fps"], f["atmosphere/wind-down-fps"] = (float(x) for x in w)
            m = self.mdl
            f["fcs/left-aileron-pos-rad"] = float(self.ctl[0] * m["aileron_rad"])
            f["fcs/elevator-pos-rad"] = float(-self.ctl[1] * m["elevator_rad"])  # ArduPilot's + is nose up; fixed_wing's nose down
            f["fcs/rudder-pos-rad"] = float(self.ctl[2] * m["rudder_rad"])
            f["external_reactions/thrust/magnitude"] = self.job["thrust"] * self.thr * sag / N_LBF
            f.run()
            v = np.array([f["velocities/v-north-fps"], f["velocities/v-east-fps"], f["velocities/v-down-fps"]]) * M_FT
            self.vel = v                                                  # JSBSim's own position and specific force (its eye at the CG)
            self.pos = np.array([self.ne0[0] + f["position/from-start-neu-n-ft"] * M_FT, self.ne0[1] + f["position/from-start-neu-e-ft"] * M_FT,
                                 -f["position/h-agl-ft"] * M_FT])
            self.q = np.array(q_of(f["attitude/phi-rad"], f["attitude/theta-rad"], f["attitude/psi-rad"]))
            self.om = np.array([f["velocities/p-rad_sec"], f["velocities/q-rad_sec"], f["velocities/r-rad_sec"]])
            self.sf = np.array([f[f"accelerations/a-pilot-{k}-ft_sec2"] for k in "xyz"]) * M_FT
            self.airspeed, self.alpha, self.cl = f["velocities/vt-fps"] * M_FT, f["aero/alpha-rad"], f["aero/cl"]
            if self.pos[2] >= 0.0:
                r, p, _ = FS.euler(self.q)
                self.crash = dict(t=round(self.t, 2), speed_ms=round(float(np.linalg.norm(v)), 1), descent_ms=round(float(v[2]), 1),
                                  pitch_deg=round(math.degrees(p)), roll_deg=round(math.degrees(r)))
                self.pos[2], self.vel, self.om = 0.0, np.zeros(3), np.zeros(3)
                self.sf = FS.quat_to_R(self.q).T @ -g
        self.t += dt

    def json(self, rc):
        out = dict(timestamp=round(self.t, 6), imu=dict(gyro=self.om.tolist(), accel_body=self.sf.tolist()),
                   position=self.pos.tolist(), velocity=self.vel.tolist(), quaternion=self.q.tolist())
        if self.job["airspeed_sensor"]:
            out["airspeed"] = round(self.airspeed, 3)
        if self.pack:
            out["battery"] = dict(voltage=round(self.volt, 3), current=round(self.amps, 3))
        if rc is not None:
            out["rc"] = {f"rc_{i + 1}": int(v) for i, v in enumerate(rc)}
        return (json.dumps(out, separators=(",", ":")) + "\n").encode()

    def row(self, pwm, mode, armed):
        r, p, y = FS.euler(self.q)
        return [self.t, *self.pos, *self.vel, math.degrees(r), math.degrees(p), math.degrees(y), *[math.degrees(x) for x in self.om],
                *self.wind(self.t), mode, armed, self.airspeed, math.degrees(self.alpha), self.cl, self.thr, *self.ctl,
                self.volt, self.amps, self.mah]

    def cols(self):
        return "t n e d vn ve vd roll pitch yaw p q r wn we wd mode armed airspeed alpha cl thr ail elev rud volt amps mah".split()


class Sitl(FS.Sitl):
    MODES, BIN = MODES, "arduplane"

    def upload(self, items):
        """A mission by MAVLink's mission protocol: items (command, p1, p2, north_m, east_m, alt_m) after home."""
        mav = self.mavutil.mavlink
        lat0, lon0 = (float(x) for x in FS.HOME.split(",")[:2])
        rows = [(16, 0, 0, 0.0, 0.0, 0.0)] + list(items)
        with self.lock:
            self.mav.mav.mission_count_send(1, 1, len(rows), 0)
        t0 = time.time()
        while time.time() - t0 < 60:
            with self.lock:
                m = self.mav.recv_match(type=["MISSION_REQUEST_INT", "MISSION_REQUEST", "MISSION_ACK"], blocking=False)
            if m is None:
                time.sleep(0.005)
                continue
            if m.get_type() == "MISSION_ACK":
                return m.type == 0
            cmd, p1, p2, n, e, alt = rows[m.seq]
            lat, lon = lat0 + math.degrees(n / 6378137.0), lon0 + math.degrees(e / 6378137.0 / math.cos(math.radians(lat0)))
            with self.lock:
                self.mav.mav.mission_item_int_send(1, 1, m.seq, mav.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT, cmd, 0, 1, p1, p2, 0, 0,
                                                   int(lat * 1e7), int(lon * 1e7), alt, 0)
        return False


def circle(n, e):
    """The least-squares circle through the points: centre (north, east) and radius."""
    import numpy as np
    A = np.column_stack([2 * n, 2 * e, np.ones(len(n))])
    (cn, ce, k), *_ = np.linalg.lstsq(A, n * n + e * e, rcond=None)
    return float(cn), float(ce), float(math.sqrt(max(k + cn * cn + ce * ce, 0.0)))


def fly(args):
    try:
        return _fly(args)
    except Exception as e:                                               # one case failing must not lose the others
        return dict(case=args[2], error=f"{type(e).__name__}: {e}")


def _fly(args):
    """One case: armed in TAKEOFF (AUTO for the mission) held 1.5 m up, thrown, climbs to TKOFF_ALT, then the case."""
    import numpy as np
    run, tree, case = Path(args[0]), Path(args[1]), args[2]
    job, mdl = json.loads((run / "job.json").read_bytes()), json.loads((run / "model.json").read_bytes())
    eff = dict(mdl["params"], **job["user"])
    R = abs(float(eff.get("WP_LOITER_RAD", 60)))
    folder = run / case
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir()
    calm = case == "takeoff"
    b = Plane(job, mdl, FS.wind_fn(0.0 if calm else job["wind_ms"], "none" if calm else job["turbulence"], job["wind_from_deg"]),
              run / "jsbsim")
    s = Sitl(folder, tree, [run / "params" / f for f in ("model.parm", "user.parm", "overlay.parm")], b, [])
    out, t_rel, t_alt, t_mark, rect = dict(case=case), None, None, None, None
    try:
        s.wait(5.0)                                                       # SITL up before anything is sent
        if case == "mission":                                             # a rectangle north then east of home, twice
            L = max(300.0, round(30 * mdl["cruise_ms"]))
            rect = [(L, 0.0), (L, round(2 * L / 3)), (0.0, round(2 * L / 3)), (0.0, 0.0)]
            items = [(22, float(eff["TKOFF_LVL_PITCH"]), 0, 0.0, 0.0, TKOFF_ALT)] + [(16, 0, 0, n, e, TKOFF_ALT) for n, e in rect]
            if not s.upload(items + [(177, 2, 1, 0.0, 0.0, 0.0)]):
                out["error"] = "the mission upload failed"
                return out
        if not s.arm_in("AUTO" if case == "mission" else "TAKEOFF"):
            out["error"] = "did not arm: " + "; ".join(m for _, m in s.texts if "rm" in m)[-600:]
            return out
        b.launch(s.b.t + 2.0)
        s.wait(b.release + 0.01)
        t_rel = b.release
        s.wait(t_rel + 120.0, until=lambda x: x.b.crash or -x.b.pos[2] > TKOFF_ALT - 3)
        t_alt = s.b.t if -b.pos[2] > TKOFF_ALT - 3 else None
        if case == "mission":
            laps = lambda x: sum("Reached waypoint #5" in m for _, m in x.texts)   # noqa: E731
            s.wait(t_rel + 900.0, until=lambda x: x.b.crash or laps(x) >= 2, wall=1800)
            out["laps"] = laps(s)
        elif t_alt and not b.crash:
            s.set_mode("LOITER")
            t_mark = s.b.t
            if case in ("takeoff", "wind"):
                s.wait(t_mark + job["hold_s"], until=lambda x: x.b.crash)
            elif case == "rc_loss":
                s.wait(t_mark + 10.0, until=lambda x: x.b.crash)
                t_mark, s.rc_lost = s.b.t, True
                s.wait(t_mark + 150.0, until=lambda x: x.b.crash)
            else:                                                         # battery: loiter until the failsafe, or empty
                s.wait(t_mark + 7200.0, until=lambda x: x.b.crash or x.b.pack.soc <= 0.02 or any("attery" in m for _, m in x.texts),
                       wall=3600)
                s.wait(s.b.t + 120.0, until=lambda x: x.b.crash or x.b.pack.soc <= 0.02, wall=600)
        out.update(mode_end=NAMES.get(s.mode, s.mode), armed_end=s.armed)
    except RuntimeError as e:
        out["error"] = str(e)
    finally:
        log = s.close()
        keys = ("ailsafe", "Radio", "RTL", "akeoff", "aypoint", "Mission", "attery", "rash", "Disarm", "stall")
        out["texts"] = [(t, m) for t, m in s.texts if any(k in m for k in keys)][:20]
        out["log"] = str(folder / "log.csv")
    out["crash"] = b.crash
    if t_rel is None or not len(log["t"]):
        return out
    a = log["t"] > t_rel + 0.05
    h = -log["d"]
    up = a & (log["t"] < (t_alt or log["t"][-1]))
    out["launch"] = dict(speed_ms=mdl["launch_ms"], lowest_m=round(float(h[a & (log["t"] < t_rel + 5)].min()), 2),
                         climb_s=round(t_alt - t_rel, 1) if t_alt else None, alpha_max_deg=round(float(log["alpha"][up].max()), 1),
                         airspeed_min_ms=round(float(log["airspeed"][up].min()), 1))
    out["stall_s"] = round(float((log["cl"][a] >= 0.999 * mdl["clmax"]).sum()) / 50, 1)   # 50 Hz rows at the lift's cap
    out["alpha_max_deg"] = round(float(log["alpha"][a].max()), 1)
    if case in ("takeoff", "wind") and t_mark:
        k = (log["t"] >= t_mark + 40) & (log["t"] < t_mark + job["hold_s"])   # out to the circle first
        if k.sum() > 50:
            cn, ce, rad = circle(log["n"][k], log["e"][k])
            r = np.hypot(log["n"][k] - cn, log["e"][k] - ce)
            alt0 = float(h[log["t"] >= t_mark][0])
            out["loiter"] = dict(seconds=round(float(log["t"][k][-1] - t_mark)), radius_set_m=R, radius_m=round(rad, 1),
                                 track_err_max_m=round(float(np.abs(r - R).max()), 1), track_err_rms_m=round(float(np.sqrt(((r - R) ** 2).mean())), 1),
                                 alt_err_max_m=round(float(np.abs(h[k] - alt0).max()), 1), bank_max_deg=round(float(np.abs(log["roll"][k]).max())),
                                 airspeed_ms=round(float(log["airspeed"][k].mean()), 1), throttle_mean=round(float(log["thr"][k].mean()), 2))
    if case == "rc_loss" and t_mark:
        k = log["t"] >= t_mark
        end = log["t"] >= log["t"][-1] - 45
        cn, ce, rad = circle(log["n"][end], log["e"][end])
        out["after_loss"] = dict(dist_at_loss_m=round(float(np.hypot(log["n"][k][0], log["e"][k][0]))),
                                 modes=sorted({NAMES.get(int(m), int(m)) for m in log["mode"][k]}, key=str),
                                 circle_centre_from_home_m=round(math.hypot(cn, ce), 1), circle_radius_m=round(rad, 1),
                                 dist_end_max_m=round(float(np.hypot(log["n"][end], log["e"][end]).max())), alt_end_m=round(float(h[end].mean()), 1))
    if case == "mission" and rect:
        hit = [t for t, m in s.texts if "Reached waypoint #2" in m]
        last = [t for t, m in s.texts if "Reached waypoint #5" in m]
        if hit and last:
            k = (log["t"] >= hit[0]) & (log["t"] <= last[-1])
            P = np.array(rect + rect[:1])
            xy = np.column_stack([log["n"][k], log["e"][k]])
            dists = []
            for p0, p1 in zip(P[:-1], P[1:]):
                d = p1 - p0
                u = np.clip(((xy - p0) @ d) / (d @ d), 0, 1)
                dists.append(np.linalg.norm(xy - (p0 + u[:, None] * d), axis=1))
            x = np.min(dists, 0)
            out["circuit"] = dict(size_m=[rect[0][0], rect[1][1]], laps=out.get("laps"), xtrack_max_m=round(float(x.max()), 1),
                                  xtrack_rms_m=round(float(np.sqrt((x ** 2).mean())), 1),
                                  alt_err_max_m=round(float(np.abs(h[k] - TKOFF_ALT).max()), 1), seconds=round(float(last[-1] - hit[0])))
    if case == "battery" and t_mark:
        k = a
        low = next((t for t, m in s.texts if "attery" in m and t >= t_rel), None)
        pk = b.pack.p                                                     # the charge when the failsafe sent it home, not after
        at_low = pk.get("charge", 1.0) - float(log["mah"][log["t"] >= low][0]) / (1000 * pk["parallel"] * pk["ah"]) if low else b.pack.soc
        out["battery"] = dict(minutes_to_low=round((low - t_rel) / 60, 1) if low else None, minutes_flown=round((b.t - t_rel) / 60, 1),
                              modes=sorted({NAMES.get(int(m), int(m)) for m in log["mode"][k]}, key=str),
                              dist_end_m=round(float(np.hypot(log["n"][-1], log["e"][-1]))), charge_left=round(max(at_low, 0.0), 3),
                              charge_end=round(b.pack.soc, 3),
                              mah_used=round(b.mah), cell_v_min=round(float(log["volt"][k].min()) / b.pack.p["series"], 2),
                              amps_mean=round(float(log["amps"][k].mean()), 1))
    return out


def report(job, mdl, outs):
    by, find = {o["case"]: o for o in outs}, []
    minacc = float(dict(mdl["params"], **job["user"]).get("TKOFF_THR_MINACC", 0))
    push = mdl["launch_ms"] / 0.3                                         # the hand's push, m/s^2
    w = f"{job['wind_ms']:g} m/s and {job['turbulence']} turbulence"
    for o in outs:
        where = o["case"] + ("" if o["case"] == "takeoff" else f" ({w})")
        if o.get("error"):
            find.append(dict(code="sim_failed", level="function", where=o["case"], msg=o["error"]))
        if o.get("crash"):
            find.append(dict(code="crashed", level="safety", where=where, msg=f"it hit the ground: {o['crash']}" + (
                f"; the throw's push ({push:.0f} m/s^2) is under TKOFF_THR_MINACC ({minacc:g}): the motor never started"
                if push < minacc and o.get("launch", {}).get("climb_s") is None else "")))
        if o.get("stall_s", 0) >= 0.5:
            find.append(dict(code="stalled", level="safety", where=where, msg=(
                f"{o['stall_s']} s at the stall's CL ({mdl['clmax']:.2f}, alpha up to {o['alpha_max_deg']} deg)"
                + (f", lowest {o['launch']['lowest_m']} m after the throw at {o['launch']['speed_ms']} m/s" if o.get("launch") else "")
                + ": raise AIRSPEED_MIN, lower TKOFF_LVL_PITCH, or throw faster")))
        elif (ln := o.get("launch")) and not o.get("crash") and ln["lowest_m"] < 1.0:
            find.append(dict(code="launch_low", level="improve", where=where, msg=(
                f"after the throw at {ln['speed_ms']} m/s it sank to {ln['lowest_m']} m before it climbed: throw faster (launch_ms) or harder")))
        if (ln := o.get("launch")) and not o.get("crash") and ln["climb_s"] is None and not o.get("error"):
            find.append(dict(code="no_climb", level="function", where=where, msg=f"it never reached {TKOFF_ALT:g} m in 2 minutes"))
        if lo := o.get("loiter"):
            R = lo["radius_set_m"]
            if lo["alt_err_max_m"] > 10 or lo["track_err_rms_m"] > 0.3 * R:
                find.append(dict(code="cant_hold", level="function", where=where, msg=(
                    f"loitering it strayed {lo['alt_err_max_m']} m in height and {lo['track_err_rms_m']} m (RMS) off its {R:g} m circle")))
            elif lo["alt_err_max_m"] > 5 or lo["track_err_max_m"] > 0.3 * R:
                find.append(dict(code="loose_hold", level="improve", where=where, msg=(
                    f"loitering: {lo['alt_err_max_m']} m off its height and {lo['track_err_max_m']} m off its {R:g} m circle at worst")))
        if c := o.get("circuit"):
            if c["xtrack_rms_m"] > 15 or c["alt_err_max_m"] > 15:
                find.append(dict(code="cant_track", level="function", where=where, msg=(
                    f"round the {c['size_m'][0]:g} x {c['size_m'][1]:g} m circuit: {c['xtrack_rms_m']} m (RMS) off the legs, "
                    f"{c['alt_err_max_m']} m off its height at worst")))
            elif c["xtrack_max_m"] > 40 or c["alt_err_max_m"] > 8:
                find.append(dict(code="loose_track", level="improve", where=where, msg=(
                    f"round the circuit: {c['xtrack_max_m']} m off a leg and {c['alt_err_max_m']} m off its height at worst "
                    "(the corners count: L1 turns early)")))
        elif o["case"] == "mission" and not o.get("error") and not o.get("crash"):
            find.append(dict(code="cant_track", level="function", where=where, msg=f"it didn't fly the circuit (laps {o.get('laps')})"))
    if (o := by.get("rc_loss")) and not o.get("error") and not o.get("crash"):
        a = o.get("after_loss") or {}
        if "RTL" not in a.get("modes", []) or a.get("circle_centre_from_home_m", 1e9) > 30:
            find.append(dict(code="no_return", level="safety", where="rc_loss", msg=(
                f"with the radio lost {a.get('dist_at_loss_m')} m out it ended circling {a.get('circle_centre_from_home_m')} m from "
                f"home, modes {a.get('modes')}: check THR_FAILSAFE 1 and FS_LONG_ACTN (1: RTL)")))
    if (o := by.get("battery")) and not o.get("error") and (bt := o.get("battery")):
        pk = job["pack"]
        v25 = sum(FS.OCV[pk["cell"]][4:6]) / 2                              # the cell at rest with 25 % left (OCV_SOC 0.2, 0.3)
        if bt["minutes_to_low"] is None or "RTL" not in bt["modes"]:
            find.append(dict(code="battery_down", level="safety", where="battery", msg=(
                f"loitering until the pack ran down ({bt['minutes_flown']} min, {bt['charge_left']:.0%} left) the battery failsafe "
                + ("never fired" if bt["minutes_to_low"] is None else f"fired at {bt['minutes_to_low']} min but it didn't return")
                + f": set BATT_LOW_VOLT (about {v25:.2f} V a cell, a quarter left: {v25 * pk['series']:.1f}) with BATT_FS_VOLTSRC 1 "
                "(resting volts: the climb's sag won't trip it), or BATT_LOW_MAH; and BATT_FS_LOW_ACT 1 (RTL)")))
        elif bt["charge_left"] < 0.15:
            find.append(dict(code="battery_thin", level="improve", where="battery", msg=(
                f"the failsafe sent it home with {bt['charge_left']:.0%} left after {bt['minutes_to_low']} min: a plane still has to "
                f"glide in and land; raise BATT_LOW_VOLT to about {v25 * pk['series']:.1f} or set BATT_LOW_MAH for 25 %")))
    a = job["aileron"]
    notes = [f"ArduPlane {AP_TAG} SITL, the real firmware, flying fixed_wing's model in JSBSim (static margin "
             f"{mdl['static_margin_pct']} %, stall {mdl['stall_ms']:.1f} m/s, cruise {mdl['cruise_ms']:.1f} m/s, top {mdl['max_ms']:.0f} m/s); "
             f"params from the model under the user's: {mdl['params']}; {len(job['left_out'])} of the user's left out (outputs, airspeed, "
             "the flight controller's own sensors, ports and radio)",
             "est: " + ("ailerons as given" if a["given"] else f"no aileron given: {a['chord_frac']:g} of the chord over {a['span']} of the half span")
             + f" (Clda {mdl['derivatives']['Clda']:.3f}, strip theory, no adverse yaw); "
             + (f"rudder Cndr {mdl['derivatives']['Cndr']:.3f}; " if job["rudder"] else "no rudder; ")
             + "thrust constant with speed; lift held at CLmax past the stall (no break or spin); "
             + ("" if job["airspeed_sensor"] else "no airspeed sensor (ArduPlane flies on its synthetic airspeed); ")
             + "GPS, compass and baro are SITL's own (clean); nothing lands: RTL ends circling home"]
    return dict(cases=outs, findings=find, notes=notes, model={k: mdl[k] for k in ("stall_ms", "cruise_ms", "max_ms", "climb_ms", "params")},
                wind=dict(ms=job["wind_ms"], turbulence=job["turbulence"], from_deg=job["wind_from_deg"]), params_left_out=job["left_out"])


def worker(run):
    from concurrent.futures import ProcessPoolExecutor
    job = json.loads((run / "job.json").read_bytes())
    try:
        tree = FS.built("plane")
        if not tree:
            FS.stage(run, stage="building ArduPilot")
            tree = FS.build(run, job["uv"], "plane")
        FS.stage(run, stage="the model")
        mdl = model(run, job)
        FS.stage(run, stage="flying")
        with ProcessPoolExecutor(len(job["cases"])) as ex:
            outs = list(ex.map(fly, [(str(run), str(tree), c) for c in job["cases"]]))
        res = report(job, mdl, outs)
        res.update(run_dir=str(run), minutes=round((time.time() - job["started"]) / 60, 1))
        FS.put(run / "result.json", json.dumps(res, indent=1, default=float))
        FS.stage(run, stage="done")
    except Exception as e:                                               # the status tool reports it
        FS.stage(run, stage="failed", error=f"{type(e).__name__}: {e}")
        raise


if __name__ == "__main__":
    worker(Path(sys.argv[1]))
