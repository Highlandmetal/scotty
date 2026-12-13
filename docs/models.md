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
has no record of its own (its row is in the CSV).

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
