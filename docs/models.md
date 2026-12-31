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
fixed. A grid over 200 variants is refused with its count, unless you give `tries` (below). Every value is checked against the model's ranges before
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

### Searching a space too big for a grid

`tries` (1 to 5000) is the most variants to try when the grid would be over 200, so give wide ranges with many steps.
The first tries are spread over the space. From them the computer guesses every untried variant's number and its chance
to pass (Gaussian processes, in scotty/models/sweep.py), tries the most promising few, and guesses again. A guess only
picks what to try: every number in the answer is computed as in a grid, and the best few are built as usual.

Sweeps also teach the next ones. Each variant's spec, pass or fail and numbers are kept on your computer
(`~/.local/share/scotty/sweeps/`, one file for each version of a model's code; `SCOTTY_SWEEPS` names another folder, or
`off`), and a later search of the same model starts from them, for another job too. Nothing in it is sent anywhere.

Measured on 2026-12-30: the median best design after 60 and 120 tries, over the best one any search found (1.00 is as
good). "After other jobs" had seen 180 variants sized for three other jobs first.

| | Random, 60 / 120 | Search before this, 60 / 120 | Search, 60 / 120 | After other jobs, 60 / 120 |
|---|---|---|---|---|
| heatsink, lightest (7 repeats) | 3.99 / 3.99 | 3.13 / 2.82 | 1.49 / 1.30 | 1.35 / 1.16 |
| heat_exchanger, least wall area (7 repeats) | 6.20 / 2.85 | 5.05 / 2.74 | 6.20 / 1.60 | 1.32 / 1.21 |
| motor, lightest, 60 tries only (2 repeats) | 1.02 | 1.02 | 1.01 | 1.01 |

Limits: a search is not proof of the best design, one objective steers it, a variant that was not built has no record of
its own (its row is in the CSV). A sweep on Highland's computers is kept for the next one too, once its result is back and
if the same version of the model's code ran there.

### When only a simulation can tell

`search_design` does the same for a part no model covers: your own `build_cad` script, its params searched against
`stress_and_modes`, `heat_check` or `airflow`. You give the objective (`min build.mass_g`) and the limits
(`{"stress_and_modes.safety_factor": [2, null]}`), each number named by the tool that gives it.

A full run is dear, so most tries are quick: one mesh and no mesh check, or airflow's coarse mesh. The guesses learn how
far each try came inside or outside every limit, not only pass or fail. The best three are then run in full, how far full
runs read from quick ones corrects the rest of the search, and the best three left are run in full again. `best` is only
ever a design whose full run held every limit. A row that says `looks good` had a quick run only.

Its tries are kept on this computer like a sweep's, for the same script and tools. A change to the script, or a version of
Scotty that simulates differently, starts afresh.

The guesses are climbed: from the most promising sizes drawn, the search steps on to better ones before it tries any, and
every other try stays close to the best so far. A limit with cliffs in it (a hole that just grazes an edge) otherwise
keeps a search gambling on light designs that fail.

Measured on 2026-12-31 on a bracket (six sizes, 41.5 million combinations, 6061-T6, safety factor 2 and 1 mm at most
under 600 N): the lightest design that held in a full run after 80 quick tries, for four different starts.

| | Start 1 | Start 2 | Start 3 | Start 4 |
|---|---|---|---|---|
| Random picks | 91.5 g | 64.1 g | 59.5 g | 76.8 g |
| Search | 36.4 g | 36.4 g | 36.4 g | 36.5 g |
| Search, after one for a 900 N job | 36.4 g | 36.4 g | 36.4 g | 36.5 g |

Each took 2 to 6 minutes on a busy laptop, on four worker processes, full runs included. An earlier search of the script
gets it there in fewer tries: on five textbook problems with a known load, the average miss after half the tries was
smaller with one than without in every case.

`heat_check` needs to know what is warm: give its study a `design`, what each try's design.json starts from, as
`{"parts": [{"id": "case", "heat_W": 8}]}` with the script's part ids. It judges a part by the box around it, so fins
and ribs count as mass but not as cooling surface: use it for the size of a case, and the `heatsink` model for fins.

An airflow try is one steady run on the coarse mesh, about a minute on one core. The full runs keep their mesh check and
go on in time when the drag swings, up to a quarter of an hour or so for a small pod. Measured on 2026-12-31 on five smooth
pods and a blunt cylinder at 20 m/s: quick runs put all six in the same order as steady runs on the normal mesh, each
within 10 % of its drag, and read 1 to 4 % high of the three run in full on the coarse mesh. A search of a pod's length and
width (20 tries, 2 full runs) took 9 minutes. Shapes whose drags are under 10 % apart need the full runs to tell them apart.

Limits: it runs on this computer only, one objective steers it, and a full run is no better than the loads and limits you
gave it. Pick held and loaded faces by `box`: face ids change with the shape.

## On Highland's computers

`run_model` and `sweep_model` take `where`, as the simulations do: left out, your setting for **models** at
highlandmetal.ca/dashboard#sims; `local`, this computer; `rented`, one of Highland's computers, paid from your
simulation credit under your job cap. A run goes there only on your setting or your own yes, never on the AI's say.
It is for a sweep too big for the cores you have free: there every core of the machine works on it.

- **Checked here first.** The model's name, every spec value and the whole grid are checked against `model.json` on
  this computer, with the same limits (200 variants, the ranges, the objective). A call that fails is refused here:
  nothing is sent and nothing is paid.
- **What goes.** The tool's name, the model's name, the spec, the grid and the options. No file: `out_dir` is only
  written, so nothing in it is sent, and its path goes as `@files/s0`, never as this computer's own.
- **What runs.** The same Scotty (a fixed commit), the same model code, the same two passes, with `time_limit_s` as
  here. The machine fetches the airfoil model and the CAD Python first, and that set-up time is billed as any run's is.
- **What comes back.** The call returns a `run_dir` at once; `highland_run_status` gives progress and cost, then the
  answer. The part, or the sweep's `sweep.csv` and its built variants, land in
  `out_dir/highland-runs/<run>/files/s0/`, laid out as they are here, and the answer's paths point there. Nothing else
  in `out_dir` is touched. The run record is the one `highland_run_status` writes here when the result arrives (in the
  run folder's `records`); the records the machine wrote for each built variant stay on it. No picture comes with it:
  `show_model` on the returned `design.json` draws one.
- **Limits.** A result holds 150 MB, 40 MB a file, and a built propeller is 12 to 40 MB (STEP and STL). Small files
  go first, so the table always comes back, then about 4 to 12 built variants; any file that stayed is named in
  `left_on_machine`. Ranking by `mass_g` builds every passing variant, which will not fit: `run_model` with a row's
  values builds that one here. The answer is marked `untrusted` and its text cut to 300 characters, as every rented
  result's is, so a long finding is cut (the CSV has it whole). Not yet run on a real rented machine: see the
  changelog.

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
   hub so the root fits in it). From 25 % radius out the cap is also 0.85 x the local radius, the widest blade
   `rotor_hover` is validated for: measured blades wider there read 26 % high on thrust and 36 % on power
   ([validation.md](validation.md#13-dec-2026-every-uiuc-prop-with-a-measured-geometry-96-and-the-one-limit-it-shows)).
   It binds on the default blade at 24 % radius and costs nothing in thrust (the scale makes it up).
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
hub, 31.75 mm at its widest, 13.3 mm at the tip; pitch 35° at the hub to 10.8° at the tip; 16.3 g in PA12. `rotor_hover`
gives 4.99 N for 46 W at the shaft, figure of merit 0.69. Blade stress 9.9 MPa at the hub (2.9 centrifugal + 7.0
bending) against 48 MPa: safety factor 4.9.

### Limits

Read these before trusting a propeller from it. No propeller from this model has been printed and spun yet.

- **Hover only.** An isolated rotor in still sea-level air: no climb, forward flight, arm, duct or second rotor.
  `rotor_hover`'s own error applies to the thrust and power ([validation.md](validation.md#rotor_hover-blade-element-momentum-on-neuralfoil-polars-bpm-broadband-noise)):
  against 90 measured UIUC props at Reynolds numbers over 20,000, thrust -0.2 % mean and 8 % mean error (68 % of
  points within 9 %), power -1.6 % mean and 10 % mean error (68 % within 12 %). With the section known (the printed
  DA4002 and DA4022), thrust +4 % and power +9 % mean, power up to +30 % on the wide DA4022 (c/R 0.23); power reads
  8 % low at P/D over 0.8. Under a Reynolds number of 20,000 thrust reads 13 % low on average (up to 24 %). This
  model's blade is SD7037 with a known section and is capped at 0.85 x the local radius inboard, so expect the
  section-known band: thrust within about +/-6 %, power +/-15 %, until a printed one is spun on a stand.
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
  no language model. A model of an assembly also returns `held` ({part id: its `held_by`, `role`, `kind` and the like}),
  which goes into `design.json`. A calculation that needs a package Scotty does not depend on runs as its own program under uv,
  as the propeller's `size.py` does.
- Before `size()` and `build()`, `run_model` asks Highland's learning store and the local alloy DFM table and builds a
  `knowledge.PreBuildContext`: `status` (`store`, `cache`, `stale cache`, `none` or `off`), `citations`, `priors`
  (numbers and correlations pulled from those citations), `dfm` (wall thickness, gap, overhang and the other LPBF
  limits for the spec's alloy) and the queries asked. A `size(spec, out_dir, context)` (or `check` / `verify` that
  names `context`) is given that object; a function that does not name it is called as before. The sized answer and
  `run_model`'s answer carry the same context as the dict `prebuild`. The store unreachable, signed out or offline
  leaves empty citations and the local DFM limits; the build still runs. `SCOTTY_KNOWLEDGE=off` skips the store.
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
   0.95 J/g K that loses heat to still air from the pack's outer box at 10 W/m² K (the still-air value
   `battery_cells` uses, convection and radiation together). Until 13 Dec 2026 it lost a fixed 0.5 W/K whatever the
   pack's size: ten times a lone cell's real loss, and too little for a big pack. The peak is judged at the end of the
   run with the RC pair settled: the whole resistance times the peak current.
4. **Strip (li-ion).** One link strip carries one cell's current between welds a cell pitch apart on two cans at the
   cells' peak temperature. It is a fin with its own Joule heat, q = I²ρ / A² a cubic metre, losing heat to still air
   on its outer face and edges (h = 10 W/m² K) and conducting the rest into the cans. Its middle runs
   ΔT = I²ρ / (A h (w + 2t)) · (1 - 1 / cosh(mL / 2)) over the cans, m = √(h (w + 2t) / (k w t)), L the pitch
   (Incropera's fin with uniform heat generation; for a short link it is q L² / 8k less a few percent). Nickel 200
   from Special Metals' bulletin: ρ 0.096 µΩ m at 20 °C rising 0.44 % a kelvin (0.130 at 100 °C), k 70.3 W/m K, ρ taken
   at the cells' limit. Until 13 Dec 2026 it was a long strip's balance with no conduction, on pure nickel's 6.99e-8 Ω m
   (CRC): 40 times the rise of a 22 mm link.
5. **Geometry.** li-ion: 21700 cells at the P45B data sheet's largest size (21.55 x 70.15 mm) standing in a square
   grid, one series group a row; a holder slab at each end; nickel strips as a ladder (one along each row, and a link
   a cell between rows on alternate ends). lipo and lihv: the pouches as slabs in one stack. Three parts at most:
   `cells`, `holders`, `strips`, each with its own material, so the mass is the cells' + the holders' + the strips'
   (Nickel 200, 8,890 kg/m³).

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
against the 3.3 V cut-off. 17 W of heat on average; the cells reach 40 °C from 25. A 10 x 0.3 mm link at 10 A runs
1.1 K over the cans at its middle (41 °C) and would carry 42.7 A before reaching 60 °C.

### Checked against

Measured 13 Dec 2026; the tests are in `evals/test_model_pack.py`, the tables in
[validation.md](validation.md#run_models-pack-flight_sims-pack).

- **Capacity against rate.** Molicel's own data sheets (INR-21700-P45B v1.2 from molicel.com, INR-18650-P28A), typical
  discharge to 2.5 V at 23 °C read off their rate graphs: the model, given each cell's typical capacity, DC resistance
  and mass, delivers -1.8 to +3.1 % of the typical curve at every rate up to the 45 A and 30 A ratings. The earlier
  "7 to 9 % over" compared the typical capacity in with the guaranteed minimums out (P45B: 4,200, 4,150, 4,100 mAh at
  4.5, 10, 20 A; Molicel's own specification INR21700P45B-01 confirms the resellers' figures): a power cell's charge
  hardly falls with current at room temperature because it warms, and the model has that. No change was needed.
- **Temperature rise**, against six measured cases (four round cells, a pouch, a 4S module of 20 Ah pouches): the
  fixed 0.5 W/K read a lone cell 76 to 95 % low and the module 37 to 125 % high (rms 84 %). From the pack's surface
  it reads -65 to +6 % (rms 36 %); at 2C and over -49 to +6 %. A P45B alone at 45 A from 23 °C now reaches 87 °C, past
  Molicel's 80 °C cut-off (it read 57 °C).
- **Sag at half charge** against the same curves: within 60 mV up to 10 A, then too high, the more the higher the
  current: +150 mV at 45 A on the P45B, +244 mV at 30 A on the P28A. Before, the cell was modelled too cool and the
  errors were smaller (+48, +123 mV) by cancelling. The cause is the resistance law, below.
- **Strip.** Not checked against a measurement: the one found (Putra et al., *Mekanika* 24(1) 2025, 0.1 x 5 mm
  nickel at 10 to 50 A) cannot be used, see validation.md.

### Limits

Read these before trusting a pack from it. No pack from this model has been built or measured.

- **The battery model is `flight_sim`'s estimate**, not the cell's own curves: generic open-circuit curves a
  chemistry, one RC pair, resistance from the chemistry and capacity unless `cell_r_mohm` is given. `battery_cells`
  runs the same pack through PyBaMM as a second opinion.
- **Heat is one lumped mass losing heat from the pack's box to still air.** Against measured cells it still reads
  low: 5 to 50 % at 2C and over, 43 to 65 % at 1C. Left out: reversible (entropic) heat, I T dU/dT, of the same order
  as I²R at 1C (a measured NMC/graphite coefficient is within ±0.3 mV/K, Geng, Groot & Thiringer 2021, arXiv
  2111.01776) and small beside it at 3C; and the resistance is Scotty's estimate unless `cell_r_mohm` is given (the
  NCA cell, the worst, is a high-energy cell whose resistance is likely above it). The middle of a large pack runs
  hotter than the average (about 5 K in the 4S module). Put a thermocouple on the middle cell in the first long run.
- **The resistance falls too fast as the cell warms.** `flight_sim`'s Arrhenius law, x4 at -20 °C, is carried above
  25 °C, where it takes a P45B at 58 °C to 0.46 of its 23 °C resistance; Molicel's curves imply about 0.7. So past
  10 A a cell's sag reads low (+150 mV at 45 A at half charge) and its run to a high cut-off long. A temperature-free
  share of the resistance (current collectors, contacts: Ludwig et al., Batteries 8, 60, 2022) is the likely cause;
  no measured resistance-against-temperature curve for these cells was found, so it is not changed.
- **Constant current**, not constant power: a motor load draws more current as the volts fall.
- **The strip is a link welded to two cans at the cells' temperature**, at steady state. The welds' own resistance
  and their heat are left out, and so is a can that is cooler or hotter than the pack's mean. For 0.15 x 8 mm Nickel
  200 between cells at 31 °C it gives 20.6 A, above the 8 to 15 A makers' guides give with no test behind them:
  the guides allow for welds and hot cells, and when the cells run near 60 °C the link carries far less here too. Not
  checked against a credible measured strip. Copper and nickel-plated steel are not modelled. The strip along each
  row and the pack's end terminals are not checked.
- **The pouch size is an estimate**: Ecker 2015's Kokam pouch (7.5 Ah, 7.5 x 106 x 100 mm) scaled to the cell's Ah at
  the same proportions. An RC LiPo of that capacity is a different shape: use the bought pack's own size.
- **One round cell size**, the 21700, and a square grid: no 18650, no offset (honeycomb) rows.
- **Not drawn and not in the mass**: leads, connectors, the balance harness, a BMS, insulation, wrap, a case.
- **Not checked**: cell-to-cell imbalance, ageing, charging, the welds' resistance, fusing and short-circuit
  protection, vibration, crush, and a thermal runaway spreading from one cell to the next.

It added two things a model may use: a spec field's `choices` may be a list of names (the value must be one of them),
and `size()` may return `materials`, `{part id: a material or a density in kg/m³}`, when the parts are not all the
spec's `material`.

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
| `material` | | 6061-T6 | a row of [materials.json](../scotty/materials.json) | `6061-T6`, `AlSi10Mg` (printed, stress relieved) and `C110 copper` are the usual ones |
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
- **Ducted air and pressure drop: not checked against a measured sink.** No measured plate-fin sink with its full
  geometry and its own numbers could be read on 13 Dec 2026 (see validation.md). One open paper reports that a
  measured, fully ducted copper plate-fin sink agrees with the Teertstra correlation used here at 12.7 % mean
  deviation, and its pressure drop with Copeland's model at 15.3 %, at Reynolds numbers 3,100 to 6,000 (Heliyon 2024,
  PMC11226816); that is the authors' comparison, not a Scotty run.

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
- **Material values are the table's**: printed AlSi10Mg has its stress-relieved strength (155 MPa) and, to stay on
  the safe side, its as-built conductivity in the weaker build direction (100 W/m K; T6 or stress relief raise it to 155 to 165, EOS's M 290 process data sheet); C110 copper is half-hard (391 W/m K, Aurubis).
- **Geometry.** Square corners, no root fillets, no mounting holes, fins flush with the base's edges.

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
| `max_length_mm` | mm | none | 8 to 250 | Limit from the base's mount bosses to the top of the prop mount |
| `magnet_grade` | | 42 | 35 to 52 | NdFeB grade number (N42 is 42) |
| `magnet_max_c` | °C | 150 | 80 to 200 | The grade's working limit: 80 plain, 120 H, 150 SH, 180 UH |
| `peak_nm` | N m | none | 0.001 to 200 | Shaft torque held for 1 s at the design speed, from the working temperature: a robot joint's peak. At least power / speed |
| `hold_still` | | no | yes, no | yes for a robot joint or a gimbal: the same torque is also held for good with the rotor stopped, where it moves no air. no for a propeller, a fan or a wheel; `winding_still_C` is reported either way |
| `airflow_m_s` | m/s | 5 | 0 to 40 | Air speed over the motor: 0 is still air, a propeller's wash is 5 to 12 |

Its numbers for `sweep_model`: `kv`, `resistance_ohm`, `efficiency`, `loss_w`, `current_a`, `winding_c`, `winding_still_c`, `mass_g`,
`stator_diameter_mm`, `stack_mm`, `outer_diameter_mm`, `length_mm`. All of them come from the sizing, so a sweep ranks
by any of them without building.

### Method

`scotty/models/motor/size.py` is plain Python: 0.1 to 1 s a motor, up to 3 s for several kilowatts at low rpm. Sources: Hanselman, *Brushless Permanent Magnet
Motor Design* (2006); Hendershot & Miller, *Design of Brushless Permanent-Magnet Machines* (2010); Pyrhönen, Jokinen &
Hrabovcová, *Design of Rotating Electrical Machines* (2014); IEC 60404-8-4 for the lamination's loss; Bertotti's loss
separation; Saari (1998, as Pyrhönen quotes it) for windage; SKF's catalogue for bearing friction; Machinery's
Handbook for tapped depth; Becker & Kaye (1962) for heat across the gap; Scotty's own `heat.film` for the air films.
Two constants come from twelve makers' motors (seven fit, five held out; see [Against real motors](#against-real-motors)).

1. **Torque** = power / speed. The shaft is the smallest standard size that keeps torsion under 40 MPa, with a
   thin-section bearing for its bore.
2. **Stator sizes**: every diameter from 8 to 200 mm and every stack from 2 mm to twice the diameter, both in 0.5 mm
   steps, is a candidate.
3. **Slots and poles** from the diameter: 9N12P under 16 mm, 12N14P under 45, 24N28P under 75, 36N42P above; every
   combination with fewer poles (down to 12N10P, 9N6P, 6N4P) is a candidate too.
4. **Magnetic circuit** (Hanselman). Remanence from the grade (an ideal magnet's energy product is Br² / 4μ₀μᵣ: N42
   gives 1.33 T), less 0.12 % a kelvin. Gap flux density = 0.9 x Br / (1 + μᵣ x 1.05 x gap / magnet thickness), flat
   over magnets that cover 85 % of the pole. Teeth, yoke and flux ring are made wide enough to sit at 1.7, 1.4 and
   1.6 T with cold magnets (Pyrhönen's permitted ranges). The slot is what is left.
5. **Winding.** Concentrated, one coil a tooth, a phase's coils in series, in star. The line-to-line back-EMF constant
   of one turn is √3 x pole pairs x winding factor x coils a phase x the fundamental flux a pole. Kt = Ke and
   Kv = 60 / (2π Ke), the hobby convention `vibration_check`'s motor already uses. Turns are the most that reach the
   design point inside throttle x supply (back EMF + resistance drop) with 40 % copper in the slot inside the
   stator's 0.2 mm epoxy coat. A turn runs round the coated tooth with rounded corners: 2 x (stack + tooth + 4 x coat)
   + π x the coil's thickness. The wire is the thickest whole AWG gauge that fits, in parallel strands of AWG 18 or
   thinner.
6. **Losses.** Copper: current² x resistance at the winding's temperature. Iron: 12 W/kg at 1 T and 400 Hz (0.2 mm
   lamination, NO20-1200), of which 2.6 W/kg is classical eddy loss (π² σ d² B² f² / 6ρ) and goes with frequency²,
   the rest with frequency; x flux density², times 2.0 in the teeth and 1.6 in the yoke for a built stator
   (Pyrhönen), times 1.8 for the no-load loss nothing here computes (eddy loss in the magnets and the solid bell,
   punching damage, PWM ripple): 1.8 is the median of seven makers' idle currents over this iron loss. Bearing
   friction (0.5 μ F d, the rotor's weight) and windage (the rotor as a cylinder in a sleeve, the cap as a disc) come
   to milliwatts. The no-load loss over the back EMF is the no-load current.
7. **Heat.** Two nodes at steady state in 25 °C air. The winding, stator and base lose heat through `heat.film` (a
   laminar flat plate's forced film, natural convection, radiation) from the end turns and from the coil sides along
   the channel each slot keeps open between its two coils (40 % copper in round wire fills about 57 % of the slot);
   the air inside moves at half the rotor's rim speed and half the outside airflow. The gap carries heat to the bell
   and magnets by conduction, or by Taylor vortices above their onset (Becker & Kaye: Nu = 0.128 Ta^0.367, then
   0.409 Ta^0.241), and the bell loses it to the air at its rim speed. Losses and temperatures are solved together.
8. **The motor** is the lightest candidate inside the envelope that passes every check below, with the winding at or
   under 120 °C. The candidates never move with the spec, so a wider envelope never gives a heavier motor.
   With `hold_still` it also stays at or under 120 °C with the rotor stopped at the same torque: no iron loss, and no air but
   `airflow_m_s`'s. An elbow (0.81 N m, 1,146 rpm, still air) that turns at 119 °C reaches 231 °C held still; sized to hold still it
   is 246 g in place of 198 g.
   With `peak_nm` the motor is sized for that too: its copper heats alone, with no more heat leaving it than before, from
   the working temperature to 155 °C (class F) in no less than 1 s, and the turns are few enough for the design speed at
   that torque. `sizing.set_by` names what stops a smaller one: the limit a stack 0.5 mm shorter breaks, and `max_diameter_mm` or
   `max_length_mm` when a lighter motor lies outside it. When none passes, the lightest that stays cool comes back, or
   else the largest that fits, and the checks fail it. More volts can give up to 2 % more mass: the turns and the wire's
   gauge are whole numbers.
9. **Mounts.** The bell's boss is the prop mount and four bosses under the base take the frame's bolts: each as deep
   as twice its bolt's diameter (M3 under a 60 mm stator, M4 above), the thread a tapped hole in aluminium wants.
   Where four M3 bosses under the base would reach the bearing's bore (stators under about 20 mm) they are M2, and a
   stator with no room for those is not drawn.

### Checks

| Check | Passes when | Else |
|---|---|---|
| Voltage | Back EMF + resistance drop at the design point is at most 95 % of the supply | function |
| Winding temperature | At most 130 °C: 25 K under class F's 155 °C, for the hot spot one node misses | function; over 155 °C, safety |
| Magnet temperature | At least 20 K under `magnet_max_c` | function |
| Current density | At most 40 A/mm² RMS in the wire, under the median of makers' 10-minute full-throttle points | function |
| Slot fill | The turns fit at 40 % copper inside the stator's coat with wire no thinner than AWG 38 (0.1 mm) | function |
| Bell | Hoop stress in the flux ring, carrying the magnets, at the no-load speed on the full supply: safety factor 2 on 250 MPa | function; under 1, safety |
| Held still | With `hold_still`: winding and magnets inside the same limits with the rotor stopped at the same torque | function; winding over 155 °C, safety |
| Peak torque | With `peak_nm`: 1 s or more to 155 °C, and the design speed reached on 95 % of the supply | function |
| | Efficiency over 75 %; more than 2 turns a coil | improve |

The default spec (150 W at 6,000 rpm on 14.8 V, 5 m/s of air) comes out as a 45.5 x 4 mm stator, 24N28P, 6 turns of
AWG 22 a tooth: Kv 586, 0.090 Ω, 15.9 A, 30.0 W copper + 9.4 W iron + 0.05 W friction and windage, 79.2 % efficient,
winding 102 °C, magnets 36 °C, 40 A/mm² (which sets its size); 52.6 mm across, 21.3 mm long, 4 mm shaft, 74.0 g. The built parts weigh what
the sizing says.

### Against real motors

Twelve outrunners from 46 g to 865 g, from their makers' pages: T-Motor's AT2308, AT2312, MN2806, MN3508, MN4112,
MN4116, MN5008, AT4120, AT5220-A, MN8014 and AT8020, and KDE Direct's KDE7215XF-135. Seven (AT2308, MN2806, MN3508,
MN4112, AT4120, MN8014, AT8020) set the two constants taken from data, `K_NOLOAD` and `J_MAX`; five (AT2312, MN4116,
MN5008, AT5220-A, KDE7215) were chosen before any result and held out. Each motor's own stator is given to the model
with the whole number of turns nearest its Kv, so resistance is compared as R x Kv² (which turns and star or delta do
not change). [docs/validation.md](validation.md#the-motor-against-twelve-real-motors) has the table, the sources and
the error before and after; `evals/test_model_motor.py` holds the data and pins every median and the spread.

| Model / real, median | Fit (7) | Held out (5) | Spread, all twelve |
|---|---|---|---|
| Resistance x Kv² (makers' figure, leads in) | 0.92 | 0.99 | 0.58 to 1.35 |
| Idle current | 1.01 | 1.37 | 0.62 to 2.34 |
| Mass (makers' with cables) | 0.99 | 0.96 | 0.67 to 1.16 |
| Outside diameter | 1.01 | 1.03 | 0.99 to 1.05 |
| Length (body types) | 0.92 | 0.80 | 0.77 to 1.18 |
| Current at a full-throttle point | 1.09 | 1.11 | 0.96 to 1.24 |
| Loss at a full-throttle point (measured has the ESC in it) | 0.73 | 0.75 | 0.45 to 1.03 |

The MN3508 alone, at its 22.2 V test point (190 W at the shaft, 6,500 rpm, 8.35 m/s of air):

| | Real | Model on the real 35 x 8 stator | Model sized freely inside 41.8 x 26.5 mm |
|---|---|---|---|
| Stator | 35 x 8 mm | (given) | 34 x 8 mm |
| Kv | 380 | 384 (+1 %) | 396 (+4 %) |
| Resistance | 0.205 Ω (25 mΩ of it leads) | 0.186 Ω (-9 %) | 0.183 Ω (-11 %) |
| Mass | 82 g without cables | 93.7 g (+14 %) | 89.3 g (+9 %) |
| Outside diameter | 41.8 mm | 42.9 mm (+3 %) | 41.7 mm |
| Length | 26.5 mm | 25.4 mm (-4 %) | 25.3 mm |
| Current at the test point | 11.5 A | 12.0 A (+4 %) | 12.4 A |
| Idle current at 10 V | 0.4 A | 0.41 A (+2 %) | |
| Temperature | 63 °C on the surface | winding 107 °C, bell 42 °C | winding 116 °C, bell 44 °C |

How to read it:

- **Kv on a real stator is close by construction**: the turns are chosen for it. Only the whole number of turns it
  leads to tests the flux formula; resistance as R x Kv² is the real test of flux, fill and turn length together, and
  cannot tell them apart.
- **Resistance**: the 0.2 mm coat and the rounded turn moved it from 0.74 to 0.92 of the makers' figures (fit) and
  0.75 to 0.99 (held out) with the fill left at 40 %. Few-turn motors scatter most: a whole AWG gauge a turn is a
  coarse step there (MN8014 1.35, AT8020 0.71). The KDE7215 reads 0.58; its maker's conventions are not stated.
- **Idle current** was 0.58 of the makers' (fit) with iron loss alone. Friction and windage, now computed, are tens
  of milliwatts and change nothing; the gap is loss nothing here computes, carried by `K_NOLOAD` = 1.8. Held out it
  reads high, median 1.37, the KDE7215 2.3: one factor for all motors leaves ±40 %. Across one stator's Kv versions
  the makers' idle loss goes with speed^0.6 to speed^1.4, around the model's split.
- **Loss at full throttle is a quarter low** at the measured temperature, and the measured loss includes the ESC's
  (a few percent of the input). Stray loss that grows with load is not modelled: the efficiency reads high.
- **Length** was 0.66 of the body types; the prop mount and the frame's mount bosses bring it to 0.92 (fit) and
  0.80 (held out). Mass is a little under the makers' figures, which mostly include cables.
- **Thin stacks**: with no envelope the lightest motor is wide and thin: a stack under 0.1 x the
  diameter is common, and under 0.05 happens. The
  thinnest real motor compared, T-Motor's MN7005 (70 x 5 mm, 0.07), reads 16 % heavy and 40 % high in resistance: the
  model errs towards a larger motor there. `notes` says when a stack is thinner than that one's.
- **Temperature is not validated.** See [docs/validation.md](validation.md#the-motor-against-twelve-real-motors): makers
  publish a surface temperature at full throttle, never the winding's.

### Limits

- **Formulas, no field solution.** No saturation curve, armature reaction, demagnetisation check, cogging, torque
  ripple or inductance, so no field weakening and no current-rise limit at speed. Tooth, yoke and ring are sized to
  flux densities, not solved.
- **Geometry rules are read off hobby motors** (gap, magnet thickness, shoe, tooth length, stack ratio, slot and pole
  families), not optimised. The low-pole combinations a fast motor gets are less usual as outrunners.
- **Star winding, series coils, whole turns.** Many hobby motors are wound delta: the same motor has 1.73 x fewer
  turns. Kv moves in steps when turns are few, and the result says what share of the supply the design point then
  uses. Resistance is direct-current: no skin or proximity loss.
- **Losses**: eddy loss in magnets and bell appears only as the makers' idle currents show it (`K_NOLOAD`); the ESC
  and stray loss that grows with load are left out.
- **Heat is two lumped nodes** with estimated films, an open bell, 25 °C air, steady state, nothing into the mount.
  The winding's hot spot is above its node.
- **Held still, the heat is spread over the three phases.** At a standstill one can carry up to twice its share, which is not
  counted here; [`robot_motor`](#the-robot-motor) counts it. No held-still temperature has been measured.
- **The peak is a second of copper heating.** Its 155 °C is 25 K over the steady limit, which keeps that for the hot spot
  over a lifetime; 100,000 such seconds take under 1 % of a class F winding's 20,000 h. Nothing saturates in the model, so
  the current at 3 x the continuous torque is low. Longer or closer bursts are not worked out.
- **Structure**: only the flux ring's hoop stress. Not checked: the magnets' bond, the bell's cap, the shaft bending
  under a propeller, bearing life, balance and critical speeds (`rotor_dynamics` does the last on a design).
- **Parts**: the winding is one solid ring at the copper's mean density, not wire. No mounting holes, prop mount,
  shaft stub, clip, leads or fillets. Tests logged with `log_test` do not yet correct this model.

A model of several materials, as this one, puts `materials` ({part id: a material's name or a density in kg/m3}) in the
`params` its `size()` returns; `run_model` weighs each part by it.

## The robot motor

`robot_motor`: a robot joint's outrunner, designed on its own magnetic field. It is for slow, strong, short motors that have to
hold still (joints, gimbals); the [motor model](#the-motor), all formulas, is for fast ones. From a torque held for good, a speed,
a supply and an envelope it returns the lightest motor that stays cool, as solids, with a drive board that runs it.
**No motor from this model has been built or run.**

| Field | Unit | Default | Range | |
|---|---|---|---|---|
| `torque_nm` | N m | 1 | 0.05 to 30 | At the motor's shaft, held for good |
| `rpm` | rpm | 1,000 | 20 to 6,000 | At that torque |
| `volts`, `throttle` | V | 48, 0.9 | 6 to 100, 0.3 to 0.95 | Supply, and the share of it the design point may use |
| `max_diameter_mm`, `max_length_mm` | mm | 90, none | 30 to 250, 8 to 250 | The motor's; the drive board adds about 13 mm behind it |
| `peak_nm` | N m | 3 x the torque | 0.05 to 100 | What the iron and magnets must still give |
| `hold_still` | | yes | yes, no | Sized for the arm standing still, one phase carrying the peak |
| `winding_max_c` | C | 120 | 60 to 180 | In 25 C still air, no heat into the mount |
| `magnets` | | auto | radial, halbach | One block a pole, or a second one magnetised along the rim |
| `magnet_grade`, `magnet_max_c` | | 48, 120 | 35 to 52, 80 to 200 | A grade not sold for that temperature is refused |
| `iron` | | silicon | cobalt | 0.2 mm sheets |
| `slot_fill` | | 0.42 | 0.2 to 0.7 | 0.42 measured on hand-wound outrunners; about 0.6 pressed |
| `gap_mm`, `magnet_min_mm`, `ring_min_mm`, `yoke_min_mm` | mm | auto, 1.5, 0.5, 0.8 | | What can be made |
| `max_loss_w`, `grams_per_watt` | W, g/W | none, 0 | | A limit on the heat, or what a watt saved is worth in weight |
| `drive` | | auto | none | none: you bring the drive |
| `effort` | | normal | glance, quick, long | About 2,000 motors tried; 300, 1,000 or 5,000 |

### Method

1. **Field** (`field.py`). Each candidate is a 2D nonlinear magnetostatic solution (vector potential, Newton's method) on its smallest
   repeating sector. The mesh lines lie on the teeth, magnets and iron, and the rotor turns by whole columns, so nothing is meshed again.
2. **Iron shaped by the field.** The flux through any cut is the difference of the vector potential across it, so the solution says
   how thick the iron must be at each point: the steel ring is thick between magnets, where the flux turns, and thin behind their
   middles; the stator's bore is scalloped the same way. The candidate is solved again on its new shape. TalTech published the
   same step for a printed 85 mm outrunner: 39 % less rotor back iron in simulation (doi 10.23658/taltech.80/2026).
3. **Length, winding, heat.** The stack is as long as the torque needs, less what leaks out of its ends. Turns and strands are
   whole. Heat goes through four lumps: winding, stator, base, rotor.
4. **Search.** Differential evolution over ten numbers in each of up to nine slot and pole families, plain and steered magnets.
5. **The winner** is solved again on a fine mesh: ripple, cogging, the peak torque, the magnets' margin.
6. **What runs it** (`drive.py`). The lightest board of `drives.json` that carries the volts, the held and peak current, the power and the
   electrical frequency, by its maker's figures. The base gets its stand-offs, the shaft the sensor's magnet, the coils three leads.
   `sizing.winding` says how to wind every tooth. The supply and the bus are left to the robot, and `check_design` asks for them.

The numbers it takes from published work are in `library.json`, each with its source, its range, and whether it was tested,
simulated or judged.

### Limits

- **2D.** The leak at the stack's two ends is a judged factor (about 7 to 9 % here); nobody has measured it on outrunners this short.
- **The bell, base and shaft come from proportions.** Run `check_strength` on them, with the magnets' pull on a rotor off centre.
- **Edges.** Cutting makes the sheets worse along the cut, which narrow teeth feel most; only the loss carries a factor for it.
- **No clear lead over a careful hand-written design.** On one elbow motor (0.81 N m, 1,146 rpm, 90 mm) a separate simulation put this
  model's motors at 1.29 to 1.46 N m/sqrt(W) a kilogram, where six an AI agent designed with field solvers it wrote came to 1.25 to 1.48.
  The 1.46 took cobalt iron, pressed coils and 1.2 mm steered magnets, and ran past its temperature there. What it saves is the
  writing of a solver each time.
- **Two boards** are known, mjbots' moteus-c1 and n1, from their makers' figures; the board is drawn as an outline and a block.
- **Not drawn:** the joins between coils, connectors, fillets, the wires past the board.
- Checked against other people's numbers in [docs/validation.md](validation.md#the-robot-motors-field-and-heat).

## The actuator

A robot joint's actuator with every part its own solid: the motor model's outrunner, one to four planetary gear stages,
carriers, pins, bearings, housing, output flange and a drive board's envelope, 30 to 80 parts on one axis. From the
torque and speed at the joint it returns the lightest that fits the diameter, or says what stops it.
**No actuator from this model has been built or run.**

| Field | Unit | Default | Range | |
|---|---|---|---|---|
| `continuous_nm` | N m | 20 | 0.3 to 500 | Torque at the joint, held for good |
| `peak_nm` | N m | 60 | 0.3 to 1,500 | Torque for a moment; no less than `continuous_nm` |
| `speed_rad_s` | rad/s | 10 | 0.5 to 60 | Joint speed at the continuous torque; 4,000 W at most |
| `volts` | V | 44.4 | 6 to 50.4 | Supply, as the motor model takes it |
| `max_diameter_mm` | mm | 100 | 18 to 250 | Limit over the housing |
| `max_mass_g` | g | 1,500 | 10 to 30,000 | Limit, all parts |
| `ratio` | | chosen | 4 to 300 | Met within 1 %, as teeth are whole |
| `stages` | | chosen | 1 to 4 | Planetary stages |
| `max_length_mm` | mm | none | 10 to 400 | Back face to output face |
| `gear_material` | | 8620 carburised | or 17-4 PH H900 | The stainless is easier to have made; its gears come out wider and heavier |
| `hold_still` | | yes | yes, no | The motor also holds `continuous_nm` for good without moving, as an arm held out does; no: only while it turns |
| `airflow_m_s` | m/s | 0 | 0 to 40 | Over the motor and the housing; 0 is still air |

Its numbers for `sweep_model`: `mass_g`, `diameter_mm`, `length_mm`, `gear_ratio`, `bending_sf`, `contact_sf`,
`efficiency`, `loss_w`, `peak_seconds`, `housing_alone_c`. All come from the sizing, so a sweep ranks without building.

`design.json` is ready for `assemble_in_blender`: every part has its place on the axis (mm, z up to the output, x = y = 0),
what holds it (`held_by`), its material and a `role`: housing, stator, rotor, shaft, sun, planet, ring, carrier, pin,
output, bearing or board. Bought bearings carry their standard size's name; no maker, link or price is made up.

### Method

`scotty/models/actuator/size.py` and `gears.py`, plain Python and numpy, 0.3 to 9 s.

1. **Stages.** The ring is held, the sun driven, the carrier is the output: ratio 1 + ring / sun. Every sun from 18 to
   42 teeth, planet, planet count from 3 to 6 and module from 0.12 to 3 mm is tried at once. Only sets that go together
   are: ring = sun + 2 x planet, (sun + ring) divisible by the planets, neighbours clear of each other, no tooth undercut
   (18 or more, no profile shift), no tip in a fillet.
2. **Teeth.** 20° full-depth (ISO 53 A), drawn with the fillet the cutter leaves. Bending and contact by AGMA's method
   (*Shigley's Mechanical Engineering Design*, 10th ed., ch. 14), J worked out from the drawn outline, contact at the
   worst point with one pair in mesh, the heaviest planet's share from IEC 61400-4. The face width is the least that
   gives 1.5 in bending and 1.1 in contact, at the continuous torque for 10⁷ tooth loads and the peak for 10⁵.
3. **Planets' bearings.** The lightest needle cage (SKF's K sizes) that lasts 5,000 h and stands the peak, or a plain
   greased pin. Then the pin's bending, the carrier's plates and webs.
4. **Trains.** Built from the joint back to the motor, the lightest kept for each ratio reached.
5. **Motor.** The [motor model](#the-motor) itself, asked for the continuous torque for good, turning and held still, and the peak for 1 s at the
   joint's full speed: all are hard limits, as a joint that fades in a stumble is not lighter but too small. The lightest
   inside the housing is tried, then the lightest in each 7 % narrower limit up to 1.3 x its mass, as a narrower housing
   may save more.
6. **Layout.** Every motor with every kept train, part by part, with the output's two thin ball bearings (618 series),
   mounting screws and bonds. The lightest wins; a further stage has to save 10 %. Walls and clearances go with the
   envelope, so it is worked out again inside its own diameter until it stops getting lighter: more room allowed does not
   make it heavier (within about 1 %).
7. **Ratio left open.** Eight ratios with one motor each, then the best three in full. It picks on mass alone, which
   favours high ratios (110:1 for a hip roll): a leg that must give when it lands wants a low one, so ask for it.

### Checks

| Check | Passes when | Else |
|---|---|---|
| Fits | Gears, motor and output bearing go inside `max_diameter_mm` | refused, with what stops it and a diameter that does |
| Mass, length | At most `max_mass_g`, `max_length_mm` | function, with where the mass is |
| Teeth | 1.5 in bending and 1.1 in contact, every gear | function; under 1, safety |
| Bonds | 1.5 on 15 MPa at the peak torque | function |
| Heat | The housing sheds the loss at 80 °C on its own | improve, with the watts the limb must take |
| Motor | The motor model's own, held still at the continuous torque and the peak torque for 1 s at full speed with them | refused when no motor passes |

Bearings, pins, carriers and the output's hub are sized to pass, and their factors are in `checks`.

Four joints, in still air:

| Joint | Asked | Comes out as |
|---|---|---|
| Knee | 80 N m, 240 peak, 12 rad/s, 25:1, 115 mm, 2,000 g | 1,803 g, 105.3 x 100.7 mm, two stages, 24.8:1; bending 1.53, contact 1.11; 124 A at the peak; the limb must take 153 W |
| Hip yaw | 40 N m, 120 peak, 8 rad/s, 36:1, 90 mm, 1,200 g | 826 g, 89.8 x 93.0 mm, three stages, 36.0:1; bending 1.52, contact 1.12; the limb must take 58 W |
| Hip roll | 70 N m, 200 peak, 8 rad/s, 110 mm, 1,900 g, ratio open | 945 g, 80.8 x 99.6 mm, four stages, 158:1; bending 1.53, contact 1.13; the limb must take 137 W |
| Finger | 1.5 N m, 4 peak, 6 rad/s, 150:1, 22 mm, 60 g | 45 g, 21.9 x 51.4 mm, four stages, 151:1; bending 1.56, contact 1.16 |

The finger is refused at 20 mm: no train of these teeth carries 4 N m inside it.

### Checked against

- **AGMA's tables** (ANSI/AGMA 908-B89, 20° teeth, 15 pairs from 21 to 135 teeth): J within -1 and +3 %, I within 4 %.
- **Shigley's example 14-4** (17 and 52 teeth, 2.5 mm): with the book's J, size factor and contact point the model's
  stresses are the book's, 64.4 MPa in bending and 585 MPa in contact, within 0.2 %. On its own outline the model has J
  **9 % over** the book's chart value of 0.30, so 9 % less stress on that 17-tooth pinion.
- **Four actuators on sale.** CubeMars' comparison table at 48 V (cubemars.com/goods.php?id=1143, read 15 Dec 2026), each
  asked for at its own torque, speed, ratio and diameter. The maker does not say how hot or how long its ratings are,
  nor its gears' safety factors, so this places the size, it does not prove it:

  | Actuator | Rated, peak, ratio | Maker | Model | Mass |
  |---|---|---|---|---|
  | AK80-64 | 48, 120 N m, 64:1 | 850 g, 98 x 61.9 mm | 757 g, 90 x 88 mm | **-11 %** |
  | AK60-39 V3 | 24, 72 N m, 39:1 | 750 g, 79 x 67 mm | 549 g, 64 x 96 mm | **-27 %** |
  | AK80-9 V3 | 9, 22 N m, 9:1 | 490 g, 98 x 38.5 mm | 491 g, 89 x 68 mm | **0 %** |
  | AK10-9 V3 | 18, 53 N m, 9:1 | 940 g, 98 x 61.7 mm | 807 g, 97 x 84 mm | **-14 %** |

  They come out 0 to 27 % lighter than the maker's, narrower and longer; sized only for turning, as before 31 Dec 2026, they were
  19 to 33 % lighter and too hot held still. The first version of this model, before
  the motor model found its lightest motor, read -24 to +30 %: closer on three of the four, but partly because its motors were
  heavier than they had to be. What a product has and this does not (encoders, leads, connectors, seals, screws, a motor cooled through a
  closed housing, walls thick enough to be handled) is all mass, so **plan on 1.2 to 1.4 times the model's mass**.
- **Its own solids.** Built masses are within 2 % of the sizing's for every part, and Blender finds no two parts in the
  same place.

### Limits

- **No load on the output but torque.** A joint also carries the limb's weight and bending moment; the spec has neither.
  The moment the two output bearings stand at rest is in `checks`; compare it with yours.
- **No shock.** The peak is the peak: a fall or a hit stop loads the teeth harder, and 10⁵ peak tooth loads in a life
  is an estimate.
- **The motor is in open air.** In a closed housing it runs hotter than the motor model says, and that is not solved.
  The housing alone rarely sheds the loss: what the limb must take is given, and without it the continuous torque holds
  only for part of the time. The motor's own limits (no saturation, untested temperatures) carry over.
- **Grade 1 steel at 99 % reliability, quality 8.** 17-4 PH is not in AGMA's table; its strengths are estimates.
- **Not checked:** scuffing, wear, micropitting, noise, stiffness, backlash at the output (0.06 module a mesh is drawn),
  resonance, the motor's bearings, screw threads, the housing under bending.
- **Bonded with retaining compound**, so it does not come apart without heat.
- **Not drawn:** seals, thrust washers, retaining rings, fillets, wires, encoder. The drive board is an envelope.

## The heat exchanger

`heat_exchanger`: a water-to-water heat exchanger as one printed metal block. A gyroid lattice fills a cube core; hot
water crosses it along X and cold along Y, a thin wall apart, and they never mix. Four 45° funnels and four ports. It
tries every whole-cell cube the size limit allows and keeps the smallest that moves the heat, on the low estimate,
within the pressure drop allowed.

| Field | Unit | Default | Range | |
|---|---|---|---|---|
| `heat_w` | W | 1000 | 50 to 20,000 | Heat to move from the hot water to the cold |
| `hot_in_c`, `cold_in_c` | °C | 60, 20 | 5 to 95 | Inlet temperatures; hot at least 5 °C over cold |
| `hot_l_min`, `cold_l_min` | L/min | 1.5, 1.5 | 0.1 to 60 | Flows |
| `pressure_drop_max_kpa` | kPa | 10 | 0.05 to 500 | Most either water may lose, port to port |
| `pressure_bar` | bar | 3 | 0.5 to 20 | Highest working pressure on one side with the other empty |
| `core_max_mm` | mm | 60 | 20 to 150 | Largest core edge |
| `material` | | AlSi10Mg | a printed metal of [materials.json](../scotty/materials.json), below | Its conductivity, yield and density as printed |
| `wall_mm` | mm | 0.5 | 0.3 to 2 | Metal between the waters, no thinner than the material's printable wall |
| `skin_mm` | mm | 1.5 | 0.8 to 5 | Outer wall |
| `port_bore_mm` | mm | 10.1 | 3 to 25 | As printed, with two 45° flats for a roof inside the circle: 1 mm under the 11.1 mm tap drill of 1/4 NPT, which takes them off. The thread is not drawn |
| `cell_mm`, `core_mm` | mm | chosen | 3 to 20; 15 to 150 | Give either to fix it. To a core given alone the cell is fitted, so it holds whole cells |
| `voxel_mm` | mm | chosen | 0.1 to 1 | The grid: 0.6 × the thinnest of wall, skin and two thirds of a channel, 0.6 mm at most unless a large core needs more; up to 0.8 × for a quick look |

Its numbers for `sweep_model`: `heat_low_w`, `heat_formula_w`, `pressure_drop_pa`, `core_mm`, `cell_mm`, `area_m2`,
`safety_factor`, and `mass_g` (from the built shape).

The default spec gives a 40 mm core of 5 mm cells, 98 × 98 × 44 mm over the ports, 144 g in AlSi10Mg: 1,064 W on the
low estimate and 1,994 W by the formula, 0.30 kPa lost. It builds in about 15 s on a laptop to a 13 MB print file (3MF).

Printed metals it takes (rows with `prints`; the weaker build direction, in the state named, each value's
source in the table; anything else is refused, because the same alloy as bar is another metal):

| Material | W/m K | Yield, MPa | Density, kg/m³ | Thinnest wall, mm | State |
|---|---|---|---|---|---|
| `AlSi10Mg` | 100 | 155 | 2,670 | 0.4 | stress relieved, as parts normally ship |
| `AlSi10Mg as built` | 100 | 233 | 2,670 | 0.4 | as built, not stress relieved |
| `316L printed` | 16.3 | 440 | 7,970 | 0.4 | stress relieved |
| `Ti-6Al-4V printed` | 6.7 | 937 | 4,410 | 0.4 | stress relieved |
| `IN718 printed` | 11.1 | 581 | 8,150 | 0.4 | as built; ageing nearly doubles the yield |
| `IN625 printed` | 9.8 | 615 | 8,440 | 0.4 (est) | as built |
| `CuCrZr printed` | 320 (est) | 210 | 8,840 | 0.8 | 3 h at 550 °C, for conductivity |

On water the films hold the heat back, not the metal: the default block moves 1,064 W in AlSi10Mg and 1,015 W in
titanium, 5 % less. Choose by corrosion, strength, weight and price. Which alloys suit which water is not checked.

### Method

Sizing is plain Python in `scotty/models/heat_exchanger/size.py`; numbers marked W… are papers in Highland's learning
store, read 15 Dec 2026.

1. **Lattice.** A sheet gyroid of cell a and wall t has 3.0915 / a of surface per volume; each water gets
   (1 − 3.0915 t / a) / 2 of the volume, and its hydraulic diameter is 4 × that share over the surface.
2. **Film.** Nu = 0.49 Re^0.62 Pr^0.4 for 100 < Re < 2500 (Reynolds et al., as cited in W4390988050), on the speed in
   the channel and the hydraulic diameter, water's properties at each side's mean temperature.
3. **Heat.** Effectiveness-NTU, crossflow with neither fluid mixed. The wall adds its thickness over its conductivity.
   Worked twice: with the formula's films, and with both at 35 % of them (the **low estimate**, which sizes the block).
4. **Pressure drop.** Fanning f = 7.2 Re^-0.43 fitted to W4396707238's simulated gyroid, × 1.6 for printed walls
   (W4410155950 measured 50 to 70 % over smooth-wall CFD), plus 1.5 velocity heads a port.
5. **Strength.** Each flat header wall and each half-cell span of lattice wall as a long clamped plate:
   stress = 0.5 p (span / thickness)², against yield as printed.
6. **Shape.** A field part (below). The two waters are drawn first: each one's side of the gyroid half a wall back,
   a funnel on two opposite faces, a bore through each. Each water is kept a wall from the other's funnels, which
   closes its channels on the faces it does not use; pockets no port reaches are filled. The metal is everything
   within a skin of the water, plus the bosses. Then the water is taken out.
7. **Printing rules drawn as shape**, Z up: funnels at 45°; over the core each channel ends in a 45° tent over its own
   outline, with a solid lid above; each bore is roofed by two 45° flats and starts where the funnel is still as
   wide, so no lip hangs between them; each boss has a keel and a web down to the build plate; the core is square at
   the plate.

### Checks

| Check | Passes when | Else |
|---|---|---|
| Heat | The low estimate is `heat_w` or more | function |
| | Reynolds number 100 to 2500 on both sides | improve |
| Pressure drop | Each water loses `pressure_drop_max_kpa` or less | function |
| Flow spread | The core's drop is 5 × the port jet's velocity head or more (est) | improve |
| Strength | Safety factor 3 or more on yield at `pressure_bar` | function; under 1, safety |
| Printable | Cell 5 mm or more, open channel 1.5 mm or more, wall 0.5 mm or more, 4 cells or more across | function |
| Stands by itself | Cell 14 mm or less: wider channels can't carry their own roofs. Else the finding names the nearest cell that does, with its heat and pressure drop | function |
| Built shape | Measured on the shape after the build: the surface is closed; the metal is one piece; exactly two hollows in the metal, each reaching its ports; the least metal between the waters is `wall_mm`; no patch over 0.5 mm² (or one grid point) starts in mid-air, the bores included. Else the finding names a cell to try | function |

The last row is the model checking its own geometry: `build.py` measures the shape it made and `verify()` turns the
numbers into findings. On the default block: 2 hollows of 40.3 cm³ each, wall 0.500 mm, 7 mm³ of pockets filled,
nothing unsupported.

### Checked against

- **Lattice geometry**: W4220984747's printed core (4.6 mm cell, 0.3 mm wall) measured 670 m²/m³, 80 % open and a
  2.39 mm hydraulic diameter. The formulas give 672, 80 % and 2.38.
- **Film, in air**: a printed 316L gyroid at Re 792 (W4410155950) measured Nu 26.0. The formula gives 26.8.
- **Film, in water**: a printed plastic gyroid at Re 10 to 40 (W4220984747) measured U = 120 to 160 W/m² K. The
  formula gives 270 to 395, **2 to 3 times too high**, below its stated range. This is why the low estimate exists.
- **Friction**: fitted to the two ends of one simulated curve, so it matches them by construction. No measured
  pressure drop on water has been compared.
- **Nothing from this model has been printed or tested.** A bench test with hot and cold water, a bucket, a scale
  and two thermometers gives the heat to about ±15 % (W4220984747's own method) and would settle which estimate holds.

### Limits

- **Water only**, both sides, single phase, 5 to 95 °C. No fouling, no boiling.
- **Even flow is assumed.** The funnels are plain; when the flow-spread check fails the block moves less than worked
  out, by an amount this model does not give.
- **Heat leaks are left out**: through the skin to the room, and along the metal between the hot and cold headers.
- **Strength is a hand formula** on flat spans. Thin printed walls test weaker than data-sheet bars; the factor of 3
  is for that. No fatigue, thermal stress, thread or water-hammer check. Proof-test with water, never air.
- **The printing limits are the store's**, what was printed and tested in papers, not a printer's promise. The 1 mm
  bridge the support check allows is an estimate. The check was run on 834 blocks over the spec's ranges: none loose, none with a sealed pocket. Cells to 10 mm
  had nothing hanging, cells to 14 mm specks (one block of about 200 over the limit), 18 mm and up over 100 mm²
  in all. A core of broken cells, when both sizes are given, can fail it.
- **The print file is a mesh**: `3mf/heat_exchanger.3mf`, and the same triangles as an STL. 13 MB for the default block, about
  50 MB for a 60 to 90 mm core. A rented run sends the 3MF back and leaves an STL over 40 MB behind.
- **The STEP is the outside only**, solid where the lattice and the water are: for `make_drawing` (its first note says
  so) and for fitting the block in an assembly. Not for printing, stress, heat or weight; the mass in `design.json` is
  the mesh's. It is checked against the printed shape after every build (0.5 mm at its corners, 1 % of volume).
- **The grid** holds 40 million points: with a 0.5 mm wall the largest core is about 75 mm. A thicker wall allows a
  larger core.

## Field parts

`scotty/fields.py` is for shapes a boundary-representation kernel can't hold: lattices, and fluids wound through each
other. A `build_cad` script does `import fields` and sets a part to a `fields.Mesh`.

A field is a numpy array over a `Grid` holding the signed distance to a surface in mm, negative inside. Shapes
combine by `union`, `intersect` and `subtract`, and `offset(f, 1.5)` is the shape grown 1.5 mm all round. The way to
use it: **say where the fluid goes, then grow the metal round it.** The wall is then the thickness asked everywhere,
by construction.

```python
import fields
g = fields.Grid((-20, -20, -20), (20, 20, 20), 0.3)                    # a box of points 0.3 mm apart
water = fields.intersect(fields.gyroid(g, 6) - 0.25, fields.box(g, (-15,) * 3, (15,) * 3))
parts = {"block": fields.mesh(g, fields.subtract(fields.offset(water, 1.5), water))}
facts = {"pieces": len(fields.pieces(water < 0, g.h))}                 # measured here, read by a model's verify()
```

| | |
|---|---|
| `Grid(lo, hi, voxel)` | The points. Keep the voxel at or under 0.8 × the thinnest wall: a wall needs a point inside it |
| `box`, `cylinder`, `halfspace` | Exact distances. `box(..., square=True)` keeps corners square when grown |
| `gyroid(g, cell, band)` | Distance to the gyroid surface, exact to microns within `band` of it |
| `union`, `intersect`, `subtract`, `offset` | A wall made by `offset` is never thinner than asked; it is thicker at corners |
| `mesh(g, f)` | The closed surface where the field crosses zero (marching cubes, its table worked out in the code) |
| `lighter(g, f, m, within)` | The mesh with 30 to 65 % of its triangles, kept only if it is closed and measured within `within` mm of where it was against the field; else the mesh unchanged |
| `pieces(mask, voxel)` | Volumes of the separate regions: how many hollows, how many lumps of metal |
| `joined(f, to, voxel)` | Shape f without the parts that do not reach `to`: pockets no port reaches, filled |
| `gap(a, b)` | Least metal between two shapes |
| `unsupported(solid, voxel)` | Metal that starts in mid-air printed layer by layer: not carried at 45° from below, nor within 1 mm of metal that is |

Surfaces sit where the field crosses zero between grid points, so a smooth face is placed far finer than the voxel.
A field part is written as binary STL and as 3MF (a fifth of the bytes, coordinates to a micron). Give the mesh an
`outside`, a build123d solid, and the part gets a STEP of that: what a drawing or an assembly needs of it.

The approach (shapes as fields on a voxel grid, walls by offset, printing rules drawn as geometry, a recipe that
reads top to bottom) follows the practice LEAP 71 describe for PicoGK and their open HelixHeatX heat exchanger. No
code of theirs is used: the kernel here is numpy, written for Scotty.

