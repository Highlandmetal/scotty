# Models

A model is fixed code that turns a spec into a part and its checks. The same spec always gives the same part: once a
model is written, no language model takes part in sizing, building or checking. The agent's job shrinks to choosing the
spec and reading the findings.

Three tools: `list_models` names the models and their spec fields; `run_model` builds one; `sweep_model` runs one
over a grid of specs and ranks the table. The first model is `propeller`.

## Running one

```
run_model("propeller", {"thrust_n": 8, "diameter_mm": 300, "blades": 3}, out_dir="/path/to/prop")
```

`spec` holds only the fields you want to change; the rest take the defaults `list_models` shows. A field the model does
not have, or a value outside its range, is refused with the allowed range. Nothing is clamped: a model never builds a
part for a spec you did not ask for.

In `out_dir` it writes what `build_cad` writes: `cad/<id>.step`, `stl/<id>.stl` and `design.json`, whose `params` hold
the sized numbers, so `build_cad` repeats the build from them. The run record goes in `out_dir/records`.

It returns:

| | |
|---|---|
| `spec` | The spec as used, defaults filled in |
| `sizing` | What the model chose (for the propeller: rpm, chord and pitch, the blade stations) |
| `parts`, `mass_g` | As `build_cad`: each part's files, volume, box and mass |
| `checks` | The numbers behind each check |
| `findings` | What is wrong, worst first: `safety`, `function` or `improve`, as `check_design`'s |
| `passed` | False with any `safety` or `function` finding |

A finding means the spec does not make a good part. The model does not repair it: change the spec (the finding says
which way) and run it again.

## Sweeping one

```
sweep_model("propeller", {"thrust_n": 8},
            vary={"diameter_mm": {"min": 180, "max": 360, "steps": 10}, "blades": [2, 3, 4]},
            out_dir="/path/to/sweep", objective="min power_w")
```

The computer tries the sizes, not the agent: no language model runs between variants. `vary` names the spec fields to
step, each a list of values or `min`, `max` and `steps`; every combination is one variant. `spec` holds the fields kept
fixed. A grid over 200 variants is refused with its count. Every value is checked against the model's ranges before
anything runs, and one outside is refused with the range, as `run_model` does.

`objective` is `"min <number>"` or `"max <number>"`, the number one of the model's (`list_models` names them; the
propeller's are `rpm`, `thrust_n`, `power_w`, `figure_of_merit`, `mass_g`, `safety_factor`). Give a list of two and the
answer also holds the Pareto set: the passing variants no other passing variant beats on both.

What is built and what is not:

- Every variant is sized and checked (for the propeller about 3 s each), in worker processes on this computer: as
  many as keep it under your CPU limit (70 % unless you set another in your Highland account), counting what is busy.
- Only the best `build` passing variants by the first objective (3 unless you say) are then built, each in
  `out_dir/<model>-<n>` as `run_model` writes it, with a `run_model` record in `out_dir/records`.
- Every other variant has its checks but no geometry, and no number that comes from the solid: `mass_g` is empty.
  `run_model` with a row's values builds it. Ranking by such a number builds every passing variant instead (the
  propeller: about 12 s each).
- `time_limit_s` (900 unless you say) is the wall clock for the whole sweep. Variants not reached by then are rows
  that say so; one already running finishes.

It returns `rows`, best first (passing, then failing, then errors), capped to `top` (10): `n`, the varied values, the
model's numbers, `result`, `worst` (the worst finding, or the reason) and `built` (its folder). `result` is `pass`,
`fail` (a safety or function finding) or `error`: a variant that a limit tying two fields together refused, or that
broke, is a row with its reason and the sweep goes on. `best` is the first passing row. The whole table is
`out_dir/sweep.csv`, whose sha256 is in the sweep's own record in `out_dir/records`. One sweep to a folder.

Measured on a 10-core laptop with 4 cores free under the limit: 6 propellers (3 built) in 13 s, 60 (3 built) in 54 s.

Limits: a full grid only (no optimiser, no sampling), one objective for the ranking, and a variant that was not built
has no record of its own (its row is in the CSV). Sweeps run on this computer only. On Highland's computers a sweep
would need the grid sent as one job that fans out there (a models kind beside airflow's in the site's run queue, billed
by machine time) and the CSV and built folders brought back as a run's results are.

## The propeller

A hover propeller as one solid: a hub with a bore and 2 to 4 blades.

| Field | Unit | Default | Range | |
|---|---|---|---|---|
| `thrust_n` | N | 5 | 0.2 to 100 | Hover thrust this one rotor carries |
| `diameter_mm` | mm | 254 | 50 to 800 | Tip to tip |
| `blades` | | 2 | 2 to 4 | |
| `rpm` | rpm | chosen | 500 to 60,000 | Hover rpm. Left out: the rpm for a thrust coefficient of 0.11, held under a 120 m/s tip speed |
| `material` | | PA12 | a row of [materials.json](../scotty/materials.json) | Sets the mass and the strength the stress check uses |
| `hub_diameter_mm` | mm | 14 | 8 to 60 | No more than 0.3 x the diameter |
| `bore_mm` | mm | 5 | 1.5 to 20 | Leaves at least 2 mm of hub wall |

### Method

1. **rpm.** When left out: T = 0.11 ρ n² D⁴ gives n, capped where the tip reaches 120 m/s.
2. **Twist.** The ideal hovering rotor has one induced velocity over the whole disc, v = √(T / 2ρA) (momentum theory's
   least induced power). Each station's inflow angle is atan(v / Ωr), and its pitch is that angle plus one design angle
   of attack: the best lift / drag on the polars at 75 % radius. Pitch is capped at 35° near the hub.
3. **Chord.** Blade-element thrust set equal to momentum thrust at each station, with Prandtl's tip loss, gives the
   ideal chord. It is held between a floor (the section stays 1.2 mm thick) and a cap (0.25 x radius, narrower at the
   hub so the root fits in it).
4. **Thrust.** One scale on the ideal chord is iterated until `rotor.bemt()`, the function `rotor_hover` runs, gives
   the thrust at that rpm on the same NeuralFoil polars. Where three or more tests logged with `log_test` in
   `out_dir/records` have calibrated `rotor_hover`'s thrust in this regime (thrust at an rpm, or the rpm that hovers a
   thrust), the blade is sized so the calibrated thrust meets the spec, and `checks` shows both.
5. **Sections.** SD7037, `rotor_hover`'s default airfoil, its thickness scaled from 9 % of chord at the tip to 16 %
   inboard, with a shank reaching 46 % at the hub where the bending is. The trailing edge is 0.5 mm thick.
6. **Solid.** Each blade is lofted through 16 sections on a straight axis at 40 % chord, fused to a cylinder hub, and
   the bore is cut through. It turns counter-clockwise seen from above.

### Checks

| Check | Passes when | Else |
|---|---|---|
| Thrust | `rotor_hover` on the built stations gives the spec thrust within 3 % at the design rpm | function |
| Hover | Tip Mach under 0.6 | function |
| | Tip speed under 120 m/s; figure of merit over 0.5; Reynolds number at 75 % radius over 20,000 | improve |
| Blade stress | Safety factor 4 or more at hover on the material's `yield_MPa` | function; under 1, safety |
| Printable | Trailing edge 0.4 mm or more; tip section 0.8 mm or more thick; material over 1 GPa | function |

Blade stress is a hand formula. Each blade is a beam fixed at the hub. At each station: the centrifugal pull of the
blade outboard of it over the section's area, plus the thrust's bending moment there times the farthest fibre over the
section's flap-wise second moment of area. The worst station is reported. A safety factor of 4 at hover is 2 at twice
the hover thrust, since both stresses double with it.

The default spec comes out as a 254 mm two-blade propeller at 5,660 rpm (tip 75 m/s, Mach 0.22): chord 11.9 mm at the
hub, 31.75 mm at its widest, 13.3 mm at the tip; pitch 35° at the hub to 10.8° at the tip; 16.9 g in PA12. `rotor_hover`
gives 4.99 N for 46 W at the shaft, figure of merit 0.69. Blade stress 9.9 MPa at the hub (2.9 centrifugal + 7.0
bending) against 48 MPa: safety factor 4.9.

### Limits

Read these before trusting a propeller from it. No propeller from this model has been printed and spun yet.

- **Hover only.** An isolated rotor in still sea-level air: no climb, forward flight, arm, duct or second rotor.
  `rotor_hover`'s own error applies to the thrust and power ([validation.md](validation.md#rotor_hover-blade-element-momentum-on-neuralfoil-polars-bpm-broadband-noise)):
  against measured props, thrust -5 to +12 % and power -10 to +20 %, worse under a Reynolds number of 20,000.
- **A good hover blade, not a proven optimum.** One airfoil, one design angle of attack for the whole blade, the ideal
  rotor's twist, and only the chord's scale iterated. The thick shank by the hub is stalled; it is in `rotor_hover`'s
  sum, where polars for a section that thick are rough, and it makes almost none of the thrust.
- **The tip-speed cap is a rule of thumb for noise**, not a noise calculation. `rotor_hover` on the returned stations
  gives the noise.
- **The polars are a sharp trailing edge's**; the built one is 0.5 mm thick.
- **Stress is at the hover point**, with the whole thrust moment on the section's weak axis and no centrifugal
  straightening (both on the safe side). Not checked: drag bending, torsion, the stress raiser where blade meets hub,
  the hub's hoop stress round the bore, fatigue, resonance and blade deflection. `stress_and_modes` and
  `vibration_check` on the built STEP cover most of these. The root's thickness is one fixed law, not sized to the
  material.
- **Strength is the table's typical value**, not a design minimum. A printed blade is weaker across its layers: print
  it flat, layers along the span.
- **Printable means two thickness floors** for a 0.4 mm nozzle. Overhangs, supports and orientation are the slicer's.
- **Geometry.** Square tip, no fillet at the root, no sweep or rake, a plain hub: no motor bolt pattern, keyway or
  spinner. The STL's 0.01 mm facets read the thin blades about 2 % under the solid's volume; the mass is the solid's.

## Writing a model

A model is a folder, `scotty/models/<name>/`, with three files. `scotty/models/propeller/` is the worked example.

- `model.json`: `makes` (one line), `spec` (each field's `name`, `unit`, `default`, `min`, `max` and `about`;
  `"integer": true` for a count; `"choices": "materials"` for a material; a `null` default for a field that may be
  left out), `checks` (each one's `name` and what `passes`) and `numbers` (each key number's name and where it sits
  in `run_model`'s answer, `checks.shaft_W`: the columns `sweep_model` tabulates and ranks by).
- `__init__.py`: `size(spec, out_dir)` returns `params` for the build script and a short `summary`, or an `error`.
  `check(spec, sized)` returns `checks` (numbers) and `findings`. Both are plain Python: no network, no randomness,
  no language model. A calculation that needs a package Scotty does not depend on runs as its own program under uv,
  as the propeller's `size.py` does.
- `build.py`: a `build_cad` script ([cad.md](cad.md)). It reads `params` and sets `parts = {id: shape}`. It runs in
  the same fenced CAD Python as any other script.

Rules: ranges are refused, never clamped. A limit that ties two fields together (the bore to the hub) is checked in
`size()` and refused the same way. Every simplification goes in the model's docstring and in this file. A model leaves
a test in `evals/` that builds its default and proves each check can fail.

## The motor

An outrunner brushless motor as eight parts: a toothed stator, its winding, the magnets, a steel flux ring, an
aluminium bell and base, the shaft and two bearings. It is sized by formula for a continuous shaft power at a speed.
**No motor from this model has been built or run.**

| Field | Unit | Default | Range | |
|---|---|---|---|---|
| `power_w` | W | 150 | 10 to 5,000 | Continuous shaft power at the design speed |
| `rpm` | rpm | 6,000 | 500 to 40,000 | Design speed |
| `volts` | V | 14.8 | 3 to 50.4 | Supply: 3.7 V a cell nominal, up to 12S full |
| `throttle` | | 0.85 | 0.3 to 0.95 | Share of the supply the design point uses. 0.85 leaves battery sag, the ESC and the leads; a multirotor's hover point sits at 0.5 to 0.6 |
| `max_diameter_mm` | mm | none | 12 to 250 | Limit over the bell |
| `max_length_mm` | mm | none | 8 to 250 | Limit from the base to the bell's boss |
| `magnet_grade` | | 42 | 35 to 52 | NdFeB grade number (N42 is 42) |
| `magnet_max_c` | °C | 150 | 80 to 200 | The grade's working limit: 80 plain, 120 H, 150 SH, 180 UH |
| `airflow_m_s` | m/s | 5 | 0 to 40 | Air speed over the motor: 0 is still air, a propeller's wash is 5 to 12 |

Its numbers for `sweep_model`: `kv`, `resistance_ohm`, `efficiency`, `loss_w`, `current_a`, `winding_c`, `mass_g`,
`stator_diameter_mm`, `stack_mm`, `outer_diameter_mm`, `length_mm`. All of them come from the sizing, so a sweep ranks
by any of them without building.

### Method

`scotty/models/motor/size.py` is plain Python: about 0.05 s a motor. Sources: Hanselman, *Brushless Permanent Magnet
Motor Design* (2006); Hendershot & Miller, *Design of Brushless Permanent-Magnet Machines* (2010); Pyrhönen, Jokinen &
Hrabovcová, *Design of Rotating Electrical Machines* (2014); IEC 60404-8-4 for the lamination's loss; Becker & Kaye
(1962) for heat across the gap; Scotty's own `heat.film` for the air films.

1. **Torque** = power / speed. The shaft is the smallest standard size that keeps torsion under 40 MPa, with a
   thin-section bearing for its bore.
2. **Stator sizes** are tried from small to large in 0.5 mm steps, the stack 0.3 x the diameter. When the diameter
   limit is reached the stack grows instead, up to twice the diameter.
3. **Slots and poles** from the diameter: 9N12P under 16 mm, 12N14P under 45, 24N28P under 75, 36N42P above. Where
   the iron loss comes out over the copper loss, the next combination with fewer poles is taken (12N10P, 9N6P, 6N4P):
   a machine is most efficient where the two are equal.
4. **Magnetic circuit** (Hanselman). Remanence from the grade (an ideal magnet's energy product is Br² / 4μ₀μᵣ: N42
   gives 1.33 T), less 0.12 % a kelvin. Gap flux density = 0.9 x Br / (1 + μᵣ x 1.05 x gap / magnet thickness), flat
   over magnets that cover 85 % of the pole. Teeth, yoke and flux ring are made wide enough to sit at 1.7, 1.4 and
   1.6 T with cold magnets (Pyrhönen's permitted ranges). The slot is what is left.
5. **Winding.** Concentrated, one coil a tooth, a phase's coils in series, in star. The line-to-line back-EMF constant
   of one turn is √3 x pole pairs x winding factor x coils a phase x the fundamental flux a pole. Kt = Ke and
   Kv = 60 / (2π Ke), the hobby convention `vibration_check`'s motor already uses. Turns are the most that reach the
   design point inside throttle x supply (back EMF + resistance drop) with 40 % of the slot copper. The wire is the
   thickest whole AWG gauge that fits, in parallel strands of AWG 18 or thinner.
6. **Losses.** Copper: current² x resistance at the winding's temperature. Iron: 12 W/kg at 1 T and 400 Hz (0.2 mm
   lamination, NO20-1200) x (frequency / 400)^1.4 x flux density², times 2.0 in the teeth and 1.6 in the yoke for a
   built stator (Pyrhönen). The iron loss over the back EMF is the no-load current.
7. **Heat.** Two nodes at steady state in 25 °C air. The winding, stator and base lose heat through `heat.film` (a
   laminar flat plate's forced film, natural convection, radiation); the air inside moves at half the rotor's rim
   speed and half the outside airflow. The gap carries heat to the bell and magnets by conduction, and the bell loses
   it to the air at its rim speed. Losses and temperatures are solved together.
8. **The motor** is the first size whose winding is at or under 120 °C with at most 30 A/mm² in the wire. When none
   is, the largest that fits comes back and the checks fail it.

### Checks

| Check | Passes when | Else |
|---|---|---|
| Voltage | Back EMF + resistance drop at the design point is at most 95 % of the supply | function |
| Winding temperature | At most 130 °C: 25 K under class F's 155 °C, for the hot spot one node misses | function; over 155 °C, safety |
| Magnet temperature | At least 20 K under `magnet_max_c` | function |
| Current density | At most 30 A/mm² RMS in the wire | function |
| Slot fill | The turns fit at 40 % copper with wire no thinner than AWG 38 (0.1 mm) | function |
| Bell | Hoop stress in the flux ring, carrying the magnets, at the no-load speed on the full supply: safety factor 2 on 250 MPa | function; under 1, safety |
| | Efficiency over 75 %; more than 2 turns a coil | improve |

The default spec (150 W at 6,000 rpm on 14.8 V, 5 m/s of air) comes out as a 32 x 9.5 mm stator, 12N14P, 8 turns of
AWG 21 a tooth: Kv 532, 0.084 Ω, 14.1 A, 23.2 W copper + 4.1 W iron, 84.6 % efficient, winding 120 °C, magnets
46 °C; 39.4 mm across, 19.3 mm long, 4 mm shaft, 84.9 g. The built parts weigh what the sizing says (84.93 g).

### Against a real motor

One motor, T-Motor's MN3508 KV380, from the maker's product page (read 2026-12-12): 12N14P, 35 x 8 mm stator,
41.8 x 26.5 mm outside, 4 mm shaft, 82 g without cables, 205 mΩ, 0.4 A idle at 10 V. Its test table at 22.2 V with a
14 x 4.8 propeller at full throttle: 11.5 A, 6,500 rpm, 1,730 g of thrust, 63 °C on the motor's surface after ten
minutes. The model was given that point: 190 W at the shaft (back EMF x current less idle), 6,500 rpm, 22.2 V, and
8.35 m/s of air (the propeller disc's mean induced speed). No constant was changed after seeing the result;
`evals/test_model_motor.py` pins each gap.

| | Real | Model on the real 35 x 8 stator | Model sized freely inside 41.8 x 26.5 mm |
|---|---|---|---|
| Stator | 35 x 8 mm | (given) | 33.5 x 10 mm |
| Slots and poles | 12N14P | 12N14P | 12N14P |
| Kv | 380 | 384 (+1 %) | 386 (+2 %) |
| Resistance | 0.205 Ω | 0.149 Ω (-27 %) | 0.139 Ω (-32 %) |
| Mass | 82 g | 89.5 g (+9 %) | 95.7 g (+17 %) |
| Outside diameter | 41.8 mm | 42.9 mm (+3 %) | 41.1 mm |
| Length | 26.5 mm | 18.5 mm (-30 %) | 20.1 mm |
| Current at the test point | 11.5 A | 11.8 A (+3 %) | 11.9 A |
| Idle current at 10 V | 0.4 A | 0.23 A (-42 %) | |
| Temperature | 63 °C on the surface | winding 112 °C, bell 41 °C | winding 116 °C, bell 44 °C |

How to read it:

- **Kv is close mostly by definition**: the model picks turns so the test point sits at 85 % of the supply, and the
  real motor's sat near 88 % (back EMF + resistance drop over 22.2 V). The flux formula is only tested as far as the
  whole number of turns it led to, 12, being a plausible winding.
- **Resistance is a quarter to a third low.** The model fills 40 % of the slot with copper and counts no leads; the
  real motor carries 600 mm of AWG 18 lead a phase (about 25 mΩ a pair if the maker measured through them), and its
  fill is not published. Copper loss, and so the efficiency, is optimistic by the same share.
- **Idle current is 42 % low**: the model counts iron loss only; the real figure includes friction and windage.
- **Mass is 9 to 17 % high**, and the length is short because no prop mount or shaft stub is drawn.
- **Temperature cannot be compared**: the maker gives one surface reading with no ambient and does not say which
  surface. If it is the bell, the model's bell and magnets read about 20 K cool. No measured winding temperature was
  found, so the size the model picks (which the winding's temperature decides) is untested.

### Limits

- **Formulas, no field solution.** No saturation curve, armature reaction, demagnetisation check, cogging, torque
  ripple or inductance, so no field weakening and no current-rise limit at speed. Tooth, yoke and ring are sized to
  flux densities, not solved.
- **Geometry rules are read off hobby motors** (gap, magnet thickness, shoe, tooth length, stack ratio, slot and pole
  families), not optimised. The low-pole combinations a fast motor gets are less usual as outrunners.
- **Star winding, series coils, whole turns.** Many hobby motors are wound delta: the same motor has 1.73 x fewer
  turns. Kv moves in steps when turns are few, and the result says what share of the supply the design point then
  uses. Resistance is direct-current: no skin or proximity loss.
- **Losses left out**: bearing friction, windage, eddy loss in magnets and bell, the ESC.
- **Heat is two lumped nodes** with estimated films, an open bell, 25 °C air, steady state, nothing into the mount.
  The winding's hot spot is above its node. Short bursts above the continuous point are not modelled.
- **Structure**: only the flux ring's hoop stress. Not checked: the magnets' bond, the bell's cap, the shaft bending
  under a propeller, bearing life, balance and critical speeds (`rotor_dynamics` does the last on a design).
- **Parts**: the winding is one solid ring at the copper's mean density, not wire. No mounting holes, prop mount,
  shaft stub, clip, leads or fillets. Tests logged with `log_test` do not yet correct this model.

A model of several materials, as this one, puts `materials` ({part id: a material's name or a density in kg/m3}) in the
`params` its `size()` returns; `run_model` weighs each part by it.
