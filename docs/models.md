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

## The battery pack

`pack`: a battery pack sized for a current and a run time. Out come the series x parallel count, the pack as geometry,
its mass, its voltage sag, its heat and temperature rise, and five checks.

```
run_model("pack", {"voltage_v": 22.2, "continuous_a": 20, "peak_a": 30, "run_min": 15}, out_dir="/path/to/pack")
```

The cell is one of the three Scotty's battery tools know: `li-ion`, `lipo` or `lihv`. Scotty holds no table of named
cells, so the cell's capacity and current rating are spec fields you fill from its data sheet. The defaults are the
Molicel INR-21700-P45B's.

| Field | Unit | Default | Range | |
|---|---|---|---|---|
| `voltage_v` | V | 22.2 | 3 to 46 | Nominal pack voltage: the nearest whole number of cells at the label voltage (li-ion 3.6, lipo 3.7, lihv 3.8 V), 12 at most |
| `series` | | from `voltage_v` | 1 to 12 | Cells in series, given directly |
| `continuous_a` | A | 20 | 0.1 to 400 | The current for the whole run |
| `peak_a` | A | 30 | 0.1 to 800 | The most for some seconds, still possible at the end of the run; no less than `continuous_a` |
| `run_min` | min | 15 | 0.5 to 240 | Run time at `continuous_a`, with 20 % of the charge left |
| `capacity_ah` | Ah | not asked | 0.1 to 400 | Rated capacity the pack must have at least |
| `energy_wh` | Wh | not asked | 1 to 10,000 | Label energy the pack must have at least |
| `cell` | | li-ion | li-ion, lipo, lihv | li-ion is a 21700 round cell; lipo and lihv are pouches |
| `cell_capacity_mah` | mAh | 4500 | 100 to 30,000 | One cell's rated capacity, from its data sheet |
| `cell_max_a` | A | 45 | 0.5 to 400 | One cell's continuous rating, from its data sheet (a LiPo's is its C rating x its Ah) |
| `cell_r_mohm` | mΩ | estimated | 0.2 to 500 | One cell's DC resistance at 25 °C. Left out: 77 mΩ Ah / the Ah for li-ion, 12 mΩ Ah for lipo and lihv, as `flight_sim` estimates |
| `cell_g` | g | estimated | 2 to 2,000 | One cell's mass. Left out: 70 g for li-ion, 25 g an Ah for lipo and lihv, as `flight_sim` estimates |
| `parallel` | | chosen | 1 to 20 | Cells in parallel, given directly: then checked, not changed |
| `cutoff_v` | V | 3.3 li-ion, 3.5 lipo and lihv | 2.5 to 3.7 | The lowest volts a cell may reach under load |
| `ambient_c` | °C | 25 | -20 to 45 | Air and pack temperature at the start |
| `strip_width_mm`, `strip_thickness_mm` | mm | 10, 0.3 | 3 to 20, 0.1 to 1 | The nickel strip (li-ion only) |
| `cell_gap_mm` | mm | 1 | 0.8 to 10 | Gap between round cells, which the holder's web fills |
| `material` | | PETG | a row of [materials.json](../scotty/materials.json) | The holders' material |

Its numbers for `sweep_model`: `series`, `parallel`, `capacity_ah`, `energy_wh`, `cells_mass_g`, `mass_g`,
`sag_peak_v`, `heat_w`, `temp_peak_c`, `cell_a`. `mass_g` is the built parts' and is empty for a variant that was not
built; `cells_mass_g` is there for every variant.

### Method

1. **Series.** `voltage_v` / the cell's label voltage, to the nearest cell; or `series`.
2. **Parallel.** The fewest cells, 20 at most, that pass the capacity, cell-current, sag and temperature checks. When
   none does, the spec is refused with the reason at 20 in parallel. `parallel`, when given, is checked and kept.
3. **Sag, run time and heat.** `flight_sim`'s battery model (`Pack`) is stepped at 1 s through the run at
   `continuous_a`: one RC equivalent circuit a cell (a Thevenin model: 62 % of the resistance at once, 38 % through an
   RC pair of 15 s), open-circuit volts against charge from `flight_sim`'s curves, resistance rising in the cold
   (Arrhenius, x4 at -20 °C) and under 20 % charge, and the heat, I²R in every cell, going into a lumped mass of
   0.95 J/g K that loses 0.5 W/K to the air. The peak is judged at the end of the run with the RC pair settled: the
   whole resistance times the peak current.
4. **Strip (li-ion).** One link strip carries one cell's current. Its Joule heat a metre, I²ρ / A, is set against still
   air on its outer face and edges, h (w + 2t) ΔT, with h = 10 W/m² K (the still-air value `battery_cells` uses):
   ΔT = I²ρ / (A h (w + 2t)). ρ is nickel's 6.99e-8 Ω m at 20 °C, raised 0.6 % a kelvin to the limit (CRC Handbook).
5. **Geometry.** li-ion: 21700 cells at the P45B data sheet's largest size (21.55 x 70.15 mm) standing in a square
   grid, one series group a row; a holder slab at each end; nickel strips as a ladder (one along each row, and a link
   a cell between rows on alternate ends). lipo and lihv: the pouches as slabs in one stack. Three parts at most:
   `cells`, `holders`, `strips`, each with its own material, so the mass is the cells' + the holders' + the strips'
   (nickel, 8,908 kg/m³).

### Checks

| Check | Passes when | Else |
|---|---|---|
| Capacity | The run uses 80 % of the rated Ah at most; the pack has the `capacity_ah` and `energy_wh` asked for | function |
| Cell current | Continuous current a cell is within `cell_max_a` | function |
| | Peak current a cell is within it too | improve: the data sheet's pulse rating decides |
| Sag | The cells stay above the cut-off for the whole run, and at `peak_a` at the end of it | function |
| Temperature | The cells stay under 60 °C, the discharge limit `battery_cells` uses | safety |
| Strip | li-ion: the strip at one cell's continuous current stays under the cells' 60 °C | function |

The default spec comes out 6S2P: twelve 4.5 Ah cells, 21.6 V, 9 Ah, 194 Wh, in 47 x 138 x 71 mm. 899 g: 840 g of
cells, 40 g of PETG holders, 19 g of nickel. 10 A a cell (15 A at the peak) against 45 A rated. The fresh pack sags
1.03 V at 20 A and 1.54 V at 30 A. The run uses 56 % of the charge and ends at 3.53 V a cell (3.47 V at the peak)
against the 3.3 V cut-off. 17 W of heat on average; the cells reach 39 °C from 25. A 10 x 0.3 mm strip at 10 A settles
at 52 °C and carries 11.3 A.

### Checked against

One cell against the Molicel INR-21700-P45B data sheet (its numbers as resellers' listings give them; Molicel's own
PDF was not read): at least 4,200, 4,150 and 4,100 mAh at 4.5, 10 and 20 A to 2.5 V at 23 °C. The model, on its
estimated resistance, gives 4,500, 4,500 and 4,467 mAh: 7 to 9 % over the data sheet's minimum. It starts from the
typical capacity and loses less with current than the cell's minimum does, so it is on the optimistic side; the 20 %
left at the end of a run is the margin. The label energy (16.2 Wh) and the mass (70 g) agree because they are the same
numbers. The test is in `evals/test_model_pack.py`.

### Limits

Read these before trusting a pack from it. No pack from this model has been built or measured.

- **The battery model is `flight_sim`'s estimate**, not the cell's own curves: generic open-circuit curves a
  chemistry, one RC pair, resistance from the chemistry and capacity unless `cell_r_mohm` is given. `battery_cells`
  runs the same pack through PyBaMM as a second opinion.
- **Heat is one lumped mass losing 0.5 W/K to the air whatever the pack's size.** A single bare cell cools far too
  well on it (at 45 A it gives 60 °C where Molicel's rating assumes an 80 °C cut-off), and the middle of a large pack
  runs hotter than the average. Put a thermocouple on the middle cell in the first long run.
- **Constant current**, not constant power: a motor load draws more current as the volts fall.
- **The strip balance is a long strip in still air at steady state**, on its outer face only. A real link is 20 mm
  long and welded to two steel cans that take heat, and a short run never reaches steady state, so it is on the safe
  side. It gives 6.3 A for 0.15 x 8 mm nickel at 25 °C, where makers' guides give 8 to 15 A with no test behind them.
  It has not been checked against a measured strip. Copper and nickel-plated steel are not modelled. The strip
  along each row and the pack's end terminals are not checked.
- **The pouch size is an estimate**: Ecker 2015's Kokam pouch (7.5 Ah, 7.5 x 106 x 100 mm) scaled to the cell's Ah at
  the same proportions. An RC LiPo of that capacity is a different shape: use the bought pack's own size.
- **One round cell size**, the 21700, and a square grid: no 18650, no offset (honeycomb) rows.
- **Not drawn and not in the mass**: leads, connectors, the balance harness, a BMS, insulation, wrap, a case.
- **Not checked**: cell-to-cell imbalance, ageing, charging, the welds' resistance, fusing and short-circuit
  protection, vibration, crush, and a thermal runaway spreading from one cell to the next.

It added two things a model may use: a spec field's `choices` may be a list of names (the value must be one of them),
and `size()` may return `materials`, `{part id: a material or a density in kg/m³}`, when the parts are not all the
spec's `material`.
