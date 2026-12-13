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
  left out; `"choices": ["machined", "printed"]` for a field that is one of a few words), `checks` (each one's `name`
  and what `passes`) and `numbers` (each key number's name and where it sits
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

## The heat sink

`heatsink`: a plate-fin heat sink as one solid, a flat base with straight parallel fins. It tries every fin count,
thickness and height the footprint and the process allow and keeps the lightest that sheds the heat with 20 % of the
allowed temperature rise in hand. When none does, it gives the one that sheds the most, and the temperature check fails.

| Field | Unit | Default | Range | |
|---|---|---|---|---|
| `heat_w` | W | 10 | 0.5 to 1000 | Heat to shed, spread over the mounting face |
| `ambient_c` | °C | 25 | -40 to 85 | Air reaching the fins |
| `base_max_c` | °C | 70 | -20 to 200 | Highest allowed at the mounting face; at least 5 °C over ambient |
| `air_speed_m_s` | m/s | 0 | 0, or 0.5 to 20 | 0: still air, base and fins vertical. Else air ducted through the fins at this approach speed |
| `width_mm`, `length_mm` | mm | 100, 100 | 10 to 400 | Footprint across and along the fins (air flows along) |
| `height_max_mm` | mm | 40 | 4 to 200 | Base and fins together |
| `base_mm` | mm | 3 | 1 to 30 | Leaves at least 2 mm for fins |
| `material` | | 6061-T6 | a row of [materials.json](../scotty/materials.json) | `6061-T6`, `AlSi10Mg` (printed, as built) and `C110 copper` are the usual ones |
| `process` | | machined | machined, printed | Sets the limits below |
| `emissivity` | | 0.1 | 0.02 to 0.98 | 0.1 bare metal, 0.8 black anodised or painted. Still air only |
| `fins`, `fin_mm`, `fin_height_mm` | | chosen | 2 to 300; 0.3 to 20; 1 to 200 | Give any of them to fix it; the model picks the rest |

Its numbers for `sweep_model`: `base_temp_c`, `thermal_resistance_k_w`, `margin_c`, `fins`, `fin_height_mm`,
`pressure_drop_pa`, `mass_g`. The mass comes from the sizing, so a sweep ranks by it without building every variant.

### Method

All plain Python in `scotty/models/heatsink/size.py`, about 0.02 s a sink.

1. **Still air between the fins.** Bar-Cohen & Rohsenow (1984) for vertical parallel plates at one temperature
   (Incropera eq. 9.45): Nu = [576 / El² + 2.873 / √El]^-½ on the gap s, with El = g β ΔT s⁴ / (ν α L). The two end
   fins' outer faces are lone vertical plates, Nu = 0.59 Ra^¼ (McAdams), the same formula's wide-gap limit.
2. **Ducted air between the fins.** Teertstra, Yovanovich & Culham (1999): Nu = [(Re* Pr / 2)^-3 + (0.664 √Re* Pr^⅓
   √(1 + 3.65 / √Re*))^-3]^-⅓ on the gap b, Re* = (V b / ν)(b / L), V the speed in the gap. It is on the inlet air's
   temperature, so the air warming along the fins is in it; the heat is also capped at what the air can carry leaving
   at the fins' temperature.
3. **Fins.** Straight rectangular fin, adiabatic tip, corrected length H + t / 2 (Incropera eqs. 3.89, 3.94):
   efficiency tanh(mHc) / (mHc), m = √(2h / kt). The base between the fins sheds at the same film coefficient.
4. **Radiation**, still air only: the sink's outer envelope (top and four sides of the finned block) at the base's
   temperature and the given emissivity.
5. **Base.** One-dimensional conduction through its thickness, heat spread evenly.
6. **Pressure drop**, ducted: developing laminar flow in the rectangular gap, f·Re = √((3.44 / √L⁺)² + (f·Re)fd²)
   (Muzychka & Yovanovich) on Shah & London's fully developed f·Re, plus Kays & London's entry and exit losses, as
   Culham & Muzychka (2001) assemble them. The flow is approach speed x width x fin height.
7. **Air.** `heat_check`'s own fits for viscosity and conductivity at the film temperature, sea level.
8. **Search.** Fin thickness at 1, 1.25, 1.5, 2, 3, 4 and 6 x the process's thinnest; every fin count the gap limit
   allows; fin height in 1 mm steps (2 mm in an envelope over 60 mm). Lightest that sheds the heat at 80 % of the
   allowed rise; ties go to fewer, shorter fins.

Process limits, all estimates (a shop's or printer's own numbers override them):

| | Thinnest fin | Narrowest gap | Fin height / gap | Fin height / thickness |
|---|---|---|---|---|
| machined (slitting saw or long end mill) | 1.0 mm | 2.0 mm | 8 | 20 |
| printed (laser powder bed) | 0.6 mm | 1.0 mm | 30 | 40 |

### Checks

| Check | Passes when | Else |
|---|---|---|
| Temperature | The mounting face is at or under `base_max_c` | function |
| | It keeps 20 % of the allowed rise in hand | improve |
| Makeable | Fin thickness, gap, height / gap and height / thickness within the process's limits (only a given `fins`, `fin_mm` or `fin_height_mm` can break them) | function |
| Fin efficiency | 0.6 or more | improve |
| In range | Ducted: Reynolds number between the fins under 2300 | improve |

Printing 6061 is flagged too (it cracks in laser powder bed; AlSi10Mg is the printed alloy).

The default spec (10 W into 25 °C still air, base under 70 °C, 100 x 100 x 40 mm, machined 6061) comes out as 8 fins
1 mm thick and 20 mm high with 13.1 mm gaps on the 3 mm base, 23 mm tall, 124 g: 3.53 K/W, base at 60.3 °C, 9.7 °C in
hand, 0.46 W of the 10 radiated. With air ducted through at 3 m/s, 60 W in a 60 x 60 x 30 mm envelope comes out as
20 fins 1 mm thick and 16 mm high with 2.1 mm gaps, 81 g: 0.60 K/W, base at 60.9 °C, 31 Pa at 10.4 m³/h.

### Checked against

- **A measured sink.** Kirinčić, Fadiga & Delač, *Thermo* 5(4), 57 (2025), doi 10.3390/thermo5040057: a bare
  extruded aluminium sink, 123 x 100 mm, 6 mm base, 11 fins 3 mm thick and 30 mm high, vertical, shed a measured
  9.22 W with its base at 50.0 °C in 29.0 °C air (2.28 K/W, film coefficient 5.46 W/m² K). The model with those fins
  and its default emissivity of 0.1 gives 50.3 °C, 2.30 K/W and 5.32 W/m² K: the rise 1.3 % high. One sink at one
  power; the emissivity of their bare surface was not measured.
- **`heat_check`'s films**, fins far apart: a lone vertical plate in still air is 11 % over `heat_check`'s Churchill & Chu
  side (6.0 against 5.4 W/m² K at a 25 °C rise, 100 mm tall), and a plate in a 3 m/s stream 3 % over its flat-plate
  film (22.1 against 21.5).
- **Energy.** Many long fins in slow air shed no more than the air can carry away at the fins' temperature.

### Limits

Read these before trusting a sink from it. No sink from this model has been made and measured yet.

- **The heat is spread evenly over the whole base.** A chip or a transistor smaller than the base adds spreading
  resistance the model does not have: the base is hotter under the source than it says. A thicker base spreads it better.
- **No interface.** Paste, a pad or a dry joint between the part and the base adds its own rise.
- **Still air means a vertical base and vertical fins**, air free to come in below and leave above, nothing nearby.
  A horizontal base, a sink inside a box or under a shelf sheds less. Sea-level air.
- **Ducted means every bit of the air goes between the fins.** An open sink in a breeze lets air go round and over it
  and runs hotter. The speed is what reaches the sink: the fan's curve against the pressure drop is yours to match.
- **Laminar correlations.** Past a Reynolds number of 2300 between the fins the answer is rough (flagged).
- **Correlations are good to about ±20 %**, which is the margin the sizing keeps. Short fins in still air draw some
  air in over their tips, which helps a little and is left out.
- **Process limits are estimates**, not a shop's. `check_machining` on the built STEP is the real test for a cutter.
- **Material values are the table's**: printed AlSi10Mg is as built (103 W/m K; stress relief raises it to about 170).
- **Geometry.** Square corners, no root fillets, no mounting holes, fins flush with the base's edges.
