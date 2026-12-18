"""rocket_combustion (Cantera's equilibrium on NASA's thermodynamic data) against NASA's CEA code, run through RocketCEA
1.2.3 on 14 Dec 2026 (`uv run --with rocketcea`: CEA_Obj.get_IvacCstrTc_ChmMwGam, get_Temperatures, get_Isp(frozen=1),
get_PcOvPe, get_SpeciesMassFractions) for nine propellant pairs and five mixtures rich enough to make soot, at the same
mixture ratio, chamber pressure and area ratio, in vacuum; and the RL10A-3-3A's delivered Isp against its ideal. An
equilibrium model has no mesh.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import save  # noqa: E402

from scotty import server  # noqa: E402

QUANTITIES = ("chamber temperature (K)", "c* (m/s)", "vacuum Isp, shifting (s)", "vacuum Isp, frozen (s)", "chamber molecular weight",
              "chamber gamma (equilibrium)", "throat temperature (K)", "exit temperature (K)", "pc / pe")
# (fuel, oxidizer, of, pc_bar, area_ratio, water in the oxidiser %): CEA's values in QUANTITIES' order
CEA = {("lh2", "lox", 6.0, 70, 40, 0): (3485.02, 2304.57, 451.686, 430.536, 13.4604, 1.14016, 3292.37, 1440.64, 459.244),
       ("methane", "lox", 3.4, 50, 20, 0): (3506.22, 1833.22, 353.102, 330.571, 21.5784, 1.12924, 3340.36, 2102.93, 159.214),
       ("rp1", "lox", 2.6, 68.9476, 20, 0): (3676.93, 1795.10, 343.776, 321.683, 23.4831, 1.13715, 3492.61, 2080.83, 166.912),
       ("ethanol", "lox", 1.5, 20, 8, 0): (3189.07, 1720.31, 304.283, 292.831, 22.1710, 1.13456, 3018.54, 1885.52, 55.2916),
       ("propane", "lox", 2.8, 30, 15, 0): (3498.12, 1810.54, 340.676, 319.022, 22.0363, 1.13160, 3330.96, 2127.24, 113.806),
       ("htpb", "n2o", 7.0, 30, 5, 0): (3389.39, 1608.07, 272.200, 258.269, 26.7531, 1.14964, 3195.04, 2208.10, 29.552),
       ("rp1", "h2o2", 7.0, 30, 10, 10): (2744.62, 1611.94, 288.373, 283.333, 21.6341, 1.13829, 2576.03, 1445.94, 76.908),
       ("ethanol", "n2o", 4.5, 20, 5, 0): (3110.05, 1582.11, 265.780, 255.937, 25.3322, 1.14795, 2922.55, 1856.67, 31.490),
       ("methane_gas", "gox", 3.0, 10, 4, 0): (3310.04, 1863.47, 309.818, 295.844, 19.7371, 1.12700, 3158.28, 2522.02, 19.938)}
SOOTY = ("chamber temperature (K)", "throat temperature (K)", "exit temperature (K)", "c* (m/s)", "vacuum Isp, shifting (s)", "pc / pe",
         "solid carbon in the chamber (mass %)", "solid carbon at the throat (mass %)", "solid carbon at the exit (mass %)")
# mixtures that make soot, (fuel, oxidizer, of, pc_bar, area_ratio): CEA's values in SOOTY's order
RICH = {("rp1", "lox", 0.8, 20, 5): (1365.99, 1265.55, 968.58, 1303.7, 221.59, 27.615, 14.36, 15.31, 21.97),
        ("rp1", "lox", 0.4, 20, 5): (1157.59, 1097.8, 866.78, 1133.6, 193.676, 26.406, 38.59, 39.91, 45.78),
        ("methane", "lox", 0.8, 20, 5): (1122.49, 1064.06, 833.6, 1303.72, 222.222, 26.981, 8.71, 10.76, 18.76),
        ("htpb", "n2o", 1.5, 20, 5): (1755.68, 1572.1, 1008.04, 1279.17, 213.666, 31.34, 18.02, 18.12, 20.01),
        ("ethanol", "lox", 0.3, 20, 5): (1061.7, 1011.57, 801.56, 1110.08, 189.564, 26.566, 12.07, 13.69, 19.78)}


def main():
    t0, rows = time.time(), []
    for (fuel, ox, of, pc, eps, water), cea in CEA.items():
        r = server.rocket_combustion(fuel=fuel, oxidizer=ox, of=of, pc_bar=pc, area_ratio=eps, pa_bar=0, oxidizer_water_pct=water)
        assert "error" not in r, r
        e = r["equilibrium"]
        mine = (e["chamber"]["T_K"], e["cstar_ms"], e["isp_vacuum_s"], r["frozen"]["isp_vacuum_s"], e["chamber"]["molecular_weight"],
                e["chamber"]["gamma_equilibrium"], e["throat"]["T_K"], e["exit"]["T_K"], pc / e["exit"]["p_bar"])
        name = f"{ox}{' ' + str(100 - water) + ' %' if water else ''} / {fuel}, O/F {of}, {pc:g} bar, area ratio {eps}"
        rows += [dict(quantity=f"{name}: {q}", published=c, scotty=round(g, 4), error_pct=round(100 * (g / c - 1), 3))
                 for q, c, g in zip(QUANTITIES, cea, mine)]
    for (fuel, ox, of, pc, eps), cea in RICH.items():
        r = server.rocket_combustion(fuel=fuel, oxidizer=ox, of=of, pc_bar=pc, area_ratio=eps, pa_bar=0)
        assert "error" not in r, r
        e = r["equilibrium"]
        at = [e[k] for k in ("chamber", "throat", "exit")]
        mine = (*(a["T_K"] for a in at), e["cstar_ms"], e["isp_vacuum_s"], pc / at[2]["p_bar"], *(a["solid_carbon_mass_pct"] for a in at))
        rows += [dict(quantity=f"{ox} / {fuel}, O/F {of}, {pc:g} bar, area ratio {eps}: {q}", published=c, scotty=round(g, 4),
                      error_pct=round(100 * (g / c - 1), 3)) for q, c, g in zip(SOOTY, cea, mine)]
    # a fired engine: the RL10A-3-3A as NASA's engine model, matched to Pratt & Whitney's test data, gives it (TM-107318, 1997,
    # table 2.5.1: O/F 5.26, 482 psia at the injector face, area ratio 61). Ideal against delivered: the gap is the engine's losses
    e = server.rocket_combustion(fuel="lh2", oxidizer="lox", of=5.26, pc_bar=33.23, area_ratio=61, pa_bar=0)
    for kind, r in (("shifting", e["equilibrium"]), ("frozen", e["frozen"])):
        rows.append(dict(quantity=f"RL10A-3-3A: delivered vacuum Isp against the ideal, {kind} (s)", published=440.3, scotty=r["isp_vacuum_s"],
                         error_pct=round(100 * (r["isp_vacuum_s"] / 440.3 - 1), 3)))
    save("rocket", rows, t0)
    worst = max(rows[:-2], key=lambda r: abs(r["error_pct"]))
    print(f"{len(rows)} quantities, worst {worst['error_pct']:+.3f} % ({worst['quantity']})")
    for q in dict.fromkeys(QUANTITIES + SOOTY):
        errs = [r["error_pct"] for r in rows if r["quantity"].endswith(q)]
        print(f"  {q:<32} {min(errs):+.3f} to {max(errs):+.3f} %")


if __name__ == "__main__":
    main()
