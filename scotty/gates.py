"""Iteration stopping criteria: mesh independence, residual and conservation checks, DFM and factor-of-safety gates.

A run that has not settled, a part that cannot be made, or a local stress over the allowable is a fail. These helpers
name the limit and whether it holds; they never loosen a check to make a number.
"""
from __future__ import annotations

MESH_PCT = 2.0          # % change from the coarser mesh past which the answer is not independent of the mesh
RESIDUAL = 1e-4         # last initial residual a steady RANS field must reach
MASS_PCT = 2.0          # % inlet-to-outlet mass imbalance
ENERGY_PCT = 5.0        # % heat in vs heat out, when a heat load is given
FOS = 1.0               # allowable / local peak; under this the part yields


def finding(code, level, where, msg):
    return dict(code=code, level=level, where=where, msg=msg)


def mesh_change_pct(fine, coarse):
    """How far a scalar moved from the coarser mesh, as a percent of the finer value."""
    if fine is None or coarse is None:
        return None
    return abs(fine - coarse) / max(abs(fine), 1e-12) * 100


def mesh_independent(fine, coarse, limit=MESH_PCT):
    """True when the finer mesh moved the answer by at most `limit` percent."""
    ch = mesh_change_pct(fine, coarse)
    return ch is not None and ch <= limit, ch


def residuals_ok(residuals, limit=RESIDUAL):
    """True when every named field's last initial residual is at or under `limit`. residuals: {name: value}."""
    if not residuals:
        return False, residuals or {}
    bad = {k: v for k, v in residuals.items() if v is None or v > limit}
    return not bad, bad


def conservation_ok(in_flux, out_flux, limit_pct=MASS_PCT):
    """True when |in + out| / |in| is within limit_pct (outlet flux is negative when it leaves)."""
    if in_flux is None or out_flux is None or abs(in_flux) < 1e-18:
        return False, None
    err = abs(in_flux + out_flux) / abs(in_flux) * 100
    return err <= limit_pct, err


def energy_ok(heat_in, heat_out, limit_pct=ENERGY_PCT):
    """True when heat leaving the fluid matches the heat put in, within limit_pct."""
    if heat_in is None or heat_out is None or abs(heat_in) < 1e-18:
        return False, None
    err = abs(heat_out - heat_in) / abs(heat_in) * 100
    return err <= limit_pct, err


def fos_ok(safety_factor, minimum=FOS):
    return safety_factor is not None and safety_factor >= minimum


def dfm_ok(findings):
    """True when no finding is safety or function: improve alone does not fail a made part."""
    return not any(f.get("level") in ("safety", "function") for f in findings or [])


def iteration_stop(mesh_change=None, residuals=None, mass_err_pct=None, energy_err_pct=None,
                   safety_factor=None, findings=None, mesh_limit=MESH_PCT):
    """Whether an iteration may stop, and why not. All given checks must hold."""
    reasons = []
    if mesh_change is not None and mesh_change > mesh_limit:
        reasons.append(f"the answer moved {mesh_change:.1f} % from the coarser mesh (limit {mesh_limit:g} %)")
    if residuals is not None:
        ok, bad = residuals_ok(residuals)
        if not ok:
            reasons.append("residuals still over the limit: " + ", ".join(f"{k} {v:.2g}" for k, v in bad.items()))
    if mass_err_pct is not None and mass_err_pct > MASS_PCT:
        reasons.append(f"mass imbalance {mass_err_pct:.1f} % (limit {MASS_PCT:g} %)")
    if energy_err_pct is not None and energy_err_pct > ENERGY_PCT:
        reasons.append(f"energy imbalance {energy_err_pct:.1f} % (limit {ENERGY_PCT:g} %)")
    if safety_factor is not None and not fos_ok(safety_factor):
        reasons.append(f"factor of safety {safety_factor:.2f} is under {FOS:g}")
    if findings is not None and not dfm_ok(findings):
        reasons.append("a DFM gate failed")
    return dict(stop=not reasons, reasons=reasons)


def screen_fail(coarse, limits):
    """True when a coarse screening run already misses a hard limit, so a fine mesh is not worth starting.

    coarse: {pressure_drop_Pa, residual, mass_err_pct, max_c, ...}; limits: the same keys with the allowed values
    (pressure_drop_Pa and max_c are maxima; residual and mass_err_pct too).
    """
    why = []
    if (lim := limits.get("pressure_drop_Pa")) is not None and (v := coarse.get("pressure_drop_Pa")) is not None and v > lim:
        why.append(f"pressure drop {v:.3g} Pa is over the {lim:g} Pa allowed")
    if (lim := limits.get("max_c")) is not None and (v := coarse.get("max_c")) is not None and v > lim:
        why.append(f"peak temperature {v:.1f} C is over the {lim:g} C allowed")
    if (lim := limits.get("mass_err_pct")) is not None and (v := coarse.get("mass_err_pct")) is not None and v > lim:
        why.append(f"mass imbalance {v:.1f} % on the coarse mesh")
    if (lim := limits.get("residual")) is not None and (v := coarse.get("residual")) is not None and v > lim:
        why.append(f"coarse residual {v:.2g} is over {lim:g}")
    return bool(why), why
