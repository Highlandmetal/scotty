# Credibility: the evidence, question by question

Written 13 Dec 2026 for an analysis lead who has to decide how far a Scotty result may be relied on.
[validation.md](validation.md) holds the numbers; this page sorts them under the questions the published simulation
standards ask, gives each an honest level, and ranks what is missing.

**What this page is not.** Scotty does not comply with, is not certified to and is not qualified under any standard
named here. Nobody outside Highland has reviewed this assessment. The levels below are Scotty's own, in plain words;
they are not NASA's levels and must not be quoted as such. A firm that needs an assessment under one of these
standards has to do it itself, for its own use of the tool, and this page is the raw material for that.

Scotty's results support an engineer's decision; they do not replace one.

## What the standards ask

Each line is from the page linked. Where the standard itself is sold and only a summary could be read, it says so.

| Standard | What it asks of a simulation before its results inform a decision | Read tonight |
|---|---|---|
| [NASA-STD-7009B](https://standards.nasa.gov/sites/default/files/standards/NASA/B/1/NASA-STD-7009B-Final-3-5-2024.pdf), Standard for Models and Simulations (approved 2024-03-05) | "[M&S 15] The M&S shall be verified." "[M&S 17] The M&S shall be validated." A record of the domains of verification and validation ([M&S 16], [M&S 18]), of the limits ([M&S 13]) and the permissible uses ([M&S 14]), of the inputs and their pedigrees ([M&S 24]), of the uncertainties ([M&S 21], [M&S 29]) and of any sensitivity analyses ([M&S 30]). Results used outside the domains of verification and validation carry a warning ([M&S 26]). The capability is assessed on five factors ([M&S 48]: data pedigree, verification, validation, development technical review, development process and product management) and each set of results on six ([M&S 31]: use assessment, input pedigree, uncertainty characterization, results robustness, use and analysis technical review, use process and product management), each on levels 0 to 4, where 0 is "Insufficient evidence." It sets no pass mark: "This Standard levies no requirements with respect to what levels to achieve (the sufficiency threshold levels), merely that the levels be determined and reported." | The whole standard |
| ASME VVUQ 10 (was V&V 10), Verification and Validation in Computational Solid Mechanics | ASME's own summary: it "covers model development processes, code and calculation verification techniques, validation principles, experimental design and uncertainty quantification, as well as an emphasis on establishing model credibility". | ASME's [standards brochure](https://www.asme.org/getmedia/c9d712f3-cc5b-4326-b6e4-bd53c50ed9a6/ASME-VVUQ-Standards-Portfolio-Brochure-3-2026_FINAL.pdf) only; the standard is sold |
| ASME V&V 20-2009 (VVUQ 20), Verification and Validation in Computational Fluid Dynamics and Heat Transfer | ASME's summary: "a verification and validation approach that quantifies the degree of accuracy inferred from the comparison of solution and data for a specified variable at a specified validation point", considering "the errors and uncertainties in both the solution and the data". Its contents: code verification and solution verification (section 2), the effect of input uncertainty on the simulation (3), the uncertainty of the experiment (4), a validation uncertainty u_val (5) and how to read the comparison error E against it (6). | The brochure and the standard's public [contents pages](https://www.asme.org/getmedia/692ee706-d396-49fd-b62c-d8e3de655a27/21356.pdf); the formulas are in the sold text |
| ASME VVUQ 40 (was V&V 40), Assessing Credibility of Computational Modeling through Verification and Validation: Application to Medical Devices | ASME's summary: the credibility "should be commensurate with the degree to which the computational model is relied on as evidence ... to support a decision, and the consequences of that decision being incorrect". It is written for medical devices; aerospace firms borrow its idea that the evidence needed rises with the risk. Its committee's own [slides](https://www.imagwiki.nibib.nih.gov/sites/default/files/asme_vv_40_model_simulation_standard.pdf) put the risk as "combination of decision influence and consequence". | The brochure and the committee's slides; the standard is sold |
| AIAA G-077-1998, Guide for the Verification and Validation of Computational Fluid Dynamics Simulations | Its definitions, as [NASA's CFD verification and validation site](https://www.grc.nasa.gov/www/wind/valid/tutorial/glossary.html) quotes them: verification is "The process of determining that a model implementation accurately represents the developer's conceptual description of the model and the solution to the model"; validation is "The process of determining the degree to which a model is an accurate representation of the real world from the perspective of the intended uses of the model"; calibration, "adjusting numerical or physical modeling parameters ... for the purpose of improving agreement with experimental data", is a separate thing. A [NAFEMS review](https://www.nafems.org/downloads/edocs/aiaa_guide_review.pdf) notes the guide "is not intended for certification or accreditation of CFD codes" and that "there is no fixed level of credibility or accuracy that is applicable to all CFD simulations". | NASA's glossary and the NAFEMS review; AIAA's own pages refused automated readers |
| NAFEMS benchmarks and quality guidance | NAFEMS publishes single-sheet [benchmarks](https://www.nafems.org/publications/resource_center/r0006/) "for the assessment of finite element systems" (LE1 to LE11, T1 to T4 and more). Its [Engineering Simulation Quality Management Standard](https://www.nafems.org/publications/resource_center/esqms-01) interprets ISO 9001:2015 for simulation, "from simple hand-calculations to advanced computational calculations"; it is about the firm's quality system, not the software. | The two NAFEMS pages; the benchmark sheets and the standard are sold |
| RTCA DO-178C and DO-330 | DO-178C is about the software that flies in an aircraft; DO-330 is about qualifying a software tool whose output is trusted in making that airborne software without being checked. Neither is about engineering analysis of structures or airflow. | **Not confirmed from an official page**: the FAA's AC 20-115D and EASA's AMC 20-115D pages refused automated readers. This line is from general knowledge |

Two things follow for every reader. First, none of these gives a pass mark for a tool on its own: the evidence needed
depends on what the result is used for and what happens if it is wrong. Second, **Scotty is not airborne software and
is not a qualified tool under DO-330.** It is an analysis aid on an engineer's desk. Nothing here supports using its
output, unchecked, as certification evidence.

## The questions and the levels

Seven questions, each tied to the factor it comes nearest in NASA-STD-7009B:

| Question | Nearest 7009B factor | What counts |
|---|---|---|
| Code verification | Verification | A case with a closed-form or reference answer that the tool reproduces: does it solve its equations right |
| Solution verification | Verification | The numerical error of a given run: mesh or time-step convergence, a grid convergence index |
| Validation | Validation | Agreement with a measurement on a real thing |
| Input pedigree | Data pedigree, input pedigree | Where the material data, polars and parameter sets come from, and whether the source was checked |
| Uncertainty | Uncertainty characterization, results robustness | Whether a result carries a band, and what it covers; whether sensitivity to the inputs is known |
| Traceability | Use process and product management | Whether a result can be tied to its exact inputs, code and solver versions |
| Use history | The use history 7009B asks to be recorded (4.3.1.5 g) | Hardware built from a result and measured |

Levels, the same for every question:

- **0**: no evidence.
- **1**: informal. A behaviour test, a hand check or a statement, with no named reference.
- **2**: documented. A named reference, the error stated, re-run by a script and held as a golden in the test suite.
- **3**: as 2, at several points across the range the tool is used in, with the numerical error or the reference's
  own uncertainty stated.

Nothing reaches beyond 3: that would need review and reproduction by someone independent, which has not happened.

## Two answers that are the same for every tool

**Traceability: level 2 everywhere.** Every tool call writes a run record beside the design (`scotty/record.py`): the
arguments, the sha256 of every input file, Scotty's version and one sha256 over its own code, every solver version it
pins, the machine, whether it ran offline, the result and its sha256. Each record names the one before it by hash, so
a record changed or removed afterwards shows (`record.check`). Releases are built on GitHub with signed build
provenance and a bill of materials of every locked package. What is missing for more: the records are not signed, a
user who edits a record and every one after it is not caught, and no one independent has audited the scheme.

**Use history: level 0 everywhere.** No part designed with Scotty has been built and measured against its prediction.
`log_test` exists for exactly this (a measurement chained to the run that predicted it; with three or more, later
results carry measured / predicted and its band), and the store is empty. This is the largest single gap on the page.

## Summary

Levels 0 to 3 as above; a dash where the question does not apply (no mesh, or the tool computes nothing physical).

| Tool or model | Code verification | Solution verification | Validation | Input pedigree | Uncertainty |
|---|---|---|---|---|---|
| stress_and_modes | 3 | 3 | 0 | 1 | 2 |
| vibration_check | 2 | 1 | 0 | 1 | 0 |
| fatigue_check | 2 | - | 0 | 1 | 1 |
| flutter_check | 2 | 2 | 3 | 2 | 2 |
| airflow | 1 | 3 | 2 | 1 | 2 |
| airflow_compressible | 2 | 2 | 0 | 2 | 1 |
| rotor_hover | 1 | 1 | 3 | 2 | 2 |
| ducted_rotor | 2 | 0 | 0 | 1 | 0 |
| rotor_dynamics | 3 | 1 | 0 | 1 | 0 |
| turbojet_cycle | 2 | - | 0 | 1 | 0 |
| rocket_combustion | 2 | - | 1 | 2 | 0 |
| plug_nozzle | 2 | - | 0 | 2 | 0 |
| rocket_cooling | 1 | 0 | 2 | 1 | 1 |
| heat_check | 3 | 2 | 0 | 1 | 1 |
| battery_cells | 1 | 0 | 1 | 2 | 1 |
| compass_field | 2 | - | 0 | 1 | 0 |
| drop_study | 2 | 1 | 0 | 1 | 0 |
| drop_estimate | 2 | - | 0 | 1 | 1 |
| crush_check | 1 | 0 | 0 | 1 | 0 |
| fixed_wing | 1 | 0 | 0 | 1 | 0 |
| flight_margins, flight_sim, plane_sim | 1 | 0 | 0 | 1 | 0 |
| antenna_check | 2 | 2 | 0 | 1 | 1 |
| run_spice | 3 | - | 0 | 1 | 0 |
| robot_check | 3 | - | 0 | 1 | 0 |
| compute_frame | 2 | - | 0 | 1 | 0 |
| check_board, check_machining, the geometry tools, toolpaths | 2 | - | 0 | 2 | 0 |
| run_model: propeller | 1 | 0 | 0 (rotor_hover's 3 for thrust and power) | 1 | 0 |
| run_model: pack | 1 | - | 1 | 1 | 0 |
| run_model: heatsink | 1 | - | 2 | 1 | 0 |
| run_model: motor | 1 | - | 1 | 1 | 0 |
| run_model: actuator | 2 | - | 1 | 1 | 0 |
| run_model: heat_exchanger | 1 | - | 1 | 1 | 0 |
| run_model: thrust_chamber | 1 | - | 0 | 1 | 0 |
| run_model: jet_core | 1 | - | 0 | 1 | 0 |
| run_model: cooled_housing | 1 | - | 0 | 1 | 0 |

Read across: the tools are strongest where a closed form exists (most reach 2 or 3 on code verification) and weakest
on validation. Only two, flutter_check and rotor_hover, are set against several measurements. Most are at 0.

## Each tool

Evidence for the five questions that differ. The link is the tool's section in validation.md.

### stress_and_modes ([evidence](validation.md#stress_and_modes-gmsh--calculix-10-node-tetrahedra))

| Question | Evidence | Level |
|---|---|---|
| Code verification | Cantilever tip deflection -0.9 % and first modes ±0.4 % (beam theory); NAFEMS LE1 +0.03 %; plate with a hole +0.7 %; Lamé cylinder +0.01 %; a 50 g body load, a tip mass, a free beam and a bolted joint in `evals/test_fea.py`. Observed order of convergence on the plate's six meshes, worked out here from the recorded study by Celik's procedure: 1.2 to 1.8 (mean 1.5) for the peak stress, against the 2 the tool assumes | 3 |
| Solution verification | Every run can repeat itself on a coarser mesh and report how far each value moved, a Richardson value and Roache's grid convergence index. On the plate's three finest meshes the index is 0.33 % and the extrapolated Kt 3.065. On the default mesh the same check honestly reads 7.4 % | 3 |
| Validation | None. Every reference is a closed form or a benchmark, not a measured part | 0 |
| Input pedigree | `materials.json`: each property names its source (mostly maker and ASM data sheets), each marked unverified. These are typical values, not statistically based design allowables (A- or B-basis) | 1 |
| Uncertainty | The mesh band on each checked value. Material scatter, load uncertainty and the held faces' real stiffness are not carried into the result | 2 |

Limits it states itself: linear elastic only; no buckling, large deflection, plasticity or friction in contact.

### vibration_check ([not yet validated](validation.md#not-yet-validated))

| Question | Evidence | Level |
|---|---|---|
| Code verification | Gyroscopic splitting against an exact 4-degree-of-freedom model within 1.5 % (`evals/test_fea.py`); the full-throttle rpm balance against its own algebra | 2 |
| Solution verification | The modes come from stress_and_modes, whose mesh check applies; none of its own | 1 |
| Validation | None: no measured Campbell diagram | 0 |
| Input pedigree | Motor constants and the prop's inertia are the user's or an estimate the tool names | 1 |
| Uncertainty | The hover band (±15 %) is a margin, not an uncertainty | 0 |

### fatigue_check ([evidence](validation.md#fatigue_check-shigleys-stress-life-method))

| Question | Evidence | Level |
|---|---|---|
| Code verification | Thirteen values from Shigley's worked examples within 0.2 %; Miner's sum by hand +0.01 %. The book's answers were not confirmed from the book | 2 |
| Solution verification | No discretisation | - |
| Validation | None: no coupon or part fatigue data compared | 0 |
| Input pedigree | Endurance strengths from data sheets, unverified; Marin factors from the textbook | 1 |
| Uncertainty | The method's scatter is described in words, not carried as a band | 1 |

### flutter_check ([evidence](validation.md#flutter_check-theodorsen-strips-with-sweep-and-the-modified-strip-analysis-v-g))

| Question | Evidence | Level |
|---|---|---|
| Code verification | Goland wing in strip theory +0.2 % (the published value not confirmed from the primary) | 2 |
| Solution verification | 21, 61 and 181 strips: settled to 0.1 %; the tool uses 61 | 2 |
| Validation | AGARD 445.6 in the wind tunnel, six measured points, Mach 0.34 to 0.68: flutter speed -14.3 to -1.4 %, never above the measured speed; frequency 16 to 25 % low | 3 |
| Input pedigree | The wing's properties from Yates's NASA report, confirmed from the NTRS scan | 2 |
| Uncertainty | The band from the six points is stated, and its sign (it reads low, the safe side). Subsonic only; no control surfaces, no stores | 2 |

### airflow ([evidence](validation.md#airflow-openfoam-rans-k-ω-sst-snappyhexmesh))

| Question | Evidence | Level |
|---|---|---|
| Code verification | None of Scotty's own on the flow solver: it relies on OpenFOAM's. The grid convergence arithmetic reproduces Celik's published table | 1 |
| Solution verification | Grid convergence index on every run from two meshes, or three with the observed order. Cube ±3.4 %, sphere ±5.5 % | 3 |
| Validation | Cube face on: Cd -0.6 % (handbook value, not confirmed from the primary). Smooth sphere at Re 1.3e5: **-47 %**, and -82 % with the transition model. The second is a documented failure: on smooth round bodies below Re 3e5 the tool computes the wrong flow regime | 2 |
| Input pedigree | Standard air; the user's geometry | 1 |
| Uncertainty | The mesh band, with a note that the turbulence model's error is separate and can be far larger | 2 |

No streamlined body, wing or lifting case is validated. Two of its nightly cases are failing and under repair tonight.

### airflow_compressible ([evidence](validation.md#airflow_compressible-su2-euler-on-gmsh-tetrahedra))

| Question | Evidence | Level |
|---|---|---|
| Code verification | Sphere at Mach 0.5: stagnation pressure coefficient -1.2 % against the isentropic value; drag within 0.005 of zero | 2 |
| Solution verification | Four meshes on the sphere, closing on the exact value. The NACA 0012 lift shows **no trend** across meshes, and the doc says so | 2 |
| Validation | None against a measurement. NACA 0012 is set against a workshop's reference solution: CL -3.8 % at Mach 0.5, **+8.3 %** at Mach 0.8 | 0 |
| Input pedigree | The workshop's case, confirmed from its PDF | 2 |
| Uncertainty | The spread across meshes is reported, not a band | 1 |

Inviscid only: no boundary layer, no separation, no viscous drag. The ONERA M6 wing is not yet run.

### rotor_hover ([evidence](validation.md#rotor_hover-blade-element-momentum-on-neuralfoil-polars-bpm-broadband-noise))

| Question | Evidence | Level |
|---|---|---|
| Code verification | Unit tests only; no closed-form momentum-theory case is scored | 1 |
| Solution verification | Run on the measured blade stations; no station-count study | 1 |
| Validation | UIUC's measured static data, 15 points on five props (APC 10x5; DA4002 and DA4022 at 5 and 9 in). Thrust -13.7 to +12.2 %, and -21 % at Re 11,000, which the tool flags; its mean error above Re 20,000 is 5 %. Power -9.6 to +19.9 %. The APC's power is a calibration, not a validation: the drag factor 1.6 was fitted to it. Broadband noise within 0.95 dB of three measured figures | 3 |
| Input pedigree | UIUC's published geometry; the APC's airfoil is not published and is assumed; polars from NeuralFoil, a fitted model of XFoil, not a wind tunnel | 2 |
| Uncertainty | The band above is stated as the honest one. Hover only: no forward flight | 2 |

### ducted_rotor ([evidence](validation.md#ducted_rotor-ductape))

| Question | Evidence | Level |
|---|---|---|
| Code verification | The blades' share of thrust against ideal ducted-rotor theory +0.4 % | 2 |
| Solution verification | DuctAPE's default panels; no study | 0 |
| Validation | None: no public duct geometry with measured hover data was found. Tip gap is taken as zero | 0 |
| Input pedigree | DuctAPE's example duct; a made-up rotor | 1 |
| Uncertainty | None stated | 0 |

One of its nightly values has moved (0.555 against the recorded 0.605) and is under repair tonight.

### rotor_dynamics ([evidence](validation.md#rotor_dynamics-ross-about-40-timoshenko-beam-elements))

| Question | Evidence | Level |
|---|---|---|
| Code verification | Jeffcott critical speed -0.2 %, unbalance response +0.8 %, a pinned shaft -0.3 %, Friswell's example within 0.03 % | 3 |
| Solution verification | The element count is fixed at about 40; no study is offered | 1 |
| Validation | None against a measured rotor | 0 |
| Input pedigree | Bearing stiffness decides a real rotor's criticals, and the tool's ball-bearing value is an estimate | 1 |
| Uncertainty | None stated | 0 |

### turbojet_cycle ([evidence](validation.md#turbojet_cycle-pycycle-cantera))

| Question | Evidence | Level |
|---|---|---|
| Code verification | Nine quantities within 0.005 % of pyCycle's own regression values: code against code | 2 |
| Solution verification | No mesh | - |
| Validation | None against a running engine | 0 |
| Input pedigree | pyCycle's generic NASA compressor and turbine maps, not a small engine's | 1 |
| Uncertainty | None stated | 0 |

### rocket_combustion ([evidence](validation.md#rocket_combustion-cantera-equilibrium-on-nasas-thermodynamic-data))

| Question | Evidence | Level |
|---|---|---|
| Code verification | 126 quantities, nine propellant pairs and five soot-making mixtures, within 0.2 % of NASA's CEA code (solid carbon within 0.1 % of the mass): code against code | 2 |
| Solution verification | No mesh | - |
| Validation | One large engine's delivered Isp (RL10A-3-3A, 95.4 % of the ideal), from NASA's matched model of it and not a raw reading | 1 |
| Input pedigree | NASA Glenn thermodynamic coefficients (Cantera's nasa_gas.yaml) and CEA's reactant enthalpies; the efficiencies are the user's | 2 |
| Uncertainty | Shifting and frozen bound the nozzle; no band on the result | 0 |

### plug_nozzle ([evidence](validation.md#plug_nozzle-angelinos-contour-ideal-thrust-with-altitude))

| Question | Evidence | Level |
|---|---|---|
| Code verification | NASA's printed coordinates for two plugs (radius within 3.7 % of the lip's) and a published plug's theory at 15 pressure ratios (within 0.6 %) | 2 |
| Solution verification | Closed forms, no mesh | - |
| Validation | None against a fired plug; 2 to 3 % over a published CFD | 0 |
| Input pedigree | The gas from rocket_combustion, or the user's gamma and c*; the 1976 standard atmosphere | 2 |
| Uncertainty | None stated beyond the 2 to 5 % a real plug loses | 0 |

### rocket_cooling ([evidence](validation.md#rocket_cooling-bartz-and-real-fluid-channels))

| Question | Evidence | Level |
|---|---|---|
| Code verification | The coolant's heat balance on water in the test suite; no closed-form case with a name | 1 |
| Solution verification | 150 cells along the wall; no convergence study recorded | 0 |
| Validation | Three fired chambers: throat flux within 11 %; the cooled wall -17 to +6 % on NASA's (inlet pressure assumed) and, on DLR's with the flux measured, -21 to +15 % with hydrogen and +4 to +49 % with methane. No kerosene or alcohol | 2 |
| Input pedigree | Fluids from CoolProp; GRCop-84 from NASA's report; the other walls' conductivity and limits partly estimated, and marked so in the answer | 1 |
| Uncertainty | The flux carries the range seven measured chambers fell in; the wall temperature's is stated in the notes, not carried | 1 |

### heat_check ([evidence](validation.md#heat_check-a-lumped-network))

| Question | Evidence | Level |
|---|---|---|
| Code verification | Two networks against hand sums within 0.05 %; the still-air film against Churchill and Chu's correlation within 0.2 %. **New 13 Dec 2026:** one part warming up, at five times from 2 to 32 minutes, within 0.4 % of the same balance integrated apart from the tool (`evals/validation/heat_transient.py`) | 3 |
| Solution verification | The new case is a time-step check: the tool's 1 s implicit step against a step 20 times finer, on a time constant of 479 s. There is no mesh: one node a part, so a gradient inside a part is not seen | 2 |
| Validation | None: no thermocouple case | 0 |
| Input pedigree | Emissivity and specific heat are defaults unless given; the film correlations scatter ±10 to 20 % on real parts | 1 |
| Uncertainty | The correlations' scatter is stated in the doc, not carried on a result | 1 |

### battery_cells ([evidence](validation.md#battery_cells-pybamm-spme-lumped-thermal))

| Question | Evidence | Level |
|---|---|---|
| Code verification | None of Scotty's own: it relies on PyBaMM's | 1 |
| Solution verification | PyBaMM's defaults; no study | 0 |
| Validation | Capacity at 0.2C within 3 % of two cells' ratings. A rating is not a discharge curve | 1 |
| Input pedigree | Published parameter sets (O'Regan 2022, Chen 2020). The RC LiPo case borrows a Kokam pouch: no RC LiPo has a published set | 2 |
| Uncertainty | The LiPo's sag is named as an estimate | 1 |

### compass_field, drop_study, drop_estimate

| Tool | Code verification | Validation | Notes |
|---|---|---|---|
| [compass_field](validation.md#compass_field-magpylib) | A disc magnet on its axis, exact: level 2 | None: 0 | Magnet grades from makers' tables: pedigree 1 |
| [drop_study](validation.md#drop_study-mujoco-rigid-bodies) | Flat, edge and turf hits within 0.6 % of closed forms: level 2 | None, no measured drop: 0 | Contact stiffness and friction are the inputs that decide it, and they are estimates: pedigree 1 |
| [drop_estimate](validation.md#drop_estimate-one-rigid-body-one-contact-spring-a-hit) | Three hits within 0.03 %: level 2 | None: 0 | It has no friction and reads **-14.4 %** on a sliding hit; the doc says so: uncertainty 1 |

### crush_check, fixed_wing, the flight tools ([not yet validated](validation.md#not-yet-validated))

| Tool | Evidence | Level on code verification |
|---|---|---|
| crush_check | Its solver's own two checks (a bar hitting a wall within 4 %, a plastic block within 2 %), not re-run here: it runs on x86-64 Linux only | 1 |
| [fixed_wing](validation.md#fixed_wing-aerosandbox-vortex-lattice-jsbsim) | Neutral point within 1.8 % of chord of an approximate hand formula; JSBSim against the linear model's phugoid. Default panel spacing, no study. No wind-tunnel or flight data | 1 |
| flight_margins, flight_sim, plane_sim | They fly ArduPilot's own firmware; the tests are behaviour checks (holds position, lands home, motor out), not a published flight log | 1 |

All three are at 0 on validation and on uncertainty.

### antenna_check ([evidence](validation.md#antenna_check-openems-fdtd))

| Question | Evidence | Level |
|---|---|---|
| Code verification | Half-wave dipole: directivity +0.02 dB, input resistance +3.4 to +5.9 % | 2 |
| Solution verification | The range above is across mesh sizes | 2 |
| Validation | None: no measured antenna | 0 |
| Input pedigree | The user's geometry and materials | 1 |
| Uncertainty | The spread across meshes is stated | 1 |

Its nightly case cannot run on GitHub's machines yet (openEMS is not installed there); under repair tonight.

### run_spice, robot_check, check_board, check_machining, the geometry tools, toolpaths

| Tool | Evidence | Level on code verification |
|---|---|---|
| [run_spice](validation.md#run_spice-ngspice-47-batch-mode) | Seven values (RC, RLC, Sallen-Key, diode, RMS) within 0.04 % of closed forms. The circuit's part models are the user's | 3 |
| [robot_check](validation.md#robot_check-mujoco-inverse-dynamics) | Nine values on a two-link arm within 0.03 % of Spong's closed form | 3 |
| [check_board](validation.md#check_board-courtyard-fill-from-the-kicad_pcb) | Board fill +0.7 % on a Raspberry Pi HAT outline | 2 |
| [check_machining](validation.md#check_machining-highlands-design-checks-run-here) | Eleven sizes exact; inside corners exact since 11 Dec | 2 |
| [build_cad, part_faces, import_step, make_drawing](validation.md#build_cad-part_faces-import_step-make_drawing-the-geometry-tools) | Twelve values on a flanged tube exact | 2 |
| [toolpaths](validation.md#toolpaths-3-axis-cam-and-a-z-map-cut-of-its-own-g-code) | Its own G-code cut back in a z-map within 0.007 mm. No part has been cut and measured; speeds and feeds are starting values | 2 |

These are geometry and bookkeeping, where the reference is the drawn size. None has a measured counterpart.

### The models ([models.md](models.md))

A model sizes a part by formula and builds it. Its credibility is its formulas' plus the tools it leans on.

| Model | Code verification | Validation | Level (verification / validation) |
|---|---|---|---|
| [propeller](models.md#the-propeller) | rotor_hover on the built stations gives the spec thrust within 3 %, by its own check. Its blade stress is a hand formula not yet set against a finite-element run | None of its own; rotor_hover's measured band applies to thrust and power. No blade has been printed, spun or broken | 1 / 0 |
| [pack](models.md#the-battery-pack) | Arithmetic on the cell's numbers | One cell against a data sheet's minimum, taken from resellers' listings: capacity 7 to 9 % high, the optimistic side. The thermal model is optimistic for a bare cell | 1 / 1 |
| [heatsink](models.md#the-heat-sink) | Within 3 to 11 % of heat_check's films with the fins far apart; an energy cap | One measured sink at one power in still air: the rise 1.3 % high, with the surface's emissivity assumed. Forced air and pressure drop have no measured comparison | 1 / 2 |
| [motor](models.md#the-motor) | Standard sizing equations, no field solution | One real motor's published figures: Kv within 2 % (close by construction), resistance **27 to 32 % low**, mass 9 to 17 % high. Its size rests on a thermal model with no measured winding temperature | 1 / 1 |
| [actuator](models.md#the-actuator) | Teeth against AGMA 908-B89 (J within 3 %, I within 4 %) and Shigley's example 14-4 (stresses within 0.2 % on the book's factors, J **9 % over** its chart); drawn teeth mesh clear | Four makers' actuators by mass only: **19 to 33 % light**. No stress, temperature, efficiency or life is measured | 2 / 1 |
| [heat_exchanger](models.md#the-heat-exchanger) | The lattice's area, open share and hydraulic diameter match a printed core's measured ones within 1 %. The built shape is measured after every build: closed, one piece, two hollows, wall thickness | The film matches one printed metal gyroid in air (3 % high) and reads **2 to 3 times high** against one plastic gyroid on water, below its range; a low estimate at 35 % of the films is reported beside it and sizes the block. Friction is fitted, not compared. No block has been printed or tested | 1 / 1 |
| [thrust_chamber](models.md#the-thrust-chamber) | rocket_combustion's and rocket_cooling's own checks; the contour holds its volume within 1 %. The built shape is measured: one fuel passage, every channel open, the hot wall's thickness | Nothing: no chamber printed or fired | 1 / 0 |
| [jet_core](models.md#the-jet-core) | Throat area against continuity; the voxel stress solver against a cantilever within 8 %. The built shape is measured: every passage open, fuel and oil apart from the air | Nothing. The pressure its passages lose is not predicted at all | 1 / 0 |
| [cooled_housing](models.md#the-cooled-housing) | The same solvers; heat in a tube within 10 % | Nothing: the winding's path to the post is an estimate and decides the answer | 1 / 0 |

`sweep_model` runs a model over a grid and ranks the table; it adds no physics. It is also the only place a
sensitivity to the inputs is produced today.

Other agents are setting all four models against more measured data tonight; this table is as of main at 5777655.

## The gaps, ranked for an aerospace buyer

1. **No use history.** Nothing built from a Scotty result has been measured. Closing it: build and test parts, and
   log each with `log_test`. One propeller on a thrust stand, one bracket in a load frame and one thermocouple on a
   running part would move three tools off 0. Only hardware closes this.
2. **Validation is thin.** Two tools have several measured points (flutter_check, rotor_hover); airflow has two,
   one of them a failure; the rest have one point or none. In order of
   what a buyer of structures and aerodynamics would ask first: stress against a measured part (strain gauges on a
   loaded bracket, or a published test such as a NAFEMS-style round robin with test data); airflow on a wing with a
   published lift slope and on the ONERA M6 wing (both waiting on rented machines); heat against a thermocouple;
   a ducted fan and a small turbojet on a stand. The four models are being worked on tonight.
3. **Material data are typical values, not design allowables.** Every source is a data sheet marked unverified.
   Closing it: confirm each value from its primary, record the basis (typical, minimum, A or B), and let a firm load
   its own allowables table in place of Scotty's. A firm will insist on its own allowables in any case.
4. **Uncertainty is a mesh band at best.** No result carries the effect of uncertain inputs. Closing it: propagate a
   few named inputs (modulus, load, emissivity, film) through the cheap tools by sampling, and report a band; for
   the costly ones, a sensitivity to each input from a small sweep. This is what V&V 20's section 3 is about.
5. **No independent review.** Every check here was written and run by the tool's own authors. Closing it: an outside
   engineer re-runs `evals/validation/` from a clean install and signs what they found. The scripts are standalone
   to make that an afternoon's work.
6. **Published values not confirmed from primaries.** Nine rows in the summary carry "(unverified)": NAFEMS LE1,
   the plate's Kt (twice), Goland's speed, the sphere and cube drag, Friswell's example, Shigley's answers and a
   cell's rating. Closing it: read each primary and remove the mark, or correct the number.
7. **Failing nightly cases.** Four validation goldens fail on GitHub: the airflow sphere's drag moved from its
   recorded value, a transition case's script is missing, the antenna case has no solver on the runner, and the
   ducted rotor's power ratio moved. A golden that has drifted means the doc's number is no longer what the code
   gives. In progress tonight.
8. **Known wrong regimes.** airflow on smooth round bodies below Re 3e5 (-47 %), airflow_compressible at Mach 0.8
   (+8 % lift, no mesh trend), flutter frequency (16 to 25 % low), rotor_hover on wide blades (power up to +20 %)
   and below Re 20,000 (thrust to -21 %), the motor model's resistance (27 to 32 % low).
   These are documented and the tools warn; a result inside one of them should carry that warning into any report.
   7009B's [M&S 26] asks exactly this of results used outside the validated domain.
9. **No quality system.** Highland has no ISO 9001 or AS9100 certificate and no written procedure for how a tool is
   changed, reviewed and released beyond the git history, the test suite and the release build. A firm's own
   quality system would have to wrap Scotty; the NAFEMS quality standard is the usual template.
10. **Nothing proven on Highland's rented machines yet.** The rented path is meant to run the same tool on the same
    files and give the same numbers (`evals/test_remote.py` checks stress, drop and heat that way), but no validation
    case has yet been run there: a runner for it is written (branch `rented-validation`, 40adb66) and waits on a
    signed-in account with sim credit. Closing it: run that runner once and record each case's numbers beside the
    laptop's.
11. **Solution verification is missing on six tools**: ducted_rotor, battery_cells, crush_check, fixed_wing and the
    flight tools run at one resolution. Closing it: a panel or step study each, recorded like the others.

## What changed with this page

- New verification case: `evals/validation/heat_transient.py`, heat_check's time stepping within 0.4 % of an
  independent integration. It runs with the suite as a golden.
- New number, from data already recorded: the observed order of convergence of stress_and_modes on the plate with a
  hole is 1.2 to 1.8 over six meshes, the extrapolated Kt 3.065 and the grid convergence index on the finest 0.33 %.

## Could not be confirmed from an official source

- DO-178C and DO-330: the FAA and EASA pages refused automated readers. The one line above on what they cover is from
  general knowledge and should be checked before it is repeated to a customer.
- AIAA G-077: read only through NASA's glossary, which quotes its definitions, and a NAFEMS review. AIAA's pages and
  the ANSI preview refused automated readers.
- ASME VVUQ 10 and 40 and the body of V&V 20: sold standards. Only ASME's brochure, V&V 20's contents pages and the
  V&V 40 committee's slides were read.
- NAFEMS: the benchmark sheets and the quality standard are sold; only their public pages were read.
- That A- and B-basis allowables are what an aerospace firm designs to is from general knowledge, not a page read
  tonight.
