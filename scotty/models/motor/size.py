"""The motor's sizing: plain Python, no network, no randomness, so the same spec always gives the same motor.

Method (each step's simplification is listed in __init__.py's docstring and docs/models.md). Sources:
  [H]  Hanselman, Brushless Permanent Magnet Motor Design, 2nd ed., 2006: the magnet's air-gap flux density with a
       leakage factor and Carter's coefficient, the back EMF and torque of a surface-magnet machine, winding factors
  [HM] Hendershot & Miller, Design of Brushless Permanent-Magnet Machines, 2010: torque = air-gap shear stress x 2 x
       rotor volume, i.e. T = (pi / 2) D^2 L sigma, sigma = B1 A / sqrt(2) (magnetic x electric loading)
  [P]  Pyrhonen, Jokinen & Hrabovcova, Design of Rotating Electrical Machines, 2nd ed., 2014: permitted flux densities
       (table 6.1: teeth 1.5-2.0 T, yoke 1.0-1.5 T), iron-loss correction factors (table 3.2: teeth 2.0, yoke 1.5-1.7)
  [IEC] IEC 60404-8-4 names thin electrical steel by its loss: NO20-1200 is 0.20 mm, 12.00 W/kg at 1.0 T and 400 Hz
  [BK] Becker & Kaye, 1962: heat across a rotating annulus is conduction (Nusselt number 2 on the gap) below the
       Taylor-vortex onset; taken as the floor here
  heat.film (Scotty's heat tool): Churchill & Chu natural convection, a laminar flat plate's forced film, radiation
  [S]  Saari, Thermal analysis of high-speed induction machines, 1998, as Pyrhonen's losses chapter quotes it: windage
       of a cylinder in a sleeve and of a disc, with torque coefficients by Reynolds number
  [SKF] SKF's rolling-bearing catalogue: the simplified friction moment 0.5 mu F d, mu = 0.0015 for a deep-groove ball
  [MH] Machinery's Handbook: a tapped hole in aluminium wants about twice the bolt's diameter of thread
  [B]  Bertotti's loss separation: hysteresis loss ~ f, classical eddy loss ~ f^2 (the excess loss is left with the
       hysteresis term: one guaranteed point cannot separate it)
  Twelve makers' motors (evals/test_model_motor.py, docs/validation.md): seven set K_NOLOAD and J_MAX, five held out

1. Torque = power / speed. The shaft and its bearings come from the torque (SHAFTS).
2. Every stator diameter and stack (0.5 mm steps) is a candidate, with every slot and pole combination of that diameter
   (FAMILIES); gap, magnet, shoe, tooth and yoke from the flux the magnet drives [H] and the permitted flux densities
   [P], the slot from what is left.
3. Turns: the most that reach the design point inside throttle x supply (back EMF + resistance drop) with the slot,
   inside the stator's coat, filled to FILL copper; each turn goes round the coated tooth with rounded corners; the
   wire is the thickest whole AWG gauge (in parallel strands of AWG 18 or thinner) that fits.
4. Losses: copper at the winding's temperature; iron by the lamination's one guaranteed point [IEC] split into
   hysteresis and eddy loss [B], with flux density^2, times the build factors [P] and K_NOLOAD (makers' idle currents);
   bearing friction [SKF] and windage [S].
5. Temperatures: two nodes (winding + stator + base; bell + magnets) to the air through heat.film (the end turns, and
   the coil sides along the open channel each slot keeps between its two coils) and across the gap [BK], solved with
   the losses, which move with them.
6. The lightest candidate inside the envelope that passes every limit (limits(): T_TARGET, J_MAX, voltage, magnets,
   wire, bell; with a peak torque, PEAK_S of it and its voltage too) is the motor. Ranges of stacks that cannot pass or cannot be lighter are left out unsolved (hopeless()).
"""
from __future__ import annotations

import math
from functools import lru_cache

MU0 = 4e-7 * math.pi
MGOE = 7957.7             # J/m3 in 1 MGOe: an N42's energy product is 42 MGOe
MU_R = 1.05               # NdFeB recoil permeability
BR_TC = -0.0012           # /K, NdFeB's reversible remanence coefficient (typical data-sheet value)
ALPHA = 0.85              # magnet arc / pole pitch (est: flat bar magnets with a gap between them)
K_LEAK = 0.9              # share of the magnet's flux that crosses the gap [H: 0.9-0.95 for surface magnets]
K_CARTER = 1.05           # the slot openings' longer effective gap [H]; est for shoes this closed
K_STACK = 0.95            # iron in the stack's height (0.2 mm laminations and their coating)
B_TOOTH, B_YOKE, B_BELL = 1.7, 1.4, 1.6   # T, peak, with cold magnets [P table 6.1]; the bell is solid low-carbon steel
FILL = 0.40               # copper area / the slot's area inside the coat
COAT = 0.2                # mm, the epoxy powder coat on the stator that insulates the wire from the iron (est: hobby
                          # stators 0.1-0.3 mm); the slot loses it on every edge and the coil turns round a tooth that
                          # much bigger on every side
TOOTH_ASPECT = 2.0        # tooth length / width (est from hobby stators)
STACK_MIN, STACK_MAX = 2.0, 2.0           # mm; and x the stator diameter
STACK_REAL = 0.07         # stack / stator diameter of the thinnest real motor compared (MN7005, docs/validation.md)
DS_MIN, DS_MAX, STEP = 8.0, 200.0, 0.5    # mm: the stator diameters tried
FAMILIES = [(36, 42, 0.933), (24, 28, 0.933), (12, 14, 0.933), (12, 10, 0.933), (9, 6, 0.866), (6, 4, 0.866)]
SMALL = [(9, 12, 0.866), (9, 6, 0.866), (6, 4, 0.866)]
#           slots, poles, winding factor [H]: the hobby combinations and their multiples, then fewer poles for speed


def families(ds: float) -> list[tuple[int, int, float]]:
    """A stator diameter's slot and pole combinations, the usual one first, then each with fewer poles."""
    return SMALL if ds < 16 else FAMILIES[2:] if ds < 45 else FAMILIES[1:] if ds < 75 else FAMILIES
SHAFTS = [(1.5, 4, 2), (2, 5, 2.5), (3, 8, 4), (4, 9, 4), (5, 11, 5), (6, 13, 5), (8, 16, 5), (10, 19, 5), (12, 21, 5),
          (15, 24, 5), (20, 32, 7), (25, 37, 7)]    # shaft, its thin-section bearing's outside diameter and width, mm
SHAFT_TAU = 40e6          # Pa, torsion allowed in the shaft: a hardened steel's 600 MPa yield x 0.577 / 8 (est: the
                          # prop's bending is not known here, so the factor is large)
TUBE_WALL = 0.8           # mm, the least bearing-tube wall
RHO_CU, CU_TC = 1.724e-8, 0.00393         # ohm m at 20 C; /K
D_CU, D_FE, D_MAG, D_STEEL, D_BEARING = 8960, 7650, 7500, 7850, 5100    # kg/m3; a ball bearing weighs ~65 % of a solid ring
AL_BELL, AL_BASE = "7075-T6", "6061-T6"   # rows of Scotty's materials table
FE_400 = 12.0             # W/kg at 1.0 T, 400 Hz: NO20-1200 [IEC]
FE_EDDY = 2.6             # W/kg of FE_400 that is classical eddy loss: pi^2 sigma d^2 B^2 f^2 / (6 rho), 0.2 mm, 52 uohm cm
FE_B = 2.0                # loss ~ flux density^2
K_NOLOAD = 1.8            # measured no-load loss / this lamination loss, the median of seven makers' motors (1.4 to
                          # 2.9 among them); it holds what is not computed here: eddy loss in the magnets and the solid bell
                          # from the slot openings, punching damage, PWM ripple and the ESC's own draw in an idle
                          # reading (docs/validation.md, the motor against real motors)
K_FE_TOOTH, K_FE_YOKE = 2.0, 1.6          # built-stator loss / Epstein-strip loss [P table 3.2]
STRAND_MM2 = 0.83         # the thickest single strand, AWG 18: more copper than that goes in parallel strands
AWG_THIN = 38             # 0.10 mm: thinner does not wind
AMBIENT_C = 25.0
REF_WINDING_C, REF_MAGNET_C = 100.0, 60.0  # the temperatures the turns are chosen at
T_TARGET = 120.0          # C, the winding the size is chosen for: 10 K under the check's 130 C
J_MAX = 40.0              # A/mm2 RMS: makers' 10-minute full-throttle points run 26-57 on this model's wire for their
                          # stators (four fit motors, median 43; docs/validation.md)
K_INSIDE = 0.5            # the air inside turns at half the rotor's speed (a rotor-stator cavity's core), and half
                          # the outside airflow gets through the bell's openings (est)
NU_GAP, K_AIR = 2.0, 0.028                # [BK] under the Taylor-vortex onset; W/m K
NU_AIR = 1.6e-5           # m2/s, air at 30 C
BOLT_SMALL, BOLT_LARGE, BOLT_DS = 3.0, 4.0, 60.0   # mm: M3 prop and mount bolts under a 60 mm stator, M4 above (est
                                                  # from makers' mounts)
BOLT_TINY = 2.0           # mm: M2 mount bolts where four M3 bosses would reach the bearing's bore (est from makers'
                          # mounts on stators under about 20 mm)
THREAD = 2.0              # tapped depth / bolt diameter in aluminium [MH: Machinery's Handbook, length of engagement]
EPS_IN = 0.0              # no radiation counted from the winding to the inside of the bell (safe side)
SHARE_MAX = 0.95          # of the supply, at the solved temperatures
MAGNET_MARGIN = 20.0      # K under the grade's working limit
BELL_SF = 2.0
GAUGE = 0.79              # the least of the slot's copper a whole AWG gauge leaves: one gauge is 1.26 x the next's area
SHED_SLACK = 1.05         # on the heat a range of stacks can shed: a taller motor's natural film is a little thinner
PEAK_S = 1.0              # s the peak torque is held from the working temperature: a step, a stumble, a lift (est)
PEAK_C = 155.0            # C, the winding node at the end of it: class F. The 25 K check() keeps under that for the hot spot
                          # is for a lifetime; 1e5 such seconds, 25 K hotter, take under 1 % of a class F winding's 20,000 h
CU_HEAT = 385.0           # J/kg K
BELL_YIELD = 250e6        # Pa, low-carbon steel (est: 1010-1018, between hot-rolled and cold-drawn)


def awg_mm2(g: int) -> float:
    return math.pi / 4 * (0.127 * 92 ** ((36 - g) / 39)) ** 2


def shaft(torque: float) -> tuple[float, float, float]:
    need = (16 * torque / (math.pi * SHAFT_TAU)) ** (1 / 3) * 1000
    return next((s for s in SHAFTS if s[0] >= need), SHAFTS[-1])


def remanence(grade: float, temp_c: float) -> float:
    """Br in T: an ideal magnet's energy product is Br^2 / (4 mu0 mu_r)."""
    return 2 * math.sqrt(MU0 * MU_R * grade * MGOE) * (1 + BR_TC * (temp_c - 20))


def geometry(torque: float, ds: float, stack: float, grade: float, family=None) -> dict | str:
    """Every dimension (mm) of the motor on a ds x stack stator, or why that stator cannot be drawn."""
    slots, poles, kw = family or families(ds)[0]
    d_sh, bear_od, bear_w = shaft(torque)
    ro = ds / 2
    gap, lm, shoe = 0.3 + 0.004 * ds, 0.8 + 0.022 * ds, 0.5 + 0.012 * ds          # est from hobby motors
    ra, rg = ro - shoe, ro + gap
    rm = rg + lm
    tau_p = 2 * math.pi * (ro + gap / 2) / poles
    bg = K_LEAK * remanence(grade, 20) / (1 + MU_R * K_CARTER * gap / lm)           # [H], flat over the magnet
    open_ = max(1.0, 0.2 * 2 * math.pi * ro / slots)
    face = min(ALPHA * tau_p, 2 * math.pi * ro / slots - open_)                     # the most magnet a tooth's shoe faces
    wt = bg * face / (B_TOOTH * K_STACK)
    yoke = bg * ALPHA * tau_p / (2 * B_YOKE * K_STACK)                              # the yoke and the bell carry half a pole's flux
    ring = max(1.0, bg * ALPHA * tau_p / (2 * B_BELL))
    root = slots * (wt + max(0.5, 0.2 * wt)) / (2 * math.pi)                       # the radius where the slots still have a floor
    ht = min(TOOTH_ASPECT * wt, ra - yoke - (bear_od / 2 + TUBE_WALL), ra - root)
    rb = ra - ht
    ri = rb - yoke
    if ht < 1.2:
        return f"a {ds:g} mm stator has no room for {slots} slots round a {d_sh:g} mm shaft's bearing"
    slot = math.pi * (ra * ra - rb * rb) / slots - wt * ht                          # mm2
    edge = 2 * ht + (2 * math.pi * rb / slots - wt) + max(0.0, 2 * math.pi * ra / slots - wt - open_)   # coated sides
    room = slot - COAT * edge                                                       # inside the stator's coat
    coil = room / 2 / ht                                                            # a coil side's mean thickness
    prop = BOLT_SMALL if ds < BOLT_DS else BOLT_LARGE                               # the prop mount's bolts
    bolt = prop if ro - 2.5 * prop >= bear_od / 2 else BOLT_TINY                    # the base's four, clear of the bore
    # the prop mount (boss) and the base's four mount bosses hold tapped holes: 2 x the bolt's diameter of thread
    cap, boss, base = max(1.0, 0.03 * ds), max(2.0, 0.08 * ds, THREAD * prop), max(1.5, 0.05 * ds)
    base = max(base, 2 * bear_w + 0.5 - (1 + coil + stack))                         # the tube holds both bearings
    mount = max(0.0, THREAD * bolt - base)                                          # the bosses under the base plate
    mount_r = min(ro - 1.25 * bolt, max(bear_od / 2 + 1.25 * bolt + 0.5, 0.35 * ds))
    if mount > 0 and mount_r - 1.25 * bolt < bear_od / 2:                           # only below the first stator that draws
        return f"a {ds:g} mm stator has no room for four M{bolt:g} mount bosses round its {bear_od:g} mm bearing"
    wall = max(1.5, 0.04 * ds)
    rbo = rm + ring
    zb, zc = -stack / 2 - coil - 1, stack / 2 + coil + 1                            # base top, bell underside
    r_boss = d_sh / 2 + max(1.5, 0.06 * ds, 2.5 * prop)                           # a tapped hole beside the shaft
    vent = 0.5 * (rm - r_boss)
    g = dict(slots=slots, poles=poles, kw=kw, ds=ds, stack=stack, ro=ro, ra=ra, rb=rb, ri=ri, wt=wt, ht=ht, yoke=yoke,
             shoe=shoe, open=open_, slot=slot, coil=coil, gap=gap, lm=lm, rg=rg, rm=rm, ring=ring, rbo=rbo, tau_p=tau_p,
             bg20=bg, d_sh=d_sh, bear_od=bear_od, bear_w=bear_w, cap=cap, boss=boss, base=base, wall=wall, zb=zb, zc=zc,
             r_boss=r_boss, vent=vent, vent_r=(r_boss + rm) / 2, gap_w=(1 - ALPHA) * 2 * math.pi * (rg + lm / 2) / poles,
             bolt=bolt, mount=mount, mount_r=mount_r,
             room=room, mlt=2 * (stack + wt + 4 * COAT) + math.pi * coil, ring_h=stack / 2 + 1 + zc,
             outer_diameter=2 * rbo, length=mount + base + 1 + coil + stack + coil + 1 + cap + boss)
    return g


def volumes(g: dict) -> dict:
    """Each part's volume, mm3, by the same shapes build.py draws."""
    L, pi = g["stack"], math.pi
    tube_h = g["stack"] / 2 - g["zb"]
    inner, outer = g["bear_od"] / 2 + g["wall"], g["ri"] - g["wall"]
    tube = pi * (g["ri"] ** 2 - (g["bear_od"] / 2) ** 2) * tube_h
    if outer > inner:                                    # a carrier ring and a bearing tube, the base joining them
        tube -= pi * (outer ** 2 - inner ** 2) * tube_h
    return dict(
        stator=(pi * (g["rb"] ** 2 - g["ri"] ** 2) + g["slots"] * g["wt"] * g["ht"]
                + pi * (g["ro"] ** 2 - g["ra"] ** 2) - g["slots"] * g["open"] * g["shoe"]) * L,
        winding=pi * (g["ra"] ** 2 - g["rb"] ** 2) * (L + 2 * g["coil"]) - g["slots"] * g["wt"] * g["ht"] * L,
        magnets=(pi * (g["rm"] ** 2 - g["rg"] ** 2) - g["poles"] * g["gap_w"] * g["lm"]) * L,
        flux_ring=pi * (g["rbo"] ** 2 - g["rm"] ** 2) * g["ring_h"],
        bell=pi * (g["rbo"] ** 2 - (g["d_sh"] / 2) ** 2) * g["cap"] - 6 * pi / 4 * g["vent"] ** 2 * g["cap"]
             + pi * (g["r_boss"] ** 2 - (g["d_sh"] / 2) ** 2) * g["boss"],
        base=pi * (g["ro"] ** 2 - (g["bear_od"] / 2) ** 2) * g["base"] + tube + 4 * pi / 4 * (2.5 * g["bolt"]) ** 2 * g["mount"],
        shaft=pi / 4 * g["d_sh"] ** 2 * (g["length"]),
        bearings=2 * pi / 4 * (g["bear_od"] ** 2 - g["d_sh"] ** 2) * g["bear_w"])


def wind(g: dict, spec: dict, torque: float, turns: int | None = None) -> dict:
    """Turns a coil and the wire: the most turns that reach the design point inside throttle x supply, or the turns
    given (a real motor's, to compare its wire and resistance). With a peak torque, no more than still reach the speed
    on the supply then (cold magnets, the winding at PEAK_C)."""
    w = spec["rpm"] * math.pi / 30
    ke1 = flux_turn(g, spec["magnet_grade"], REF_MAGNET_C)
    hot = RHO_CU * (1 + CU_TC * (REF_WINDING_C - 20))
    r1 = 2 * hot * g["slots"] / 3 * g["mlt"] * 1e-3 / (FILL * g["room"] / 2 * 1e-6)   # ohm line to line, x turns^2
    n = turns or max(1, int(spec["throttle"] * spec["volts"] / (ke1 * w + torque * r1 / ke1)))
    while True:
        room = FILL * g["room"] / 2 / n                                             # mm2 of copper a turn
        strands = max(1, math.ceil(room / STRAND_MM2))
        gauge = next((a for a in range(18, 41) if awg_mm2(a) <= room / strands), 40)
        wd = dict(turns=n, strands=strands, awg=gauge, wire_mm=round(0.127 * 92 ** ((36 - gauge) / 39), 3), copper_mm2=strands * awg_mm2(gauge))
        if turns or n == 1 or not spec.get("peak_nm") or flux_turn(g, spec["magnet_grade"], 20) * n * w + spec["peak_nm"] / ke1 / n \
                * resistance(g, wd, PEAK_C) <= SHARE_MAX * spec["volts"]:
            return wd
        n -= 1


def flux_turn(g: dict, grade: float, magnet_c: float) -> float:
    """Line-to-line back-EMF constant of one turn a coil, V s/rad: sqrt(3) x pole pairs x winding factor x coils in
    series a phase x the fundamental flux a pole [H]. Kt = Ke and Kv = 60 / (2 pi Ke), as fea.full_throttle has it."""
    b1 = 4 / math.pi * g["bg20"] * remanence(grade, magnet_c) / remanence(grade, 20) * math.sin(ALPHA * math.pi / 2)
    flux = 2 / math.pi * b1 * g["tau_p"] * g["stack"] * 1e-6
    return math.sqrt(3) * g["poles"] / 2 * g["kw"] * g["slots"] / 3 * flux


def resistance(g: dict, wd: dict, temp_c: float) -> float:
    """Line to line (two phases in series, star), ohm."""
    return 2 * RHO_CU * (1 + CU_TC * (temp_c - 20)) * g["slots"] / 3 * wd["turns"] * g["mlt"] * 1e-3 / (wd["copper_mm2"] * 1e-6)


def iron_mass(g: dict) -> tuple[float, float]:
    """Teeth with their shoes, and the yoke, kg."""
    L, k = g["stack"], D_FE * K_STACK * 1e-9
    teeth = (g["slots"] * g["wt"] * g["ht"] + math.pi * (g["ro"] ** 2 - g["ra"] ** 2) - g["slots"] * g["open"] * g["shoe"]) * L
    return teeth * k, math.pi * (g["rb"] ** 2 - g["ri"] ** 2) * L * k


def operate(g: dict, wd: dict, spec: dict, torque: float, rpm: float, winding_c: float, magnet_c: float) -> dict:
    """The motor at a torque and speed with its winding and magnets at the given temperatures."""
    w = rpm * math.pi / 30
    ke = flux_turn(g, spec["magnet_grade"], magnet_c) * wd["turns"]
    r = resistance(g, wd, winding_c)
    b = remanence(spec["magnet_grade"], magnet_c) / remanence(spec["magnet_grade"], 20)
    teeth, yoke = iron_mass(g)
    f = g["poles"] / 2 * rpm / 60
    x = f / 400
    iron = K_NOLOAD * ((FE_400 - FE_EDDY) * x + FE_EDDY * x * x) \
        * (K_FE_TOOTH * (B_TOOTH * b) ** FE_B * teeth + K_FE_YOKE * (B_YOKE * b) ** FE_B * yoke)
    drag = friction(g, rpm)
    i0 = (iron + drag) / (ke * w) if w else 0.0          # the no-load loss as a current, I0 = loss / back EMF
    amps = torque / ke + i0
    copper = amps * amps * r
    return dict(ke=ke, back_emf=ke * w, amps=amps, i0=i0, r=r, copper=copper, iron=iron, friction=drag, hz=f,
                share=(ke * w + amps * r) / spec["volts"], j=amps * math.sqrt(2 / 3) / wd["copper_mm2"])


def friction(g: dict, rpm: float) -> float:
    """Bearing friction and windage, W: the bearings carrying the rotor's weight [SKF] (the propeller's thrust is not
    known here), the rotor in the gap as a cylinder in a sleeve and the bell's cap as a disc [S]."""
    w, m = rpm * math.pi / 30, 1e-3
    if w <= 0:
        return 0.0
    from ...fea import MATERIALS
    rho, mu = 1.18, 1.85e-5                              # air at 25 C; the bearings' mean diameter is half bore + outside
    v = volumes(g)
    rotor = (v["magnets"] * D_MAG + (v["flux_ring"] + v["shaft"]) * D_STEEL + v["bell"] * MATERIALS[AL_BELL][2]) * 1e-9
    bearing = 0.5 * w * 0.0015 * rotor * 9.81 * (g["d_sh"] + g["bear_od"]) / 2 * m
    d, gap = 2 * g["rg"] * m, g["gap"] * m
    re = rho * w * d * gap / (2 * mu)
    cm = (2 * gap / d) ** 0.3 * (10 / re if re < 64 else 2 / re ** 0.6 if re < 500 else 1.03 / re ** 0.5 if re < 1e4
                                 else 0.065 / re ** 0.2)
    sleeve = cm * math.pi * rho * w ** 3 * d ** 4 * g["stack"] * m / 32
    do = 2 * g["rbo"] * m
    rer = rho * w * do * do / (4 * mu)
    discs = (3.87 / rer ** 0.5 if rer < 3e5 else 0.146 / rer ** 0.2) * rho * w ** 3 * do ** 5 / 64
    return bearing + sleeve + discs


def links(g: dict, rpm: float, airflow: float, ts: float, tr: float) -> tuple[float, float, float]:
    """W/K: winding + stator + base to the air, bell to the air, and stator to bell across the gap."""
    from ...heat import EPS, film
    m, pi, w = 1e-3, math.pi, rpm * math.pi / 30
    inside = K_INSIDE * math.hypot(airflow, w * g["ro"] * m)
    ends = 2 * pi * (g["ra"] ** 2 - g["rb"] ** 2) + 4 * pi * (g["ra"] + g["rb"]) * g["coil"] \
        + 2 * pi * (g["rb"] ** 2 - g["ri"] ** 2)                                    # end turns, their rims, the yoke's ends
    face = pi * (g["ra"] ** 2 - g["ri"] ** 2)
    g_in = film(ends * m * m, g["ht"] * m, inside, face * m * m, (g["stack"] + 2 * g["coil"]) * m, g["ht"] / 2 * m,
                EPS_IN, ts, AMBIENT_C)
    # 40 % copper is ~57 % of the slot in round wire (packing ~0.7): the two coils in a slot leave an open channel
    # between them, which the inside air reaches through the slot opening
    sides = g["slots"] * 2 * g["ht"] * g["stack"]
    g_in += film(sides * m * m, g["stack"] * m, inside, 0.0, g["ht"] * m, g["ht"] / 2 * m, EPS_IN, ts, AMBIENT_C)
    disc = pi * g["ro"] ** 2 * m * m
    g_base = film(2 * disc, g["ds"] * m, airflow, disc, g["base"] * m, g["ds"] / 4 * m, EPS, ts, AMBIENT_C)
    top = pi * g["rbo"] ** 2 * m * m
    g_bell = film(2 * pi * g["rbo"] * g["ring_h"] * m * m + top, 2 * g["rbo"] * m, math.hypot(airflow, w * g["rbo"] * m),
                  top / 2, g["ring_h"] * m, g["rbo"] / 2 * m, EPS, tr, AMBIENT_C)
    ta = w * w * (g["ro"] + g["gap"] / 2) * m * (g["gap"] * m) ** 3 / NU_AIR ** 2         # Taylor number [BK]
    nu = NU_GAP if ta < 1700 else 0.128 * ta ** 0.367 if ta < 1e4 else 0.409 * ta ** 0.241
    g_gap = max(nu, NU_GAP) * K_AIR / (2 * g["gap"] * m) * 2 * pi * g["ro"] * g["stack"] * m * m
    return g_in + g_base, g_bell, g_gap


def settle(g: dict, wd: dict, spec: dict, torque: float, still: bool = False) -> dict:
    """The design point with its own temperatures: losses heat the two nodes, and the nodes move the losses. still: the
    same torque with the rotor stopped, so no iron loss, and no air but airflow_m_s's."""
    ts, tr, rpm = 80.0, 40.0, 0.0 if still else spec["rpm"]
    for _ in range(200 if still else 40):                                           # near a runaway it creeps up
        was = ts, tr
        op = operate(g, wd, spec, torque, rpm, ts, tr)
        gs, gr, gg = links(g, rpm, spec["airflow_m_s"], ts, tr)
        q = op["copper"] + op["iron"] + op["friction"]
        # stator: q = gs (ts - ta) + gg (ts - tr); bell: gg (ts - tr) = gr (tr - ta)
        rise = q / (gs + gg * gr / (gg + gr))
        ts = min(0.5 * ts + 0.5 * (AMBIENT_C + rise), 600.0)                        # 600 C: a runaway is reported, not followed
        tr = 0.5 * tr + 0.5 * (AMBIENT_C + (ts - AMBIENT_C) * gg / (gg + gr))
        if abs(ts - was[0]) + abs(tr - was[1]) < 1e-4:
            break
    return dict(op, winding_c=ts, magnet_c=tr, to_air_W_K=gs + gg * gr / (gg + gr))


def mass(g: dict, wd: dict) -> dict:
    """Each part's mass, g; and the density (kg/m3 or a material's name) build.py's solids take to weigh the same."""
    v = volumes(g)
    copper = D_CU * wd["turns"] * wd["copper_mm2"] * g["mlt"] * g["slots"] * 1e-6
    from ...fea import MATERIALS
    dens = dict(stator=D_FE * K_STACK, winding=copper / v["winding"] * 1e6, magnets=D_MAG, flux_ring=D_STEEL,
                bell=AL_BELL, base=AL_BASE, shaft=D_STEEL, bearings=D_BEARING)
    grams = {k: v[k] * (MATERIALS[d][2] if isinstance(d, str) else d) * 1e-6 for k, d in dens.items()}
    return dict(parts={k: round(x, 2) for k, x in grams.items()}, total=sum(grams.values()),
                materials={k: d if isinstance(d, str) else round(d, 1) for k, d in dens.items()})


def bell(g: dict, rpm: float) -> tuple[float, float]:
    """The flux ring's hoop stress at a speed, carrying the magnets' mass (Pa), and its safety factor."""
    hoop = (rpm * math.pi / 30 * (g["rm"] + g["ring"] / 2) / 1000) ** 2 * (D_STEEL * g["ring"] + D_MAG * g["lm"]) / g["ring"]
    return hoop, BELL_YIELD / hoop


def kv_cold(g: dict, wd: dict, grade: float) -> float:
    """rpm a volt with the magnets at 20 C."""
    return 60 / (2 * math.pi * flux_turn(g, grade, 20) * wd["turns"])


def peak(g: dict, wd: dict, op: dict, spec: dict) -> dict:
    """The motor at peak_nm and the design speed, its copper at PEAK_C: the seconds it takes to get there from its working
    temperature with no more heat leaving it than before."""
    hot = operate(g, wd, spec, spec["peak_nm"], spec["rpm"], PEAK_C, op["magnet_c"])
    copper = D_CU * wd["turns"] * wd["copper_mm2"] * g["mlt"] * g["slots"] * 1e-9              # kg
    return dict(hot, seconds=max(0.0, PEAK_C - op["winding_c"]) * copper * CU_HEAT / max(hot["copper"] - op["copper"], 1e-9))


def hotter(op: dict, still: dict | None) -> dict:
    """Where a peak starts from: the hotter of turning and, for a motor that holds still, held still."""
    return still if still and still["winding_c"] > op["winding_c"] else op


def limits(g: dict, wd: dict, op: dict, spec: dict) -> dict:
    """What check() fails a motor on, each as used / allowed: over 1 is over the limit."""
    st = settle(g, wd, spec, spec["power_w"] / (spec["rpm"] * math.pi / 30), still=True) if spec.get("hold_still") == "yes" else None
    pk = peak(g, wd, hotter(op, st), spec) if spec.get("peak_nm") else None
    return {"winding temperature": op["winding_c"] / T_TARGET, "current density": op["j"] / J_MAX,
            "voltage": op["share"] / SHARE_MAX,
            "magnet temperature": op["magnet_c"] / (spec["magnet_max_c"] - MAGNET_MARGIN),
            "wire": awg_mm2(AWG_THIN) / wd["copper_mm2"],
            "bell stress": BELL_SF / bell(g, kv_cold(g, wd, spec["magnet_grade"]) * spec["volts"])[1]} | (
                {"peak torque": PEAK_S / max(pk["seconds"], 1e-9), "voltage at the peak": pk["share"] / SHARE_MAX} if pk else {}) | (
                {"winding held still": st["winding_c"] / T_TARGET, "magnets held still": st["magnet_c"] / (spec["magnet_max_c"] - MAGNET_MARGIN)} if st else {})


def hopeless(lo: dict, hi: dict, spec: dict, torque: float, heeded: tuple) -> bool:
    """No stack from lo's to hi's can pass the heeded limits. With the slot filled to FILL exactly (a whole gauge holds
    less) the copper loss only falls along the stack and the iron loss only rises, so hi's copper and lo's iron are the
    least loss in the range; hi sheds the most heat at T_TARGET. Back EMF rises along the stack, so lo's one turn is
    the least voltage; the bell turns at least at the design speed."""
    rpm, grade = spec["rpm"], spec["magnet_grade"]
    if "voltage" in heeded and flux_turn(lo, grade, T_TARGET) * rpm * math.pi / 30 > SHARE_MAX * spec["volts"] \
            or "bell stress" in heeded and bell(lo, rpm)[1] < BELL_SF:
        return True
    tr = 40.0
    for _ in range(2):
        gs, gr, gg = links(hi, rpm, spec["airflow_m_s"], T_TARGET, tr)
        tr = AMBIENT_C + (T_TARGET - AMBIENT_C) * gg / (gg + gr)
    a, b = (operate(g, full_slot(g), spec, torque, rpm, T_TARGET, tr) for g in (lo, hi))
    shed = (gs + gg * gr / (gg + gr)) * (T_TARGET - AMBIENT_C)
    cu = b["copper"] - b["i0"] ** 2 * b["r"]
    if cu + a["iron"] > SHED_SLACK * shed or torque / b["ke"] * b["j"] / b["amps"] > J_MAX:
        return True
    if "winding held still" in heeded:                   # the same bound with the rotor stopped: hi's copper alone against what hi sheds
        trs = 40.0
        for _ in range(2):
            gs0, gr0, gg0 = links(hi, 0.0, spec["airflow_m_s"], T_TARGET, trs)
            trs = AMBIENT_C + (T_TARGET - AMBIENT_C) * gg0 / (gg0 + gr0)
        if operate(hi, full_slot(hi), spec, torque, 0.0, T_TARGET, trs)["copper"] > SHED_SLACK * (gs0 + gg0 * gr0 / (gg0 + gr0)) * (T_TARGET - AMBIENT_C):
            return True
    if "peak torque" not in heeded:
        return False
    # the coolest it can work at (copper loss falls with its own temperature and with cold magnets), and the least its
    # copper heats from there: the turns' length falls out of loss / mass, so hi's current density is the least
    cu *= (remanence(grade, tr) / remanence(grade, AMBIENT_C)) ** 2
    per_k, cu0 = cu * CU_TC / (1 + CU_TC * (T_TARGET - 20)), cu * (1 - 20 * CU_TC) / (1 + CU_TC * (T_TARGET - 20))
    cool = SHED_SLACK * shed / (T_TARGET - AMBIENT_C)
    start = (cool * AMBIENT_C + cu0 + a["iron"]) / (cool - per_k) if cool > per_k else PEAK_C
    k = (1 + CU_TC * (PEAK_C - 20)) / (1 + CU_TC * (T_TARGET - 20))
    grams = D_CU * full_slot(hi)["copper_mm2"] * hi["mlt"] * hi["slots"] * 1e-9
    return cu * (k * (spec["peak_nm"] / torque) ** 2 - 1) * PEAK_S > max(0.0, PEAK_C - start) * grams * CU_HEAT


def full_slot(g: dict, share: float = 1.0) -> dict:
    """One turn a coil of a share of FILL: the loss and the copper's mass are the same for any number of turns."""
    return dict(turns=1, copper_mm2=share * FILL * g["room"] / 2)


@lru_cache(maxsize=20000)
def least(d_sh: float, ds: float, stack: float, grade: float, fam: tuple) -> tuple:
    """A stator's drawing and the least its motor can weigh (g). Nothing else in the spec moves them, and one search after
    another asks for the same ones."""
    g = geometry(math.pi * SHAFT_TAU * (0.999 * d_sh / 1000) ** 3 / 16, ds, stack, grade, fam)
    return g, math.inf if isinstance(g, str) else mass(g, full_slot(g, GAUGE))["total"]


def design(spec: dict) -> dict:
    """The lightest motor on the grid of stators (diameter and stack in 0.5 mm steps, every slot and pole combination of
    that diameter) that passes every limit inside the envelope. The grid never moves with the spec, so a wider envelope
    only adds motors to choose from. When none passes, the lightest that stays cool; when none does, the largest that
    fits, for the checks to fail."""
    torque = spec["power_w"] / (spec["rpm"] * math.pi / 30)
    grade, box = spec["magnet_grade"], {k: spec[k] for k in ("max_diameter_mm", "max_length_mm") if spec.get(k)}
    pairs = [(i * STEP, fam) for i in range(round(DS_MIN / STEP), round(DS_MAX / STEP) + 1) for fam in families(i * STEP)]
    first, d_sh = round(STACK_MIN / STEP), shaft(torque)[0]

    def draw(ds, fam, n):
        return least(d_sh, ds, n * STEP, grade, fam)[0]

    def fits(g, box=box):
        return not isinstance(g, str) and all(g[dict(max_diameter_mm="outer_diameter", max_length_mm="length")[k]] <= v
                                              for k, v in box.items())

    def run(g, under=math.inf):
        """The motor on that stator, or None when it weighs `under` or more: that much is known before its temperatures."""
        wd = wind(g, spec, torque)
        if mass(g, wd)["total"] >= under:
            return None
        op = settle(g, wd, spec, torque)
        return g, wd, op, mass(g, wd), limits(g, wd, op, spec)

    def lightest(heeded, box=box, best=None):
        def look(ds, fam, a, b):
            """Every stack from a to b steps, halving the range and leaving out what can't win."""
            nonlocal best
            lo, grams = least(d_sh, ds, a * STEP, grade, fam)
            if not fits(lo, box) or best and grams >= best[3]["total"]:
                return                                   # longer is heavier, and no narrower
            while best and a < b and least(d_sh, ds, (a + b + 1) // 2 * STEP, grade, fam)[1] >= best[3]["total"]:
                b = (a + b + 1) // 2 - 1                 # the taller half is heavier than the best so far
            hi = draw(ds, fam, b)
            if not isinstance(hi, str) and hopeless(lo, hi, spec, torque, heeded):
                return
            if a < b:
                look(ds, fam, a, (a + b) // 2)
                look(ds, fam, (a + b) // 2 + 1, b)
                return
            m = run(lo, best[3]["total"] if best else math.inf)
            if m and all(m[4][k] <= 1 for k in heeded):
                best = m

        for ds, fam in pairs[::16] + pairs:              # a coarse pass first: a light motor early rules out most of the rest
            look(ds, fam, first, round(STACK_MAX * ds / STEP))
        return best

    def largest():
        """Each combination's widest stator that fits, as long as fits; of those, the one least far over a limit."""
        got = {}
        for ds, fam in reversed(pairs):
            if fam not in got and fits(draw(ds, fam, first)):
                got[fam] = run(draw(ds, fam, max(n for n in range(first, round(STACK_MAX * ds / STEP) + 1)
                                                 if fits(draw(ds, fam, n)))))
        return min(got.values(), key=lambda m: max(m[4].values()), default=None)

    cool = ("winding temperature", "current density") + (("winding held still",) if spec.get("hold_still") == "yes" else ())
    every = cool + ("voltage", "magnet temperature", "wire", "bell stress") + (
        ("peak torque", "voltage at the peak") if spec.get("peak_nm") else ()) + (("magnets held still",) if spec.get("hold_still") == "yes" else ())
    passing = lightest(every)
    best = passing or lightest(cool) or largest()
    if best is None:
        small = next((g for ds, fam in pairs if not isinstance(g := draw(ds, fam, first), str)), None)
        if small is None:
            return {"error": f"no motor this model draws carries {torque:.3g} N m: lower the power or raise the rpm"}
        return {"error": f"no motor for {torque:.3g} N m fits inside the limits: the smallest this model draws is "
                         f"{small['outer_diameter']:.1f} mm across and {small['length']:.1f} mm long"}
    g, wd, op, grams, used = best
    # what stops a smaller motor: the limit a stack one step shorter breaks, and an envelope limit a lighter one is outside
    if passing and g["stack"] > STACK_MIN:
        used = run(draw(g["ds"], (g["slots"], g["poles"], g["kw"]), round(g["stack"] / STEP) - 1))[4]
    set_by = [max(used, key=used.get)] + [k for k in box if lightest(every, {j: v for j, v in box.items() if j != k}, passing)
                                          is not passing]
    return dict(torque=torque, g=g, wd=wd, op=op, mass=grams, fits=all(best[4][k] <= 1 for k in cool),
                capped=bool(box), set_by=set_by)
