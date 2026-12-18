# Validation

Written 9 Dec 2026; every tool covered 11 Dec 2026. Every number here comes from a script in `evals/validation/` that builds a public benchmark's
geometry itself, runs the Scotty tool through its normal entry point, and writes what it got to
`evals/validation/results/<case>.json` beside the published value. Nothing was tuned to hit a published number: where
Scotty is off, the error is reported with its likely cause.

**What this is for.** These results show how far each tool can be trusted, and where it cannot. They support an
engineer's decision; they do not replace it. A Scotty result on a new design is a prediction until a test agrees.

How to read the tables:

- **Published** is the benchmark's value: a measurement, a closed-form solution or a reference solver's converged
  answer. The source column says which.
- **Error** is (Scotty / published - 1). Where the published value is zero or the comparison is not a ratio, the
  difference is given instead.
- **Verification** (against a closed form) shows the tool solves its equations correctly. **Validation** (against a
  measurement) shows the equations fit the real thing. Both are marked.
- **(unverified)** marks a published value not confirmed from a primary source here (the primary is paywalled or was
  not fetched). The value itself is widely quoted.
- Where a tool meshes, the case runs at three or more mesh sizes and the trend is stated.

Machine: Apple M1 Max laptop (10 cores), macOS. Runtimes are wall-clock for the whole script; the airflow runs
overlapped with each other and with some FEA runs, so their times are on a busy machine.

### The same case on two machines (13 Dec 2026)

Every case is also a golden (`evals/test_goldens.py`): re-run, it must land within 2 % of its record, the quick ones
in every CI run and the meshed ones nightly on Linux. The first nightly runs showed which answers do not repeat, and
why:

- **A mesher on several threads gives another mesh each run.** gmsh's HXT on 8 threads made the SU2 sphere's air
  81,154 cells, then 81,096, from the same input; on one thread it gave the same mesh, byte for byte, twice (at
  81,541 and at 254,562 cells), and on a busy laptop it was faster at the fine level (160 s against 445 s).
  airflow_compressible now meshes on one thread, so the same design and settings give the same answer twice. SU2
  sphere, re-run 13 Dec on the Mac on one thread: the same four meshes as on 9 Dec (52,044 / 81,284 / 139,101 /
  259,846 cells), stagnation coefficient 1.0509 and pressure drag -0.00467, unchanged. Linux, two runs
  on 14 Dec on two rented machines: the same four meshes both times (51,651 / 81,140 / 140,732 / 253,321 cells),
  stagnation coefficient 1.0524 and pressure drag -0.00452. The meshes are not the Mac's, so Linux keeps its own rows.
- **Two kinds of machine give two meshes** where the answer is sensitive to the mesh. The NACA 0012's subsonic lift on
  the finest mesh reads 0.2756 on the Mac and 0.2928 on Linux (x86-64), each the same every run; the cell counts
  differ (290,929 against 290,943), so the triangles do. This is the scatter the section on airflow_compressible
  states (±4-8 % mesh to mesh), now seen across machines. A record now keeps each kind of machine's own rows
  ("machines" in the results file), and the golden compares a run with its own machine's. The Linux rows came from
  the two nightly runs (identical to five figures at every level); every other case agrees across the two machines
  within 2 %, so it keeps one record (the fully turbulent sphere: 0.2305 Mac, 0.2300 and 0.2308 Linux).
- Nothing was tuned or widened to make a golden hold: where a record changed, the section says what moved it.

## Summary

| Tool | Case | Published | Scotty | Error | Kind |
|---|---|---|---|---|---|
| stress_and_modes | Cantilever tip deflection | 2.327 mm | 2.307 mm | -0.9 % | verification |
| stress_and_modes | Cantilever first bending mode | 204.0 Hz | 204.8 Hz | +0.4 % | verification |
| stress_and_modes | NAFEMS LE1, σyy at D | 92.7 MPa (unverified) | 92.73 MPa | +0.03 % | benchmark |
| stress_and_modes | Plate with a hole, Kt (d/W 0.1) | 3.032 (unverified) | 3.053 | +0.7 % | verification |
| stress_and_modes | Plate with a hole, Kt on the default mesh | 3.032 (unverified) | 2.96; extrapolated 3.08 ± 16.5 % | **-2.4 %**; extrapolated +1.4 %; the mesh check now reads 7.4 % (was 0.5 %) | verification |
| stress_and_modes | Lamé cylinder, hoop stress at the bore | 166.67 MPa | 166.69 MPa | +0.01 % | verification |
| flutter_check (aero strip) | Goland wing, flutter speed | 137 m/s (unverified) | 137.3 m/s | +0.2 % | benchmark (2D strip theory) |
| flutter_check | AGARD 445.6 weakened, Mach 0.338 | 116.9 m/s | 111.5 m/s | **-4.6 %** (was -3.2 % with the uncoupled fit, -6.6 % before the twist-rate terms, **-18.7 %** before 10 Dec: 2D strips, and a sign slip) | validation |
| flutter_check | AGARD 445.6 weakened, Mach 0.499 | 172.5 m/s | 155.5 m/s | **-9.8 %** (was -8.3 %, -10.0 %, and **-20.4 %** before 10 Dec) | validation |
| flutter_check | AGARD 445.6, four more points (Mach 0.45-0.68, solid and weakened, 2.5 and 3.75 ft), new | 155-231 m/s | | **-14.3 to -1.4 %**, none above the measured speed now (was -13.0 to +0.5 %; 2D strips: -14.9 to -22.9 %); frequency **16-25 % low** | validation |
| flutter_check's beam under a doublet lattice (an experiment, not in the tool) | AGARD 445.6, the same six points | | | speed **+1.9 to +10.6 %** (high: why it is not the default), frequency -0.8 to -13.8 % | validation |
| airflow | Cube face on, Cd (existing test, coarse mesh) | 1.05 (unverified) | 1.043 | -0.6 % | validation |
| airflow | Sphere, Re 1.3e5, Cd | 0.47 (unverified) | 0.231 (13 Dec; was 0.250, unsettled); 0.083 with transition | **-51 %**, mesh band ±16 %; **-82 %** with transition | validation |
| airflow_compressible | Sphere, Mach 0.5, stagnation Cp | 1.0641 | 1.0509 | -1.2 % | verification |
| airflow_compressible (SU2 settings) | NACA 0012, Mach 0.5, 2°, CL | 0.2864 | 0.2756 (Mac); 0.2928 (Linux) | -3.8 % / +2.2 % (-3.9 to +3.4 % across meshes and machines) | benchmark |
| airflow_compressible (SU2 settings) | NACA 0012, Mach 0.8, 1.25°, CL / CD | 0.3529 / 0.02275 | 0.3823 / 0.02422 | **+8.3 %** / +6.5 % | benchmark |
| rotor_hover | APC 10x5, CT (3 rpm) | 0.094-0.099 | | -5.1 to +0.3 % (was -9.3 to -3.0 %) | validation |
| rotor_hover | APC 10x5, CP (3 rpm) | 0.037-0.038 | | -2.6 to +7.3 % (was -4.8 to +4.6 %; the drag factor fitted here) | calibration |
| rotor_hover | DA4002 5x3.75 (its own SDA1075, was Clark-Y), CT / CP (3 rpm) | | | **CT -21.1 to -1.6 %** (was -23.4 to -9.0 %; the -21 % at Re 11,000, which the tool flags), CP -4.8 to -0.3 % | validation |
| rotor_hover | DA4002 9x6.75, DA4022 5x3.75 and 9x6.75 (new, 9 points) | | | CT -13.7 to +12.2 %, CP **-9.6 to +19.9 %** (the wide-bladed DA4022 high on both) | validation |
| rotor_hover | 96 UIUC props measured static (19 with their section published, 77 bought with Clark-Y assumed), 3 rpm each, Re over 20,000, wide-root blades apart (13 Dec) | CT, CP | | section known: CT +4.3 % mean, 6.2 % mean \|error\|; CP +9.0 %, 14.4 %. Section assumed: CT -0.2 %, 8.0 %; CP -1.6 %, 9.9 % | validation |
| rotor_hover | the 6 props wider than 0.85 x the local radius at 25-60 % radius (UIUC DA4052, Graupner CAM Slim 9x5) | CT, CP | | **CT +26.5 %, CP +35.9 % mean** (now flagged by the tool) | validation |
| rotor_hover (noise) | BPM airfoil self-noise, 3 figures | measured spectra | | within 0.95 dB | validation |
| ducted_rotor | Blades' share of thrust | 0.468 | 0.469 | +0.3 % | verification (ideal theory) |
| rotor_dynamics | Jeffcott critical speed | 2374 rpm | 2370 rpm | -0.2 % | verification |
| rotor_dynamics | Friswell Ex. 5.9.5, first two modes | 834.3 / 2890.7 rpm (unverified) | 834.6 / 2890.8 rpm | +0.03 / 0.00 % | benchmark |
| turbojet_cycle | pyCycle's turbojet benchmark, 9 quantities | pyCycle regression values | | within 0.005 % | code-to-code |
| rocket_combustion | NASA's CEA code on nine propellant pairs, 81 quantities (new 14 Dec) | CEA through RocketCEA 1.2.3 | | within 0.2 % (Isp and c* within 0.06 %) | code-to-code |
| rocket_combustion | CEA on five mixtures rich enough to make soot, 45 quantities (new 14 Dec) | CEA through RocketCEA 1.2.3 | | temperatures, c*, Isp within 0.1 %; solid carbon within 0.1 % of the total mass | code-to-code |
| rocket_combustion | The RL10A-3-3A's delivered vacuum Isp against its ideal (new 14 Dec) | 440.3 s (NASA's engine model, matched to the maker's tests) | 461.4 s shifting, 441.9 s frozen | +4.8 % / +0.4 %: the engine's own losses | validation (one engine) |
| plug_nozzle | Two NASA plugs' printed coordinates, TN D-3852 (new 14 Dec) | lip radius 65.3 and 61.3 mm | | radius within 3.7 % of the lip's, length +1.2 and +3.0 % | reference design |
| plug_nozzle | DemoP1 plug, thrust coefficient at 15 pressure ratios, 3.21 to 90 (new 14 Dec) | its paper's theory; its CFD | | -0.6 to +0.3 %; +2.2 to +3.3 % | code-to-code |
| rocket_cooling | Throat heat flux of two fired hydrogen-oxygen chambers at three conditions (new 14 Dec) | 16.5-54 MW/m² | | -8.4 to +10.6 % | validation |
| rocket_cooling | Hot-gas wall of three hydrogen-cooled copper cylinders, fired, 5 runs (new 14 Dec) | 492-765 K | 407-808 K | **-17 to +6 %**; the inlet pressure is assumed | validation |
| rocket_cooling | Hot-gas wall of DLR's fired chamber, four channel shapes, flux measured, 15 points each fluid (new 14 Dec) | methane 329-484 K; hydrogen 314-368 K | | methane **+4 to +49 %** (mean +19 %); hydrogen **-21 to +15 %** (mean -4 %) | validation (coolant side) |
| heat_check | Network against hand sums (2) | | | within 0.05 % | verification |
| heat_check | One part warming up: its rise at 2, 4, 8, 16 and 32 min (new 13 Dec) | the same balance by Runge-Kutta at 0.05 s | | within 0.4 % (the tool reports to 0.1 °C) | verification |
| heat_check | Still-air film against Churchill-Chu + radiation | 26.6 K (ε 0.9), 41.4 K (ε 0.1) | 26.6 K, 41.4 K | -0.2 % / +0.1 % (was +25 % / -19 %) | correlation |
| battery_cells | LG M50T at 0.2C, capacity | 5.0 Ah (unverified) | 4.86 Ah | -2.8 % | maker's rating |
| run_model's pack | Molicel P45B and P28A, charge to 2.5 V at 4.5-45 A (9 rates) | the makers' typical curves | | -1.8 to +3.1 % | validation (maker's data) |
| run_model's pack | Same, volts at half charge | the makers' curves | | -44 to +60 mV to 10 A; **+150 mV at 45 A, +244 mV at 30 A** | validation (maker's data) |
| run_model's pack | Surface temperature rise, 6 cells and packs, 19 points | measured | | **-65 to +6 %** (rms 36 %; was -95 to +125 %, rms 84 %); 2C and over -49 to +6 % | validation |
| compass_field | Disc magnet on its axis | 8130.5 µT | 8130.5 µT | 0.0 % | verification |
| drop_study | Flat, edge and turf hits | closed forms | | within 0.6 % | verification |
| fixed_wing | Trainer's neutral point | 0.589 c (hand formula) | 0.571 c | -1.8 % of chord | verification (approximate) |
| antenna_check | Half-wave dipole, directivity | 2.15 dBi | 2.16-2.17 dBi | +0.02 dB | verification |
| antenna_check | Half-wave dipole, input resistance | 73.1 Ω | 75.6-77.4 Ω | +3.4 to +5.9 % | verification |
| fatigue_check | Shigley 10th ed. Ex. 6-2, 6-3, 6-4, 6-10: S-N line, life, Marin factors, Gerber and Langer factors (13 values) | the book's answers (unverified) | | within 0.2 % | textbook |
| fatigue_check | Miner's sum, two blocks on Ex. 6-2's line | 0.51145 (by hand) | 0.51152 | +0.01 % | verification |
| run_spice | RC, series RLC, Sallen-Key, diode, RMS: 7 values (new 11 Dec) | closed forms | | within 0.04 % | verification |
| check_board | Raspberry Pi HAT outline with KiCad library parts: top-side fill | 11.71 % | 11.8 % | +0.7 % (its rounding; was **+9.3 %** with a part turned 45°) | verification |
| drop_estimate | Flat and edge hits, a part's peak g (3) | closed forms | | within 0.03 % | verification |
| drop_estimate | Edge hit sliding with friction 0.3 (drop_study's case) | 3816 N | 3269 N | **-14.4 %** (no friction in the estimate) | verification |
| robot_check | Two-link arm: holding, peak and RMS torque, speed, reach (9 values) | Spong's closed form | | within 0.03 % | verification |
| check_machining | Walls, holes, stock removed (11 values) | the drawn sizes | | exact (stock removed -0.4 %: whole %) | verification |
| check_machining | Inside corners a round cutter cannot make | 4 / 0 | 4 / 0 | exact (read 8 / 4 **until 11 Dec**) | verification |
| build_cad, part_faces, import_step, make_drawing | A flanged tube: volume, mass, faces, sizes, ISO 2768 tolerances (12 values) | closed forms, ISO 2768 | | exact (part_faces' cylinders were **wrong until 11 Dec**) | verification |
| toolpaths | Test block: holes found, drill depth, fillet clearance, cut back in a z-map | the drawn part | | within 0.007 mm; worst stock left 0.018 mm | verification |
| run_model's motor | 12 makers' outrunners on their own stators: resistance x Kv², 7 fit / 5 held out (new 13 Dec) | makers' figures | | median 0.92 / 0.99, spread 0.58 to 1.35 (was **0.74 / 0.75**) | validation |
| run_model's motor | The same: idle current | makers' figures | | 1.01 fitted / **1.37** held out, spread 0.62 to 2.34 (was **0.58 / 0.81**) | calibration / validation |
| run_model's motor | The same: loss at full throttle (10 points) | V x I - torque x speed | | **0.73 / 0.75** (was 0.49 / 0.49) | validation |
| run_model's motor | The same: winding temperature | none published | | not validated | |
| run_model's actuator | Tooth geometry factors J (30) and I (15), 20° teeth, 21 to 135 teeth (new 15 Dec) | ANSI/AGMA 908-B89 | | J -1 to +3 %, I within 4 % | verification |
| run_model's actuator | Shigley example 14-4: bending and contact stress on the book's J, Ks and contact point | 64.44, 585.3 MPa | 64.4, 585 MPa | within 0.2 %; its own J is **9 % over** the book's chart | verification |
| run_model's actuator | Four CubeMars actuators at their own torque, speed, ratio and diameter: mass | 490 to 940 g | 397 to 699 g | **19 to 33 % light**, all longer and narrower | validation (size only) |

Bold: an error an engineer must allow for. Each is explained in its section.

Not yet validated, with the reason, is [at the end](#not-yet-validated). The same evidence sorted by the questions the simulation
standards ask, with a level for each and the gaps ranked, is in [credibility.md](credibility.md). Tools that do not calculate anything physical
are listed [after it](#tools-that-do-not-calculate), each with what it does.

## On Highland's computers

Every number above was computed on the laptop named at the top. The same cases can be run on Highland's rented
machines, one published case for each kind Highland rents, with `evals/validation/rented.py`: it sends each case's
own tool call there, compares the rented answer with the published value exactly as the case does here, and stops
before a job whose cap could pass the spending cap it is given. `evals/validation/models.py` adds `run_model` for each
model at its default spec and a six-variant `sweep_model`, against the same calls on this computer (every number, and
the part files back whole).

**Status, 14 Dec 2026: every kind Highland rents that has a published case has run on a rented machine, and each
gave the answer it gives here.** 82 rented jobs, $10.16 CAD of simulation credit, on rented AMD EPYC machines (56-128
cores) installing Scotty v0.42.0 (from 92caa18 for the runs before the release; the rows that differ between the two
were run again). "Same as here" means the rented answer equals this computer's for the same code, row for row; the
error against the published value is then the model's own, discussed in its section below, not the machine's.

| Kind | Case | Rented result |
|---|---|---|
| heat | heat.py | within 0.16 % of published; 4 of 4 rows same as here |
| models | models.py: four models and a six-variant sweep against this computer | 433 numbers, none different from this computer's run (propeller 107, pack 79, heat sink 38, motor 147, sweep 62); all 28 part files back complete (an STL by its triangle count: OCCT meshes the curved blade 7.5 % finer on Linux) |
| compass | compass_field.py | within 0.34 %; 5 of 5 same as here |
| robot | robot_arm.py | within 0.03 %; 9 of 9 same as here |
| fixed_wing | fixed_wing.py | within 1.11 %; 2 of 2 same as here |
| turbojet | turbojet.py | within 0.005 %; 10 of 10 same as here |
| rotor | rotor_hover.py | 33 of 33 rows same as here; worst 21 % against published (the DA4002 5 in at low rpm, the model's known low-Re miss) |
| drop | drop_study.py | within 0.56 %; 3 of 3 same as here |
| stress | fea_cantilever.py (four mesh levels) | within 0.87 %; 3 of 4 same as here, mid-span stress 29.99 MPa there against 29.97 here |
| flutter | flutter.py | 20 of 20 same as here; worst 25 % against published (the swept-wing strip-theory gap) |
| battery | battery_cells.py | within 2.84 %; 2 of 2 same as here |
| toolpaths | toolpaths.py | 6 of 6 same as here |
| rotor_dynamics | rotor_dynamics.py | within 0.83 %; 5 of 5 same as here |
| ducted_rotor | ducted_rotor.py | within 0.34 %; 2 of 2 same as here (the power ratio 0.582, with v0.42.0's blade tables) |
| antenna | antenna.py | within 5.9 %; 7 of 9 same as here, the other two 0.001 dB apart (openEMS built on the machine) |
| airflow_compressible | su2_sphere.py (coarse and fine) | pressure drag coefficient -0.00493 on the fine mesh (exact 0; the Linux nightlies give -0.0049 to -0.0052). Only the solver's logs come back, not surface.csv, so the stagnation-pressure row is checked here only |
| airflow | airflow_sphere.py (coarse and fine, 2.1 million cells) | Cd 0.2307, settled (0.59 % spread); 0.2305 here at the same settings, Linux nightlies 0.2300 and 0.2308; -51 % against 0.47, the fully turbulent RANS miss in its section |
| flight_sim, plane_sim, crush, assemble | no published case in `evals/validation` yet | not covered |

---

## stress_and_modes (gmsh + CalculiX, 10-node tetrahedra)

| Benchmark | Source | Published | Scotty (finest) | Error | Mesh and convergence | Runtime | Reproduce |
|---|---|---|---|---|---|---|---|
| Cantilever 200 x 20 x 10 mm, 6061-T6, 100 N at the tip: tip deflection | Beam theory with shear, PL³/3EI + PL/kGA (Timoshenko & Gere, Mechanics of Materials) | 2.327 mm | 2.307 mm | -0.87 % | 10, 6.67, 4.44, 2.96 mm: 2.298, 2.301, 2.305, 2.307 mm, rising steadily toward about 2.308 | 27 s | `uv run python evals/validation/fea_cantilever.py` |
| same: bending stress at mid-span | Mc/I | 30.0 MPa | 29.97 MPa | -0.1 % | 29.99, 29.89, 29.67, 29.97: within 1.1 % at every size (read at the nearest node) | | |
| same: first bending and first sideways mode | Euler-Bernoulli, (1.8751²/2π)√(EI/ρAL⁴) (Blevins, Formulas for Natural Frequency and Mode Shape, 1979) | 204.0, 408.0 Hz | 204.8, 406.4 Hz | +0.4, -0.4 % | 205.3, 205.1, 204.9, 204.8 Hz: falling steadily | | |
| NAFEMS LE1, elliptic membrane: σyy at D | NAFEMS, The Standard NAFEMS Benchmarks, rev. 3, 1990, LE1 | 92.7 MPa (unverified) | 92.73 MPa | +0.03 % | 100, 66.7, 44.4, 29.6 mm: 91.93, 92.58, 92.76, 92.73 MPa: settled by 44 mm | 35 s | `uv run python evals/validation/fea_nafems_le1.py` |
| Plate with a central hole in tension, d/W 0.1, 2 mm thick: peak stress / gross stress at the hole (mid-plane) | Heywood's finite-width formula, Kt_net = 2 + (1 - d/W)³, as quoted in Peterson's Stress Concentration Factors (Pilkey & Pilkey, 3rd ed. 2008); Kirsch (1898) gives 3.0 in an infinite plate | 3.032 (unverified) | 3.057 | +0.8 % | 4.0, 2.67, 1.78, 1.19, 0.79, 0.53 mm: 2.877, 2.959, 3.010, 3.037, 3.050, 3.057: settled at 0.79 mm (re-run 10 Dec 2026 with curvature sizing scaled to the mesh; was 2.873, 2.882, 3.000, 3.025, 3.050, 3.053) | 2 min | `uv run python evals/validation/fea_plate_hole.py` |
| Thick cylinder, bore 50, outside 100 mm, 100 MPa inside, plane strain: hoop stress at the bore | Lamé, p(b² + a²)/(b² - a²) (Timoshenko & Goodier, Theory of Elasticity, 3rd ed. 1970, sec. 33) | 166.67 MPa | 166.69 MPa | +0.01 % | 10, 6.67, 4.44, 2.96 mm: 172.0, 167.4, 167.1, 166.7 MPa: falling to the exact value | 6 s | `uv run python evals/validation/fea_lame.py` |
| same: hoop stress outside, radial stress at the bore, bore growth | Lamé | 66.67 MPa, -100 MPa, 0.0454 mm | 66.66, -99.95 MPa, 0.0454 mm | -0.01, -0.05, +0.01 % | all three settled by 4.44 mm | | |

### Where it is off and why

- **The cantilever's tip deflects 0.9 % less than beam theory**, and the gap does not close as the mesh is refined.
  That is the model being more exact than the formula: the solid's root is held on its whole face, which also stops
  the Poisson contraction there and stiffens the root a little; beam theory has no such effect. A real bolted root is
  softer than either.
- **A hole on the default mesh reads low; the mesh check now says so.** Run as a user would (no `mesh_mm`), the
  plate's mesh is 3.7 mm and the hole's peak reads 2.96 (2.4 % under the settled 3.05-3.06). Until 10 Dec 2026 the mesh
  check compared it with a mesh 1.5 times coarser and reported the peak moved only 0.5 %, because gmsh sized the
  elements round a hole by its curvature (12 to a circle) on both meshes. The curvature setting now scales with the
  mesh size (8 to a circle on the coarser mesh, more below the default size), so the check reads 7.4 %, and each
  checked quantity gets a Richardson value from the two meshes (order 2 assumed) with Roache's grid convergence index
  as its band (safety factor 3): here 3.08 ± 16.5 %, which holds the settled 3.05 (re-run 10 Dec 2026 with the
  six-size study above). For a peak at a hole or fillet, still give `mesh_mm` at a quarter of
  the hole's radius or less.
- **Kt is 0.7 % over the 2D handbook value at the mid-plane and 1.3 % under it on the faces.** That is real 3D
  behaviour in a plate of finite thickness (the mid-plane is more constrained), not an error: the handbook value is
  for plane stress.
- The stress at a probe is the nearest node's, so it moves a little with the mesh (the mid-span stress wanders
  ±0.6 %). Put a probe on a node-rich face, or read the trend.
- Not covered: nonlinear material, large deflection, contact with friction, buckling. The tool does none of them and
  says so in its notes.

## flutter_check (Theodorsen strips with sweep and the modified strip analysis, V-g)

| Benchmark | Source | Published | Scotty | Error | Resolution | Runtime | Reproduce |
|---|---|---|---|---|---|---|---|
| Goland wing, clamped, ρ 1.02 kg/m³, `aero: strip`: flutter speed | Goland, J. Appl. Mech. 12, 1945, as re-solved since (e.g. Patil, Hodges & Cesnik): a 2D strip-theory answer | 137 m/s (unverified) | 137.3 m/s, 10.9 Hz | +0.2 % | 21, 61, 181 strips: settled to 0.1 % (the tool uses 61) | 28 s (all cases) | `uv run python evals/validation/flutter.py` |
| same, the default (lifting surface) | not scored: Goland's 137 is strip theory | | 180.4 m/s | | | | |
| AGARD 445.6, 2.5 ft weakened model 4 in air, Mach 0.338 | Yates, NASA TM-100492, 1987, tables I and II (its appendix is NASA TN D-1616, 1963). Confirmed from the NTRS scan | 116.9 m/s, 21.9 Hz | 111.5 m/s, 18.5 Hz | -4.6 %, -15.5 % (2D strips: 95.8 m/s, -18.0 %) | 61 strips; the lattice 40 spanwise x 8 chordwise | | |
| AGARD 445.6, weakened model 3, Mach 0.499 | same | 172.5 m/s, 20.4 Hz | 155.5 m/s, 15.9 Hz | **-9.8 %**, **-22.1 %** (2D strips: -19.7 %) | same | | |
| same model, Mach 0.678 (new) | same | 231.4 m/s, 18.0 Hz | 198.2 m/s, 14.6 Hz | **-14.3 %**, -19.0 % (2D strips: -22.9 %) | | | |
| solid 2.5 ft model 1, Mach 0.451 (new) | same | 154.8 m/s, 30.9 Hz | 146.8 m/s, 23.7 Hz | -5.2 %, **-23.2 %** (2D strips: -18.9 %) | | | |
| solid 2.5 ft model 2, Mach 0.463 (new) | same | 159.4 m/s, 30.6 Hz | 157.2 m/s, 24.2 Hz | -1.4 % (was +0.5 %), -20.9 % (2D strips: -14.9 %) | | | |
| solid 3.75 ft model, Mach 0.496 (new) | same; the panels are geometrically similar | 173.4 m/s, 20.0 Hz | 155.9 m/s, 15.0 Hz | **-10.1 %**, **-25.1 %** (2D strips: -21.8 %) | | | |

Every point table II has in air under Mach 0.7 with a measured frequency; the 1.25 ft model did not flutter and the
rest are transonic (Mach 0.83-1.14), where strip methods miss the dip.

AGARD 445.6 inputs, all from the report: panel span 2.5 ft, root chord 1.833 ft, tip 1.208 ft, 45° quarter-chord
sweep (figure 1); panel mass and the measured first bending and first torsion natural frequencies (f_h,1 and f_t,1,
coupled modes) of each model (table I); Mach, density and measured flutter speed (table II). The elastic axis at 50 % chord is where figure
1's 43.15° elastic-axis sweep puts it. The centre of mass (44.7 % chord) and radius of gyration (0.228 chord) are the
NACA 65A004 section's own, from its ordinates (TM-100492 table I), as the models were homogeneous laminated mahogany.
With EI and GJ fitted to f_h,1 and f_t,1, weakened model 3's beam has its second bending and torsion at 50.9 and
93.7 Hz against the measured 50.7 and 98.5 Hz (table I). The solid models' beams are further off: their second bending
reads 11-12 % high (76.8, 74.5, 45.5 Hz against 67.3, 69.3, 40.9), their second torsion within 1-2 %.

### What changed on 10 Dec 2026 (overnight), and why

1. **A sign slip in the swept-strip terms.** The apparent-mass moment from the bending slope h' is
   πρb³ a V ḣ' tan Λ (from the b a ḧ term; Barmby, Cunningham & Garrick, NACA Rep. 1014; Yates, J. Aircraft 3(1),
   1966, eq. 5); the code had −πρb³ (½ − a) V ḣ' tan Λ, the pitch rate's form. Fixed: on the first two points,
   -18.7 / -20.4 % to -17.3 / -17.8 %, the frequency -4.5 / -12.9 % to +4.8 / -5.8 %. Unswept wings (Goland) do not
   have the term.
2. **Yates's modified strip analysis, by default.** 2D strips give every strip a lift-curve slope of 2π (normal to
   the axis) right up to the tip. Yates's method (NACA RM L57L10, 1958, reviewed in J. Aircraft 3(1), 1966; the same
   method TM-100492's appendix used on this wing) puts each strip's steady lift-curve slope c_lα,n and aerodynamic
   centre a_c,n from lifting-surface theory into Theodorsen's circulatory terms: 2π → c_lα,n, the quarter chord →
   a_c,n, and the downwash point → c_lα,n/2π + a_c,n semichords (its eqs. 4-6). Here they come from a vortex lattice
   on the panel's planform (root on a mirror plane, Prandtl-Glauert by Göthert's stretch at the flutter point's Mach
   number), checked against Helmbold-Diederich's lift slope (AGARD 445.6 incompressible 2.96 against 2.93 per rad;
   at Mach 0.5, 3.11 against 3.04). On AGARD 445.6 c_lα,n runs from 0.60 x 2π at the root to 0.73 at mid-span and
   0.31 near the tip. Over the six points: 2D strips -13.5 to -20.5 %, the modified strip analysis -2.6 to -14.0 %.
   `aero: strip` keeps 2D strips.
3. **One departure from Yates's eq. 5, stated.** His grouping puts the downwash point's arm into the non-circulatory
   pitch-rate moment too. With it, the tip strips (where c_lα,n → 0 and the point moves ahead of the axis) drove
   spurious high-frequency torsion roots: the solid 2.5 ft model "fluttered" at 181 Hz and 57 m/s, and the free-plane
   form found an unstable root at any speed. Yates keeps the non-circulatory terms in their 2D incompressible form
   (same paper, p. 7), so the pumping moment keeps Theodorsen's arm, ½ − a, in both forms. With eq. 5's arm the two
   original points read -4.3 / -7.3 % on speed and -4.8 / -17.2 % on frequency; with the 2D arm, -6.6 / -10.0 % and
   -16.4 / -21.9 %: more conservative, and no spurious roots. The free-plane form now agrees with V-g within 1 % on the
   Goland wing (lifting surface: 178.8 against 180.4 m/s).

### Round 2 (10 Dec 2026, night): the frequency, three candidates tried one at a time

Each was run on all six AGARD 445.6 points, the Goland wing (strip) held at +0.2 %. Mean |error| over the six:

| Candidate (source) | Speed | Frequency | Kept? |
|---|---|---|---|
| Before | 8.5 % (-13.9 to -2.6) | 21.2 % (-25.4 to -16.4) | |
| **The twist rate's terms**: the spanwise flow V sin Λ over a twisting strip acts as a pitch rate, in lift, moment and the downwash Q (Yates, NACA RM L57L10, 1958, eqs. 3-7; Barmby, Cunningham & Garrick, NACA Rep. 1014) | **6.2 %** (-13.0 to +0.5) | **20.1 %** (-24.2 to -14.6) | **yes**: every point's speed and frequency moved closer |
| Compressible C(k), Yates's own form: C = (F_C/F_I)(F_I + iG_I), magnitude only (RM L57L10 p. 15). Jordan's tables (ARC R&M 2932) were not to hand, so F_C came from the circulatory indicial lift's Prandtl-Glauert time scale β²s (Leishman, J. Aircraft 25(10), 1988), with the twist terms | 5.6 % | 20.3 % | no: the frequency did not improve (21.4 % without the twist terms) |
| Compressible C(k) in full, C(k/β²) (Leishman 1988), with the twist terms | 6.4 % | 21.2 % | no: worse at Mach 0.68 (speed -15.2 %, frequency -21.7 %) |
| 3D apparent mass: the noncirculatory terms x 1/E, E the elliptic plate's edge factor at the wing's aspect ratio 3.29 (1/E = 0.875; Jones, NACA Rep. 681, 1940; Lamb's elliptic disc) | 8.9 % | 21.1 % | no: 0.1 point on frequency, speed worse, and it moved Goland to -3.7 %. Yates (p. 11) says the same: the virtual mass is small at these k |

What this says: the frequency error is not in the circulation function or the apparent mass. At the mass ratios here
(17 to 95, on the mean normal chord) the noncirculatory terms barely move the coalescence. The one term that did move it was Yates's own
pumping-moment arm (round 1: -4.8 / -17.2 % on the first two points), which drove spurious tip roots. The next
thing to try is a true unsteady lifting surface (a doublet lattice) at the flutter k, rather than the steady lattice's
c_lα,n put into Theodorsen's strips.

### Round 3 (11 Dec 2026): the frequencies the beam is fitted to, and a doublet lattice

1. **The fit now matches the coupled modes (kept).** `f_bend_Hz` and `f_tors_Hz` come from a tap test or
   stress_and_modes, which give a wing's natural (coupled) modes. The tool fitted EI and GJ to the beam's *uncoupled*
   bending and torsion, so its coupled torsion mode came out 2-2.4 % above the frequency given (AGARD 445.6's centre of
   mass sits 5 % chord ahead of the axis). It now fits the first mostly-bending and first mostly-twisting coupled modes
   (by kinetic energy) to them, and reports those. The case now gives each model's measured first torsion natural
   frequency f_t,1 (table I; TM-100492 p. 3 asks that the measured modal frequencies be used), where it gave f_α, the
   report's own uncoupled torsion, 0.03-0.3 % lower. Every AGARD speed moved down 1.5-2 %: mean |error| 6.2 to 7.6 %,
   the frequency's 20.1 to 21.0 %, and the one point above the measured speed (solid model 2, +0.5 %) is now -1.4 %.
   This is a correctness fix, not a gain in agreement: the old fit's 2 % stiffer torsion had been helping. The fit no
   longer runs a V-g sweep per step, so the case runs in 28 s, not 84 s. Goland (EI and GJ given) is unchanged.
2. **A doublet lattice under the same beam (tried, not adopted).** Albano & Rodden's doublet lattice (AIAA J. 7(2),
   1969; planar, the parabolic numerator, Laschka's series for the kernel's I1 integral as in Rodden, Taylor & McIntosh,
   J. Aircraft 35(5), 1998), the root on a mirror plane, the beam's bending and twist carried onto the boxes. Checked
   against Theodorsen on a wing of semispan 200 chords (its root strip within 2.5 % of Theodorsen in lift and moment at k 0.1-0.3, 0.3 % steady) and settled to
   0.1 % in boxes (20 x 6 to 45 x 12), k samples and modes. `evals/validation/flutter_dlm.py` (40 s):

   | Point | Speed (modified strip / doublet lattice) | Frequency (modified strip / doublet lattice) |
   |---|---|---|
   | weakened 4, M 0.338 | -4.6 / +6.0 % | -15.5 / -0.8 % |
   | weakened 3, M 0.499 | -9.8 / +8.7 % | -22.1 / -3.4 % |
   | weakened 3, M 0.678 | -14.3 / +7.6 % | -19.0 / -0.9 % |
   | solid 1, M 0.451 | -5.2 / +5.6 % | -23.2 / -13.8 % |
   | solid 2, M 0.463 | -1.4 / +10.6 % | -20.9 / -10.3 % |
   | solid 3.75 ft, M 0.496 | -10.1 / +1.9 % | -25.1 / -13.4 % |
   | mean \|error\| | 7.6 / 6.7 % | 21.0 / 7.1 % |

   What it says: **the frequency error was the strips'**. Under a real unsteady lifting surface the weakened wings'
   flutter frequency is within 1-3.4 %; the solid wings' stays 10-14 % low, and those are the beams whose second
   bending reads 11-12 % high (above), so that remainder is the beam's. But the speed then reads **2-11 % high**, on the
   unsafe side, so part of the modified strip analysis's agreement is its low lift cancelling the beam's error (a
   plate's modes have chordwise bending and a root the beam lacks). Not adopted: a flutter speed that reads high is
   the wrong way to be wrong, and the strips' band is measured. With the FE mode shapes TM-100492 tabulates (tables 3
   and 4) in place of the beam, the doublet lattice would test the aerodynamics alone; not done (the tables are a scan).
3. **A bug in `free: true`, fixed.** The free-body form rebuilt each surface's strips without the fit, so a wing given
   by `f_bend_Hz` and `f_tors_Hz` flew on unscaled stiffness: the Goland wing given its own frequencies showed a
   still root growing at 2.2 m/s and no flutter, against 137.9 m/s with EI and GJ given. Both forms now share the fit
   (`evals/test_flutter.py::test_free_fits_given_frequencies`). No validation number moves: the cases give EI and GJ.

### Where it is still off and why

- **The flutter frequency reads 16-25 % low** with the default modified strip analysis. Round 3 shows why: the strips'
  steady lift slopes in Theodorsen's 2D unsteady terms. A doublet lattice brings it within 1-14 % but reads the speed
  2-11 % high with the tool's beam (above), so it is not the default. Read the flutter frequency as a lower bound.
- **Speed 1-14 % low** (mean 7.6 %), on one wing family (six points, three sizes, Mach 0.34-0.68), every point on the
  safe side. No measured unswept case; no structural damping credited (TM-100492 p. 3 suggests 0.02, which would raise
  the speed slightly).
- The beam is the limit now: a plate wing's chordwise bending and its swept root are not in it. On the solid AGARD
  models its second bending reads 11-12 % high from the same first two frequencies.
- Past normal Mach 0.7 neither form has the transonic dip: read the speed high there.

## airflow (OpenFOAM RANS, k-ω SST, snappyHexMesh)

| Benchmark | Source | Published | Scotty (finest) | Error | Mesh and convergence | Runtime | Reproduce |
|---|---|---|---|---|---|---|---|
| Smooth sphere, 100 mm at 20 m/s (Re 1.3e5, subcritical): Cd, fully turbulent (the default) | The standard sphere drag curve, Cd about 0.47 for 1e4 < Re < 2e5 (Achenbach, J. Fluid Mech. 54, 1972; Hoerner, Fluid-Dynamic Drag, 1965) | 0.47 (unverified) | 0.231 (13 Dec) | **-51 %** | 13 Dec, all four levels at 5777655: 40k, 87k, 377k, 2.1M cells: 0.226, 0.225 (the mean over 8 shedding cycles, std 1.7 %), 0.257, 0.231 (steady, spread 0.4 %); y+ 26 coarse, 6 finest. Linux (the nightly, twice): 0.230, 0.231. Before (0.34): 0.180, 0.200, 0.233, 0.250, the finest stopped at its 600-iteration cap with the drag still swinging 5.4 % | 13 Dec: 42 min (8 cores, a busy machine) | `uv run python evals/validation/airflow_sphere.py` |
| same, `transition: true` (k-ω SST-LM, the wall resolved) | same | 0.47 (unverified) | 0.083 | **-82 %** | 62k, 150k, 552k, 2.5M cells: 0.154, 0.083, 0.053, 0.083: **no trend toward 0.47**, each level settled steady (spread 0.1-3 %); y+ 0.5 mean, 0.8 max (12-16 prism layers, all of the surface); laminar separation at 95-105° | fine 45 min (5 cores, a busy machine), coarse 2.4 min | `uv run python evals/validation/airflow_sphere.py transition` |
| 100 mm cube face on at 20 m/s: Cd (from `evals/test_airflow.py`) | Hoerner, Fluid-Dynamic Drag, 1965 | 1.05 (unverified) | 1.043 (coarse mesh) | -0.6 % (was -0.5 %) | one level (coarse) in that test, settled steady; with `meshes: 3`, GCI ±3.4 % (below) | 3.4 min | `uv run pytest -q evals/test_airflow.py -k cube` |

**13 Dec: the golden re-recorded.** The fully turbulent sphere's record (0.250) was 0.34's, whose finest level stopped
at its 600-iteration cap with the drag still swinging 5.4 %; 0.35 changed the wall treatment and the stopping rule
and only the coarse mesh was re-run then. The current code on all four meshes gives 0.231 (steady, spread 0.4 %), and
the nightly on Linux gave 0.230 and 0.231. So the record is now that converged answer. It is further from the
measured 0.47 than the old one (-51 % against -47 %): the old number was closer by not being converged, and the
reason the answer is wrong (below) is the same.

### Grid convergence index (10 Dec 2026, round 2)

The mesh check used to give only the drag's % change from the coarser mesh. It now gives Roache's grid convergence
index and the drag's band (`mesh_check.drag_gci`, `mesh_check.drag_band_N`, and a note), from results the run already
has. The mesh size is h = (1/cells)^(1/3) (Celik et al., J. Fluids Eng. 130, 078001, 2008, eq. 1), because
snappyHexMesh refines the surface and the boxes, not the whole domain evenly.

- **Two meshes (the default).** Safety factor 3 at the formal order 2: linearUpwind momentum and linear gradients.
  k and ω are first-order upwind, but a factor of 3 at order 2 still covers order 1 for refinement ratios up to
  about 2.
- **`meshes: 3`.** This adds a mesh one level coarser still, which is cheap. It uses Celik et al.'s procedure with the
  observed order and a factor of 1.25. If the value oscillates between meshes, or the order lands outside 0.5 to 4,
  the three meshes are not in the asymptotic range. The band then falls back to the two finest meshes, and it says
  why.
- **Unit test:** Celik's table 1, first column. Scotty gives p 1.53, φ_ext 6.1685, e_ext 1.7 % and GCI 2.2 %, as
  published (`evals/test_airflow.py::test_grid_convergence_index`).

| Case | Meshes (cells) | Drag | GCI |
|---|---|---|---|
| Cube, coarse, `meshes: 3` (new run, 1.8 min) | 31,859 / 75,460 / 169,275 | 2.647 / 2.577 / 2.556 N | observed order 4.15, outside 0.5-4, so two meshes: **±3.4 %**, 2.47-2.64 N (Cd 1.043, handbook 1.05) |
| Sphere, fully turbulent (13 Dec, current code) | 87k / 377k / 2.1M | Cd 0.225 / 0.257 / 0.231 | oscillates, so two finest: **±16 %** (0.34's unsettled study read order 1.64, ±5.5 %) |
| Sphere, `transition: true` (recorded) | 150k / 552k / 2.5M | Cd 0.083 / 0.053 / 0.083 | oscillates, so two finest: **±62 %** |

The sphere shows what a GCI is not. Its band is ±16 %, but the drag is 51 % below the measured value. The GCI is
the mesh's share of the error only; the turbulence model's share is separate. The tool's note says so.

### Where it is off and why

- **On a smooth, round body below Re 3e5 it reads the drag about half of what it is, and the transition model does
  not fix it.** The k-ω SST model treats the boundary layer as turbulent from the nose. On a real sphere at this
  Reynolds number the boundary layer is laminar and separates early (near 80° from the nose) into a wide, unsteady
  wake; a turbulent layer holds on to about 120° here and leaves a narrow wake, the supercritical sphere's flow (Cd
  about 0.1-0.2 above Re 4e5). So the default computes the wrong flow regime.
- **With `transition: true` the boundary layer is right and the wake is wrong.** The γ-Reθ model keeps the layer
  laminar (wall shear peaking near 57°, as laminar theory has it) and separates it at 95-105°, but it keeps the
  separated shear layer laminar too (eddy viscosity about 10 ν in the near wake, against about 110 ν fully
  turbulent), so the steady wake closes right behind the ball: the base pressure comes back to Cp +0.25 to +0.36,
  where a real subcritical sphere holds about -0.4. The drag reads a third of fully turbulent's, and the mesh study
  shows no trend toward the measured value. Going on in time (pimpleFoam, from the steady answer, coarse mesh) kept Cd 0.080 for 8 lengths of air with
  no shedding growing, so the unsteady fallback does not rescue it either. The real wake is an unsteady, turbulent
  one fed by the shear layer's own instability: that needs scale-resolving simulation (DES or LES, millions of cells
  for many shedding cycles), not RANS.
- So `transition: true` stays an option, not the default, and no setting of it is suggested for a bluff round body.
  It is untested on streamlined bodies (an airfoil, a fuselage nose), where laminar skin friction is what it is for.
- **The tool now says so itself:** a design with no edge sharper than 30° (the mesher's own feature test) at Re under
  3e5 gets a `smooth_body_low_re` finding: read the drag as a lower bound. The sphere gets it; the cube does not.
- **y+:** the finding fires only outside the wall treatment's range. Spalding's wall function holds from y+ 1 up
  through the log layer (mean y+ up to about 300), so the default sphere's mean y+ 26 raises nothing, rightly. The
  transition model needs every wall cell resolved: over a mean of 2 or a max of 5 is a finding. Until now its
  prism layers failed (they also went on the inlet, outlet and slip sides, and the 14 µm cells failed the mesher's
  determinant check: 0.6 % coverage, y+ 30-43); they now go on the design only, with relaxed extrusion controls,
  and cover all of it.
- **Unsteady wake:** when the steady drag swings over 5 %, the run now goes on in time for 10 lengths of air plus 8
  shedding cycles (St 0.2 on the length) and reports the mean, its peak-to-peak and standard deviation, and how far
  the two halves of the window differ (a finding over 2 %). On a fine mesh that is hours on a laptop.
- Where the edges fix the separation (a cube, a box, a plate, most drone frames and housings) the regime question
  does not arise, and the cube reads within 0.6 %. **Trust airflow for sharp-edged bluff bodies; for smooth round
  bodies (a ball, a canopy, a round fuselage at low Reynolds number) treat its drag as a lower bound** until a tunnel
  or flight test agrees.

## airflow_compressible (SU2 Euler on gmsh tetrahedra)

| Benchmark | Source | Published | Scotty (finest) | Error | Mesh and convergence | Runtime | Reproduce |
|---|---|---|---|---|---|---|---|
| Sphere, 100 mm, Mach 0.5, sea level, through the tool's entry point: stagnation pressure coefficient at the nose | Isentropic, 2/(γM²)((1 + (γ-1)/2 M²)^(γ/(γ-1)) - 1) | 1.0641 | 1.0509 | -1.2 % | 52k, 81k, 139k, 260k cells: 1.024, 1.030, 1.037, 1.051, closing on the exact value | 40 min (two runs, on a shared machine) | `uv run python evals/validation/su2_sphere.py` |
| same: pressure drag coefficient | Zero: inviscid and shock-free (d'Alembert; Mach 0.5 is under the sphere's critical Mach of about 0.57, Kaplan, NACA TN 762, 1940) | 0 | -0.005 | (difference) | 0.013, 0.004, -0.002, -0.005: within ±0.005 of zero from the second level | | |
| NACA 0012, Mach 0.5, 2°, inviscid: CL | 1st International Workshop on High-Order CFD Methods, case C1.2, adaptive hp reference (Balan, May & Woopen, RWTH Aachen; confirmed from the workshop's PDF) | 0.2864 | 0.2756 (Linux 0.2928) | -3.8 % (Linux +2.2 %) | 10k, 37k, 144k, 291k cells: 0.2753, 0.2758, 0.2896, 0.2756: **no trend**; at 144k cells with the reference's 1000-chord far field instead of 100, 0.2960 | 49 min (all NACA runs; the finest subsonic level alone 26 min) | `uv run python evals/validation/su2_naca0012.py` |
| same: CD | same (4.7e-6, nothing) | 0.0000 | 0.00007 | (difference) | -0.0001 to +0.0001 at every level | | |
| NACA 0012, Mach 0.8, 1.25°, inviscid: CL | same | 0.3529 | 0.3823 | **+8.3 %** | 10k, 37k, 144k cells: 0.3865, 0.3617, 0.3823: **no trend**; at 144k cells and 1000 chords, 0.3636 | | |
| same: CD (wave drag) | same | 0.02275 | 0.02422 | +6.5 % | 0.02315, 0.02276, 0.02422; at 1000 chords, 0.02312 | | |

The NACA 0012 runs use the SU2 settings the tool writes (`su2.config`, `su2.solve`) on a 2D gmsh mesh the script
builds, because the tool's entry point meshes 3D bodies only. The airfoil has the workshop's closed trailing edge.

### Where it is off and why

- **The stagnation pressure converges cleanly** toward the exact value (-1.2 % at 260k cells), and the pressure drag
  of a shock-free body is within ±0.005 of zero: the compressible solver and the tool's settings are right in the
  smooth parts of the flow. The tool's own findings flagged every sphere run "not settled" and "mesh unsettled":
  the drag it measures there is near zero, so its relative changes are large, which is a false alarm in this case.
- **On the airfoil, lift scatters by ±4-8 % from mesh to mesh with no trend**, subsonic and transonic, and the same
  mesh size with a 1000-chord far field moves it by 2-5 %. Each run converged (density residual down 7-8 orders, lift
  steady to four figures), so this is discretisation, not iteration: second-order Roe without a limiter on
  unstructured triangles is sensitive to the trailing edge (which fixes the circulation) and to the far field's
  distance (a 100-chord circle without a vortex correction). The transonic wave drag is within 2-7 % at every level.
  So: use airflow_compressible for drag rise, shocks and pressure peaks, which it gets; **do not take its lift to
  better than about ±8 %** until a structured or adapted airfoil mesh is offered.
- Euler has no viscosity: the tool adds a flat-plate friction estimate and says so. Separated drag behind blunt parts
  is out of its reach (airflow has it).
- ONERA M6 (the standard 3D transonic wing) was not run: see [Not yet validated](#not-yet-validated).

## rotor_hover (blade-element momentum on NeuralFoil polars; BPM broadband noise)

Re-run 10 Dec 2026 (overnight) with rotation's stall delay (Du & Selig, AIAA 98-0021, 1998) on the inner blade, the
DA4002's own airfoil (SDA1075, from its designers' paper, Deters, Ananda & Selig, AIAA 2014-2151, appendix A: it had
been run as a Clark-Y) and three more measured props with the same section. Swirl, Prandtl's tip and hub losses,
Prandtl-Glauert on each element's lift and NeuralFoil's profile drag x 1.6 (fitted to the APC 10x5's three powers
earlier on 10 Dec, so its CP row is a calibration) are as before. Re is at 75 % radius.

| Benchmark | Source | Published | Scotty | Error | Resolution | Runtime | Reproduce |
|---|---|---|---|---|---|---|---|
| APC Thin Electric 10x5, static, 3093 / 5025 / 6708 rpm (Re 33k-73k): CT | UIUC Propeller Data Site (Brandt & Selig, AIAA 2011-1255), apce_10x5 geometry and static_pg0819; airfoil not published, Clark-Y assumed | 0.0937 / 0.0964 / 0.0994 | | -5.1 / +0.3 / +0.1 % (was -9.3 / -3.3 / -3.0 %) | the measured stations, the model's own elements | 20 s (all, busy machine) | `uv run python evals/validation/rotor_hover.py` |
| same: CP (the drag factor is fitted to these) | same | 0.0371 / 0.0369 / 0.0379 | | +7.3 / +1.9 / -2.6 % (was +4.6 / -0.5 / -4.8 %) | | | |
| DA4002 5x3.75 (printed, SDA1075), 3060 / 4967 / 6913 rpm (Re 11k / 19k / 26k): CT | UIUC, volume 2, da4002_5x3.75 geometry and static_1121md | 0.1225 / 0.1248 / 0.1296 | | **-21.1** / -9.2 / -1.6 % (was -23.4 / -15.9 / -9.0 % as a Clark-Y) | | | |
| same: CP | same | 0.0934 / 0.0905 / 0.0893 | | -0.3 / -0.7 / -4.8 % (was -2.4 / -4.3 / -8.0 %) | | | |
| DA4002 9x6.75, 2053 / 3940 / 5943 rpm (Re 25k-72k): CT / CP, new | UIUC volume 2, da4002_9x6.75 geometry and static_1107rd | CT 0.1290 / 0.1349 / 0.1405 | | CT -4.6 / +1.5 / +0.8 %; CP -6.0 / -8.7 / -9.6 % | | | |
| DA4022 5x3.75 (c/R 0.23), 2953 / 4923 / 6920 rpm (Re 14k-33k): CT / CP, new | UIUC volume 2, da4022_5x3.75 geometry and static_0642rb | CT 0.1510 / 0.1481 / 0.1518 | | CT -13.7 / +5.5 / **+11.5 %**; CP **+18.4 / +18.9 / +18.5 %** | | | |
| DA4022 9x6.75, 1953 / 3950 / 5940 rpm (Re 30k-93k): CT / CP, new | UIUC volume 2, da4022_9x6.75 geometry and static_0767rd | CT 0.1461 / 0.1496 / 0.1567 | | CT +7.5 / **+12.2** / +9.7 %; CP **+19.9 / +18.8 / +11.7 %** | | | |
| BPM airfoil self-noise, figures 12a (tripped), 45a and 54a (untripped): largest deviation over each figure's 1/3-octave points | Brooks, Pope & Marcolini, NASA RP-1218, 1989, as digitized in AcousticAnalogies.jl's test data | measured spectra | 0.52, 0.95, 0.94 dB | | | | |

### What changed and why

- **The DA4002 had the wrong airfoil.** Its designers' paper gives SDA1075 (12 %, thick trailing edge) on the whole
  blade, with coordinates; the case ran a Clark-Y. The right section alone made thrust 3-4 % lower: the input was
  wrong, the model was not tuned to it. `rotor_hover` now takes an airfoil's own coordinates.
- **Stall delay.** The inner elements of these props sit at 15-30° and stall in 2D polars; on a rotating blade the
  boundary layer is pumped outward and the section holds lift well past 2D stall. Two published corrections were
  tried, neither fitted: Snel, Houwink & Bosschers (ECN-C--93-052, 1994), CL + 3 (c/r)² (CL_lin - CL), and Du & Selig
  (AIAA 98-0021, 1998), whose factor also falls off with r/R (in hover Λ = 1, a = b = d = 1). Over the 12 points
  above Re 20,000 on all five props, thrust's mean |error| was 6.8 % with no correction, 6.8 % with Snel's (worst
  15.8 %) and 5.0 % with Du & Selig's (worst 12.2 %). Du & Selig's is in the tool. Choosing between two published models
  on these five props is a choice made on data, and is stated as one; the profile drag factor was not touched.

### Where it is still off and why

- **The wide-bladed DA4022 (c/R 0.23) reads 6-12 % high on thrust and 12-20 % high on power**, at every Re; the
  narrow-bladed APC and DA4002 (c/R 0.18) are within 5 % on thrust above Re 20,000. Without stall delay the DA4022's
  thrust is within 8 %, so the correction overshoots on wide blades; its power is 7-15 % high even without it, so the
  drag factor (1.6, fitted to the APC) is too much for these printed blades while the DA4002's power reads 5-10 % low
  with the same factor. One factor cannot serve all; the honest band is thrust -5 to +12 %, power -10 to +20 %.
  **Tried on 10 Dec (round 2) and dropped: Du & Selig's drag-side correction**, alongside their lift correction (AIAA
  98-0021: CD = CD_2D - f_d (CD_2D - CD_0), with f_d's exponent R/(2r), hovering so Λ = 1, a = b = d = 1). Over the
  15 points, mean |error| on thrust went 6.96 to 7.00 % and on power 9.87 to 9.81 %. The DA4022's power fell 2-4
  points (5 in: +18.4 / +18.9 / +18.5 % to +14.7 / +15.8 / +16.0 %). But the DA4002 9 in's power, already low, fell
  as far (-6.0 / -8.7 / -9.6 % to -8.7 / -10.9 / -11.6 %), and the DA4022's thrust rose about 1 point. With the drag
  factor refitted to the APC (1.64, the calibration the factor already has), the two means were 7.00 % and 9.86 %.
  So it is no better overall and is not in. What the DA4022 needs is a better 2D drag for wide printed blades, not a
  rotational correction.
- **Tried on 11 Dec and dropped (round 3):**
  - Du & Selig's stall delay with their own potential lift, C_l,p = 2π(α − α0) (AIAA 98-0021), where the tool uses
    the polar's own slope from 0 to 4°. Thrust's mean |error| over the 15 points went 6.96 to 6.14 %, all of it under
    Re 20,000 (DA4002 5 in at Re 11,000: -21.1 to -12.7 %; DA4022 5 in at 2953 rpm: -13.7 to -8.3 %). Above Re 20,000
    it went 5.04 to 5.32 % and power 9.87 to 10.13 %, so it is not in.
  - No drag factor at all (NeuralFoil's drag as it is), to see what the factor hides: the DA4022's power comes within
    -4.9 to +8.6 %, the DA4002's falls to 18-23 % low and the APC's to 8-11 % low. The two DA props share the airfoil,
    the pitch and the twist; only the chord differs ("the geometry of the DA4022 is the same as the DA4002 with only
    the c/R at 0.23", Deters, Ananda & Selig, AIAA 2014-2151). So the 25-point power gap between them comes with the
    chord, not the section's drag: BEMT on 2D polars has no term for a blade that wide (c/r 0.6-0.8 inboard, where 2D
    polars and the stall delay both strain). That is a limit of the method, and the band says so.
- **Under Re 20,000 at 75 % radius thrust reads 9-21 % low** (the 5 in props at 3000-5000 rpm). The polars come from
  an XFOIL-trained net and XFOIL's laminar-bubble model is weak there; the polar table's floor is Re 10,000. The tool
  now says so in its notes and its uncertainty band.
- Hub loss changed the answer by under 0.2 %; Prandtl-Glauert added about 1 % to thrust at these tip Mach numbers
  (0.12-0.26).
- The noise model matches the measured airfoil spectra within 1 dB. It is an isolated rotor's noise: tones from an arm,
  a duct or another rotor, often louder on a small drone, are not modelled.
- Next: polars below Re 20,000 from measured low-Re airfoil data, and a measured case for the wide-root limit's
  edge (no measured prop sits between 0.82 and 0.97 of the local radius).

### 13 Dec 2026: every UIUC prop with a measured geometry (96), and the one limit it shows

Data: J.B. Brandt, R.W. Deters, G.K. Ananda, O.D. Dantsker and M.S. Selig, UIUC Propeller Database, Vols 1-4,
University of Illinois at Urbana-Champaign, Department of Aerospace Engineering, retrieved 13 Dec 2026 from
https://m-selig.ae.illinois.edu/props/propDB.html. Volume 1 (Brandt & Selig, AIAA 2011-1255): all 77 props with a
`<name>_geom.txt` and a static run (APC Thin Electric, Slow Flyer, Sport and 29FF; Graupner CAM, CAM Slim, Super Nylon;
GWS Direct Drive and Slow Flyer; Kyosho; Master Airscrew, Electric, G/F and Scimitar); sections not published, Clark-Y
assumed. Volume 2 (Deters, Ananda & Selig, AIAA 2014-2151): the 19 printed DA4002 (8 pitches, P/D 0.32-0.99, 5 and
9 in), DA4022 (c/R 0.23, 2-4 blades) and DA4052 (tapered, 2-4 blades) configurations, all SDA1075. Each prop runs from
its measured chord and twist at the lowest, middle and highest rpm of its `<name>_static_<run>.txt`. Volumes 3 and 4
have no geometry files; NR640 is left out (its thickness distribution is not in the files). 35 of the 96 are embedded
in `evals/validation/uiuc_props.json` (all 19 volume-2 configurations, 16 volume-1 props, file names in each entry),
so the case runs offline; `--all` fetches the rest.

Mean / mean |error| / worst, percent, at Re over 20,000 at 75 % radius (255 points; the method as shipped, stall
delay Du & Selig, profile drag x 1.6 fitted to the APC 10x5 on 10 Dec):

| Group | Points (props) | CT | CP |
|---|---|---|---|
| DA4002, P/D 0.32-0.53 | 7 (4) | +5.5 / 5.5 / +12.7 | +8.5 / 10.7 / +24.8 |
| DA4002, P/D 0.75 | 3 (2) | +1.0 / 1.0 / +1.4 | -9.2 / 9.2 / -9.6 |
| DA4002, P/D 0.98-0.99 | 3 (2) | -4.4 / 4.4 / -8.4 | -12.6 / 12.6 / -14.3 |
| DA4022 (c/R 0.23), 2-4 blades | 14 (6) | +6.3 / 8.0 / +13.3 | **+17.8 / 17.8 / +29.9** |
| Section known, all but the flagged | 27 (14) | +4.3 / 6.2 / +13.3 | +9.0 / 14.4 / +29.9 |
| Section assumed (volume 1), all but the flagged | 228 (76) | -0.2 / 8.0 / +37.2 | -1.6 / 9.9 / -33.3 |
| **Flagged: chord over 0.85 x local radius at 25-60 % R** | 10 (6) | **+26.5 / 26.5 / +49.0** | **+35.9 / 35.9 / +52.3** |
| Under Re 20,000 (all but the flagged) | 15 | **-13.3 / 13.3 / -23.7** | |

Over the 255 unflagged points, 68 % are within 9.3 % on thrust and 12.3 % on power, 90 % within 15.2 % and 20.7 %.
By Re (unflagged): 20-35k CT -2.2 % CP +6.7 % (72 points); 35-60k +2.5 / +0.3 % (74); over 60k +0.4 / -5.7 % (109).
By P/D: under 0.55 CT -2.2 % CP -0.5 % (70); 0.55-0.8 +1.5 / +1.3 % (152); over 0.8 -0.3 / **-8.5 %** (33). By
volume-1 family the means run from CT -16 % / CP -16 % (APC Slow Flyer, whose unpublished section is evidently far
from Clark-Y) to +11 / +12 % (Master Airscrew): the assumed section is most of the bought props' scatter.

**The limit found: blades wide inboard.** Error against the widest chord / local radius between 25 and 60 % radius,
props' mean at Re over 20,000: 0.4-0.5 (1 prop) CT -4 % CP -10 %; 0.5-0.6 (23) +2 / -3 %; 0.6-0.7 (47) -1 / -2 %;
0.7-0.85 (19) +3 / +9 %; over 0.85 (6) +26 / +36 %. The six are the DA4052 5 and 9 in with 2, 3 and 4 blades (c/r 1.15,
chord 1.0-1.1 of the radius from 24 to 33 % R) and Graupner's CAM Slim 9x5 (0.97), a different maker and process, so it
is the planform, not the DA4052's print. On the 9 in DA4052 the error grows with blade count (2 blades +29 % thrust,
3 blades +44 %), while the DA4022 at 0.74 shows none (+6 / +5 / +6 % with 2 / 3 / 4). Strip theory treats each
element as a 2D section in its own inflow; at c/r near 1 the section's chord spans as much radius as it sits at, the
spanwise flow and the rotational augmentation are three-dimensional, and the stall delay's (c/r)-driven boost runs
past anything it was fitted on. No published correction for this was found that would not be a fit to these six.
The tool now says so: `rotor_hover` notes when the chord passes 0.85 of the local radius between 25 and 60 % R
(`WIDE` in rotor.py; the measured props fall at 0.82 and under, or 0.97 and over, so the edge is not pinned closer),
with the measured bias, and the propeller model caps its chord there (models.md).

**Tried and dropped (nothing improved the held-out props; the method is unchanged):**

| Change | Why it was a candidate | Result |
|---|---|---|
| Viterna-Corrigan post-stall past the polar table's 20° (CD_max 1.25) | inner elements of high-pitch props pass 20° | volume 1 CT mean \|error\| 8.1 to 8.1 %, CP 10.1 to 10.0 %; P/D over 0.8 power -8.1 to -7.7 %: the inner blade carries too little to matter |
| No stall delay | the DA props read high | DA4002 P/D 0.98 thrust -23 % and P/D 0.75 -10 %: stall delay is needed there |
| Corrigan-Schillings stall delay (a shift in α) | another published model | DA set thrust +14.1 % mean (Du & Selig +10.2 %), power +18.7 % (+16.0 %) |
| Chaviaropoulos-Hansen (lift and drag) | another published model | DA thrust +12.9 %, power +28.1 % |
| Du & Selig anchored at the section's own stall point | the reference line choice | DA (unflagged) thrust -0.3 % mean, 6.4 % \|error\| (shipped +4.9 %, 6.2 %); volume 1 8.7 % (8.1 %) |
| An induced-power factor with, or instead of, the drag factor (fitted on APC E + Sport, held out: other volume-1 families, 165 points, and DA4002 + DA4022, 27) | power's split between induced and profile parts | held-out power \|error\| 10.2 and 13.2 % (k = 1.15, drag x 1.52), against 7.1 and 8.8 % shipped; the two-factor fit is not identifiable (DA4002 wants drag x 1.81, DA4022 x 0.66 with k 1.17) |
| An additive drag increment instead of the multiplier, same fit and hold-out | a roughness-like offset | held-out 10.8 and 14.6 % (cd + 0.040), 8.6 and 11.5 % (x 1.51 + 0.013): worse |

A drag-only least-squares fit over all 231 volume-1 points gives 1.64, against the 1.6 fitted to one prop: the
factor holds across 77 props in the mean. These figures are from a scratch harness calling rotor.py's `bemt()` with
the same polars; the table above is from the tool itself.

**Still off, and why:** power reads high under Re 35,000 (+7 %) and low over 60,000 (-6 %), and low at high pitch
(P/D over 0.8: -8.5 %): one drag factor across Reynolds numbers, and polars (XFOIL-trained) whose laminar-bubble drag
at low Re is weak. The printed DA4022's power is 18 % high with the same section and pitch as the DA4002, which is
within 9 % on power: the chord is the only difference (Deters, Ananda & Selig), so it is the wide-chord limit
starting below the flag, not the drag. With an unpublished section (any bought prop) the section moves the answer as
much as the method: give `rotor_hover` the section's coordinates when you have them. For context, published RANS on
two of these props (APC 14x12E and 19x12E, Fluent k-ω, "Analyzing UAV Propeller Performance at Various Advance
Ratios Using Wind Tunnel Testing and CFD", 2026, from Scotty's learning store) differed from UIUC's static CT by
10.1-10.8 % and CP by 1-17 %: the method's 8 % on thrust is in the band 3D CFD reaches on the same data.

Tests: `evals/test_rotor.py` runs three of these (DA4002 9x8.95, DA4022 9x6.75 4-blade, DA4052 9x6.75) at their two
rpm over Re 20,000 with each band the error seen widened by 3 points, and checks the flag fires only on the DA4052;
`evals/validation/rotor_hover_uiuc.py` (47 s, nightly golden) reruns all 35 embedded props. Reproduce:
`uv run python evals/validation/rotor_hover_uiuc.py` (the 35, writes results/rotor_hover_uiuc.json), or with
`--all --cache <dir>` for all 96 (about 15 minutes, prints the table, saves nothing).

## ducted_rotor (DuctAPE)

| Benchmark | Source | Published | Scotty | Error | Resolution | Runtime | Reproduce |
|---|---|---|---|---|---|---|---|
| DuctAPE's example duct and hub with made-up 3-blade rotor at 1500 g: the blades' share of the thrust | Ideal momentum theory for a ducted rotor, 1/(2σ), σ = exit area / disc area = 1.069 (e.g. Pereira, PhD thesis, Univ. of Maryland, 2008: not re-checked) | 0.468 | 0.469 | +0.3 % | DuctAPE's default panels | 1 min | `uv run python evals/validation/ducted_rotor.py` |
| same: power against the same blades open | ideal 1/√(2σ) | 0.684 | 0.582 (was 0.605, then 0.555) | (not scored) | | | |

### Where it is off and why

- This is a check against ideal theory only: no measured hover data comes with a public duct geometry. The power
  ratio reads below the ideal because a real open rotor loses more at its tips than the ideal one, so the duct saves
  more; it is not scored. The tip gap is taken as zero, which flatters a real duct. Validation against a measured
  ducted fan is still to do.
- **Fixed 13 Dec: the two sides of the power ratio had different blades.** rotor_hover's changes of 10 Dec (profile
  drag x 1.6, rotation's stall delay) went into the open rotor the duct is compared with, but not into the blade
  tables DuctAPE gets, so from then on the open rotor carried 1.6 times the profile drag of the same blades in the
  duct and the ratio read the duct's saving too large: 0.555 (open rotor 192.0 W against 106.5 W ducted). Found by
  running the case at each of the 10 Dec commits (before them 0.605; with the drag factor 0.534; with the stall delay
  0.555). DuctAPE now gets the same blades, each station's lift with the stall delay at its own c/r and r/R and its
  drag x 1.6: the ducted rotor takes 111.8 W, the ratio is **0.582**, and the blades' share of the thrust moved
  0.470 to 0.469. Prandtl-Glauert stays on the open side only (about 1 % at these tip speeds).

## rotor_dynamics (ROSS, about 40 Timoshenko beam elements)

| Benchmark | Source | Published | Scotty | Error | Resolution | Runtime | Reproduce |
|---|---|---|---|---|---|---|---|
| Jeffcott rotor, 10 kg disc on a massless 20 x 500 mm shaft: critical speed | √(48EI/L³/m) | 2374.4 rpm | 2370 rpm | -0.2 % | about 40 elements (fixed by the tool) | 106 s (all) | `uv run python evals/validation/rotor_dynamics.py` |
| same: G2.5 unbalance response at 1800 rpm | e r²/(1 - r²), ISO 1940 G2.5 | 17.92 µm | 18.07 µm | +0.8 % | | | |
| Uniform 20 x 400 mm steel shaft, pinned: first bending | Euler-Bernoulli, (π/L)²√(EI/ρA) | 250.85 Hz | 250.1 Hz | -0.3 % | | | |
| Friswell et al., Dynamics of Rotating Machines (Cambridge, 2010), Example 5.9.5: first two natural frequencies at rest | ROSS's user guide, which builds the example and documents its values | 834.32 / 2890.66 rpm (unverified against the book) | 834.6 / 2890.8 rpm | +0.03 / 0.00 % | | | |

### Where it is off and why

- Within 1 % everywhere. The pinned shaft reads 0.3 % low because ROSS's Timoshenko beam includes shear and rotary
  inertia, which Euler-Bernoulli leaves out. Bearing stiffness is the input that decides a real rotor's criticals; the
  tool's `type: ball` estimate (2e7 N/m) is an estimate, not validated here.
- The element count is fixed by the tool, so no mesh study is offered; at about 40 elements on these shafts the modes
  that matter are converged (Friswell's agree to 0.03 %).

## turbojet_cycle (pyCycle, Cantera)

| Benchmark | Source | Published | Scotty | Error | Resolution | Runtime | Reproduce |
|---|---|---|---|---|---|---|---|
| pyCycle's simple turbojet, design point (11,800 lbf, PR 13.5, T4 2370 R): airflow, fuel-air ratio, turbine PR, TSFC, T3 | pyCycle's own regression values, example_cycles/tests/benchmark_simple_turbojet.py (confirmed from GitHub). pyCycle was checked against NPSS by its authors (Hendricks & Gray, Aerospace 6, 2019: not re-checked here) | e.g. TSFC 0.7985165 lbm/h/lbf | 0.79852 | all five within 0.005 % | a cycle model: no mesh | 9 s | `uv run python evals/validation/turbojet.py` |
| same, off design at 11,000 lbf: airflow, rpm, fuel-air ratio, TSFC | same | e.g. rpm 7943.93 | 7944 | all four within 0.002 % | | | |
| Cantera's equilibrium combustor exit against the cycle's T4 | internal consistency | 0 % | -1.4 % | | | | |

### Where it is off and why

- This shows Scotty drives pyCycle correctly; it is code against code, not against a running engine. A small hobby
  turbojet's real compressor and turbine maps differ from pyCycle's generic NASA maps, so off-design numbers (and the
  points the tool flags as off the map at low power) need the engine's own test data. No public small-turbojet dataset
  with its maps was found; that is the next case.

## rocket_combustion (Cantera equilibrium on NASA's thermodynamic data)

New 14 Dec 2026. The chamber burns at constant enthalpy and pressure, the nozzle expands at constant entropy
(shifting equilibrium, and frozen at the chamber's composition), and the throat is where the mass flux peaks: the
method of NASA's CEA code (NASA RP-1311), solved by Cantera on its nasa_gas.yaml, the NASA Glenn coefficients.

| Benchmark | Source | Published | Scotty | Error | Resolution | Runtime | Reproduce |
|---|---|---|---|---|---|---|---|
| Nine propellant pairs in vacuum: liquid oxygen with liquid hydrogen (O/F 6, 70 bar, area ratio 40), methane (3.4, 50 bar, 20), RP-1 (2.6, 68.9 bar, 20), ethanol (1.5, 20 bar, 8) and propane (2.8, 30 bar, 15); nitrous oxide with HTPB (7, 30 bar, 5) and ethanol (4.5, 20 bar, 5); 90 % peroxide with RP-1 (7, 30 bar, 10); gaseous oxygen and methane (3, 10 bar, 4). Nine quantities each | NASA's CEA code, run here through RocketCEA 1.2.3 on 14 Dec 2026 at the same inputs (confirmed: the values are that run's output) | e.g. oxygen and methane: 3506.2 K, c* 1833.2 m/s, vacuum Isp 353.10 s shifting and 330.57 s frozen | 3509.6 K, 1833.8 m/s, 353.20 s, 330.72 s | chamber temperature +0.03 to +0.13 %; c* +0.01 to +0.05 %; Isp shifting +0.01 to +0.04 %, frozen +0.03 to +0.05 %; molecular weight within 0.05 %; equilibrium gamma within 0.02 %; throat temperature within 0.14 %; exit temperature -0.13 to +0.09 %; pc / pe within 0.19 % | an equilibrium model: no mesh | 5 s (all nine) | `uv run python evals/validation/rocket.py` |
| Five mixtures that make soot, 20 bar, area ratio 5: liquid oxygen with RP-1 (O/F 0.8 and 0.4), methane (0.8) and ethanol (0.3); nitrous oxide with HTPB (1.5). Nine quantities each | The same CEA run (confirmed) | e.g. oxygen and RP-1 at 0.8: 1366.0 K, c* 1303.7 m/s, solid carbon 14.36 % of the mass in the chamber and 21.97 % at the exit | 1364.9 K, 1303.4 m/s, 14.38 %, 21.98 % | temperatures -0.10 to +0.05 %; c* and Isp within 0.02 %; pc / pe within 0.06 %; solid carbon 0.00 to +0.08 % of the mass (up to +0.9 % of its own value) | no mesh | 28 s (all five) | the same |

### Where it is off and why

- The chamber is 1 to 5 K hotter than CEA's in every case. The likely cause is the thermodynamic data: RocketCEA
  carries an older NASA table than Cantera's, and the mole fraction of OH differs most (0.0427 against CEA's 0.0447
  for oxygen and hydrogen). Not confirmed by swapping the tables.
- The CEA rows are code against code: they show the equilibrium and the expansion are solved correctly, not that an
  engine delivers them. A fired engine loses to incomplete mixing and burning, the boundary layer, divergence and
  finite reaction rates in the nozzle; cstar_eff and cf_eff are left at 1.0 unless given.
- One fired engine: the RL10A-3-3A delivers 440.3 s in vacuum at O/F 5.26, 482 psia and area ratio 61 (NASA TM-107318,
  1997, table 2.5.1: NASA's engine model, which it matched to Pratt & Whitney's data, not a raw test reading). The ideal
  here is 461.4 s shifting and 441.9 s frozen, so it delivers 95.4 % of the upper bound. A small engine loses more.
- Solid carbon (soot) is counted since later on 14 Dec 2026; the first version left it out. It is the equilibrium
  amount, moving at the gas's speed and temperature. Real flames this rich, a kerosene gas generator's above all, burn
  well short of equilibrium, so the tool flags them and a hot-fire test's numbers should be used. The molecular
  weight is the whole mass over the gas's moles; CEA's printed MW counts the solid's moles too, so it reads lower.
- Solid propellants, metals and hydrazines are not in its table.
- The exit pressure under 0.4 x ambient that it flags as separation in a bell nozzle is a rule of thumb (est), not
  checked against a test.

## plug_nozzle (Angelino's contour, ideal thrust with altitude)

New 14 Dec 2026. A plug (aerospike) nozzle's contour by Angelino's approximate method, and its thrust from momentum: an
ideal nozzle matched to the ambient pressure down to the design point, the design nozzle's beyond it, less what a cut
tip carried.

| Benchmark | Source | Published | Scotty | Error | Resolution | Runtime | Reproduce |
|---|---|---|---|---|---|---|---|
| Two plugs designed for gamma 1.266 and pressure ratio 16.5 (lip radius 6.53 and 6.13 cm) | Berrier & Mercer, NASA TN D-3852, 1967 (NTRS 19670009635): its printed coordinates (confirmed) | exit Mach 2.456, area ratio 2.940, throat turned 43.817°; 14 points each; lengths 14.48 and 13.35 cm | 2.456, 2.940, 43.606°; 14.65 and 13.75 cm | angle -0.5 %; length +1.2 and +3.0 %; the radius is up to 3.4 and 3.7 % of the lip's too large | closed form | 0.1 s | `uv run python evals/validation/plug.py` |
| The DemoP1 plug: gamma 1.206, area ratio 5, pc/pa 3.21 to 90 | Aerospace 13 (1) 12, 2026, doi 10.3390/aerospace13010012, table 5 (confirmed) | its theory's thrust coefficient, 0.95 to 1.59, and its CFD's loss from it, 2.3 to 3.0 % | 0.945 to 1.587 | against the theory -0.55 to +0.32 %; against the CFD +2.2 to +3.3 % | closed form | 0.1 s | the same |
| The standard atmosphere at 5, 11, 20 and 32 km | US Standard Atmosphere 1976 (unverified: from the standard's widely printed table) | 0.5402 to 0.00868 bar | the same | 0.00 % | closed form | 0 s | the same |

### Where it is off and why

- The plug is slightly fat in its middle. Angelino's method treats each Mach line from the lip as straight and the flow
  as if plane; the true annular flow curves them. A method-of-characteristics contour would close it.
- The theory row is close because it is the same theory: it checks the sums. The CFD row is what friction and real flow
  take off; put 0.95 to 0.98 in cf_eff.
- No plug was fired against it, and it is for still air. NASA's plugs lost thrust in an airstream around Mach 0.7 to 1
  (TN D-3852, figure 13: at a jet pressure ratio of 4, 0.95 of ideal at Mach 0.5 and about 0.86 at Mach 0.9), which this
  leaves out.
- A cut plug's base is taken at the ambient pressure, or the design exit pressure above the design altitude. Measured
  closed-wake bases often sit higher, so the loss from cutting is on the high side.

## rocket_cooling (Bartz, and real-fluid channels)

New 14 Dec 2026. The gas side is Bartz's closed-form equation with the flame from rocket_combustion; the coolant side is
Jackson's correlation for fluids over their critical pressure (equations 4 and 5 of DOE/NETL-2021/2842) with the ribs as
fins, marched along the wall on CoolProp's fluids.

| Benchmark | Source | Published | Scotty | Error | Resolution | Runtime | Reproduce |
|---|---|---|---|---|---|---|---|
| Throat heat flux, an annular throat (66 mm bore, 53.3 mm centerbody), oxygen and hydrogen at O/F 6, 41.4 bar | Quentmeyer 1977 (NTRS 19770024295); Carlile & Quentmeyer, NASA TM-105679, 1992 (confirmed; the 1992 report prints 97.1 MW/m² beside the same 33 Btu/in²s, which is 54) | 54 MW/m² | 49.5 MW/m² | -8.4 % | 150 cells | 2 s | `uv run python evals/validation/cooling.py` |
| Throat heat flux and coefficient, a 109.2 mm round throat, the same propellants, 21.1 and 42.6 bar | Quentmeyer, Schacht & Jones, NASA TN D-6638, 1972 (NTRS 19720009286), read off figure 16, about 5 % | 16.5 and 31.5 MW/m²; 7,500 and 13,900 W/m²K | 18.2 and 32.1; 7,740 and 13,590 | +10.6 and +2.0 %; +3.2 and -2.2 % | 150 cells | 2 s | the same |
| Hot-gas wall, liquid hydrogen in 72 channels 1.70 mm wide and 1.27 high, 0.841 kg/s | TM-105679 (confirmed) | 765 K | 808 K (790 to 890) | **+6 %** (+3 to +16 %) | 150 cells | 2 s | the same |
| The same, 100 channels 1.02 wide and 1.52 high, at 0.909, 0.841 and 0.773 kg/s | TM-105679, read off figure 12 | 700, 727, 753 K | 647, 659, 677 K | -7.6, -9.3, -10.1 % (-6 to -11 %) | 150 cells | 5 s | the same |
| The same, 400 channels 0.254 wide and 1.27 high at the throat, 0.714 kg/s | TM-105679, read off figure 12 | 492 K | 407 K | **-17 %** (-17 to -20 %) | 150 cells | 5 s | the same |
| Hot-gas wall at four places, liquid methane at 78 bar and 139 K in channels 1.2 x 2.0, 0.8 x 2.8, 0.5 x 4.6 and 0.3 x 9.0 mm, 12.5 to 14.9 MW/m² as measured | Haemisch, Suslov & Oschwald, Trans. JSASS Aerospace Tech. Japan 19 (1), 2021, doi 10.2322/tastj.19.96, open access; walls read off figure 9, about 5 K | 329 to 484 K | | mean +34, +19, +17 and +5 % by shape; **+4 to +49 %** in all | 81 cells | 3 s | the same |
| The same chamber with hydrogen at 155 bar and 65 K, 16.4 to 25.2 MW/m² | the same, figure 8 | 314 to 368 K | | mean +10, -2, -4 and -20 % by shape; **-21 to +15 %** in all | 81 cells | 3 s | the same |

### Where it is off and why

- **The coolant's inlet pressure was not printed.** 95 bar is assumed; the bracket is 83 and 110 bar. The 400-channel
  cylinder's channels away from the throat had no printed width either, and were given the same total width.
- **Methane walls read hot, hydrogen walls in many narrow channels read cold.** The wall here is one layer with fins and
  one coolant temperature a section; in a channel 30 times taller than wide the hydrogen by the hot wall is much warmer
  than the rest, which this misses (-20 %). **Keep the wall's margin above that error:** an estimate under the limit by
  less than about 20 % is not a pass.
- Six published correlations were run on DLR's 30 points before one was taken. Mean errors, methane then hydrogen: Jackson
  +19 and -4 %; NASA's property-averaged one (TN D-7207), made on hydrogen, +58 and -3 %; Taylor's +4 and +8 %, but
  35 and 51 % out at worst; Spencer & Rousar's, made on oxygen, +50 and +39 %; Dittus-Boelter -7 and -12 %; Gnielinski
  -14 and -19 %. The last two read cold, the unsafe side.
- Worked-out pressure drop in the 72-channel cylinder is 21 to 30 bar against 41 measured across its manifolds too; the
  velocity thrown away at the outlet (out_head_bar) is a good part of the rest.
- Both chambers burned hydrogen and oxygen. With kerosene, soot insulates the wall and Bartz reads high. Over seven
  measured sets the throat's flux was 0.69 x Bartz's, with 90 % of chambers from 0.43 to 1.08 (Kiracoglu 2026, doi
  10.5281/zenodo.24839440: a preprint by one author, not reviewed); range_MW_m2 carries that band.
- Kerosene, alcohols, oxygen, water and any coolant under its critical pressure were not compared with a measured wall.
- DLR's comparison is the coolant side alone, driven by the flux they measured. Its 1.1 mm wall is scaled off a photograph,
  and two channel heights its table misprints come from the aspect ratios.
- A plug's surface uses the Mach number of plug_nozzle's contour and twice the gas layer's thickness as its size; no
  measured plug surface was compared.

## heat_check (a lumped network)

Re-run 10 Dec 2026: the outside films are now Churchill & Chu on a part's sides and the plate correlations on its
top and bottom at its own temperature difference, mixed with the forced film by cubes, plus radiation εσ(T⁴ - T∞⁴)
(thermal.emissivity, 0.9 unless given), re-evaluated as the temperatures move. It was one still-air film, 6 W/m²K
radiation + 4 convection, for every part.

| Benchmark | Source | Published | Scotty | Error | Resolution | Runtime | Reproduce |
|---|---|---|---|---|---|---|---|
| 3 W board in a sealed 100 mm box | Two 10 W/m²K inside films in series with the skin's outside films (the hand sum, `surface()` in evals/test_heat.py, written out from Incropera apart from the tool) | 109.45 °C | 109.4 °C | -0.05 % | one node a part | under 1 s (all) | `uv run python evals/validation/heat.py` |
| 10 W motor in an 8 m/s prop wash | Forced 3.9√(V/L) and natural mixed by cubes, radiation at ε 0.9 | 54.09 °C | 54.1 °C | +0.04 % | | | |
| 5 W in a 50 mm cube in still air: its rise over the air | Churchill & Chu (Int. J. Heat Mass Transfer 18, 1975) on the sides, the upper/lower-surface plate correlations on top and bottom (Incropera, Fundamentals of Heat and Mass Transfer, ch. 9), radiation at ε 0.9 and 0.1 | 26.6 K (ε 0.9), 41.4 K (ε 0.1) | 26.6 K, 41.4 K | -0.2 %, +0.1 % (was +25 %, -19 %) | | | |
| 5 W in a 50 mm cube of 100 g in still air, warming from 20 °C: its rise at 2, 4, 8, 16 and 32 min (new 13 Dec 2026) | The same heat balance, C dT/dt = Q - G(T)(T - T_air), with the film written out from Incropera apart from the tool, by classical Runge-Kutta at 0.05 s (20 times finer than the tool's 1 s implicit Euler). Bound: the exponential with the film frozen at its settled value (16.8 K at 8 min) must lie below | 6.08, 10.95, 17.68, 23.84, 26.38 K | 6.1, 10.9, 17.7, 23.8, 26.4 K | +0.4, -0.4, +0.1, -0.2, +0.1 % | time step 1 s against a time constant of 479 s; the tool rounds to 0.1 °C, which is the 0.4 % | 2 s | `uv run python evals/validation/heat_transient.py` |

### Where it is off and why

- The film now follows the correlations, so the old 25 % hot (painted) / 19 % cold (bare metal) error on a still-air
  part is gone, provided its emissivity is given (thermal.emissivity: about 0.1 for bare aluminium, 0.9 painted or
  anodised). This agreement is with the correlations the tool now uses, not a measurement: the correlations
  themselves scatter about ±10-20 % on real parts, and a part's box is its shape here. A thermocouple settles it; no
  measured case was run.
- "What cools it" is now each link doubled in the settled state of the peak's phase, scaled by how far the peak got
  toward that state (est), instead of the whole mission re-run per link.

## battery_cells (PyBaMM SPMe, lumped thermal)

| Benchmark | Source | Published | Scotty | Error | Resolution | Runtime | Reproduce |
|---|---|---|---|---|---|---|---|
| The tool's li-ion set (O'Regan et al. 2022's LG M50T), one cell, 0.2C to 2.5 V at 25 °C: capacity | LG M50T rated capacity | 5.0 Ah (unverified) | 4.86 Ah | -2.8 % | PyBaMM's defaults | 39 s (both) | `uv run python evals/validation/battery_cells.py` |
| Chen et al. 2020's LG M50 (J. Electrochem. Soc. 167 080534), same discharge | LG Chem's M50 product specification, 2016 (4.85 Ah minimum) | 5.0 Ah (unverified) | 5.12 Ah | +2.3 % | | | |

### Where it is off and why

- Within 3 % of the label either way, and the M50T reads just over its 4.85 Ah minimum. A rated capacity checks the
  parameter set and the tool's scaling, not the shape of the voltage curve under a flight's load. The RC LiPo case
  stands in a Kokam high-power pouch (no RC LiPo has a published set), so its sag is an estimate the tool names as
  such. Validation against a measured discharge curve at high C-rate and in the cold is still to do.

## compass_field (Magpylib)

| Benchmark | Source | Published | Scotty | Error | Resolution | Runtime | Reproduce |
|---|---|---|---|---|---|---|---|
| 5 x 2 mm N52 disc 10 mm off, on its axis, pointing three ways | Closed form for a cylinder on its axis (Furlani, Permanent Magnet and Electromechanical Devices, 2001) | 8130.5 µT | 8130.5 µT | 0.0 % | closed-form fields, no mesh | 2 s (all) | `uv run python evals/validation/compass_field.py` |
| same disc 200 mm off | Dipole, 2(µ0/4π)m/r³ | 1.0937 µT | 1.09 µT | -0.3 % (rounding) | | | |
| 30 A lead, 600 mm long, 40 mm away | Biot-Savart for a finite segment | 148.68 µT | 148.68 µT | 0.0 % | | | |

### Where it is off and why

- Exact for magnets and leads. The real uncertainty is in its inputs: a magnet's Br (grade tolerance ±3 % or so),
  steel parts' magnetisation (estimated from the Earth's field) and lead routing. Not validated against a measured
  compass on a frame.

## drop_study (MuJoCo rigid bodies)

| Benchmark | Source | Published | Scotty | Error | Resolution | Runtime | Reproduce |
|---|---|---|---|---|---|---|---|
| 700 g box flat on a rigid floor from 2 m, 2000 N/mm | v√(Km) for an undamped spring contact (Goldsmith, Impact, 1960) | 7412 N | 7421 N | +0.1 % | MuJoCo's time step as the tool sets it | 27 s (all; re-run 10 Dec 2026) | `uv run python evals/validation/drop_study.py` |
| 1 kg bar on its edge at 45°, sliding through the hit | √(1 + µ²) v √(K m_eff), m_eff from the inverse inertia at the contact (Stronge, Impact Mechanics, 2000) | 3816 N | 3795 N | -0.6 % | | | |
| 5 kg slab on turf yielding at 0.5 MPa | yield x face area | 3000 N | 3001 N | 0.0 % | | | |
| 1 kg bar 60° up on its lower edge, damped (ζ 0.2), sliding | a spring-damper on the sliding contact's mass, damper 2ζ√(K m_eff) with m_eff the mass the contact point feels (`evals/test_drop_study.py`) | 3888 N | within 1.5 % | (was -3.0 %: the damper used the whole mass) | | | `uv run pytest -q evals/test_drop_study.py -k damping` |

### Where it is off and why

- The solver and contact law are right. The answer rests on the contact stiffness the user gives (`drop.k_n_mm`):
  the tool reruns the worst hits at half and twice it because that is the real uncertainty. A drop test, or
  `crush_check` on the part, settles it. The body is rigid: the parts' own flex is left out.
- Since 10 Dec 2026 each case stops once the body has left the ground and no point would reach it again inside the
  60 ms window, the cases run on all cores, and the contacts are worked out for all parts at once: a three-part
  design's 26 drops (and the six stiffness reruns) took 3.3 s against 12.6 s, with the same forces to 0.1 %.

## fixed_wing (AeroSandbox vortex lattice, JSBSim)

| Benchmark | Source | Published | Scotty | Error | Resolution | Runtime | Reproduce |
|---|---|---|---|---|---|---|---|
| A textbook 2 m trainer (wing AR 8, tail AR 4): neutral point | Etkin & Reid, Dynamics of Flight (1996), ch. 2 hand formula with lifting-line slopes | 0.589 chord | 0.571 chord | -1.8 % of the chord | the tool's default lattice | 3 s | `uv run python evals/validation/fixed_wing.py` |
| JSBSim flying the same numbers: phugoid period after an elevator doublet | the tool's own linear model | 7.38 s | 7.30 s | -1.1 % | | | |

### Where it is off and why

- The hand formula is itself approximate (it treats the tail's downwash simply), so a couple of % of chord is
  agreement, not error. This checks consistency, not a flown aircraft. Validation against a published flight-test or
  wind-tunnel stability dataset is still to do.

## antenna_check (openEMS FDTD)

| Benchmark | Source | Published | Scotty | Error | Resolution | Runtime | Reproduce |
|---|---|---|---|---|---|---|---|
| Half-wave wire dipole in free space: directivity, at 915 / 2400 / 5800 MHz | Balanis, Antenna Theory, 4th ed. 2016, sec. 4.6 | 2.15 dBi | 2.16 / 2.17 / 2.17 dBi | +0.01 to +0.02 dB | cell λ/40 held to 1-4 mm: λ/82 at 915 MHz, λ/40 at 2.4 and 5.8 GHz | 47 s (all) | `uv run python evals/validation/antenna.py` |
| same: input resistance at exactly half a wavelength | same, thin-wire limit | 73.1 Ω | 75.6 / 77.4 / 77.4 Ω | +3.4 / +5.9 / +5.9 % | | | |
| same: resonance | a half-wave wire resonates a few % below its half-wave frequency, by its thickness | | -1.5 / -2.1 / -2.1 % | (not scored) | | | |

### Where it is off and why

- Directivity is exact to 0.02 dB. The input resistance reads 3-6 % high and comes closer on the finer mesh (λ/82
  against λ/40), so the λ/40 cell is the main cause, with the wire's finite thickness and the feed gap. A 5 % change in
  73 Ω is under 0.05 dB of mismatch: it does not change a link budget. The tool gives no mesh control, so the
  915 MHz run is the only finer level. Installed performance in carbon (what the tool is for) is not validated against
  a measurement.

## fatigue_check (Shigley's stress-life method)

The published values are the worked examples' answers in Budynas and Nisbett, Shigley's Mechanical Engineering Design,
10th ed. (McGraw-Hill, 2015), ch. 6, as quoted from that edition; the book was not re-read for this page (unverified).
Inputs in kpsi are turned to MPa and the answers back.

| Benchmark | Source | Published | Scotty | Error | Resolution | Runtime | Reproduce |
|---|---|---|---|---|---|---|---|
| 1050 HR, Sut 90 kpsi, polished, f 0.86: Se', a, b | Ex. 6-2 | 45.0 kpsi, 133.1 kpsi, -0.0785 | 45.0, 133.13, -0.07851 | 0.0 / +0.02 / +0.01 % | closed form | 0.1 s (all) | `uv run python evals/validation/fatigue_shigley.py` |
| same: strength at 1e4 cycles; life at 55 kpsi | Ex. 6-2 | 64.6 kpsi; 77 500 cycles | 64.6; 77 614 | 0.0 %; +0.15 % (the book rounds) | | | |
| Surface factor, Sut 520 MPa, machined | Ex. 6-3 | 0.860 | 0.8599 | -0.01 % | | | |
| Size factor, 32 mm, Sut 690 MPa, rotating / not rotating | Ex. 6-4 | 0.858 / 0.954 | 0.8577 / 0.9539 | -0.03 / -0.01 % | | | |
| 1050 CD bar, 0-16 kip axial, Kf 1.85: Se, stress, Gerber nf, Langer ny | Ex. 6-10 | 33.9 kpsi, 8.38 kpsi, 3.66, 5.01 | 33.91, 8.374, 3.667, 5.015 | +0.03 / -0.07 / +0.19 / +0.10 % | | | |
| same: modified Goodman nf | by hand from Ex. 6-10's Se and stresses (Table 6-6; not printed in the example) | 3.021 | 3.024 | +0.1 % | | | |
| Miner's sum: 1e4 cycles at 55 kpsi, 1e5 at 50 kpsi on Ex. 6-2's line | by hand | 0.51145 | 0.51152 | +0.01 % | | | |

### Where it is off and why

- The differences are the book's rounding (it carries three figures). This checks that the method is coded as Shigley
  states it; it does not check that the method predicts a real part's life. Stress-life fatigue scatters by 3-10 x in
  life, the Marin factors are fitted to steel (applied to aluminium and titanium as is usual), and the plastics' and
  composites' endurance limits are estimates unless the user gives a measured one. A fatigue test on the part settles it.

## run_spice (ngspice 47, batch mode)

New 11 Dec 2026. Each circuit's number comes back through the tool's own reading of ngspice's `.meas` lines.

| Benchmark | Source | Published | Scotty | Error | Resolution | Runtime | Reproduce |
|---|---|---|---|---|---|---|---|
| 1 k, 1 µF, 1 V step: voltage at one time constant; time to half | 1 - 1/e; τ ln 2 | 0.632121 V; 0.693148 ms | 0.632121 V; 0.693148 ms | 0.0 / 0.0 % | ngspice's own time step | 0.6 s (all) | `uv run python evals/validation/spice.py` |
| Series RLC, 10 Ω, 1 mH, 1 µF (ζ 0.158), step: overshoot; first time through the final value | exp(-πζ/√(1-ζ²)); (π - atan(√(1-ζ²)/ζ))/ω_d (Ogata, Modern Control Engineering, 5th ed. 2010, sec. 5-3) | 0.604679; 55.391 µs | 0.60468; 55.391 µs | 0.0 / 0.0 % | | | |
| Unity-gain Sallen-Key low-pass, 10 k, 10 k, 20 n, 10 n (Butterworth): -3 dB frequency | 1/(2π√(R1R2C1C2)) (Sallen & Key, IRE Trans. Circuit Theory 2(1), 1955) | 1125.40 Hz | 1125.39 Hz | -0.0 % | 2000 points a decade | | |
| Diode at 10 mA, IS 2.52 nA, N 1.752, 27 °C | Shockley, N Vt ln(I/IS + 1) | 0.688514 V | 0.688774 V | +0.04 % | | | |
| 1 V, 1 kHz sine over ten cycles: RMS | 1/√2 | 0.707107 V | 0.707107 V | 0.0 % | | | |

### Where it is off and why

- **The diode reads 0.26 mV high** at the middle point of a .dc sweep (9, 10, 11 mA), while the two ends are within
  10 µV and the same diode in an .op reads exact. ngspice stops its Newton iterations at RELTOL 1e-3 (0.1 %), so a
  sweep point can sit anywhere inside that band. Tighten `.options reltol` when a fraction of a millivolt matters.
- **Two traps found while building the cases**, now in the tool's description so the agent writes netlists that avoid
  them: in an `.ac` `.meas`, a bare `v(out)` is the real part, not the magnitude (the Sallen-Key read 561.6 Hz,
  half the right answer, that way), and `vdb()` or `vm()` there needs a `.save all` line or ngspice 47 runs no
  `.ac` at all. There is no `.meas op`: sweep a `.dc` over the one point.
- This checks ngspice and the tool's reading of it on circuits with exact answers. A real board's answer rests on the
  part models (a maker's SPICE model, or one built from the data sheet); none is validated here against a measured
  board.

## check_board (courtyard fill from the .kicad_pcb)

New 11 Dec 2026. A Raspberry Pi HAT outline (65 x 56.5 mm, 3 mm corner radius, four 2.75 mm mounting holes; Raspberry
Pi's HAT+ specification, unverified here) holding KiCad 10.0.6 library footprints with their own courtyards: a 2 x 20
pin header, a QFN-32 and two SOIC-8 (stepped courtyards, as KiCad's IPC-7351 generator draws them) on top, ten 0603
resistors underneath.

| Benchmark | Source | Published | Scotty | Error | Resolution | Runtime | Reproduce |
|---|---|---|---|---|---|---|---|
| Board area | W H - (4 - π) r² | 3664.77 mm² | 3672.5 mm² | +0.21 % | | under 1 s | `uv run python evals/validation/board_fill.py` |
| Top fill, parts square to the board | each courtyard's own polygon area (shoelace) over the board's | 11.71 % | 11.8 % | +0.7 % (0.09 points) | the tool gives 0.1 % | | |
| Bottom fill | same | 1.18 % | 1.2 % | +1.8 % (0.02 points: its rounding) | | | |
| Top fill, one SOIC-8 turned 45° | same (a turn does not change an area) | 11.71 % | 11.8 % (was 12.8 %) | +0.7 % (was **+9.3 %**) | | | |

### Where it is off and why

- **A part turned off the board's axes counted as its box on the board, until 11 Dec 2026.** The SOIC-8 turned 45°
  added 1.1 points to the side's fill on its own (its courtyard's box on the board is twice its area). The tool
  now takes each courtyard's box in the footprint's own frame, so a turn changes nothing.
- What remains is the tool's stated shortcut: a courtyard's box, not its outline (a stepped SOIC-8 courtyard reads
  3.7 % over its area), and the outline's box (the HAT's round corners: +0.2 %). They partly cancel; on this board
  the fill is within 0.1 point. A notched or round board reads emptier than it is.
- The 70 % "crowded" line is a rule of thumb, not a validated limit.

## drop_estimate (one rigid body, one contact spring a hit)

New 11 Dec 2026, on drop_study's own bodies so the two can be read side by side.

| Benchmark | Source | Published | Scotty | Error | Resolution | Runtime | Reproduce |
|---|---|---|---|---|---|---|---|
| 700 g box flat from 2 m, 2000 N/mm | v√(Km) (Goldsmith, Impact, 1960) | 7412 N | 7412 N | 0.0 % | closed form | 0.1 s (all) | `uv run python evals/validation/drop_estimate.py` |
| 1 kg bar 200 x 20 x 20 mm on its end's lower edge at 45°, 600 N/mm, frictionless | v√(K m_eff), m_eff from the bar's inverse inertia at the contact (Stronge, Impact Mechanics, 2000) | 3269 N | 3269 N | 0.0 % | | | |
| The bar's end, its hardest edge hit (+x -y) | F/m + α x r, α = I⁻¹(r x F) | 896.8 g | 897 g | +0.03 % | | | |
| The 45° edge hit with friction 0.3, sliding through it (drop_study's case) | √(1 + µ²) v √(K / (W_nn - µ\|W_tn\|)) (Stronge) | 3816 N | 3269 N | **-14.4 %** | | | |

### Where it is off and why

- **It reads an edge or corner hit that slides 14 % low**: the estimate has no friction, by design. drop_study, which
  has it, reads the same hit at 3795 N (-0.6 %). Use the estimate to choose which hits to run, not as the answer.
- The contact stiffness (`requirements.drop.k_n_mm`) is still the big unknown: the defaults are the Scout's carbon box
  on concrete and the tool says so. Rebounds, a second strike and the parts' own flex are not in it.

## robot_check (MuJoCo inverse dynamics)

New 11 Dec 2026.

| Benchmark | Source | Published | Scotty | Error | Resolution | Runtime | Reproduce |
|---|---|---|---|---|---|---|---|
| Two-link arm in a vertical plane (2 kg, 0.5 m and 1 kg, 0.4 m slender links), stretched level: shoulder and elbow holding torque | (m1 lc1 + m2 l1) g + m2 lc2 g; m2 lc2 g | 11.772 / 1.962 N m | 11.772 / 1.962 N m | 0.0 / 0.0 % | | 3.1 s | `uv run python evals/validation/robot_arm.py` |
| Both joints moving at once, -30 → 60° and 90 → -45° in 0.8 s, still at both ends: peak torque | Spong, Hutchinson & Vidyasagar, Robot Modeling and Control (2006), sec. 7.4.2: inertia, Coriolis and gravity terms, on the same cubic | 15.220 / 2.087 N m | 15.22 / 2.087 N m | 0.0 / 0.0 % | the tool's 2000 samples; the reference 200,001 | | |
| same: RMS torque | same | 10.715 / 1.483 N m | 10.716 / 1.483 N m | +0.01 / -0.03 % | | | |
| same: peak speed | the cubic's 1.5 Δq / T | 2.945 / 4.418 rad/s | 2.945 / 4.418 rad/s | 0.0 / 0.0 % | | | |
| Reach, shoulder to tool | l1 + l2 | 900 mm | 900 mm | 0.0 % | | | |

### Where it is off and why

- The dynamics are exact for the model given. What the model leaves out is what decides a real arm: no joint
  friction, no gearbox efficiency or reflected rotor inertia, rigid links, and the masses and inertias as the MJCF or
  URDF states them (a maker's URDF often has them rough). Allow a margin, or measure the current on a move.

## check_machining (Highland's design checks, run here)

New 11 Dec 2026. Parts built with gmsh's OpenCascade kernel to known sizes: 40 x 30 x 20 mm cups (3 mm floor, walls
0.5, 1 and 2 mm; pocket corners sharp and R3) and a block with blind Ø6 x 15 and Ø3 x 18 holes and a Ø4 hole through
its 40 mm length.

| Benchmark | Source | Published | Scotty | Error | Resolution | Runtime | Reproduce |
|---|---|---|---|---|---|---|---|
| Thinnest wall, three cups | as drawn | 0.5 / 1 / 2 mm | 0.5 / 1 / 2 mm | 0.0 % | | 15 s (all) | `uv run python evals/validation/machining.py` |
| Stock removed, 1 mm cup, from the 46 x 36 x 26 mm stock it picks | 1 - V_part / V_stock | 86.3 % | 86 % | -0.4 % (it gives whole %) | | | |
| Each hole's diameter and depth (three holes) | as drawn | Ø3 x 18, Ø4 x 40, Ø6 x 15 | the same | 0.0 % | | | |
| Deepest hole over its diameter | the through hole, 40 / 4 | 10 | 10 | 0.0 % | | | |
| Inside corners a round cutter cannot make, sharp pocket / R3 pocket | the four vertical pocket corners / none | 4 / 0 | 4 / 0 | 0.0 % (8 / 4 before the 11 Dec fix) | | | |

### Where it is off and why

- **Until 11 Dec it counted a pocket's floor-to-wall edges as sharp inside corners** (8 / 4 here), so an R3 pocket
  was told to "add a radius". A flat end mill coming in along either face's normal leaves such an edge sharp, so an
  edge now counts only when a ray along each face's normal is blocked. Fixed on highlandmetal.ca's file first, copied
  here identical. The casting check still counts every valley: sharp edges there crack the shell either way.
- The sizes it reads (walls, holes, stock) are exact on these parts. Where its limits sit (0.8 mm walls, 6 x diameter
  holes) is a shop's judgement, not checked here.

## build_cad, part_faces, import_step, make_drawing (the geometry tools)

New 11 Dec 2026. A flanged tube written in build123d: an 80 x 80 x 8 mm flange with four Ø6.6 holes on a 60 mm square,
a tube 40 mm outside, 30 mm bore, 60 mm above it, the bore through both. Volume 80² x 8 - 4π 3.3² x 8 + π(20² - 15²) x
60 - π 15² x 8.

| Benchmark | Source | Published | Scotty | Error | Resolution | Runtime | Reproduce |
|---|---|---|---|---|---|---|---|
| build_cad: volume; mass at 6061-T6's 2.70 g/cm³ | closed form; Aluminum Association, Aluminum Standards and Data | 77,437.07 mm³; 209.08 g | 77,437.07 mm³; 209.08 g | 0.0 / 0.0 % | OpenCascade's exact solid | 25 s (all) | `uv run python evals/validation/geometry.py` |
| part_faces: the bore's radius and axis; the flange's top face; the underside's normal | closed form | 15 mm, z; 5006.52 mm²; -z | 15 mm, z; 5006.52 mm²; -z | 0.0 % | | | |
| import_step: the STEP read back: volume and size | closed form | 77,437.07 mm³, 80 x 80 x 68 mm | the same | 0.0 % | | | |
| make_drawing: overall sizes, hole callout | as drawn | 80, 68; 4× Ø6.6 THRU | the same | | | | |
| make_drawing: hole pattern position; flatness on datum A | ISO 2768-1 class m, ±0.3 mm for 30-120 mm, so position Ø0.6; ISO 2768-2 class K, 0.2 mm for 30-100 mm | Ø0.6; 0.2 mm | Ø0.6; 0.2 mm | 0.0 % | | | |

### Where it is off and why

- **part_faces gave every cylinder a radius of infinity and a tangent for its axis, until 11 Dec 2026.** gmsh signs a
  surface's principal curvatures, so for a cylinder the "largest" came back as 0 and 1/r as the smallest (negative).
  The tool now takes the larger in size, and the axis from the other. Faces were picked by their ids, centres and
  areas, which were right, so no stress result was wrong; an agent reading the radius to size a bolt would have been
  misled. `evals/test_fea.py::test_part_faces_gives_a_holes_radius_and_axis` holds it.
- The rest is exact: these tools read OpenCascade's own solid. The drawing's GD&T is a starting point an engineer
  checks (its description says so); the tolerance values themselves follow ISO 2768.

## compute_frame (shape grown from loads, solved by stress_and_modes)

The shape is only a proposal: what decides is stress_and_modes' 3D solve of the built STEP, whose own checks apply. The
search's parts are checked by `uv run python evals/test_frame.py`:

| Case | Reference | Expected | Got |
|---|---|---|---|
| Its plate element as a cantilever strip, Poisson's ratio 0 | P L³ / 3 E I | 1 | within 0.5 % |
| Heat into one end of a solid bar, its two faces in air | the fin with a closed tip, Q / (√(h P k A) tanh mL) | 1 | within 2 % |
| A cable led past a bolt, and one whose end sits on a bolt | clear; not clear | as said | as said |

Not validated: no part it has drawn has been cut, loaded or run warm. The temperatures take a film of 10 W/m²K (est) and
heat spreading along the frame only.

## toolpaths (3-axis CAM and a z-map cut of its own G-code)

New 11 Dec 2026, on `evals/test_toolpaths.py`'s block (70 x 50 x 20 mm, R3 fillets on the top edges, a pocket with R4
corners, five through holes and a blind Ø6 hole with a 140° drill point).

| Benchmark | Source | Published | Scotty | Error | Resolution | Runtime | Reproduce |
|---|---|---|---|---|---|---|---|
| Holes it finds to drill | as drawn | Ø3, 4 x Ø5 through; Ø6 blind | the same | | | 39 s | `uv run python evals/validation/toolpaths.py` |
| The blind hole's drilling depth, to the drill point's tip | 10 - 3/tan 70° above the base: -12.092 mm from the stock's top | -12.092 mm | -12.092 mm | 0.000 mm | | | |
| The ball end mill's centre along the front R3 fillet: least distance from the fillet's axis | 3 + 3 mm, or it cuts into the fillet | 6.0 mm | 5.9932 mm | -0.007 mm (inside the 0.01 mm tolerance) | | | |
| Its own G-code cut back in a z-map: gouges; stock left on the part, 99th percentile and worst cell | none; under the 0.01 mm tolerance | 0; 0.01 mm | 0; 0.0071 mm; 0.0179 mm | worst cell 0.008 mm over | 0.1 mm cells | | |
| The z-map's sweep of a ball and a flat end mill along a sloped move | the tool placed point by point, 2001 places (`evals/test_toolpaths.py::test_sweep_matches_the_hand_answer`) | | | within 0.002 mm | 0.1 mm cells | | `uv run pytest -q evals/test_toolpaths.py -k sweep` |

### Where it is off and why

- On the drawn part it is true to 0.01 mm at the 99th percentile; the worst cell left 0.018 mm, 0.008 mm over
  the tolerance. The check is of its own G-code against its own z-map; the z-map is checked
  against the tool placed point by point.
- **Not checked: cycle time (20.9 min for this block), speeds and feeds** (starting values from Harvey Tool's and
  Haas's published guidelines), the machine's own acceleration and look-ahead. No measured run on a machine yet. The
  vise and clamps are not modelled. Run it first above the part (a dry run), as the tool says.

---

## The motor against twelve real motors

run_model's `motor` (docs/models.md) on twelve real outrunners' own stators, 13 Dec 2026. Each motor's published
stator, slots and poles go in, with the whole number of turns nearest its Kv; the model's wire, resistance, idle
current, mass and size come out, and at the maker's full-throttle test point its current and loss with the winding at
the measured surface + 20 K. Resistance is compared as R x Kv², which turns and star or delta do not change. Seven
motors set the two constants taken from data; five were picked before any result and held out. The data and every
median and spread are in `evals/test_model_motor.py`.

Sources, read 2026-12-13: T-Motor's store pages (store.tmotor.com/product/ at2308-long-shaft-fixed-wing-motor,
at2312-long-shaft-fixed-wing-motor, mn2806-motor-antigravity-type, mn4112-motor-navigator-type,
mn4116-motor-navigator-type, mn5008-kv170-motor-antigravity-type, mn8014-motor-antigravity-type,
at4120-long-shaft-fixed-wing-motor, at5220-a-fixed-wing-motor, at8020-fixed-wing-motor; goods-354-MN3508.html) and
KDE Direct's (kdedirect.com/products/kde7215xf-135). Each gives slots and poles, Kv, resistance, idle current at a
voltage, mass and size; T-Motor's test tables give volts, amps, rpm and measured torque at each throttle and "the
motor's surface temperature" after 10 minutes (MN) or 3 minutes (AT) at full throttle. Stator size is from the model
name. No independent dyno data was found for these motors; the learning store has measured motor losses and winding
temperatures (Nukki et al. 2017; IEEE Access 2025, doi 10.1109/access.2025.3586240) but not with a geometry the model
can be run on.

Model / real, before (main, 5777655) → after:

| Motor | Set | R x Kv² | Idle current | Mass | Length | Current at full throttle | Loss at full throttle |
|---|---|---|---|---|---|---|---|
| AT2308 KV1450 | fit | 0.56 → 0.89 | 0.74 → 1.28 | 0.82 → 0.93 | | 1.10 → 1.12 | 0.43 → 0.70 |
| MN2806 KV400 | fit | 0.74 → 0.92 | 0.77 → 1.27 | 0.99 → 1.11 | 0.58 → 0.88 | 1.07 → 1.08 | 0.58 → 0.76 |
| MN3508 KV380 | fit | 0.74 → 0.92 | 0.58 → 1.02 | 1.09 → 1.14 | 0.70 → 0.96 | | |
| MN4112 KV320 | fit | 0.74 → 0.92 | 0.34 → 0.62 | 0.98 → 0.99 | 0.62 → 0.78 | 1.05 → 1.07 | 0.54 → 0.75 |
| AT4120 KV250 | fit | 0.80 → 0.80 | 0.46 → 0.87 | 0.85 → 0.88 | | 1.08 → 1.10 | 0.40 → 0.45 |
| MN8014 KV100 | fit | 1.09 → 1.35 | 0.60 → 1.01 | 1.14 → 1.16 | 1.02 → 1.18 | 0.97 → 0.99 | 0.60 → 0.80 |
| AT8020 KV180 | fit | 0.73 → 0.71 | 0.40 → 0.70 | 0.82 → 0.84 | | 1.17 → 1.19 | 0.44 → 0.57 |
| **Fit, median** | | **0.74 → 0.92** | **0.58 → 1.01** | 0.98 → 0.99 | **0.66 → 0.92** | 1.08 → 1.09 | **0.49 → 0.73** |
| AT2312 KV1150 | held | 0.62 → 0.99 | 0.81 → 1.37 | 0.88 → 0.96 | | 1.19 → 1.21 | 0.51 → 0.84 |
| MN4116 KV340 | held | 0.75 → 0.74 | 0.42 → 0.76 | 1.01 → 1.04 | 0.65 → 0.80 | 0.95 → 0.96 | 0.41 → 0.47 |
| MN5008 KV170 | held | 0.83 → 1.03 | 0.86 → 1.43 | 1.03 → 1.05 | 0.65 → 0.80 | 1.21 → 1.24 | 0.75 → 1.03 |
| AT5220-A KV220 | held | 0.98 → 1.23 | 0.46 → 0.81 | 0.66 → 0.67 | | 0.99 → 1.01 | 0.46 → 0.66 |
| KDE7215XF-135 | held | 0.59 → 0.58 | 1.19 → 2.34 | 0.86 → 0.88 | 0.65 → 0.77 | | |
| **Held out, median** | | **0.75 → 0.99** | **0.81 → 1.37** | 0.88 → 0.96 | **0.65 → 0.80** | 1.09 → 1.11 | **0.49 → 0.75** |

Outside diameter was and is within 5 % on all twelve. Mass is the makers' with cables but for the MN3508 and the
KDE7215, and the model draws no cables. Length is for the body types; the AT types' long shafts are not compared.

A thirteenth motor, added 15 Dec 2026 when the model was made to pick the lightest motor (often a wide, thin one) and
used to set nothing: T-Motor's MN7005 KV115 (store.tmotor.com/product/mn7005-kv115-motor-antigravity-type.html), a
70 x 5 mm stator, where the thinnest of the twelve is 50 x 8. Model / real: R x Kv² 1.40, idle current 0.95, mass 1.16,
outside diameter 1.01, length 1.35, current at full throttle 1.20, loss 1.42. The model is pessimistic there. The
figures above are on given stators, so that change moves none of them; the MN3508 sized freely inside its own envelope
went from 33 x 9 mm and 91.4 g to 34 x 8 mm and 89.3 g (the real one: 35 x 8 mm, 82 g).

What changed and why, one fix a bias:

- **Resistance** (0.74 of the makers' figures): the slot's copper is now counted inside the stator's epoxy coat
  (0.2 mm, est from hobby stators), and a turn runs round the coated tooth with rounded corners (2 x (stack + tooth
  + 4 x coat) + π x the coil's thickness, geometry) where it had square corners a coil's thickness out. Fill stays
  40 %: the fit motors then read 0.92, 0.96 with the leads the pages name taken off. Nothing was fitted.
- **Idle current** (0.58): friction (SKF's 0.5 μ F d) and windage (Saari's cylinder and disc) are now computed, and
  come to 10 to 50 mW: they are not the gap. The lamination's loss is split into hysteresis and classical eddy loss
  (Bertotti; the eddy part from the sheet's thickness and resistivity), which moves little. The rest, loss that the
  model does not compute (eddy loss in the magnets and solid bell, punching damage, PWM ripple, the ESC's own draw in
  an idle reading), is one factor, `K_NOLOAD` = 1.8: the median over the seven fit motors of measured idle loss /
  model iron loss (1.42 to 2.90 among them). Held out it reads 1.26 to 2.37 on the T-Motors and 0.77 on the KDE,
  which is why the held-out idle current is 37 % high. Across one stator's Kv versions the makers' idle loss goes with
  speed^0.6 to speed^1.4 (MN4112, MN4116, MN5008, AT2308, AT4120): no single exponent holds.
- **Length** (0.66): the prop mount and four mount bosses under the base are now drawn as deep as their tapped holes
  (Machinery's Handbook: twice the bolt's diameter in aluminium; M3 under a 60 mm stator, M4 above, est).
- **Mass** stays near the makers' figures; making the whole base 6 mm thick for the tapped holes (a first try) put it
  14 % over on the MN3508, so the depth is in four bosses, as on real motors.
- **Current density limit**: at their full-throttle points the real motors run 22 to 76 A/mm² on the model's wire
  (the four fit MN motors' 10-minute points 26 to 57, median 43); the old 30 A/mm² limit flagged nine of eleven.
  `J_MAX` is now 40, and the MN3508 sized freely inside its own envelope passes, as the real one does.
- **Heat**: the coil sides along the open channel each slot keeps between its two coils (40 % copper in round wire
  fills about 57 % of the slot) now lose heat to the air inside, as the end turns did; the gap's film follows
  Becker & Kaye above the Taylor-vortex onset. Not fitted (see below).

### The winding temperature is not validated

No measured winding temperature with a geometry the model can run was found: not on the makers' pages, not in the
learning store. Makers publish "the motor's surface temperature" at full throttle without saying where on the motor,
and T-Motor gives the air's temperature for two motors only. A surface reading bounds the winding from below and
says nothing above. At the eleven full-throttle points (the model's films at an assumed 8 m/s of propeller wash):

| Motor | Measured surface | Winding, before → after | Bell, before → after | Model loss at its temperatures / measured, after |
|---|---|---|---|---|
| AT2308 (3 min) | 53 °C | 324 → 463 °C | 84 → 124 °C | 1.75 |
| MN2806 | 45 °C | 176 → 173 °C | 52 → 52 °C | 1.02 |
| MN3508 | 63 °C | 113 → 108 °C | 41 → 43 °C | 0.68 |
| MN4112 (15 °C air) | 79 °C | 75 → 71 °C | 27 → 29 °C | 0.69 |
| AT4120 (3 min) | 65 °C | 460 → 218 °C | 122 → 88 °C | 0.61 |
| MN8014 | 66 °C | 341 → 297 °C | 81 → 95 °C | 1.29 |
| AT8020 (3 min) | 63 °C | 182 → 144 °C | 52 → 62 °C | 0.62 |
| AT2312 (3 min) | 74 °C | 529 → runs away | 135 → 181 °C | 2.54 |
| MN4116 (23 °C air) | 72 °C | 157 → 111 °C | 54 → 48 °C | 0.48 |
| MN5008 | 63 °C | 144 → 139 °C | 44 → 50 °C | 1.15 |
| AT5220-A (3 min) | 81 °C | 375 → 282 °C | 101 → 113 °C | 0.93 |

How to read it: the model's winding is over the surface at ten points and under it at one, the MN4112 (also so
before), whose loss the model has 30 % low. On the small fast AT motors it is far over: a 47 g motor shedding 70 W at
a 53 °C surface needs about 2.4 W/K to the air, where the model has 0.3. Air pumped through an open motor by its bell
and the propeller's wash, and heat into the test stand, are not modelled; with no winding measured, neither can be
set honestly. The winding temperature decides the motor's size, so the size is untested: on these points the model
errs towards a larger motor for small fast ones. The next step is a thermocouple in a winding on a thrust stand,
logged with log_test.

## run_model's pack (flight_sim's Pack)

13 Dec 2026. One cell or pack through `flight_sim.Pack` at constant current to the cut-off, as the pack model steps
it; the cases are in `evals/test_model_pack.py`. The makers' data sheets and the papers are in the sources column;
the curves were read off the makers' graphs at 600 dpi (±30 mAh, ±10 mV). Before: the model of 5777655 (heat to the
air a fixed 0.5 W/K). After: heat to still air from the pack's outer surface at 10 W/m² K. Nothing else in the
model changed; nothing was fitted to these cases.

**Charge delivered to 2.5 V at 23 °C**, against the typical curve (cell inputs: the data sheet's typical capacity,
DC resistance and mass)

| Cell | Source | A | Published mAh | Before | After |
|---|---|---|---|---|---|
| Molicel INR-21700-P45B (4.5 Ah, 15 mΩ, 70 g) | Molicel Product Data Sheet v1.2, molicel.com | 4.5 | 4,580 | -1.8 % | -1.8 % |
| | | 10 | 4,560 | -1.4 % | -1.4 % |
| | | 20 | 4,540 | -1.5 % | -0.9 % |
| | | 30 | 4,520 | -1.5 % | -0.6 % |
| | | 45 | 4,440 | -0.1 % | +1.4 % |
| Molicel INR-18650-P28A (2.8 Ah, 20 mΩ, 46 g) | Molicel Product Data Sheet INR-18650-P28A | 2.8 | 2,730 | +2.5 % | +2.5 % |
| | | 10 | 2,726 | +2.6 % | +2.7 % |
| | | 20 | 2,775 | -0.3 % | +0.9 % |
| | | 30 | 2,726 | +0.9 % | +2.7 % (+3.1 % in the pack model's 21700 box) |

Against the P45B's guaranteed minimums (4,200, 4,150, 4,100 mAh at 4.5, 10, 20 A; Molicel's specification
INR21700P45B-01 v0.2) the model is 7 to 9 % over, as a typical cell is: the old "7 to 9 % over" was that comparison.

**Volts at half the rated charge** (model - curve). At the lowest rate the P45B's curve sits 55 mV over `flight_sim`'s
generic li-ion open-circuit curve and the P28A's 3 mV.

| Cell | A | Published V | Before | After |
|---|---|---|---|---|
| P45B | 4.5 / 10 / 20 / 30 / 45 | 3.66 / 3.60 / 3.50 / 3.41 / 3.27 | -51 / -66 / -67 / -39 / +48 mV | -44 / -38 / +1 / +51 / **+150** mV |
| P28A | 2.8 / 10 / 20 / 30 | 3.60 / 3.46 / 3.31 / 3.18 | +20 / +29 / +60 / +123 mV | +25 / +76 / **+157 / +244** mV |

**Surface temperature rise, discharge to the cut-off in still air** (cell resistance Scotty's estimate where none is
published: 77 mΩ Ah / the Ah)

| Case | Source | A (C-rate) | Published K | Before | After |
|---|---|---|---|---|---|
| Samsung INR18650-25R, 25.7 °C | Powar & Patil, JJMIE 19(3) 2025, doi 10.59038/jjmie/190303 | 2.5 (1C) / 5 / 7.5 | 11.8 / 16.8 / 20.2 | -95 / -86 / -77 % | -59 / -22 / +6 % |
| Samsung NMC 21700 4 Ah, 23 °C | Buidin & Mariasiu, Batteries 8, 291 (2022), doi 10.3390/batteries8120291, Table 2 at the end of discharge | 4 / 8 / 12 | 11.7 / 20.3 / 29.6 | -91 / -82 / -76 % | -49 / -23 / -17 % |
| Panasonic NCA 18650 3.1 Ah | same | 3.1 / 6.2 / 9.3 | 17.5 / 32.4 / 49.7 | -95 / -91 / -88 % | **-65 / -49 / -48 %** |
| KeepPower 18650 2.6 Ah | same | 2.6 / 5.2 / 7.8 | 9.2 / 19.1 / 30.7 | -92 / -87 / -84 % | -43 / -25 / -25 % |
| Power-Xtra PX105080 pouch 5.2 Ah (41 mΩ read off its Fig. 3, 69.5 g from its density and size), 25 °C | Ozdemir et al., MHMT'24, doi 10.11159/enfht24.346 | 1.3 / 2.6 / 5.2 | 2.55 / 5.45 / 14.0 | -90 / -83 / -76 % | -57 / -31 / -19 % |
| 4S module of EiG ePLB-C020 20 Ah pouches, 7 mm gaps, 25 °C (3 mΩ from W2807277986's EIS, 364 g from the paper's density and size), mean of 8 thermocouples | Vehicles 1, 8 (2019), doi 10.3390/vehicles1010008 | 20 / 40 / 60 / 80 | 3.1 / 10.8 / 17.0 / 21.9 | +125 / +46 / +38 / +37 % | -12 / -23 / -14 / -5 % |

All 19 points: before mean -55 %, rms 84 %, worst -95 / +125 %; after mean -31 %, rms 36 %, worst -65 / +6 %. The
tests hold 12 points (2C and over, and the pouch at 1C) within 0.5 to 1.1 of the measured rise.

Buidin & Mariasiu give fits, ΔT = a t³ - b t² + c t, not the end values; the minus on b is lost in the HTML and
restored here because only with it do the fits match what the paper says of them (the NCA cell past 70 °C at 3C, the
LCO 1C rise about 3 °C under the NMC's). Each is evaluated at the nominal end, 3600 / C s. Their measurement scatter:
three cells a chemistry, a fourth run when one differed by over 5 %; thermocouples ±0.5 °C, up to 3 °C apart on one
cell. Powar & Patil: 1.5 to 3.7 °C across the surface.

### Where it is off and why

- **The heat path was the cause of the optimistic temperature** (shown above: a lone cell lost ten times too much,
  a big module too little). Fixed.
- **Still low at 1C (43 to 65 %).** Reversible heat, I T dU/dT, is left out; for NMC/graphite the measured coefficient
  is within ±0.3 mV/K across the charge (0.2 mV/K at half), which at 25 °C is up to 0.09 W an ampere: the size of I²R
  at 1C, a fifth of it or less at 3C and over. It matters where the cell stays cool, not for the 60 °C check, so it
  is not added.
- **Low on the Panasonic NCA (-48 % at 3C).** Its resistance is Scotty's estimate (25 mΩ); a high-energy NCA cell is
  likely higher. With measured resistances the round cells would read closer; none were published with these tests.
- **Sag too high past 10 A, up to +244 mV.** With the cell now as hot as it gets, the Arrhenius law (x4 at -20 °C,
  carried above 25 °C) takes the resistance to 0.46 of its cold value at 58 °C where the P45B's curves imply about 0.7.
  The likely cause is a share of the resistance that does not fall with temperature (current collectors, contacts;
  Ludwig et al., Batteries 8, 60, 2022, fit R = R0 + R1 exp(Ea / kT)). Splitting the law that way with Ludwig's
  electrolyte activation energy (0.1 eV) on the 62 % instant share only brought +150 mV to +103 mV and needs a
  measured R(T) for the cell, so `flight_sim`'s law is unchanged: it drives every flight simulation too.
- **The strip.** The one published measurement found, Putra et al., *Mekanika* 24(1) 73-79 (2025), 0.1 x 5 mm nickel
  links on an 18650 holder at 25 °C with 10 to 50 A, read 13.5, 18, 33.5, 38.5 and 53.5 K over the room after 60 s by
  thermal camera. It cannot check a model: the rise grows about linearly with current where Joule heat grows with its
  square, the camera's emissivity on bright nickel is not given (it reads low unless set), and the link's span is not
  stated. Against it the old long-strip balance gave 299 to 9,080 K and the new link (20 mm span assumed) 28 to 809 K.
  The change rests on physics and Special Metals' Nickel 200 data, not on a measurement.

## run_model's heat sink: materials and ducted air

13 Dec 2026. The two material rows are now from makers' sheets (`scotty/materials.json`, each source named):

| Row | Field | Was | Now | Source |
|---|---|---|---|---|
| AlSi10Mg (printed, as built) | yield / UTS | 240 / 460 MPa | 233 / 461 MPa | EOS process data sheet, EOS M 290 30 µm (eos.info), weaker build direction |
| | conductivity | 103 W/m K | 100 W/m K | same, EN ISO 22007-2, vertical |
| | fatigue | 97 MPa at 5e7 | 110 MPa at 2e7, turned, R = -1 | same, ASTM E466-15 |
| | modulus | 70 GPa | 70 GPa (est: the sheet leaves it blank) | |
| C110 copper (H02) | E, density | 115 GPa, 8,890 | 117 GPa, 8,900 kg/m³ | Aurubis C11000 (Cu-ETP) technical data sheet |
| | conductivity, expansion | 388, 17.0 | 391 W/m K, 17.6 µm/m K | same |
| | yield / UTS | 250 / 290 MPa | 255 / 286 MPa (the middle of 255-317) | same |

The Copper Development Association's page refused an automated reader; its fatigue figure (90 MPa at 1e8) is still
unverified.

**Ducted air and pressure drop are still not validated.** No measured plate-fin sink with its geometry and its own
thermal resistance and pressure drop in a duct could be read: the papers found were paywalled, behind a bot check
(not worked around), or plotted only finned variants (Heliyon 2024, PMC11226816, reports its plain copper sink
agreeing with Teertstra's correlation at 12.7 % mean deviation and Copeland's pressure drop at 15.3 %, without the
numbers). The one still-air case (1.3 %) stands.

## Not yet validated

| Tool or case | Why | Next step |
|---|---|---|
| ONERA M6 wing (airflow_compressible) | About 1-3 M cells to be meaningful: hours on one Rosetta core on this laptop | Next, on Highland's computers |
| NACA 0012 or a flat plate in airflow (OpenFOAM) | The tool meshes 3D bodies with no symmetry planes, so a 2D airfoil would be a finite wing with tip effects; a long-span wing at 30 min a level is past the laptop budget | A 3D wing with a published lift slope, on Highland's computers |
| crush_check (OpenCourant) | x86-64 Linux only; this Mac has no Linux VM set up for it. Its existing checks (README): a bar hitting a wall within 4 % of ρcvA, a plastic block within 2 % of the closed form | Run the same cases plus a published Taylor-bar test on Highland's Linux computers |
| flight_margins, flight_sim, plane_sim | They fly ArduPilot's own firmware; the existing tests are behaviour checks (holds position, lands home, motor out) rather than a published dataset. The ArduPilot build on a Mac is 1.4 GB | Against a published log of a real multirotor and its params |
| vibration_check | Its gyroscopic splitting is checked against an exact 4-degree-of-freedom model in evals/test_fea.py (within 1.5 %); no measured Campbell diagram was found cheaply | A tap test on a frame with a spinning prop |
| ducted_rotor against measurement | No public duct geometry with measured hover data found | A bench test of Highland's whoop duct |
| turbojet_cycle against an engine | No public small-turbojet dataset with its maps | A hobby engine on a thrust stand |
| rocket_combustion against a small fired engine | Only the RL10's delivered Isp was compared; a small engine's c* is further from ideal | A published small engine's measured c* and thrust, then our own stand |
| plug_nozzle against a fired plug | No fired plug's thrust with its contour and altitude was found printed | A cold-gas plug on a bench, then a fired one |
| rocket_cooling with kerosene or alcohol, and on a plug's surface | No open fired chamber with its channels and wall temperatures was found for them; NASA's air-cooled plug (1972) has air as its coolant | A published kerosene or ethanol chamber; a calorimeter on our own stand |
| heat_check, battery_cells against measurement | No measured case was run | A thermocouple on a hovering ESC; a discharge log at high C and in the cold |
| run_model's motor: winding temperature, and so the size it picks | Makers publish only a surface temperature at full throttle; no measured winding with a known geometry was found ([above](#the-winding-temperature-is-not-validated)) | A thermocouple in the winding of a motor on a thrust stand, logged with log_test |
| run_model's heat sink in ducted air, and its pressure drop | No measured plate-fin sink with its full geometry and numbers could be read (13 Dec 2026) | Teertstra 1999 or Jonsson & Moshfegh 2001's data from a library copy; or a bought extrusion in a duct with a fan and a manometer |
| run_model's pack: the nickel strip; resistance against temperature | No credible measured strip; no measured R(T) for the P45B | A thermocouple on a welded link at 10-40 A; the P45B's DC resistance at 25, 45 and 60 °C |
| run_model's propeller (list_models lists it, sweep_model runs it over a grid of specs; [models.md](models.md)) | Its thrust and power are rotor_hover's on the stations it built, within 3 % of the spec by its own check, so rotor_hover's error above is the propeller's; its volume and mass are build_cad's. Its blade stress is a hand formula not yet set against a finite-element run or a broken blade, and no propeller from it has been printed and spun | stress_and_modes on the built STEP at the hover loads; a printed propeller on a thrust stand, logged with log_test |
| check_design, make_or_buy, assemble_in_blender, the parts and supply tools | Not simulations: they check a design's own data, tested by the cases in evals/ | See [Tools that do not calculate](#tools-that-do-not-calculate) |

## part_cost (sourced rates, physics-based formulas)

What one part costs to make by laser powder bed fusion (AlSi10Mg, Ti-6Al-4V, 316L, CuCrZr), laser sintering (PA12),
injection moulding, die casting, metal injection moulding and 3-axis milling of 6061, at a quantity: build time from
height and volume, cooling time from the thickest wall squared, mould cost from size and surface patches, removal
volume over the cutter's rate. Every rate has a named, dated source in `SRC` in scotty/part_cost.py; a rate no source
gives is listed under `missing` and its total is a floor, never filled in. Every answer is "est": public sources, not a
quote. `cheapest` ranks them and `crossovers` gives the quantities where the cheapest changes.

| Benchmark | Source | Published | Scotty | Error | Spread allowed | Reproduce |
|---|---|---|---|---|---|---|
| Cooling time, polystyrene, 2.1 mm wall | Boothroyd, Dewhurst & Knight eq. 8.5, as worked in MIT 2.810 2015 quiz 1 solutions | 7.9 s | 7.9 s | under 0.5 % | rounding | `uv run python evals/test_part_cost.py` |
| Press time, HDPE cone, 1/8 in wall | Univ. of Michigan IPD Product Costing Guidelines (2007), short form 131 h²/α at $60/h | $0.31 | $0.36 | +17 % | the short form against BDK's full formula for HDPE, 17 % | |
| LPBF build, 85 parts of 17-4PH, 52 mm, EOSINT M270 | Baumers et al. 2012 (their rates in) | 354,806 s (their estimator); C_Build 3,218.87 GBP at the measured 388,031 s | 353,575 s; 3,002 GBP | -0.3 %; -6.7 % | 1 %; 10 % (their estimator is 8.56 % under the measured time, and their 19 GBP of energy is not counted) | |
| Laser sintering, PA2200, EOSINT P100: 1 part, and 55 at full height | Baumers, Tuck & Hague 2015 | $274.08; $26.42 a part | $273.18; $25.18 | -0.3 %; -4.7 % | 1 %; 7 % (a full build keeps the single build's warm-up and cool-down here; theirs, 215 min more, is 6 % of its cost) | |

These check the formulas and their arithmetic on each source's own numbers; none is a part bought at these prices.

### Where it is off and why

- Rates come from where their sources were: UK and Italian papers, German and US makers, Chinese metal prices,
  converted at the ECB rate of 16 Dec 2026, with no inflation or regional adjustment. The mould formula is in about
  2002 dollars.
- Not known, so left out: CuCrZr powder price; a glass-filled PA12 powder's price; diffusivity and ejection temperature
  of PA66-GF30 and PA12, and their resin prices; magnesium's die-casting cycle; trim dies; MIM debinding and sintering a
  part; loading, tool changes and deburring on the mill; a Multi Jet Fusion machine rate; supports, stress relief,
  inspection and finishing of a printed part; mould and die design; a mould's life.
- The press is charged for the cooling time only (as the Michigan guide does); filling and opening are not counted.
- Parts are packed by their boxes with no gap; one layer of parts on a metal plate.
- Low confidence: the MIM feedstock, cycle and mould figures are from one web page that gives no sources of its own.
- The manifold block (43.9 cm³, 99 x 99 x 41 mm, 117 g in AlSi10Mg) has closed channels: only printing makes it. LPBF
  AlSi10Mg $399 for one, $172 each from 4 (a plate holds 4); PA12 laser sintered $305 for one, $42 each from 32.

## Tools that do not calculate

These give no number to validate: they report a run's progress, read or move data, or keep records. Each is tested for
what it does by its cases in evals/. A status tool's accuracy is its tool's.

| Tool | What it does | Accuracy |
|---|---|---|
| airflow_status | The progress and result of an airflow run | airflow's, [above](#airflow-openfoam-rans-k-ω-sst-snappyhexmesh) |
| airflow_compressible_status | The progress and result of an airflow_compressible run | airflow_compressible's, [above](#airflow_compressible-su2-euler-on-gmsh-tetrahedra) |
| antenna_status | The progress and result of an antenna_check run | antenna_check's, [above](#antenna_check-openems-fdtd) |
| crush_status | The progress and result of a crush_check run | crush_check's: [not yet validated](#not-yet-validated) |
| flight_sim_status | The progress and result of a flight_sim or plane_sim run | theirs: [not yet validated](#not-yet-validated) |
| assemble_status | The progress and report of assemble_in_blender on Highland's computers | assemble_in_blender's: it places parts, it does not simulate |
| highland_run_status | The progress and result of any other simulation sent to Highland's computers (stress, drop, flight, plane, fixed wing, flutter, heat, cells, rotors, rotor dynamics, turbojet, compass, robot, tool paths) | The tool's own: the machine runs the same tool on the same files (`evals/test_remote.py` checks stress, drop and heat give the same numbers there as here) |
| board_from_kicad | Reads a KiCad schematic's connector pins and guesses each pin's kind from its net's name | A parser: tested on a made-up netlist (`evals/test_kicad.py`). The guessed kinds are guesses, and the tool says to check them |
| show_model | Shows an STL, STEP or design in 3D in the chat | A viewer: its size and triangle count are read off the mesh |
| fmea | A design FMEA: one row per finding and per part, severity, occurrence and detection, RPN = S x O x D | The scores are suggestions for an engineer to edit, not predictions |
| requirements_report | Each requirement in design.json against the run record that proves it: pass, fail or unproven | Bookkeeping: it reports other tools' results, whose accuracy is theirs |
| screen_makers | Screens every bought part's maker against the US, Canadian, EU and UK sanctions and export lists | A name match against the governments' lists: a hit needs reading, a miss is not a clearance |
| report, report_look_from_highland, save_report_to_highland | A run record laid out as a report (one HTML file), in the firm's look; the look fetched from the dashboard; one report sent to the user's Documents | No calculation: every number is the run record's own, copied (`evals/test_reports.py` checks the copy, and that no file path or CAD leaves) |
| log_test | Keeps a measurement against the run that predicted it; with three or more, later results carry measured / predicted and its band | Arithmetic on the user's own measurements: it is how a tool's error gets measured on real parts |
| add_shop_quote | Puts another shop's quote for a part on the parts list | Records the user's numbers |
| find_shops | The web search for machine shops near a place, run by the agent's own web search | Nothing calculated |
| highland_sign_in, highland_sign_out, highland_account | Signing in and out of highlandmetal.ca; the account's simulation credit and settings | Account tools |
| search_papers, find_open_pdf, read_paper | Finding papers (OpenAlex, Semantic Scholar), their free legal copies (Unpaywall) and their text | Search and reading: a paper's numbers are its authors' |
| search_knowledge, contribute_knowledge, my_contributions | Highland's learning store: searching what Highland and users have read and shared; sharing the user's own data with their yes; listing and withdrawing it ([docs/learning.md](learning.md)) | Search and bookkeeping: each result keeps its source, and a user's entry is their data, reviewed by Highland, not a standard |
| send_feedback | Sends Highland a bug report, question, idea or praise in the user's words, after their yes | Moves words; nothing calculated |

## Running it all

Each script is standalone. pytest (testpaths = evals) collects only `test_*.py`, so none of these runs in the default
suite or in CI. Total runtime of every case here, added up: 2 h 54 min of script time on the laptop (the OpenFOAM sphere 73 min,
the NACA 0012 49 min, the SU2 sphere 40 min, everything else 12 min). The CFD cases overlapped, so the wall-clock time
was about 1 h 50 min, and their times are on a busy machine.

```sh
for f in evals/validation/[a-z]*.py; do [ "$(basename $f)" = common.py ] || uv run python "$f"; done
```
