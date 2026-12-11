"""flutter_check (Theodorsen strips and Yates's modified strip analysis, V-g) against two published cases.

1. The Goland wing: a uniform cantilever 6.096 m long, chord 1.829 m, EI 9.77e6 N m2, GJ 0.987e6 N m2, 35.71 kg/m,
   elastic axis at 33 % chord, centre of mass at 43 %, 8.64 kg m2/m about it, air at 1.02 kg/m3. Published flutter
   speed 137 m/s (Goland, J. Appl. Mech. 12, 1945; as re-solved by many since, e.g. Patil, Hodges & Cesnik, J. Aircraft
   38, 2001). The beam is cut into strips: three strip counts as the resolution study (61 is what the tool uses).
2. AGARD 445.6, wall-mounted models in air (Yates, NASA TM-100492, 1987, its appendix NASA TN D-1616), every point
   under Mach 0.7 in table II with a flutter frequency (weakened 2.5 ft models 3 and 4, solid 2.5 ft models 1 and 2,
   the solid 3.75 ft model; all the panels geometrically similar). The 2.5 ft panel:
   panel span 0.762 m, root chord 0.559 m, tip 0.368 m, 45 deg quarter-chord sweep, NACA 65A004 streamwise. Elastic axis
   at 50 % chord (its 43.15 deg sweep in figure 1 puts it there); the centre of mass and radius of gyration are the
   65A004 section's own (the models were homogeneous laminated mahogany). Mass and the measured first bending and torsion natural frequencies (f_h1, f_t1) from table I,
   the flutter points (Mach, density, speed, frequency) from table II. x is forward (the tool's default), so the tip's leading edge sits
   at -x: swept back. The tool's strips are normal to the elastic axis with the sweep terms, at the tunnel's speed of
   sound (V / Mach): by default Yates's modified strip analysis (the lift-curve slope and aerodynamic centre of each
   strip from a vortex lattice at the Mach number, J. Aircraft 3(1), 1966; the method TM-100492's appendix itself
   used), and with aero="strip" 2D strips with Prandtl-Glauert. The Goland wing is run incompressible on 2D strips, as
   published (its 137 m/s is a strip-theory answer); its lifting-surface speed is recorded, not scored.
"""
import json
import math
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import err_pct, save  # noqa: E402

from scotty import flutter, server  # noqa: E402

FT, SLUG, SLUG_FT3 = 0.3048, 14.5939, 515.379
C, L = 1828.8, 6096.0
GOLAND = dict(name="goland", sections=[[0, 0, 0, C, 0], [0, L, 0, C, 0]],
              structure=dict(EI_Nm2=9.77e6, GJ_Nm2=0.987e6, mass_kg_m=35.71, ea_frac=0.33, cg_frac=0.43,
                             r_cg_frac=(8.64 / 35.71) ** 0.5 / (C / 1000)))

# NACA 65A004: x/c and half-thickness z/c (TM-100492 table I)
X = [0, .005, .0075, .0125, .025, .05, .075, .1, .15, .2, .25, .3, .35, .4, .45, .5, .55, .6, .65, .7, .75, .8, .85, .9, .95, 1]
Z = [0, .00304, .00368, .00469, .00647, .00875, .01059, .01213, .01459, .01645, .01788, .01892, .01962, .01997, .01996,
     .01954, .01868, .01743, .01586, .01402, .01195, .00967, .00729, .00490, .00250, .00009]
# table I and II: model, mass slugs, f_h1 and f_t1 (the measured first bending and torsion natural modes, coupled, as
# the tool fits them; table I's f_alpha is the report's uncoupled torsion, 0.03-0.3 % lower) Hz; Mach, rho slugs/ft3,
# V ft/s, omega rad/s
# every point measured in air under Mach 0.7 with a flutter frequency (the 1.25 ft model did not flutter); span ft
AGARD = [dict(model="weakened model 4", span=2.5, mass=0.12143, f_h=9.80, f_t=39.20, mach=0.338, rho=0.00221, v=383.4, w=137.5),
         dict(model="weakened model 3", span=2.5, mass=0.12764, f_h=9.60, f_t=38.10, mach=0.499, rho=0.000830, v=565.8, w=128.1),
         dict(model="weakened model 3", span=2.5, mass=0.12764, f_h=9.60, f_t=38.10, mach=0.678, rho=0.000404, v=759.1, w=113.0),
         dict(model="solid 2.5 ft model 1", span=2.5, mass=0.14347, f_h=14.60, f_t=47.70, mach=0.451, rho=0.00216, v=507.8, w=194.1),
         dict(model="solid 2.5 ft model 2", span=2.5, mass=0.14658, f_h=14.10, f_t=50.70, mach=0.463, rho=0.00209, v=522.9, w=192.2),
         dict(model="solid 3.75 ft", span=3.75, mass=0.51304, f_h=8.60, f_t=32.30, mach=0.496, rho=0.00194, v=569.0, w=125.6)]


def trap(y, x):
    return sum((x[i + 1] - x[i]) * (y[i] + y[i + 1]) / 2 for i in range(len(x) - 1))


def section():
    """The solid section's centre of mass and radius of gyration, as fractions of the chord."""
    a = trap(Z, X)
    xc = trap([x * z for x, z in zip(X, Z)], X) / a
    return xc, math.sqrt(trap([(x - xc) ** 2 * z for x, z in zip(X, Z)], X) / a)


def run(tmp, surf, rho, sound=0.0, aero="lifting_surface"):
    (tmp / "d.json").write_text(json.dumps(dict(flight=dict(surfaces=[surf]))))
    r = server.flutter_check(str(tmp / "d.json"), rho=rho, sound_ms=sound, aero=aero)
    assert "error" not in r, r
    return r["surfaces"][surf["name"]]


def main():
    t0 = time.time()
    tmp = Path(tempfile.mkdtemp())
    g = run(tmp, GOLAND, 1.02, aero="strip")
    g3 = run(tmp, GOLAND, 1.02)
    strips = []
    for n in (21, 61, 181):
        s = flutter.strips(GOLAND["sections"], GOLAND["structure"], n)
        v, f, *_ = flutter.flutter(s["s"], s["b"], s["a"], s["m"], s["s_a"], s["i_a"], s["ei"], s["gj"], 1.02)
        strips.append(dict(strips=n, flutter_ms=round(v, 2), flutter_hz=round(f, 2)))
    rows = [dict(quantity="Goland: flutter speed (m/s)", published=137.0, scotty=g["flutter_ms"], error_pct=err_pct(g["flutter_ms"], 137.0)),
            dict(quantity="Goland, lifting surface (not scored: 137 is 2D strip theory): flutter speed (m/s)", published=None,
                 scotty=g3["flutter_ms"], error_pct=None)]
    cg, rg = section()
    agard = []
    for c in AGARD:
        k = c["span"] / 2.5                                  # "all of the wing panels were geometrically similar" (TM-100492)
        cr, ct, span = 1.833 * k * FT * 1000, 1.208 * k * FT * 1000, c["span"] * FT * 1000
        le_tip = span * math.tan(math.radians(45)) + 0.25 * (cr - ct)
        surf = dict(name="agard", sections=[[0, 0, 0, cr, 0], [-le_tip, span, 0, ct, 0]],
                    structure=dict(f_bend_Hz=c["f_h"], f_tors_Hz=c["f_t"], mass_kg=c["mass"] * SLUG, ea_frac=0.50,
                                   cg_frac=round(cg, 4), r_cg_frac=round(rg, 4)))
        r = run(tmp, surf, c["rho"] * SLUG_FT3, c["v"] * FT / c["mach"])
        r2 = run(tmp, surf, c["rho"] * SLUG_FT3, c["v"] * FT / c["mach"], aero="strip")
        v = c["v"] * FT
        agard.append(dict(model=c["model"], mach=c["mach"], rho=round(c["rho"] * SLUG_FT3, 4), measured_ms=round(v, 1),
                          measured_hz=round(c["w"] / (2 * math.pi), 2), scotty=r))
        rows.append(dict(quantity=f"AGARD 445.6 {c['model']}, Mach {c['mach']}: flutter speed (m/s)",
                         published=round(v, 1), scotty=r["flutter_ms"], error_pct=err_pct(r["flutter_ms"], v)))
        rows.append(dict(quantity=f"AGARD 445.6 {c['model']}, Mach {c['mach']}: flutter frequency (Hz)",
                         published=round(c["w"] / (2 * math.pi), 2), scotty=r["flutter_Hz"],
                         error_pct=err_pct(r["flutter_Hz"], c["w"] / (2 * math.pi))))
        rows.append(dict(quantity=f"AGARD 445.6 {c['model']}, Mach {c['mach']}, 2D strips: flutter speed (m/s)",
                         published=round(v, 1), scotty=r2["flutter_ms"], error_pct=err_pct(r2["flutter_ms"], v)))
    save("flutter", rows, t0, goland=g, goland_strips=strips, agard=agard, section=dict(cg_frac=round(cg, 4), r_cg_frac=round(rg, 4)))


if __name__ == "__main__":
    main()
