# Models

A model is fixed code that turns a spec into a part and its checks. The same spec always gives the same part: no
language model takes part in sizing, building or checking. The agent chooses the spec and reads the findings.

The models are Highland's own and are not in this repository. Signed in (`scotty login`), Scotty fetches them from
highlandmetal.ca the first time you run one, keeps them in `~/.cache/scotty/highland-models` and runs them on your
computer for free; they are yours to run, not to copy or share. On Highland's server (`where: rented`) a run is billed
by the second from your Highland credit. What is here is their catalogue
([catalog.json](../scotty/models/catalog.json)): each model's name, spec fields and checks. The rest of Scotty stays
open source and runs on your computer. (Scotty 0.42 to 0.45 carried the propeller, pack, heat sink and motor models;
those copies stay under the licence they came with.)

Four tools: `list_models` names the models and their spec fields; `run_model` builds one; `sweep_model` runs one over a
grid of specs and ranks the table; `compute_frame` grows a frame part from its loads.

## On your computer

Free, with nothing sent but the sign-in check: Scotty asks the site once a session for the newest copy (checked against
its SHA-256 before it runs) and keeps the one it has when the site can't be reached. Offline (`SCOTTY_OFFLINE`), it runs
the copy already here. The answer's paths point into `out_dir`.

## On Highland's server: what it costs and what goes

- **Scotty asks first.** Before a run, Scotty tells you the most it may cost and asks, unless you set **models** to Highland's
  computers in your dashboard. It is never the AI's say alone.
- **You pay for the time it takes**, by the second, as for every run on Highland's computers, and never more than the most
  you let one run cost. A sweep is one run. A spec refused on your computer costs nothing.
- **Checked here first.** The model's name, every spec value and the whole grid are checked on your computer; a call that
  fails is refused here and nothing is sent. (`compute_frame`'s spec is checked on the server.)
- **What goes** is the spec: numbers and names, no file and none of your computer's paths.
- **What comes back.** The call returns a `run_dir` at once; `highland_run_status` gives progress, then the answer. The
  part lands in `out_dir/highland-runs/<run>/files/s0/`: STEP, STL, `design.json`, and a sweep's `sweep.csv`.

## Running one

```
run_model("propeller", {"thrust_n": 8, "diameter_mm": 300, "blades": 3}, out_dir="/path/to/prop")
```

`spec` holds only the fields you want to change; the rest take the defaults `list_models` shows. A field the model does
not have, or a value outside its range, is refused with the allowed range. Nothing is clamped: a model never builds a
part for a spec you did not ask for.

It writes what `build_cad` writes: `cad/<id>.step`, `stl/<id>.stl` and `design.json`, whose `params` hold the sized
numbers. Its answer holds:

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

- Every variant is sized and checked.
- Only the best `build` passing variants by the first objective (3 unless you say) are then built, each in its own folder
  as `run_model` writes it.
- Every other variant has its checks but no geometry, and no number that comes from the solid: `mass_g` is empty.
  `run_model` with a row's values builds it. Ranking by such a number builds every passing variant instead.
- `time_limit_s` (900 unless you say) is the wall clock for the whole sweep. Variants not reached by then are rows
  that say so; one already running finishes.

It returns `rows`, best first (passing, then failing, then errors), capped to `top` (10): `n`, the varied values, the
model's numbers, `result`, `worst` (the worst finding, or the reason) and `built` (its folder). `result` is `pass`,
`fail` (a safety or function finding) or `error`: a variant that a limit tying two fields together refused, or that
broke, is a row with its reason and the sweep goes on. `best` is the first passing row. The whole table is
`sweep.csv`. One sweep to a folder.

Limits: a full grid only (no optimiser, no sampling), one objective for the ranking, and a variant that was not built
has no record of its own (its row is in the CSV).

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
| `material` | | 6061-T6 | a row of [materials.json](../scotty/materials.json) | `6061-T6`, `AlSi10Mg` (printed, as built) and `C110 copper` are the usual ones |
| `process` | | machined | machined, printed | Sets the limits below |
| `emissivity` | | 0.1 | 0.02 to 0.98 | 0.1 bare metal, 0.8 black anodised or painted. Still air only |
| `fins`, `fin_mm`, `fin_height_mm` | | chosen | 2 to 300; 0.3 to 20; 1 to 200 | Give any of them to fix it; the model picks the rest |

Its numbers for `sweep_model`: `base_temp_c`, `thermal_resistance_k_w`, `margin_c`, `fins`, `fin_height_mm`,
`pressure_drop_pa`, `mass_g`. The mass comes from the sizing, so a sweep ranks by it without building every variant.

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
- **Material values are the table's**: printed AlSi10Mg is as built, the weaker build direction (100 W/m K; EOS T6 or
  stress relief raise it to 155 to 165, EOS's M 290 process data sheet); C110 copper is half-hard (391 W/m K, Aurubis).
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
| `airflow_m_s` | m/s | 5 | 0 to 40 | Air speed over the motor: 0 is still air, a propeller's wash is 5 to 12 |

Its numbers for `sweep_model`: `kv`, `resistance_ohm`, `efficiency`, `loss_w`, `current_a`, `winding_c`, `mass_g`,
`stator_diameter_mm`, `stack_mm`, `outer_diameter_mm`, `length_mm`. All of them come from the sizing, so a sweep ranks
by any of them without building.

### Checks

| Check | Passes when | Else |
|---|---|---|
| Voltage | Back EMF + resistance drop at the design point is at most 95 % of the supply | function |
| Winding temperature | At most 130 °C: 25 K under class F's 155 °C, for the hot spot one node misses | function; over 155 °C, safety |
| Magnet temperature | At least 20 K under `magnet_max_c` | function |
| Current density | At most 40 A/mm² RMS in the wire, under the median of makers' 10-minute full-throttle points | function |
| Slot fill | The turns fit at 40 % copper inside the stator's coat with wire no thinner than AWG 38 (0.1 mm) | function |
| Bell | Hoop stress in the flux ring, carrying the magnets, at the no-load speed on the full supply: safety factor 2 on 250 MPa | function; under 1, safety |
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
- **The peak is a second of copper heating.** Its 155 °C is 25 K over the steady limit, which keeps that for the hot spot
  over a lifetime; 100,000 such seconds take under 1 % of a class F winding's 20,000 h. Nothing saturates in the model, so
  the current at 3 x the continuous torque is low. Longer or closer bursts are not worked out.
- **Structure**: only the flux ring's hoop stress. Not checked: the magnets' bond, the bell's cap, the shaft bending
  under a propeller, bearing life, balance and critical speeds (`rotor_dynamics` does the last on a design).
- **Parts**: the winding is one solid ring at the copper's mean density, not wire. No mounting holes, prop mount,
  shaft stub, clip, leads or fillets. Tests logged with `log_test` do not yet correct this model.

A model of several materials, as this one, puts `materials` ({part id: a material's name or a density in kg/m3}) in the
`params` its `size()` returns; `run_model` weighs each part by it.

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
| `airflow_m_s` | m/s | 0 | 0 to 40 | Over the motor and the housing; 0 is still air |

Its numbers for `sweep_model`: `mass_g`, `diameter_mm`, `length_mm`, `gear_ratio`, `bending_sf`, `contact_sf`,
`efficiency`, `loss_w`, `peak_seconds`, `housing_alone_c`. All come from the sizing, so a sweep ranks without building.

`design.json` is ready for `assemble_in_blender`: every part has its place on the axis (mm, z up to the output, x = y = 0),
what holds it (`held_by`), its material and a `role`: housing, stator, rotor, shaft, sun, planet, ring, carrier, pin,
output, bearing or board. Bought bearings carry their standard size's name; no maker, link or price is made up.

### Checks

| Check | Passes when | Else |
|---|---|---|
| Fits | Gears, motor and output bearing go inside `max_diameter_mm` | refused, with what stops it and a diameter that does |
| Mass, length | At most `max_mass_g`, `max_length_mm` | function, with where the mass is |
| Teeth | 1.5 in bending and 1.1 in contact, every gear | function; under 1, safety |
| Bonds | 1.5 on 15 MPa at the peak torque | function |
| Heat | The housing sheds the loss at 80 °C on its own | improve, with the watts the limb must take |
| Motor | The motor model's own, the peak torque for 1 s at full speed with them | refused when no motor passes |

Bearings, pins, carriers and the output's hub are sized to pass, and their factors are in `checks`.

Four joints, in still air:

| Joint | Asked | Comes out as |
|---|---|---|
| Knee | 80 N m, 240 peak, 12 rad/s, 25:1, 115 mm, 2,000 g | 1,619 g, 103.7 x 91.7 mm, two stages, 24.8:1; bending 1.53, contact 1.11; 116 A at the peak; the limb must take 158 W |
| Hip yaw | 40 N m, 120 peak, 8 rad/s, 36:1, 90 mm, 1,200 g | 747 g, 74.9 x 91.3 mm, three stages, 36.0:1; bending 1.52, contact 1.12; the limb must take 70 W |
| Hip roll | 70 N m, 200 peak, 8 rad/s, 110 mm, 1,900 g, ratio open | 977 g, 69.6 x 98.3 mm, three stages, 110:1; bending 1.50, contact 1.15; the limb must take 106 W |
| Finger | 1.5 N m, 4 peak, 6 rad/s, 150:1, 22 mm, 60 g | 45 g, 21.9 x 50.9 mm, four stages, 151:1; bending 1.56, contact 1.16 |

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
  | AK80-64 | 48, 120 N m, 64:1 | 850 g, 98 x 61.9 mm | 658 g, 68 x 87 mm | **-23 %** |
  | AK60-39 V3 | 24, 72 N m, 39:1 | 750 g, 79 x 67 mm | 503 g, 65 x 91 mm | **-33 %** |
  | AK80-9 V3 | 9, 22 N m, 9:1 | 490 g, 98 x 38.5 mm | 397 g, 70 x 67 mm | **-19 %** |
  | AK10-9 V3 | 18, 53 N m, 9:1 | 940 g, 98 x 61.7 mm | 699 g, 95 x 80 mm | **-26 %** |

  All four come out lighter than the maker's, by 19 to 33 %, narrower and longer. The first version of this model, before
  the motor model found its lightest motor, read -24 to +30 %: closer on three of the four, but partly because its motors were
  heavier than they had to be. What a product has and this does not (encoders, leads, connectors, seals, screws, a motor cooled through a
  closed housing, walls thick enough to be handled) is all mass, so **plan on 1.25 to 1.5 times the model's mass**.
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

## The thrust chamber

`thrust_chamber`: a small rocket engine's chamber and nozzle as one printed copper part, cooled by its own fuel. The
injector is a separate part and is not drawn. **None has been printed or fired. Pressure-test it with water, flow-test
every channel, and fire it only at a proper test site, remotely, with people who do it for a living.**

What each shape comes from:

| Shape | Set by |
|---|---|
| Throat, exit, length | `rocket_combustion`'s chemistry for the thrust, pressure and mixture; `lstar_mm` |
| Channels' depth, station by station | `rocket_cooling`'s wall temperature, steered to 78 % of the alloy's limit: shallow and fast where the heat is high |
| Spiral | The pressure the fuel may lose, 45° at most so the roofs print |
| Manifolds | The flow left at each angle: a scroll that shrinks as the channels take their share, square on its corner so it prints |
| Outer skin | The fuel's pressure, wrapped round each channel: no metal between them that isn't needed |
| Sensor ports | The rib between two channels; they part round a port by 0.6 of the rib at most, and a port with no room is refused and listed |

The default (2 kN, 10 bar, ethanol with 25 % water, GRCop-42) gives a 46 mm throat, 58 channels, 271 mm long, 3.1 kg; the
wall peaks at 826 K against 973 K and the fuel loses 3.3 bar.

Not worked out: the hot wall's thermal strain and fatigue (how many firings it lasts), the injector's streaks, ignition,
start and stop. The channels are taken as straight by the heat tool; the spiral's extra cooling is not credited and its
pressure loss is. No fired chamber has been compared on ethanol.

## The jet core

`jet_core`: the still middle of a small turbojet as one printed nickel part, between the compressor wheel and the
combustor. It takes the place of a vaned diffuser, its straightening vanes, the shaft tunnel, the fuel ring and the oil
tube. **None has been printed or run. A rotor at this speed needs a burst shield and a remote stand.**

| Shape | Set by |
|---|---|
| Throats: how many, how wide, at what angle | The air's speed and swirl off the wheel; a number that shares no factor with the blades |
| Each passage's width on the way | A cone of about 10°, so the air can stay on the wall, within the room its neighbour leaves at the nearest point |
| The sweep | The best of about 1,400 tried: wide bends, gentle widening, no flat ceiling while it lies down |
| The fork and flat outlets | The ring of air the combustor wants |
| Tunnel | The stiffness asked at the rear bearing, then solved on the part's own grid |

The pressure lost in the throats, the fork and the turn is **not worked out**: run airflow on the passages, then a cold
flow bench, before believing it beats the vanes it replaces. In IN718 the default is also heavier than the aluminium
diffuser and steel tunnel it replaces. The front cover has to be redrawn to meet it, and a screwed ring (not drawn) has to
hold the front bearing's cartridge. The wall behind the wheel prints on supports and is turned.

## The cooled housing

`cooled_housing`: the `actuator` model's back housing as one printed, water-cooled part. Several channels are solved in 3D
and the coolest kept; the cup starts as a thin skin and is thickened, solve after solve, where the joint's load works it
hardest. On the default joint it holds the load at a safety factor of 3, and the winding still settles over its 130 °C
limit: nine tenths of the rise is between the winding and the post (estimates), where more water does nothing. None built.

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

Printed metals it takes (rows with `prints`; as-built numbers in the weaker build direction unless said, each value's
source in the table; anything else is refused, because the same alloy as bar is another metal):

| Material | W/m K | Yield, MPa | Density, kg/m³ | Thinnest wall, mm | State |
|---|---|---|---|---|---|
| `AlSi10Mg` | 100 | 233 | 2,670 | 0.4 | as built |
| `316L printed` | 16.3 | 490 | 7,970 | 0.4 | as built |
| `Ti-6Al-4V printed` | 6.7 | 945 | 4,410 | 0.4 | 2 h at 800 °C in argon |
| `IN718 printed` | 11.1 | 650 | 8,150 | 0.4 | as built; ageing nearly doubles the yield |
| `IN625 printed` | 9.8 | 630 | 8,440 | 0.4 (est) | as built |
| `CuCrZr printed` | 320 (est) | 230 | 8,840 | 0.8 | 3 h at 550 °C, for conductivity |

On water the films hold the heat back, not the metal: the default block moves 1,064 W in AlSi10Mg and 1,015 W in
titanium, 5 % less. Choose by corrosion, strength, weight and price. Which alloys suit which water is not checked.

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

## The manifold block

`manifold_block`: the heat exchanger's duty with the shape taken from the flow. Hot water enters at -X and leaves at +X,
cold enters at -Y and leaves at +Y; a gyroid wall keeps them apart in a round core.

Limits: nothing has been printed or tested. The low heat takes the films at 35 % of the formula. Fork and tip losses are
textbook shares of a velocity head (est), strength is by hand formulas, and heat along the metal is left out. The ports
sit low, so run it ports up or flush it fast to clear the air. It has no STEP.

## The lift frame

`lift_frame`: a multirotor's frame for 0.1 to 250 kg of payload (500 lb is 227 kg). Give the payload, the rotors (`4`, `6`,
`8`, or `x8`, coaxial pairs on four arms) and the hover time; it gives the drone's mass, the rotors, the frame part by part
with its process and price, the worst safety factor and where, and the arms' modes against the rotors.

### Checked against

Six published drones, each in `size.py` with where its numbers come from: the DJI Matrice 350 RTK, Freefly Alta X,
DJI FlyCart 30, DJI Agras T50, FlyingBasket FB3 and Griff 300 (press figures only). Their payload shares run 0.30 to
0.75 and their mass without battery 0.25 to 0.45 of MTOW. `evals/test_lift_frame.py` holds a 25 kg design inside both
spreads, and its frame under any of their whole airframes (their mass without battery less the motors, ESCs and
propellers the same estimates give them: 0.22 to 0.31; they carry tanks, winches, covers and gimbals this frame does not).
At the cited drones' own specs the frame comes out at about half what they leave for theirs (the Alta X: 9 % of
MTOW against 22 % less the 13 % rest): the tubes and joints here are bare, with no body, covers or quick-release parts.

The same test holds the 500 lb design's arms clear of blade pass. On 8 rotors at most, 227 kg closes only with
big rotors and short hovers: x8 on 2.5 m rotors and 6 in x 0.125 in 6061 arms at 5 min (640 kg all up, frame 76 kg),
a carbon quad on 2 m rotors at 5 min (488 kg, but no motor out) or an aluminium quad at 10 min (about 890 kg). At 15 min nothing closes.

Built (grown joints, not printed or flown): the 2 kg quad's frame came to 0.59 kg against 0.79 kg sized, every joint one
piece, the hub's safety factor 4.5; the 500 lb x8's to 112 kg against 76 kg sized (the grown joints are heavier than
their estimate: the motor mounts, mostly fixed plate and sleeve, hold 65 times the load), hub 1.95. The Griff 300's 300 kg (press) means far lighter motors than the
`motor` model gives at 825 rpm (about 1 kW/kg), or minutes of hover.

### Limits

Nothing from this model has been built, crashed or flown. The mass closure, eta, the rest-of-drone share (from one drone), the sprung foot,
the gust's solidity and the machinable joints' metal are estimates. The arm's mode takes the hub as rigid and the hinge
as tight: both lower it. The arms' tubes are Rock West's theoretical values. The motor model stops at 5 kW (bigger motors are k of one, a shortcut) and has
no gearbox; rotors stop at 8. The carbon catalogue jumps from 6 to 19 mm and has no thick-walled big tube. Not checked: fatigue, the hinge's play, the
payload's hook, the battery's mount, a fall on the propellers. Run `stress_and_modes` and `vibration_check` on the built
frame before anything flies.

## The grown limb

`grown_limb`: the limb between two joints of a robot as one printed metal part. Its shape is worked out from the loads, not
drawn: metal grows in the room that is left once the two actuators, the swing of the limbs next to it and the screws' keys
are kept clear. The cables' conduit and two coolant lines run inside its own members.

```python
run_model("grown_limb", {"length_mm": 420, "axial_n": 1717, "bend_n": 570, "torque_nm": 240}, "out/thigh")
```

A thigh takes about an hour on six cores and up to 22 GB of memory; an arm, about 45 minutes. It is fenced like any build.

### Limits

- None has been printed or tested. The loads are still ones: no fatigue, no shock, no vibration.
- Loads go in through the metal round the four screws, as if bonded to the housing. Stress within 1.6 mm of those patches is left
  out of the safety factor and reported apart.
- Stress in a sharp corner reads some 10 % low on these bricks, against a tetrahedral solve of the same part.
- Buckling is linear: a real limb, a little bent from the start, goes sooner. It is solved before the last rounds of added metal.
- The pads are drawn as finished and need stock and a cutter; the M5 ports need a tap.
- The first mode is not checked: a stiff but heavy metal (titanium) can grow a limb that holds and still rings low.
- Both housings lie across the limb. A joint that turns about the limb's own axis (a shoulder's yaw, a wrist's roll) is not
  modelled as such.

## The grown palm

`grown_hand`: a humanoid hand's palm as one printed metal part, between the wrist-roll output above and the fingers below,
its shape grown in 3D from every load the hand puts on it at once (printable without support), smoothed,
then trimmed on its own solved stress and first mode. **None has been printed or tested.**

Built (estimates, on the rented machine, nothing printed or tested). The default (tendons, printed on the wrist face)
passes every check: 51.0 g of AlSi10Mg in one piece, safety factor 2.17 where the little finger presses, 321 Hz held at
the wrist with the fingers on (981 Hz bare), the five bundle tubes open, each bundle's route graded (tightest bend 10.1 mm
against 9). It took 30 min on 16 cores. `drive=palm` does not pass yet: 88.6 g, safety factor 2.06, but 146 Hz against
150, and its cable channels bend tighter than 5 diameters. Highland's humanoid v001 had
a 66 g milled 7075 palm plus a 19 g knuckle bar (85 g), 431 Hz bare; its palm held five actuators, which with tendons sit
in the forearm. The palm is held only under the wrist screws' lip: the rest of the wrist face may press but never pull.
An earlier build held over the whole face grew feet onto it and left the screw bosses as a loose piece.

Its checks: safety factor 2.0 on yield in every case (stress within 1.2 mm of a held or loaded face is the model's corner,
given apart as `edge_MPa`), first natural frequency 150 Hz or more held at the wrist with the actuators and fingers on
(`voxels.shake`, a lumped-mass solve on the same grid, within 2 % of a cantilever's formula), at most 110 g, closed, one
piece, channels open, no metal where something must move, buckling, each route (bent no tighter than 5 diameters, no
more than 25 mm with less than 3/4 of a ring of metal round it), and what hangs flatter than 45°.

Limits: still loads, linear; the actuators add mass but no stiffness; a finger's links are rigid; the gear mesh, the pin's
own bending, the screws, fatigue and a blow are not checked. Sheath friction is an estimate (μ = 0.1), from the bundle's
bends. The palm cover that closes the actuators' side is not drawn.

## The grown torso

`grown_torso`: a humanoid's chest frame as one printed metal part (AlSi10Mg unless the spec names another printed
metal). It joins the waist actuator below to both shoulder actuators and the neck above, carries the battery and the
computer inside, sheds the computer's heat and runs its cables. **None has been printed, loaded or tested.**

It is grown for six load cases at once (the top load, both shoulders at peak torque the same and opposite ways, a shove
from behind and from the side, and everything it carries jolted sideways) and the computer's heat, then trimmed on its
stress, temperature and the shape of its first mode. The frame alone must ring at `hz_min` (150 Hz) or more; with the
battery, computer and actuators on it, `hz_contents_min` (80 Hz, an estimate) is a finding to improve, not a fail.

The default (AlSi10Mg, 330 mm tall, 160 deep, 224 between the shoulder faces, 12S4P pack of 3.78 kg, 18 fins), built on
a rented machine in 1 h 52 min on 6 cores at 7.8 GB: **1,335 g**, safety factor 2.15 on yield (both shoulders at peak
torque the worst case), first mode 158.6 Hz held at its bottom, **52 Hz with the pack, computer and actuators on it**
(under the 80 Hz finding), the computer's case 55 C and the battery's cleats 46 C in a 35 C room, every cable tube open,
one closed piece. **It is 27 % heavier than v001's milled 7075 torso (1,050 g)**, which was a closed box checked only
against the top load. The chest rocks on its waist ring with 7.5 kg carried high; none of the trims tried raised that
mode.

Estimates: the film (one number for all metal, 20 W/m2K for air the computer's fan moves), the gap pad, the jolt and where
the shove lands, the pack's holders. Not checked: fatigue from walking, a fall, the screws, the frame's modes with the arms
moving. The computer's own hole pattern is drilled through the plate on fitting (it is not in the spec book).

## The nano helicopter

`nano_heli`: a pocket single-rotor scout for paramedics and first responders, about 70 g by its target, carrying a
640 thermal core and a 4K day camera on Highland's own board. It sizes the whole aircraft (main and tail rotors, motors,
cells, the board and its heat, flight time, noise, wind and gusts, the tail boom, every cable) and grows its faceted nylon
hull from the rotor's pull, the motor's torque, drops and the cells' clamp, keeping every part, cable, vent and window
clear. **Nothing of it has been built, flown or dropped.**

The default (PA11, 190 mm rotor) builds in about 25 min at 11 GB: a 14.3 g hull, one closed piece, flight safety factor
2.47. **It does not meet 70 g: 95.2 g all up**, 26.8 min of hover (target over 30), thrust to weight 1.34 (target 1.5).
The thermal core and the 4K camera's chip are the difference, and every feature stays. A 1.5 m drop dents the nylon hull
locally; it does not shatter.

Estimates: the blades' and head's masses, the main motor's iron loss, the camera chip's power, every film coefficient,
the hull's drop by a linear stiffness. Not checked: the flight controller's mixer, roll, ground effect and vortex ring
(the flight model is longitudinal only).
