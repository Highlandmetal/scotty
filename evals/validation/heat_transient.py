"""heat_check's time stepping (implicit Euler, 1 s) on one part warming up, against the same heat balance integrated
apart from the tool.

A 5 W, 50 mm cube of 100 g (cp 900 J/kg K, emissivity 0.9) in still 20 C air: C dT/dt = Q - G(T) (T - T_air), with
G(T) the cube's films written out from Incropera (heat.py's correlation(): Churchill & Chu on the sides, the plate
correlations on top and bottom, radiation), at the cube's own temperature.
The reference: classical Runge-Kutta at 0.05 s, 20 times finer than the tool's step, at 2, 4, 8, 16 and 32 minutes.
A closed-form bound is asserted too: with the film frozen at its settled value G_s the rise is the exponential
(Q / G_s)(1 - exp(-G_s t / C)); the real film is weaker while the cube is cooler, so the cube must run warmer than
that (17.7 K against 16.8 K at 8 min). The tool reports temperatures to 0.1 C, which is the 0.4 % seen at 2 and 4 min.
There is no mesh: the only discretisation is the time step.
"""
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import err_pct, save  # noqa: E402
from heat import run  # noqa: E402

Q, SIDE, MASS_G, CP, AIR, EPS = 5.0, 0.05, 100.0, 900.0, 20.0, 0.9
C = MASS_G / 1000 * CP


def conductance(ts):
    """The cube's films to the air (W/K) at surface temperature ts: one pass of heat.py's correlation()."""
    if ts - AIR < 1e-9:
        return 4 * EPS * 5.670e-8 * (AIR + 273.15) ** 3 * 6 * SIDE ** 2          # radiation only: no buoyancy yet
    tf = (ts + AIR) / 2 + 273.15
    nu, k, pr = 1.5e-5 * (tf / 293.15) ** 1.75, 0.0257 * (tf / 293.15) ** 0.85, 0.71
    ra = lambda L: 9.81 / tf * (ts - AIR) * L ** 3 / (nu * nu / pr)             # noqa: E731
    side_nu = (0.825 + 0.387 * ra(SIDE) ** (1 / 6) / (1 + (0.492 / pr) ** (9 / 16)) ** (8 / 27)) ** 2
    lc = SIDE / 4
    h_a = (4 * side_nu * k / SIDE + 0.81 * ra(lc) ** 0.25 * k / lc) * SIDE ** 2
    t, ta = ts + 273.15, AIR + 273.15
    return h_a + EPS * 5.670e-8 * (t * t + ta * ta) * (t + ta) * 6 * SIDE ** 2


def reference(seconds, dt=0.05):
    f = lambda T: (Q - conductance(T) * (T - AIR)) / C                          # noqa: E731
    T = AIR
    for _ in range(int(round(seconds / dt))):
        k1 = f(T)
        k2 = f(T + dt / 2 * k1)
        k3 = f(T + dt / 2 * k2)
        k4 = f(T + dt * k3)
        T += dt / 6 * (k1 + 2 * k2 + 2 * k3 + k4)
    return T


def main():
    t0 = time.time()
    cube = dict(id="esc", mass_g=MASS_G, heat_W=Q, box=[SIDE * 1000] * 3, pos=[0, 0, 0], thermal=dict(emissivity=EPS))
    tool = lambda minutes: run([cube], [dict(name="on", minutes=minutes, ambient_c=AIR)])["esc"]   # noqa: E731
    rows, levels = [], []
    for minutes in (2, 4, 8, 16, 32):
        got, want = tool(minutes)["end_c"], reference(minutes * 60)
        levels.append(dict(minutes=minutes, reference_c=round(want, 3), scotty_c=got))
        rows.append(dict(quantity=f"rise after {minutes} min (K), against Runge-Kutta at 0.05 s", published=round(want - AIR, 2),
                         scotty=round(got - AIR, 2), error_pct=err_pct(got - AIR, want - AIR)))
    steady = tool(32)["steady_c"]
    g_s = Q / (steady - AIR)
    frozen = (Q / g_s) * (1 - math.exp(-g_s * 480 / C))
    at8 = levels[2]["scotty_c"] - AIR
    assert at8 > frozen, (at8, frozen)                 # a film that weakens as the cube cools can only leave it warmer
    save("heat_transient", rows, t0, levels=levels, settled_conductance_W_K=round(g_s, 4), time_constant_s=round(C / g_s, 1),
         frozen_film_rise_at_8_min_K=round(frozen, 2))


if __name__ == "__main__":
    main()
