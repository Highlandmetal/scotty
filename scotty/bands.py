"""Numeric uncertainty bands on a result, from the errors measured in docs/validation.md: where the true value has
been found relative to Scotty's, as [low, high] percent (band_pct) or in the output's own units (band). Each says what
it rests on. A band is what the benchmarks showed, not a bound: a design unlike them can be off by more.
Keep these in step with docs/validation.md when a benchmark is re-run.
"""
from __future__ import annotations


def truth(*errors_pct):
    """Scotty's measured errors (Scotty / published - 1, %) as where the truth lies relative to Scotty's value (%)."""
    t = [100 * (1 / (1 + e / 100) - 1) for e in errors_pct]
    return [round(min(t), 1), round(max(t), 1)]


STRESS = dict(max_deflection_mm=dict(band_pct=truth(-0.87, -0.9), basis="cantilever against beam theory"),
              peak_away_MPa=dict(band_pct=truth(0.03, 0.7, -2.4, 0.01), basis="NAFEMS LE1, plate with a hole (default and settled "
                                 "mesh), Lame cylinder; a peak at a sharp inside corner has no settled value: see mesh_check"),
              first_mode_hz=dict(band_pct=truth(0.4, -0.4), basis="cantilever's first two modes against Euler-Bernoulli"))
AIRFLOW = dict(drag_N=dict(band_pct=truth(-0.6, -46.8, -52.6), basis="sharp-edged bluff body +0.6 % (cube, Cd 1.05); a smooth "
                           "round body under Re 3e5 reads low, up to +111 % (sphere at Re 1.3e5, fully turbulent, finest and "
                           "coarse meshes): the wide side is for round bodies (a smooth_body_low_re finding says so)"))
AIRFLOW_TR = dict(drag_N=dict(band_pct=truth(-67.2, -82.3, -88.8), basis="transition: true, one benchmark: a sphere at Re 1.3e5 read "
                              "0.154, 0.083, 0.053 and 0.083 on four meshes for 0.47 (the steady wake closes); untested on "
                              "streamlined bodies"))
SU2_SUB = dict(lift_N=dict(band_pct=truth(-3.8, -3.9, 3.4), basis="NACA 0012 at Mach 0.5, 2 deg, across meshes"))
SU2_TRANS = dict(lift_N=dict(band_pct=truth(8.3), basis="NACA 0012 at Mach 0.8, 1.25 deg (shocks)"),
                 pressure_drag_N=dict(band_pct=truth(6.5), basis="NACA 0012 at Mach 0.8, wave drag"))
ROTOR = dict(ct=dict(band_pct=truth(-5.1, 0.3, 0.1, -1.6, -4.6, 1.5, 0.8, 5.5, 11.5, 7.6, 12.2, 9.7), basis="five UIUC props' "
                     "static thrust (APC 10x5, DA4002 5 and 9 in, DA4022 5 and 9 in), Reynolds number at 75 % radius over 20,000"),
             cp=dict(band_pct=truth(7.3, 1.9, -2.6, -4.8, -6.0, -8.7, -9.6, 18.9, 18.5, 19.9, 18.8, 11.7), basis="the same "
                     "points' power (the drag factor fitted to the APC's)"))
ROTOR_LOW_RE = dict(ct=dict(band_pct=truth(-21.1, -9.2, -13.7), basis="UIUC's 5 in DA4002 and DA4022 at Reynolds numbers "
                            "11,000-19,000 at 75 % radius: read thrust as a lower bound"),
                    cp=dict(band_pct=truth(-0.3, -0.7, 18.4), basis="the same points' power"))
FLUTTER = dict(band_pct=truth(-6.6, -10.0, -14.0, -6.6, -2.6, -11.0), basis="AGARD 445.6, six measured points (45 deg sweep, "
               "Mach 0.34-0.68, three model sizes), modified strip analysis; no measured unswept case")
FLUTTER_STRIP = dict(band_pct=truth(-17.4, -17.5, -20.3, -18.0, -13.5, -20.5), basis="AGARD 445.6, six measured points: 2D "
                     "strips read swept wings low")
ROTORDYN = dict(band_pct=truth(-0.2, 0.03, -0.3), basis="Jeffcott rotor, Friswell's Example 5.9.5 and a pinned shaft, for "
                "the bearings given: the bearing stiffness, an input, moves a real rotor's criticals far more")


def uncertainty(tool: str, out: dict) -> dict:
    """The bands that apply to this tool's result, keyed by the output they qualify."""
    if tool == "stress_and_modes":
        u = {k: v for k, v in STRESS.items() if k in out}
        if out.get("modes"):
            u["modes.0.hz"] = STRESS["first_mode_hz"]
        return u
    if tool == "flutter_check":
        u, strip = {}, out.get("aero") == "strip"
        for name, s in (out.get("surfaces") or {}).items():
            if s.get("flutter_ms") is None:
                continue
            u[f"surfaces.{name}.flutter_ms"] = (FLUTTER if not strip else FLUTTER_STRIP if abs(s.get("sweep_deg") or 0) > 10
                                                else dict(band_pct=truth(0.2), basis="Goland wing (unswept, 2D strips as published), one benchmark"))
        return u
    if tool == "rotor_dynamics" and out.get("criticals"):
        return {f"criticals.{i}.rpm": ROTORDYN for i in range(len(out["criticals"]))}
    if tool == "airflow_status" and "drag_N" in out:
        return dict(AIRFLOW_TR if out.get("transition") else AIRFLOW)
    if tool == "airflow_compressible_status" and "drag_N" in out:
        return dict(SU2_TRANS if (out.get("mach") or 0) >= 0.7 else SU2_SUB)
    if tool == "rotor_hover" and (out.get("curve") or out.get("hover")):
        rows = {f"curve.{i}": r for i, r in enumerate(out.get("curve") or [])} | ({"hover": out["hover"]} if out.get("hover") else {})
        return {f"{at}.{k}": v for at, r in rows.items()
                for k, v in (ROTOR_LOW_RE if (r.get("re_75") or 1e9) < 20000 else ROTOR).items()}
    if tool == "fixed_wing" and "margin_pct_mac" in (out.get("static") or {}):
        return {"static.margin_pct_mac": dict(band=[0.0, 1.8], basis="trainer's neutral point 1.8 % of the chord forward of "
                                              "the hand formula's: the true margin may be that much larger")}
    return {}
