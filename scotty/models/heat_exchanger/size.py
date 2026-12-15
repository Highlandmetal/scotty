"""The heat exchanger's physics and its search, in plain Python (no packages, no network, no randomness: the same spec
gives the same block). Lengths in metres and temperatures in C unless a name says otherwise.

Where each number comes from (W... are papers in Highland's learning store, read 15 Dec 2026):
- Geometry of a sheet gyroid of cell a and wall t: the surface has 3.0915 / a of area per volume (the gyroid's own
  constant), each water gets (1 - 3.0915 t / a) / 2 of the volume, and its hydraulic diameter is 4 x that share over
  the area. On W4220984747's printed core (4.6 mm cell, 0.3 mm wall) this gives 672 m2/m3, 80 % open and 2.38 mm; the
  paper measured 670, 80 % and 2.39.
- Film: Reynolds et al.'s gyroid correlation Nu = 0.49 Re^0.62 Pr^0.4 for 100 < Re < 2500 (as cited in W4390988050),
  Re on the speed in the channel and the hydraulic diameter. Against a printed 316L gyroid measured in air at Re 792
  (W4410155950, Nu 26.0) it reads 26.8. Against a printed plastic gyroid on water at Re 10 to 40 (W4220984747,
  U = 120 to 160 W/m2K) it reads 2 to 3 times too high, below its own range. So two heats are worked out: the
  formula's, and a low one with both films at FILM_LOW of it. The block is sized on the low one.
- Friction: Fanning f = 7.2 Re^-0.43 on the speed in the channel, fitted through W4396707238's simulated 1.62 at
  Re 31 and 0.30 at Re 1574 (10 mm gyroid, water), times ROUGH for as-printed walls: W4410155950 measured 50 to 70 %
  more loss than smooth-wall CFD. Each port adds 1.5 velocity heads (a sudden expansion in, a contraction out).
- Heat exchanger: effectiveness-NTU for crossflow with neither fluid mixed (Incropera eq. 11.32).
- Water: saturated-liquid table values every 10 C, 5 to 95 C, read straight between rows.
"""
import math

AREA = 3.0915             # gyroid surface per volume x cell size
FILM_LOW = 0.35           # of the formula's film, for the low heat: what the one water test supports
ROUGH = 1.6               # as-printed loss over smooth-wall CFD
PORT_HEADS = 1.5
CELL_MIN = 5.0            # mm: the finest cell in the store that was printed in metal and tested (W4410155950)
CELL_STANDS = 14.0        # mm: the coarsest cell whose channels roof themselves. Measured on this model's own shapes, 4 to 14
                          # cells across: nothing hangs to 10 mm, specks under 0.4 mm2 to 14, over 100 mm2 in all by 18
GAP_MIN = 1.5             # mm of open channel (cell / 2 - wall) for the powder to come out, est
CELLS_MIN = 4             # cells across the core: fewer and the faces, not the lattice, set the flow
RE = (100.0, 2500.0)      # the film correlation's own range

WATER = [  # C, k W/m K, nu m2/s, Pr, rho kg/m3
    (5, .571, 1.519e-6, 11.2, 1000.0), (10, .580, 1.307e-6, 9.45, 999.7), (20, .598, 1.004e-6, 7.01, 998.2),
    (30, .615, .801e-6, 5.42, 995.7), (40, .631, .658e-6, 4.33, 992.2), (50, .644, .553e-6, 3.56, 988.0),
    (60, .654, .474e-6, 2.99, 983.2), (70, .663, .413e-6, 2.56, 977.8), (80, .670, .365e-6, 2.22, 971.8),
    (90, .675, .326e-6, 1.96, 965.3), (95, .677, .310e-6, 1.85, 961.9)]
CP = 4186.0               # J/kg K, within 0.5 % over the table


CROWN = 0.5               # mm: half the flat left at the top of a port's roof, short enough to bridge


def roof(r: float) -> float:
    """Where the two 45 degree flats that roof a printed bore of radius r would meet, over its axis (mm). They stay
    inside the circle, so drilling the bore takes them off, and leave 2 x CROWN of the round top between them."""
    return CROWN + math.sqrt(r * r - CROWN ** 2)


def port_area(bore: float) -> float:
    """The open area of a port as printed (m2, bore in m): the circle less the two slivers its roof cuts off."""
    r = bore * 500
    d = roof(r) / math.sqrt(2)                           # the flats' distance from the axis
    return (math.pi * r * r - 2 * (r * r * math.acos(d / r) - d * math.sqrt(r * r - d * d))) * 1e-6


def water(t_c: float):
    """k, nu, Pr, rho at t_c, held at the table's ends."""
    t = min(max(t_c, WATER[0][0]), WATER[-1][0])
    for a, b in zip(WATER, WATER[1:]):
        if t <= b[0]:
            f = (t - a[0]) / (b[0] - a[0])
            return tuple(x + f * (y - x) for x, y in zip(a[1:], b[1:]))


def lattice(cell: float, wall: float):
    """Area per volume (1/m), one water's share of the volume, and its hydraulic diameter (m)."""
    s = AREA / cell
    void = (1 - s * wall) / 2
    return s, void, 4 * void / s


def effectiveness(ntu: float, cr: float) -> float:
    if cr < 1e-9:
        return 1 - math.exp(-ntu)
    return 1 - math.exp(ntu ** 0.22 / cr * (math.exp(-cr * ntu ** 0.78) - 1))


def state(core: float, cell: float, wall: float, k_wall: float, spec: dict, bore: float, film: float = 1.0) -> dict:
    """The block running: a cube core of edge `core` (m), hot water across one pair of faces and cold across another.
    film scales both film coefficients."""
    s, void, dh = lattice(cell, wall)
    area = s * core ** 3
    th, tc = spec["hot_in_c"], spec["cold_in_c"]
    sides = []
    q = 0.0
    for _ in range(30):                                  # properties at each water's mean temperature
        sides = []
        for t_in, lpm, sign in ((th, spec["hot_l_min"], -1), (tc, spec["cold_l_min"], 1)):
            flow = lpm / 60000
            k, nu, pr, rho = water(t_in)                 # the flow is metered at the inlet
            c = flow * rho * CP
            k, nu, pr, rho = water(t_in + sign * q / c / 2)
            v = flow / core ** 2 / void
            re = v * dh / nu
            h = film * 0.49 * re ** 0.62 * pr ** 0.4 * k / dh
            f = ROUGH * 7.2 * re ** -0.43
            port = flow / port_area(bore)
            sides.append(dict(c=c, re=re, h=h, v=v, out=t_in + sign * q / c, port_m_s=port,
                              core_pa=4 * f * core / dh * rho * v * v / 2, port_pa=2 * PORT_HEADS * rho * port * port / 2,
                              head_pa=rho * port * port / 2))
        u = 1 / (1 / sides[0]["h"] + 1 / sides[1]["h"] + wall / k_wall)
        cmin, cmax = sorted(x["c"] for x in sides)
        eps = effectiveness(u * area / cmin, cmin / cmax)
        q = eps * cmin * (th - tc)
    return dict(q=q, u=u, area=area, eps=eps, dh=dh, void=void, hot=sides[0], cold=sides[1],
                drop=max(x["core_pa"] + x["port_pa"] for x in sides))


def search(spec: dict, k_wall: float, bore: float):
    """(core mm, cell mm): the smallest cube of whole cells that moves the heat on the low estimate within the pressure
    drop allowed; when none does, the one that moves the most within it (or, failing that too, the largest). A cell that
    needs support inside (over CELL_STANDS) is taken only when no finer one does the job. A given cell_mm or core_mm is
    kept; to a core given alone the cell is fitted, so that it holds whole cells."""
    wall = spec["wall_mm"]
    cells = [c for c in range(int(CELL_MIN), 21) if c / 2 - wall >= GAP_MIN]
    if spec["cell_mm"]:
        cells = [spec["cell_mm"]]
    elif spec["core_mm"]:
        fitted = [round(spec["core_mm"] / n, 4) for n in range(CELLS_MIN, int(spec["core_mm"] // CELL_MIN) + 1)]
        cells = [c for c in fitted if c / 2 - wall >= GAP_MIN] or cells
    best = most = None
    for cell in cells:
        if spec["core_mm"]:
            cores = [spec["core_mm"]]
        else:
            cores = [n * cell for n in range(CELLS_MIN, int(spec["core_max_mm"] // cell) + 1)]
        for core in cores:
            st = state(core / 1000, cell / 1000, wall / 1000, k_wall, spec, bore, FILM_LOW)
            ok = st["drop"] <= spec["pressure_drop_max_kpa"] * 1000
            stands = cell <= CELL_STANDS
            rank = (not stands, core, -st["q"])
            if ok and st["q"] >= spec["heat_w"] and (best is None or rank < best[0]):
                best = (rank, (core, cell))
            key = (ok, stands, st["q"])
            if most is None or key > most[0]:
                most = (key, (core, cell))
    return (best or most or (None, (None, None)))[1]     # no cell leaves a channel, or no core holds four cells
