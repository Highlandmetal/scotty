# Scotty

Scotty is Highland's open-source engineering agent: an add-on that makes AI coding tools better at designing
physical things such as drones, machines, boards, enclosures and fixtures. It gives the AI a method to follow, checks it
cannot talk its way past, and a Blender assembly step that shows whether the design could really be put together.

It runs on your own machine. Your design files never leave it.

## What it does (version 0.41)

- **Design checks** (`check_design`): every lead pin by pin and along its route; circuits traced through plugs and
  junctions (a + crossed to - behind a plug is a short); the system's must-have links; ties at least every 100 mm; the
  field at the compass from lead currents, moving magnets and moving steel; bends tighter than the wire takes; leads
  drawn through each other; every rating against the worst the part sees; tolerance stacks; that every part is joined
  back to the root part (a joint holds both its parts);
  the parts list (real parts, prices, stand-ins, certified radios); and the requirements. Findings come in three levels
  (safety, function, improve) with a scorecard: parts, grams, cost, stand-ins, leads drawn.
- **Is it clean?** (`check_clean`): every part against every other, from the shapes alone and without Blender: parts that
  run into each other and how deep, parts nearer than the design's own rule, joints that don't meet or meet over less than
  they claim, parts nothing holds, and parts that can't be put together or taken apart in straight lines, alone or in
  groups. A turn or a bend on the way in is not tried.
- **Repeat until clean** (`make_clean`): the computer changes the sizes you name, rebuilds, checks again and keeps what helps,
  until nothing is wrong or it can say what it could not fix. It never touches a rule or a joint.
- **Blender assembly** (`assemble_in_blender`): builds the design one part at a time in build order and reports parts
  that float, pass through each other, or do not meet the part that holds them; parts that cannot get in the way they
  come; leads drawn through parts or too near hot ones; screws that miss (one drawn without threads may sit a thread's
  depth, 0.4 mm, off its hole); the centre of mass. It writes grey pictures (outside, inside, exploded) with faults in red.
  Blender runs headless: yours, its portable Linux build (`scotty prefetch blender`), or Highland's computers if you'd
  rather not install it (your dashboard settings; paid from your credit; `assemble_status`).
- **Wires routed by computation** (`route_wires`): the agent says what each wire is and where its pins are; the routes
  are worked out, not guessed. Each lead finds the cheapest way round the real parts, gathers with its neighbours into
  looms, is laid as an elastic rod that never bends tighter than its data sheet allows, leaves its plug straight, keeps
  off hot parts, and gets the fewest tie mounts that hold it, each on a real surface. Plugs come at their makers' sizes
  from `scotty/wires.json` (33 wires, 24 connectors, each with its source). Out come the routed design, pictures of the
  real conductors, braid, plugs and ties in Blender, and one STEP of the harness. It counts the faults before and after
  the same way, and names the part in the way when a lead has no way through.
- **Run records**: every engineering tool writes a record beside its result: the request, the sha256 of every input
  file and of Scotty's own code, every solver version, the machine, and the result. For a firm's quality records.
- **Offline**: `scotty prefetch` fetches every solver once; `SCOTTY_OFFLINE=1` then refuses every network call. For
  work that can't leave the building: [docs/offline.md](docs/offline.md).
- **3D viewer in the chat** (`show_model`): in Claude and ChatGPT (MCP Apps), the model in 3D on black, with
  `stress_and_modes` (von Mises, deflection), `airflow` (Cp, pressure), `drop_study` (peak g) and `heat_check` (peak
  temperature) painted on it. Elsewhere the tools answer in text as before: [docs/hosted.md](docs/hosted.md#3d-viewer).
- **The AI sees what it made**: `show_model`, `build_cad`, `run_model`, `import_step` and `assemble_in_blender` send your AI one small grey picture of the result (four views, about 800 tokens; `SCOTTY_PICTURES=off` stops it): [docs/hosted.md](docs/hosted.md#what-the-ai-sees).
- **CAD import** (`import_step`): a part or assembly from CATIA, NX, SolidWorks or any CAD program, as STEP or IGES
  (or Rhino .3dm, ACIS .sat/.smt and Inventor .ipt, converted on this computer with Highland's readers), becomes a design: one closed STL per solid in millimetres (whatever unit the file is in), named from the STEP's
  part names, and a design.json listing them in the file's order with each one's volume, and its mass when you give a
  material or density. An IGES of bare surfaces is sewn into solids. Solids that will not mesh are reported, not
  dropped quietly. Then fill in what holds each part and run the checks and the assembly. Uses gmsh (GPL, fetched by
  uv on the first run). Checked: boxes and a cylinder within 1 % of their volumes, from files in mm, metres and inches.
- **CAD from a script** (`build_cad`): the agent writes a [build123d](https://github.com/gumyr/build123d) script
  (Apache-2.0, fetched by uv on the first run) that sets `parts = {id: shape}` and reads its sizes from `params`;
  Scotty runs it on your computer in a separate process with a time limit, no network and no writes outside its output
  folder, and writes each part's STEP and STL and its entry in design.json (volume, material, mass). Change a size by
  running it again with `params`. See [docs/cad.md](docs/cad.md) for what fences the script on each system.
- **Models** (`list_models`, `run_model`): fixed code that turns a spec into a part and its checks, the same spec
  always giving the same part, with no language model in the loop once the model is written. A value outside a spec
  field's range is refused, not clamped. The first is a hover propeller: thrust, diameter, blade count and material in;
  chord and twist sized until `rotor_hover` gives the thrust within 3 %, one solid as STEP and STL through
  `build_cad`, and findings for blade stress (centrifugal + thrust bending, safety factor 4 at hover) and thicknesses
  that print. Its method and limits: [docs/models.md](docs/models.md). Not yet checked against a printed propeller.
  `sweep_model` runs a model over a grid of specs on this computer and ranks the table: every variant sized and checked, the best few built.
- **Drawings** (`make_drawing`): a part's STEP as a dimensioned A3 drawing (SVG, PDF, PNG): three views with hidden
  lines and an iso view, baseline sizes, hole callouts, datums A, B, C, flatness and hole position frames, and a title
  block with the ISO 2768 class. The GD&T is a starting point for an engineer to check; one part a sheet, no assembly
  drawings yet.
- **Drop estimate** (`drop_estimate`): the assembled design dropped on its 26 faces, edges and corners as a rigid body:
  peak forces, each part's peak g, and the safety factor of every joint that gives its strength.
- **Drop study** (`drop_study`): the same drops run in time with [MuJoCo](https://mujoco.org) (Apache-2.0, fetched by
  uv on the first run) onto concrete, turf or a rigid floor: each part that reaches the ground is a contact of its own,
  shaped by its mesh, with its stiffness, the ground's under the patch it presses, damping and friction, so the body
  turns and slides as it hits. Each carried part loads its holds with its mass times the shock response at its mount's
  frequency. The worst runs are repeated at half and twice every stiffness to show how much the answer rests on them.
  Checked: a flat hit against v√(Km) (within 0.2 %), an edge hit that turns and slides against the hand answer with
  friction (within 0.6 %), and turf giving way at its yield (within 0.1 %). One rigid body: the parts' own flex is left
  out. 26 drops take about 15 seconds.
- **Crush of a printed part** (`crush_check`, `crush_status`): one printed part (a TPU foot, a latch, a pack's cradle)
  hitting a rigid floor or a kerb with the design's mass behind it, in explicit FEA with
  [OpenCourant](https://github.com/OpenCourant/OpenCourant) (the live AGPL-3 fork of OpenRadioss, run unmodified and
  fetched from its own release on the first run): 10-node tetrahedra of an elastic-plastic PLA, PETG, ASA, TPU or
  nylon that cracks past its failure strain. It gives the peak force, the crush, the energy taken and given back, the
  worst plastic strain, whether it cracked, and the stiffness to give `drop_study` in place of a guessed
  `drop.k_n_mm`. Checked: a bar hitting a wall end on presses ρcvA (within 4 %) for 2L/c (within 2 %), a perfectly
  plastic block squashes as the closed form says (within 2 %), energy in against out within 1.5 %, and a PLA rod at
  60 m/s cracks. The failure strains are estimates. It runs on x86-64 Linux only (OpenCourant's closed input reader
  has no macOS build), so on a Mac or Windows it runs on Highland's computers. Seconds to a minute for a small
  part.
- **Airflow** (`airflow`, `airflow_status`): the design's drag, lift, side force and the moments about its centre of
  mass at a speed and attitude, with each part's share of the drag, from [OpenFOAM](https://www.openfoam.com) (GPL,
  your own install) on your machine: steady RANS with the k-ω SST model on a snappyHexMesh mesh of the parts as drawn.
  Each run is first done on a coarser mesh to show how settled the answer is, with a grid convergence index and the
  drag's band from the two (or three, for the observed order), and it says whether the drag stopped moving. Checked: a cube face on reads Cd 1.045 against the handbooks' 1.05. Air a skin closes in (around a battery
  or a board inside a shell) is kept out of the mesh, so seams between shell halves are sealed rather than letting the
  air in; an opening is left open. It runs in the background: minutes for a small part, about an hour for a drone. It
  stays under your CPU limit (70 % unless you set another in your Highland account) and, past it or when you ask,
  runs on Highland's computers, paid from your prepaid credit. Incompressible, so above Mach 0.3 it says the
  pressure forces read low.
- **Compressible airflow** (`airflow_compressible`, `airflow_compressible_status`): drag, lift, side force and the
  moments from Mach 0.3 up, at an altitude, with the highest Mach on the surface and a finding where a shock forms, from
  [SU2](https://su2code.github.io) (LGPL-2.1): the Euler equations on a gmsh tetrahedral mesh of the parts, plus each
  part's turbulent flat-plate skin friction, named as an estimate. It follows the drag's rise with Mach (compressibility,
  supersonic pockets, wave drag) but not separated drag behind blunt parts, so give it your `airflow` run to compare.
  Checked: NACA 0012 at Mach 0.8 and 1.25° reads CL 0.362 and CD 0.02276 against the published 0.353 and 0.02275; a
  sphere stays subsonic at Mach 0.5 and forms a shock at 0.65, either side of its published critical Mach of 0.562,
  with its stagnation pressure 4 % under the exact one on the coarse mesh and 1 % under on the fine one. Each run is
  first done on a coarser mesh, like airflow, and runs locally or on Highland's computers the same way. About a minute
  for a small part on a laptop, longer for a drone. The first run fetches SU2's own release build (18-26 MB; the Mac
  build is Intel-only, so Apple silicon runs it under Rosetta, on one core) and gmsh.
- **Circuits** (`run_spice`): runs a SPICE netlist in ngspice and returns its measurements.
- **Flight control margins** (`flight_margins`): a multirotor's rate loops as ArduPilot flies them, from the placed
  parts and the rotors (where, which way they spin, their thrust): the motor mix, each rotor's hover throttle, and per
  axis the phase and gain margins of your ArduPilot parameters (or the firmware's defaults), with start gains that
  meet 45 deg and 8 dB. Checked: it reads the Scout's stock gains unstable in roll (-49 deg), as its own study did
  before the real firmware showed the oscillation in SITL. Under a second, no install.
- **Flight sim** (`flight_sim`): ArduCopter's real firmware (4.7.3, SITL) flying a 6-DOF model of the design: holding
  position in wind and Dryden gusts, full stick into the wind, a lost radio (does the failsafe bring it home?), a
  motor out and, given the pack, hovering until the battery failsafe acts (flight time, charge left, where it lands;
  the pack sags, drains and feels the cold), and a hand throw in Throw mode when asked. Reports how far it wandered, tilt, motors pinned, speed into the wind,
  where it landed and any crash. ArduPilot's default battery settings never act: it says so, with the values to set. Your
  own ArduPilot params fly it, less the flight controller's sensors, ports and radio. Checked: a quad holds within
  0.2 m in 5 m/s and lands 0.1 m from home on a lost radio; with one motor out a quad and a hex X come down and an
  octocopter flies on, as ArduPilot's own motor-failure test expects. About a minute for all three cases; the first
  run fetches ArduPilot's own build on Linux (7 MB) or builds it on a Mac (1.4 GB, a few minutes). macOS and Linux
  (Windows: WSL).
- **Fixed wing** (`fixed_wing`): a plane's static margin, stall and top speed, trim (alpha, elevator, thrust) at each
  speed, and its five modes against MIL-F-8785C level 1, from the placed parts and its surfaces given as sections:
  AeroSandbox's vortex lattice (with the wing's downwash on the tail) and AeroBuildup on NeuralFoil polars, then
  [JSBSim](https://github.com/JSBSim-Team/jsbsim) (LGPL) flies the same numbers. Checked: a textbook trainer's
  neutral point within 2 % of the chord of the hand formula; through an elevator doublet and a sideslip JSBSim's
  pitch, roll and yaw rates follow the linear model within 7 % (RMS) and its phugoid period within 2 %. Seconds; the
  first run fetches about 100 MB.
- **Plane sim** (`plane_sim`): ArduPlane's real firmware (4.7.3, SITL) flying the plane `fixed_wing` models, in JSBSim:
  a hand launch and climb to a loiter, the same in wind and Dryden gusts, a lost radio (does the failsafe bring it
  home?), an AUTO circuit and, given the pack, loitering until the battery failsafe acts. Reports the launch (lowest
  point, climb, alpha), how well it holds its loiter circle and height, cross-track round the circuit, where it ends up
  after the radio is lost, any stall or crash. Airspeeds, trim throttle and pitch, and the TECS and takeoff params
  come from the model, under your own params. Checked: a 2 m trainer thrown at 1.25 x stall loiters within 4 m of its
  circle and 1 m of its height, circles 1 m from home after a lost radio and holds a 300 x 200 m circuit within 7 m
  (RMS); a soft nose-down lob stalls and crashes. A minute or two for the four cases. macOS and Linux (Windows: WSL).
- **Flutter** (`flutter_check`): each wing, tailplane and fin panel's flutter speed against 1.2 x the dive speed, from
  its stiffness (EI and GJ, or the bending and torsion frequencies a tap test or `stress_and_modes` gives), mass and
  where its elastic axis and centre of mass sit: Theodorsen strip theory and the V-g method, Highland's speed-jet
  method. Checked on the Goland wing: 138.7 against the published 137 m/s. With `free`, the whole plane free in the air
  as well: the wings bend and twist on a body that heaves, pitches and rolls, the tails riding it (a time-domain
  model, Theodorsen through R.T. Jones's lags: 137.8 on Goland), which finds a flying wing's body-freedom flutter and a
  plane that is statically unstable. Under a second, no install.
- **Turbojet cycle** (`turbojet_cycle`): a turbojet's airflow, fuel, TSFC, rpm and temperatures at its design point
  and off it (part power, a hot day, altitude, flight speed) in [pyCycle](https://github.com/OpenMDAO/pyCycle)
  (NASA, Apache-2.0), and the combustor's flame in [Cantera](https://cantera.org) (BSD-3): a hot turbine, overspeed,
  EGT and surge margin flagged. Checked: pyCycle's own NPSS-checked turbojet benchmark through Scotty's cycle to
  0.1 % (airflow, fuel-air ratio, TSFC, T3, off-design rpm), Cantera's exit within 1.5 % of the cycle's T4. Seconds;
  the first run fetches about 150 MB.
- **Heat** (`heat_check`): every part's temperature over a mission (ground, hover, cruise, in the sun), as a network
  of the parts, the air in each sealed bay, the joints and the air outside, from the design: which part runs out of
  margin first and what a pad, screws, a vent or a fan would buy. Checked against hand sums for one part in still air,
  a board in a sealed box, a motor in its prop wash and the sun on a skin. Under a second, no install.
- **Battery cells** (`battery_cells`): the pack through [PyBaMM](https://github.com/pybamm-team/PyBaMM) (BSD-3),
  a cell model from published measured parameters (the LG M50T 21700 for Li-ion; a Kokam high-power pouch stands in
  for LiPo, which has no published set), at 25, 0 and -20 C with its own heating: volts over the flight, minutes to
  the cut-off, usable mAh, peak cell temperature and the sag, then the same load through flight_sim's own pack model
  and how far apart they are. Checked: Chen2020's LG M50 at 1C, 4.99 Ah against its rated 5.0 (5.13 at 0.1C), and the
  cold taking 27 % at -20 C at 0.5C. About 5 s; the first run fetches PyBaMM (about 330 MB installed).
- **Rotor dynamics** (`rotor_dynamics`): a spinning shaft on its bearings (a turbojet spool, a motor shaft, a long
  prop shaft) in [ROSS](https://github.com/petrobras/ross) (Apache-2.0): its critical speeds, forward and backward
  whirl, each mode shape in words, the Campbell diagram, the log decrement, each critical's separation margin against
  API 684 and the response to an ISO 1940 G2.5 unbalance. Checked: a Jeffcott rotor's critical within 0.2 % of
  sqrt(k/m) and its unbalance response within 1 % of the closed form, a pinned shaft within 1 % of beam theory, and
  Friswell's Example 5.9.5 within 0.1 % of ROSS's documented 834 and 2891 rpm. Seconds; the first run fetches ROSS.
- **Robot arms** (`robot_check`): a robot's MJCF or URDF (MuJoCo Menagerie's models as they are) in
  [MuJoCo](https://github.com/google-deepmind/mujoco) (Apache-2.0): the torque each joint needs to hold the arm and its
  payload at the worst pose, the peak and RMS torque and peak speed along a move (inverse dynamics), the reach and
  workspace, and what the move hits, each judged against the motor's ratings with its margin. Checked: a two-link arm
  within 0.5 % of m g r and a turntable within 1 % of the closed form. Seconds; the first run fetches MuJoCo.
- **Field at the compass** (`compass_field`): the magnets (by their real shape and direction), steel and currents
  at each compass as vectors, with [Magpylib](https://github.com/magpylib/magpylib) (BSD-2): the offset calibration
  takes out against ArduPilot's limit, what swings in flight and the heading error it causes. Checked against a disc
  magnet's closed form, the dipole far off, and check_design's own Biot-Savart. Seconds; the first run fetches Magpylib.
- **Antennas** (`antenna_check`, `antenna_status`): each radio's antenna as a wire dipole, alone in free space and
  then installed in the design's carbon, metal and plastic with the other antennas terminated, in
  [openEMS](https://openems.de) (FDTD, GPL-3): what the body costs it at the horizon and over the sky, a blind side,
  the detuning, and how much reaches each other antenna. Checked: a free half-wave dipole at 73-77 ohm and 2.17 dBi
  (theory 2.15), and the same dipole sealed in a 1 mm carbon box flagged at over 100 dB down. Seconds for a free
  dipole, minutes to an hour installed; `python -m scotty.antenna setup` builds openEMS here, or it runs on
  Highland's computers.
- **Rotor in hover** (`rotor_hover`): a prop's hover rpm, power, figure of merit and a first noise estimate, from its
  blade stations and NeuralFoil airfoil polars. Checked against UIUC's measured props; it reads power 5–18 % low.
- **Ducted rotor** (`ducted_rotor`): the same blades inside a duct, hovering, with
  [DuctAPE](https://github.com/byuflowlab/DuctAPE.jl) (BYU FLOW Lab, MIT): rpm, power, how the thrust splits between
  the blades, the duct and the hub, and what the duct saves against the same blades in the open. The first run fetches
  Julia and DuctAPE through uv (about 1 GB, 10–20 minutes). The tip gap is taken as zero.
- **Stress and vibration** (`part_faces`, `stress_and_modes`): one part's stress, deflection, safety factor and natural
  frequencies from its STEP file, held and loaded on the faces you pick, with [gmsh](https://gmsh.info) and
  [CalculiX](http://www.calculix.de) (both GPL, fetched by uv and conda-forge on the first run, about 100 MB, never
  copied here). Each run is repeated on a coarser mesh to show how settled the answer is. Checked against beam theory
  (deflection within 1.1 %, modes within 0.8 %, with and without a tip mass, held and free) and the NAFEMS LE1
  benchmark (within 0.1 %). Carried parts (a motor and its prop on an arm) ride on their faces as rigid masses with
  their inertia and spin. An assembly (a STEP with several solids, a material each) is bonded where its parts touch,
  and bolted where you say: each bolt is tightened to its preload (or its torque), the parts it clamps can open, and it
  reports its force, shear, stress and safety factor under the loads and whether friction alone would hold the joint.
  Checked: a beam cut in two and bonded bends and rings as one piece (within 0.1 %), and a bolted joint holds its
  preload, carries all of a sideways load and, pulled open, all of the pull (within 0.1 %). Linear materials, no
  friction; a bolted joint takes a few minutes.
- **Vibration against the rotors** (`vibration_check`): those modes set against what the rotors shake the part with,
  once a turn, twice, blade passing and the motor's electrical rate, from standstill to full throttle (a Campbell
  diagram, drawn as an SVG), with a finding for every mode the hover or high-throttle rpm sits on. The modes follow the
  rpm: the spinning props' gyroscopic moments split them (checked against the exact spinning disc on a beam, within
  1.5 %). Full-throttle rpm comes from the motor's KV, resistance and no-load current against the prop's torque.
- **Materials**: one table, `scotty/materials.json`, that every tool reads: E, Poisson's ratio, density, yield, UTS,
  endurance, conductivity, expansion, service temperature and a machining note for 6061-T6, 7075-T6, Ti-6Al-4V, 304,
  17-4 PH, quasi-isotropic carbon, PLA, PETG, ASA, TPU, PA12 and PC, with the source of every value.
- **Fatigue** (`fatigue_check`): each part's endurance limit with Shigley's Marin factors (surface, size, load,
  reliability), its modified Goodman and (for ductile metals) Gerber safety factors, first-cycle yield and its life on
  the S-N line, from numbers or `stress_and_modes` results; over a load spectrum (hours at each rotor order from
  `vibration_check`), Miner's damage sum and the hours to a crack. Checked against Shigley's worked examples 6-2, 6-3,
  6-4 and 6-10 (within 0.2 %). Under a second, no install.
- **FMEA** (`fmea`): a failure modes and effects table from the checks' findings and the parts nothing has checked:
  failure mode, effect, cause, severity, occurrence, detection, RPN and action, ranked. The scores are suggestions; your
  edits are kept in design.json.
- **Requirements report** (`requirements_report`): each requirement in design.json against the run record that proves
  it: pass, fail or unproven, with the record. Only a record of the same design file counts.
- **Boards** (`board_from_kicad`, `check_board`): a KiCad board's connector pins as a device, with kinds from the net
  names; parts whose pin numbers are not the datasheet's; how full each side of the board is.
- **Supply** (`screen_makers`): every maker and its parent against the US, Canadian, EU and UK sanctions and export
  lists. It downloads the public lists; nothing about your design is sent.
- **Machined parts** (`check_machining`): each made part's STEP or IGES checked before cutting:
  thin walls, hole depth, faces a cutter can't reach and how many setups, sharp inside corners, tapped holes, the stock,
  and the simplest way to make it (sheet, lathe, mill, print only if it must be). Printed parts also fail on overhang
  under the self-supporting angle, walls under the process minimum, and trapped powder. A made part with no STEP fails.
  These are Highland's own design checks, run on your computer. Needs Node; the first run installs OpenCascade's
  reader (occt-import-js, LGPL-2.1) from npm.
- **Internal channel flow** (`channel_flow`, `channel_flow_status`): pressure drop (and, with a heat load, the
  energy balance from inlet and outlet enthalpy) through a duct, cooling passage or heat-exchanger channel in
  OpenFOAM. Laminar under Re 2300, k-omega SST above. A coarse mesh screens a bad design before a fine one.
  External airflow stays `airflow`.
- **Tool paths** (`toolpaths`): G-code for a 3-axis mill from a part's STEP: facing, adaptive pocket clearing, wall
  and floor finishing, drilling with peck cycles, and 3D finishing (raster and waterline), with feeds from chip load,
  surface speed and the machine's power. Posts for Grbl, LinuxCNC and Fanuc/Haas. The G-code is then cut on a
  heightmap of the stock to look for gouges, stock left, holder and shank hits and rapids through metal, and timed with
  acceleration; you get the findings and a preview picture. Always dry-run it on the machine first. See
  [docs/toolpaths.md](docs/toolpaths.md).
- **Shop finder** (`find_shops`): machine shops near you, found by your AI's own web search, with a
  request-for-quote email drafted for each, for you to send from your own email.
- **Shop quotes** (`add_shop_quote`): a machine shop's quote for a part, read from the PDF or email you have, goes
  on that part of the parts list. If you say yes for that quote, its numbers go to Highland's rates index (below).
- **Papers** (`search_papers`, `find_open_pdf`, `read_paper`): engineering papers found in OpenAlex or Semantic
  Scholar, the legal free copies of one from Unpaywall, and a paper read into text with its sections, figure and table
  captions and equations: from arXiv first, then the free copies on university repositories and publishers' sites, or
  from a PDF you have. PDFs are read in memory and never saved. Unpaywall asks for a contact email: set
  `SCOTTY_CONTACT_EMAIL`. Free keys make searching faster and less often busy: `OPENALEX_API_KEY`
  (openalex.org/settings/api) and `SEMANTIC_SCHOLAR_API_KEY` (semanticscholar.org).
- **Learning store** (`search_knowledge`, `contribute_knowledge`, `my_contributions`): Highland's library of papers and
  numbers quoted from them, searched by meaning and by word, which grows as Scotty is used: papers
  you read from a free public copy go in (`SCOTTY_SHARE_PAPERS=off` stops it), and measurements or lessons you choose to
  share go in after Highland reviews them. Nothing of yours is sent without your yes, never files. Signed in only. See
  [docs/learning.md](docs/learning.md).
- **Feedback** (`send_feedback`): when a tool fails, you're stuck, or you want something Scotty can't do yet, it
  offers to send Highland a bug report, a question, an idea or praise in your words. A person reads every one and
  answers bugs and questions by email. What ships is in the changelog.
- **Skills**: how to design for real parts and real materials, how to audit a design, how to assemble and look at it,
  and how to run and report a simulation honestly.
- **A reviewer agent** that audits a design from its files alone, so the builder does not mark their own work.

It has learnt from four real designs: a sub-250 g cinewhoop, a turbojet speed drone, a folding throw drone and a
472 km/h electric speed quad.

Not in this version yet: drops with the parts' own flex, and 4- and 5-axis tool paths. Those are next.

## Install

You need [uv](https://docs.astral.sh/uv/) and, for the assembly step, [Blender](https://www.blender.org/) 4.0 or newer.

**Claude Code** (terminal, VS Code extension, desktop app):

```sh
claude plugin marketplace add Highlandmetal/scotty
claude plugin install scotty@highland
```

To update: `claude plugin marketplace update highland`, then `claude plugin update scotty@highland`.

**Any other tool that takes an MCP server** (Claude Desktop, Codex, VS Code with Copilot, Cursor, Gemini CLI, the
OpenAI Agents SDK, Google ADK): start it with

```sh
uvx --from https://github.com/Highlandmetal/scotty/releases/download/v0.44.0/scotty-0.44.0-py3-none-any.whl scotty
```

That is the release's wheel, so you need no git. Always use the full `--from` command: `scotty` on PyPI is an
unrelated project, so `uvx scotty` runs someone else's code. To update, change the version in the command or config
(both `v0.44.0` and `scotty-0.44.0`); for the Gemini CLI extension, `gemini extensions update scotty`.

The exact settings for each tool are in [docs/install.md](docs/install.md). The skills are plain `SKILL.md` folders
under `skills/`; copy them to wherever your tool reads skills from. [AGENTS.md](AGENTS.md) is the short version for
tools that read one.

**Signing in to Highland** (only to use your simulation settings and credit):

1. Ask your AI for something that needs your account: Scotty opens Highland's Approve page in your browser. Or run
   the full command in a terminal: `uvx --from https://github.com/Highlandmetal/scotty/releases/download/v0.44.0/scotty-0.44.0-py3-none-any.whl scotty login`.
2. Click **Approve** (sign in with the emailed code first if you aren't). Your browser goes on to your Highland
   dashboard, which says Scotty is connected, and Scotty carries on. On a computer without a browser (SSH), sign in
   with the emailed code instead: `scotty login` asks for it, or the AI calls `highland_sign_in`.
3. `scotty whoami` says who Scotty is signed in as; `scotty logout` signs it out. Or ask for `highland_account` to check who you are signed in as, your credit, and where each sim runs.

Nothing runs on Highland's computers just because the AI asks for it. Your setting for that kind of sim must be
Highland's computers, or Scotty asks you and you say yes, with the most the job may cost shown.

If Blender is not found, set `SCOTTY_BLENDER` to the full path of the Blender program, or set where `assemble` runs
to Highland's computers in your Highland dashboard. For a machine with no internet, see [docs/offline.md](docs/offline.md).

On Linux, the stress and compressible airflow tools' mesher (gmsh) needs a few system libraries: `sudo apt-get install libglu1-mesa libxcursor1
libxft2 libxinerama1 libgl1`.

## How a design is described

One file, `design.json`, lists the requirements, the parts in build order, the devices and their pins, and the leads.
The format is in [skills/engineering-design/design-format.md](skills/engineering-design/design-format.md).

You can run the checks without an AI:

```sh
uv run python -m scotty.checks design.json
```

## Your data

- Nothing of your work is uploaded unless you say so. Not signed in to highlandmetal.ca, Scotty tells Highland
  nothing at all. Signed in, it sends Highland one thing by itself: the names of the tools that ran and how many
  times (for example airflow 3, toolpaths 1), and which of them failed by the error's type only (airflow:
  TimeoutError 1), so Highland can see what Scotty is used for, what breaks and what to build next. Never a file or
  its name, what you asked, a tool's settings, its results or an error's message. `SCOTTY_USAGE=off` stops it, and so
  does `SCOTTY_OFFLINE=1`. Scotty in ChatGPT or Claude runs on Highland's server, which counts its own tool calls.
- `send_feedback` sends Highland a bug report, a question, an idea or praise, in your words, with your account,
  and only when you say yes.
- When you say yes to
  sharing a shop's quote, `add_shop_quote` sends Highland the quote's numbers (shop, city, date, material, quantity,
  price, lead time) and the part's size (box, volume, area). Never the quote, the model or a file path. Highland uses
  them for real-world cost data; nobody outside Highland sees them.
- Signing in keeps the site's session in `~/.config/scotty/highland-cookies.txt`, readable only by you.
- `find_shops` asks nobody for shops: your AI runs the web search itself. Signed in, it tells Highland the kind of
  shop you looked for, never the place, by the same rule as the tool counts above (`SCOTTY_USAGE=off` stops it).
  Highland counts it by its process, one of a fixed list (CNC machining, sheet metal, laser cutting, 3D printing and
  so on), as a day's total with no account and no place.
- The paper tools send your search words to OpenAlex or Semantic Scholar, a paper's DOI to Unpaywall, and fetch the
  paper from arXiv, Europe PMC or the site holding its free copy. `SCOTTY_CONTACT_EMAIL`, if you set it, goes only to
  OpenAlex and Unpaywall, as they ask. Signed in, a paper read from a free public copy also goes to Highland's
  learning store (`SCOTTY_SHARE_PAPERS=off` stops it); a PDF on your computer never does. A paper's text is kept in
  your temp folder so reading another section of it doesn't fetch it again.
- The tools read the design file you point them at and write pictures next to it, and a run record in `records/`
  beside it (or in `SCOTTY_RECORDS`).
- `report` writes a run's report (one HTML file, your logo and colours) into `records/reports/` and sends none of it.
  `save_report_to_highland` sends one report's numbers, findings, settings, file hashes and pictures to your Documents
  at highlandmetal.ca, only when you ask for it; where your app lets Scotty ask you itself, it asks first. The CAD
  files, their paths and the record stay on your computer (docs/offline.md).
- A run goes to Highland's computers (every simulation: airflow, compressible airflow, antennas, assembly, crush,
  stress, drop, flight and plane sims, fixed wing, flutter, heat, cells, rotors, rotor dynamics, turbojet, compass,
  robot, tool paths) only when your Highland settings say so for that kind, or you say yes when Scotty asks
  (`where: rented`). The default, Ask me, never sends anything by itself. Such a run uploads that run's case to
  Highland: the files the call names, and the files a named design or assembly names inside its own folder (never a
  hidden one, never one outside it). The result comes back into `highland-runs/` beside the design; your own files
  are never overwritten. The machine is wiped when the run ends. Highland deletes the case once the machine has it,
  and the result files 7 days after the run. What Highland keeps, while your account is open, is the run's line in
  your account (its name, cost and headline numbers) and its report in your dashboard's Documents: the numbers,
  findings, settings and pictures, with the model's name, size and file hash, never the CAD. You can delete a report
  there at any time. Results come back marked untrusted, their text cleaned. Don't send export-controlled designs
  (ITAR, Controlled Goods) to Highland's computers.
  Set a kind to Your computer and nothing of it leaves your computer. `SCOTTY_OFFLINE=1` stops every upload.

## Contributing

The most useful contribution is a lesson: a fault a real build had that the checks missed. How to add one,
and the rules every change follows, are in [CONTRIBUTING.md](CONTRIBUTING.md).

## Licence

Apache 2.0. See [LICENSE](LICENSE).

`scotty/bpm.py` is ported, with changes, from [AcousticAnalogies.jl](https://github.com/OpenMDAO/AcousticAnalogies.jl),
Copyright 2023 NASA, Apache 2.0.

`evals/test_duct.py` uses the example duct and centre body from [DuctAPE.jl](https://github.com/byuflowlab/DuctAPE.jl)'s
tutorial, Copyright 2024 Judd Mehr, MIT. DuctAPE itself is fetched when `ducted_rotor` first runs, not copied here.
