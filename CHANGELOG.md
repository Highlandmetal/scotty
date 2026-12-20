# Changelog

Each release in one line. The commits between tags have the detail: `git log v0.37.0..v0.38.0`.
Releases from 0.33 on are tagged and built on GitHub with provenance and an SBOM.

## Unreleased

- channel_flow: heat_W is a wall heat flux and the energy balance uses inlet and outlet enthalpy; snappyHexMeshDict includes errorReduction; laminar ducts (Re under 2300) run laminar, turbulent ones k-omega SST with near-wall layers
- print DFM on large meshes: wall and trapped-powder checks use a triangle spatial index so a 100k-triangle STL finishes in seconds; short self-bridging overhang patches (gyroid saddles, small channel roofs) pass while a long unsupported ceiling still fails
- channel_flow: a run_dir with spaces is staged in a spaceless cache folder and status/result are written back; mesh=fine no longer tells the user to re-run mesh=fine
- check_machining: additive parts marked form=mesh are checked by print DFM and are not failed for lacking a STEP; a machined part with no STEP still fails
- flight_sim and plane_sim: ArduPilot republished the Copter-4.7.3 and Plane-4.7.3 Linux SITL builds on 14 Dec 2026 (same tag commit); the pinned sha256 values follow those files so the Linux fetch is not refused
- check_machining: a made part with no STEP or IGES fails (grown and generated parts are not skipped); printed parts fail on overhang under the process's self-supporting angle (45 deg unless set), walls under the minimum, and trapped powder or a drain too small; machining fails stay function, not a silent skip
- stress_and_modes: safety_factor uses the local peak at holes and concentrations, not the average; a local peak over yield fails even when the bulk stress passes
- channel_flow: internal channel, cooling-passage and heat-exchanger flow in OpenFOAM (steady RANS, k-omega SST), with residual, mass and energy balance checks, mesh independence under 2 %, and a coarse screening run that stops a bad design before a fine mesh
- design_heat_pipes: what a drawn heat pipe really touches, measured from the parts; new ones bent round the real parts, flattened where room is thin, with what they carry in every attitude (a wick law fitted to a maker's measured curves) and their source's temperature
- grow_heat_spreader: a cap from a chip to a heat pipe, or a sink's shoe, its shape grown by topology optimisation clear of every other part, set against the best ordinary shape of the same mass; written as finished and as printed, with stock on the faces machined afterwards
- check_clean: every part against every other from the shapes alone, no Blender: clashes and how deep, gaps against the design's own rule (`clean`), joints that don't meet or meet over less than they claim, parts nothing holds, and parts that can't be put together or taken apart in straight lines, alone or in groups (43 parts in under a minute)
- make_clean: the computer repeats rebuild and check on its own: it changes only the sizes you name in a build_cad script, keeps what helps, and stops when nothing is wrong or says what it can't fix; a rule or a joint is never its to change
- check_machining names the simplest way to make each part (cut from sheet, lathe, mill, mill with the part tilted, print only where no cutter can make it), and says when a part said to be printed needn't be; parts drawn at an angle, as they sit in the assembly, are laid square first; `clear_holes_mm` tells it which holes are not threads
- check_machining, fewer false alarms: the fewest sides that reach every face (a two-sided plate was read as three), the fillet round a pocket's floor, specks of faces, and holes that come out through a round face
- Asking which points lie inside a part is up to about 100 times faster on a big mesh (design_heat_pipes, grow_heat_spreader, route_wires, check_clean): the points are sorted into cells first; same answers
- route_wires: a design's wires, plugs and ties worked out by computation instead of by the AI: least-cost paths round the real parts, laid as elastic rods within each wire's bend radius, gathered into looms, tied to real surfaces, graded the same way before and after; pictures of the real conductors in Blender and one STEP of the harness. `scotty/wires.json`: 33 wires and 24 connectors with their makers' sizes

## 0.44.0 (2026-12-14)

- Highland quotes are gone: highland_price and highland_send_quote are removed, locally and hosted (Highland is a CAD and simulation platform, not a machine shop); add_shop_quote still records other shops' quotes, and check_machining and find_shops stay
- airflow where: rented no longer needs OpenFOAM on your computer (it stopped with the install hint; the machine has its own)

## 0.43.0 (2026-12-14)

- airflow: a steady run stopped at its iteration cap without settling now goes on in time and is averaged, as one swinging over 5 % did (a sphere with transition: true drifted 0.078-0.089 for 1000 iterations and was read wherever it stopped)
- build_cad: each part's STEP file names the part by its id and states its material and density (the standard material property), and a script that makes several parts also writes them all in one file, `out_dir/<script name>.step`; the studio on highlandmetal.ca and CAD programs open it named, in its materials

## 0.42.1 (2026-12-14)

- Validation on Highland's computers: every rented kind with a published case has run there and gives the same answer as on your own computer (docs/validation.md, `evals/validation/rented.py`)
- The exact-repeat cache no longer answers with a run that failed: a rented run that ended in an error (a machine fault since fixed) runs again

## 0.42.0 (2026-12-14)

- Install without git: every documented `uvx` command now runs the release's wheel (`uvx --from https://github.com/Highlandmetal/scotty/releases/download/vX.Y.Z/scotty-X.Y.Z-py3-none-any.whl scotty`); the docs warn that `scotty` on PyPI is someone else's project, say how to update each install, and add a PowerShell line for VS Code
- Claude Desktop: each release attaches scotty.mcpb, and the docs link to the latest (the old download link was gone)
- `scotty --help` and `scotty --version` print and exit (they started the server and seemed to hang); the server tells the app its version
- Signing in: the dashboard Approve leads to says Scotty is connected; a second tool asking while the Approve tab is open says to use that tab; the browser's callback no longer stalls on an idle connection; a slow token refresh keeps its lock (no two refreshes racing)
- A missing permission (403) says so and how to reconnect, instead of opening the Approve tab for someone already signed in; signing out offline says to disconnect Scotty in Settings on highlandmetal.ca, as the site still has it
- Windows: the sign-in and keys are kept in %APPDATA%\scotty (moved from %USERPROFILE%\.config\scotty, so nobody is signed out)
- Hosted: a request with no token gets a plain sign-in challenge (no `error`, RFC 6750); a bad token still gets `invalid_token`
- send_feedback replaces request_feature: a bug report, a question, an idea or praise, in the user's words, on their
  yes; Scotty offers it when a tool fails or its answer looks wrong, when the user is stuck, or when they want
  something no tool does. A person at Highland reads every one and answers bugs and questions by email
- Signed in, Scotty also tells Highland which tools failed, by the error's type only (airflow: TimeoutError 1, or
  `error` for an answer that says it failed), never the message, a file or an argument; same rules as the tool counts
  (`SCOTTY_USAGE=off`, offline or signed out: nothing is sent)
- Signing in from your computer: once you click Approve, the browser goes on to your Highland dashboard instead of a page that says to close the tab. `scotty login` no longer exits before the browser has its answer (it could leave a blank page), the Approve page waits 15 minutes (was 5), and a failed sign-in no longer says admin accounts can't connect
- docs/credibility.md: every tool and model against seven credibility questions (code and solution verification, validation, input pedigree, uncertainty, traceability, use history), a level for each, the gaps ranked; no claim of compliance with any standard. New verification case: heat_check's time stepping within 0.4 % of an independent integration (evals/validation/heat_transient.py)
- rotor_hover validated on all 96 UIUC props with a measured geometry (evals/validation/rotor_hover_uiuc.py): thrust -0.2 % mean, 8 % mean error; power -1.6 %, 10 %. It now warns when the chord passes 0.85 of the local radius inboard (measured blades that wide read 26 % high), and the propeller model's chord is capped there (docs/validation.md)
- Models: list_models and run_model turn a spec into a part and its checks with fixed code, no language model in the
  loop (docs/models.md). The first is a hover propeller sized on rotor_hover's method, with blade-stress and
  printability checks; out-of-range spec values are refused with the range
- sweep_model: a model over a grid of specs (200 at most) in worker processes under the CPU limit; every variant sized and checked, the best few built, ranked by a number you name, with the Pareto set for two; the table as CSV
- A rented run's long error keeps its end (the first 100 and last 196 characters), so a traceback says what went wrong
- airflow on Highland's computers (where: rented) no longer fails before sending: the run took its local core count, which a rented run has none of (int(None))
- Rented runs: an error longer than 300 characters keeps its start and its end (100 + 196), so a traceback's last line is no longer cut off
- build_cad: the script runs at most 4 threads (OCCT pool, OMP, OpenBLAS, MKL; 2 malloc arenas) under its memory cap, and a script stopped at timeout_s says where it was (file:line); an 8 s propeller ran past 120 s on a 128-core rented host
- Model: heatsink, a plate-fin heat sink sized as the lightest that holds the base's temperature in still or ducted air (Bar-Cohen & Rohsenow, Teertstra, fin efficiency, pressure drop), 1.3 % off a measured sink; materials gain printed AlSi10Mg and C110 copper; a model's spec field can be one of a few words (docs/models.md)
- run_model and sweep_model on Highland's computers (where: rented, kind models): the spec and grid checked here first, no file sent, every core of the machine on the sweep, the table and built variants back in the run folder; a rented result's small files come back first and any that don't fit are named (left_on_machine); an out_dir is never read or sent. Needs the site's models kind, not live yet
- Pictures for the AI: show_model, build_cad, run_model, import_step and assemble_in_blender add one small grey picture of the result (four views, drawn with numpy, about 800 tokens) after their unchanged text; SCOTTY_PICTURES=off stops it (docs/hosted.md)
- Model `pack`: a battery pack from a voltage, a current and a run time: the series x parallel count (the fewest cells that pass), 21700 cells in holders with nickel strips or a pouch stack as geometry, mass, sag, heat and a strip check, on flight_sim's battery model (docs/models.md). A model's spec can name a choice from a list, and a model can give each part its own material
- Models: an outrunner brushless motor (`motor`): shaft power, rpm, voltage and an envelope in; stator, winding, Kv, resistance, losses, temperatures, mass and eight parts out, by formula (no field solution); compared with one real motor's published figures in docs/models.md, not built
- build_cad and the models on Windows: the script's process is given a home folder (without one every build failed there)
- Model `motor` against twelve makers' outrunners (7 fit, 5 held out): resistance now 0.92 / 0.99 of theirs (was 0.74) with the stator's coat and a rounded turn; idle current 1.01 / 1.37 (was 0.58) with friction, windage and a no-load factor from the fit motors; length 0.92 / 0.80 (was 0.66) with the prop mount and mount bosses drawn; current density limit 40 A/mm² from the makers' points; the winding temperature is still unvalidated (docs/validation.md)
- Models checked against measured data (docs/validation.md): `pack` loses heat from its own surface to still air (was a fixed 0.5 W/K: a lone cell read 76-95 % cool), its strip is a link welded to the cans on Nickel 200's data, and its capacity matches Molicel's curves within 3.1 %; AlSi10Mg and C110 copper rows from EOS's and Aurubis's data sheets
- find_shops no longer asks Google Maps through Highland: it gives the agent the web search to run with its own web
  search, works with no sign-in and offline, and (signed in) tells Highland only the kind of shop, never the place

## 0.41.0 (2026-12-11)

- request_feature (ask Highland for something Scotty can't do yet, on your yes); signed in, Scotty sends Highland the
  names of the tools that ran and how many times, nothing else (`SCOTTY_USAGE=off` stops it; not signed in or offline,
  nothing is sent). The README's Your data says exactly what goes

## 0.40.0 (2026-12-11)

- every simulation can run on Highland's computers (scotty.remote); the learning store (search_knowledge,
  contribute_knowledge, my_contributions; read_paper adds public papers when signed in; search_papers asks OpenAlex and
  Semantic Scholar together); run reports (report, save_report_to_highland, report_look_from_highland); not signed in,
  sims no longer ask the site for account settings; CONTRIBUTING, CODE_OF_CONDUCT and issue templates

## 0.39.0 (2026-12-11)

- every tool validated or listed, Phase 1 offline gate, joints on a bigger face, records beside the design

## 0.38.0 (2026-12-11)

- flutter fit to coupled modes, the free-body flutter fix

## 0.37.0 (2026-12-10)

- security (build_cad sandbox, hosted limits, cleaned run text, safe archive reads), physics (Yates strip flutter with stall delay, three-mesh grid convergence index, airflow mesh band), cleanup (dead code and data removed), OpenAI review hints on hosted tools, and the fresh-eyes review fixes

## 0.36.0 (2026-12-10)

- build_cad and make_drawing (CAD from a build123d script, GD&T drawings); toolpaths with Grbl, LinuxCNC and Fanuc/Haas posts and heightmap verification; fatigue_check, fmea, requirements_report and one sourced materials table; scotty host (hosted MCP), scotty login/logout/whoami and a Claude Desktop bundle; 3D viewer (show_model, results on the model); airflow transition prism layers and the smooth-body low-Re finding; runs off your computer are on Highland's computers, paid from credit

## 0.35.1 (2026-12-10)

- flight and plane sims no longer stop on Windows when the status is read during a progress write

## 0.35.0 (2026-12-10)

- paid runs only with the user's setting or own yes; sign-in code through the host; highland_account; install docs for 8 hosts; sim accuracy (flutter, airflow, FEA, heat, drop, rotor); result cache; uncertainty bands; log_test and calibration

## 0.34.0 (2026-12-10)

- robot_check, a robot arm's holding torques, moves, reach and collisions in MuJoCo

## 0.33.0 (2026-12-09)

- security for buyers who need it, both sides of the rented path

## 0.32.0 (2026-12-09)

- CAD import, Blender anywhere, run records, offline mode, validation, audit fixes

## 0.31.0 (2026-12-09)

- flutter_check free: the whole plane free in the air

## 0.30.1 (2026-12-09)

- Windows-safe run check, sphere side force against q·A

## 0.30.0 (2026-12-09)

- airflow_compressible (SU2) and crush_check (OpenCourant)

## 0.29.0 (2026-12-09)

- rotor_dynamics (ROSS) and plane_sim (ArduPlane SITL), Python 3.12 for the compiled workers

## 0.28.0 (2026-12-09)

- battery_cells, PyBaMM cells in the cold against flight_sim's pack

## 0.27.0 (2026-12-09)

- turbojet_cycle, pyCycle cycle and Cantera flame, checked on pyCycle's NPSS benchmark

## 0.26.0 (2026-12-09)

- flutter_check, each surface's flutter speed by strip theory and V-g, checked on the Goland wing

## 0.25.0 (2026-12-09)

- antenna_check, each radio's antenna free and installed in openEMS, local or rented

## 0.24.0 (2026-12-09)

- fixed_wing, a plane's static margin, trim and modes, checked in JSBSim

## 0.23.0 (2026-12-09)

- compass_field, the field at each compass as vectors with Magpylib

## 0.22.0 (2026-12-09)

- heat_check, every part's temperature over a mission as a lumped heat network

## 0.21.0 (2026-12-09)

- flight_sim throw case, ArduCopter's Throw mode from the hand

## 0.20.0 (2026-12-09)

- flight_sim flies on the pack; a battery case to the failsafe

## 0.19.0 (2026-12-09)

- flight_sim, ArduCopter's real firmware flying the design in wind, radio loss and a motor out

## 0.18.0 (2026-12-08)

- flight_margins, a multirotor's rate loops as ArduPilot flies them

## 0.17.0 (2026-12-08)

- airflow seals seams into a closed skin (snappyHexMesh leak closure)

## 0.16.0 (2026-12-08)

- airflow, OpenFOAM on the user's machine

## 0.15.0 (2026-12-08)

- drop_study, the drops run in time with MuJoCo

## 0.14.0 (2026-12-08)

- assemblies in stress_and_modes, bonded where parts touch, bolts with preload and contact

## 0.6.0 (2026-12-07)

- what the speed quad's audit knows

## 0.5.0 (2026-12-07)

- KiCad boards, ngspice, drop estimate, magnets and steel at the compass

## 0.7.0 to 0.13.0 (2026-12-07 to 12-08)

- Not tagged; their commits are in `git log`.
