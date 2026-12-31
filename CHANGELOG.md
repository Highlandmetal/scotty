# Changelog

Each release in one line. The commits between tags have the detail: `git log v0.37.0..v0.38.0`.
Releases from 0.33 on are tagged and built on GitHub with provenance and an SBOM.

## Unreleased

## 0.47.0 (2026-12-31)

- sweep_model takes `tries` (up to 5000): a space too big for a grid is searched, each batch picked by guesses learned from the variants before and from this computer's earlier sweeps of the model (kept in ~/.local/share/scotty/sweeps, never sent). Every number in the answer is still computed. docs/models.md has the measurements
- New tool `search_design`: a part's sizes searched by simulation (your build_cad script against stress_and_modes, heat_check or airflow). Quick runs explore, full runs confirm, and only a design whose full run held every limit is the answer. On a six-size bracket, 80 tries found 36.4 to 36.5 g where random picks found 60 to 91 g (four starts)
- A sweep on Highland's computers teaches the next search here too, when the same version of the model ran there
- New model `robot_motor`: a robot joint's motor designed on its own magnetic field. Each candidate is a nonlinear field solution, the teeth, stator and steel ring are as thick at each point as the flux there needs, magnets are plain or steered (Halbach), and it is sized to hold its torque with the arm still. It comes with a real drive board that fits, its position sensor, mounts, leads and a winding table. It can also be made with a flat back and a ring of tapped holes for the robot's maker to fasten (`back_screws`), in aluminium or AZ31B magnesium; that base is then solved in 3D as drawn, at the peak torque with a 20 g knock, with cooling webs where they pay, and the bell with its magnets so the air gap stays open. Its search starts from the best motors of six other joints (seeds.json); on four joints it had not seen, a quick search with them came within 1 % of a normal one without. It takes your own numbers for the coil, the joint, the film and the iron
- Corrected: `motor` and `actuator` passed motors that overheat when they hold still. A joint that holds a load without moving gives its motor no air: of 60 random joints 58 passed, and all 58 went over 130 °C held still, by the model's own formulas. `motor` has a new `hold_still` (say yes for a joint or a gimbal) and reports the held-still temperature either way; `actuator` now sizes for it by default, so its motors come out heavier, and nearer the weight of actuators on sale. **Size robot joints again that an earlier version passed**
- Corrected: sweep_model called a variant a pass when its size passed but its built shape failed the model's own checks. It read "4 passed" where all four had failed. Such a variant is now a fail with its reason, the next best is built instead, and best is only ever one whose built shape passed. Models that check the built shape: `robot_motor`, and `heat_exchanger`, whose sweeps in 0.46.0 had the same fault
- Corrected: `actuator` skipped its own diameter when it looked for a lighter one, so a hip allowed 100 mm came out 4 % heavier than one allowed 90
- Corrected: a sweep of a model that starts workers of its own (robot_motor) started a whole computer's worth in every one of its own workers, up to 48 threads on 4 cores; each worker now gets its share
- Corrected: the tool path tool failed on a computer whose own Python is 3.15, which its libraries have no builds for; it and `robot_motor` now ask uv for Python 3.12
- Corrected: stress_and_modes failed on thin discs and walls whose curved elements turned inside out; it now goes on with straight ones
- Corrected: stress_and_modes stopped with "SPRING card without data" when a spring's stiffness came out as a whole number
- Corrected: heat_check gave a part with a mesh and no box (as build_cad leaves one) no outside to lose heat through, and read 1,900 C; it now has its mesh's size
- airflow gives a force under 1 N to four digits: a small pod's 0.0364 N read as 0.036
- New material: AZ31B-H24 magnesium sheet
- check_design reports a motor nobody can run: a motor part with no wiring at all, phases that do not reach one controller, and a controller with no supply or no command. The motor and actuator models say what drive they need

## 0.46.0 (2026-12-30)

- Corrected: the metal print rules said every limit came from a peer-reviewed paper; most were our estimates. 48 of 56 now carry their paper or print shop guide with the sentence (scotty/dfm/print_evidence.json), and most gaps and some powder drains got stricter; the overhang limit is 45 degrees for AlSi10Mg, IN718 and copper alloys. The other 8, how fast a layer's area may jump, are marked as estimates. New: how much strength a thin printed wall keeps (wall_strength)
- Corrected: fatigue_check judged printed metals by the figures for polished bars. It now uses strengths measured on the as-printed skin (AlSi10Mg 50 MPa, not 110), each with its paper; without one, 0.13 x tensile strength
- Printed metals are judged at the yield of the state they ship in: AlSi10Mg stress-relieved 155 MPa (its as-built row is `AlSi10Mg as built`), 316L 440, Ti-6Al-4V 937, IN718 581, IN625 615, CuCrZr 210
- A material is found by whole words: "steel plate" and "titanium plate" were read as PLA
- stress_and_modes reports a safety factor under 1.5, and a bolt that yields, as findings, so they reach the risk report
- Runs started in the same second get folders of their own; they shared one, and one saved answer
- PDFs are read one at a time: several at once crashed the server
- Hosted: STEP and IGES up to 15 MB, one heavy file at a time; a 50 MB one took all the server's memory
- The tool list is 14 % shorter for apps that load it all; a finished airflow run drops its bulky case files; five questions to a store that doesn't answer wait once, not five times
- CI runs every test file, the server's on every push, checks that viewer.html is the build, and gives each long nightly case its own job
- Two versions of Scotty on one computer no longer rebuild the shared CAD environment under each other: one that wants
  other packages gets its own beside it.
- flutter_check takes about half the computing time and drop_study about a tenth less, with the same answers (the
  benchmark cases land on their records exactly).
- sweep_model's engine (scotty/models/sweep.py): optional Bayesian sampling (`strategy="bo"` or `"auto"`), Stage-0 size() refusal before any build, and multi-fidelity coarse-then-full screening when the model has a voxel or mesh field. Default calls stay the Cartesian grid of at most 200 variants
- Learning store: `SCOTTY_LEARN_TOKEN` is sent as a bearer on `/api/learn/search` and `/api/learn/contribute` (and the other store calls), so a headless machine or CI can ask the store without a browser sign-in or `highland-token.json`. Unset, the existing sign-in is unchanged; the token is never logged
- heat_exchanger's build script names every value it reads: params from the build, and the finer gyroid layer the channel tents measure, so CI's undefined-name check passes
- run_model asks Highland's learning store and reads the local alloy DFM table before size() and build(), and hands a model that accepts it a PreBuildContext (cited numbers, correlations, wall and overhang limits). A size() that does not take the extra argument still runs as before. The store being offline, signed out or slow never stops a build; the day's cache is reused so the same question is not asked twice
- run_model, sweep_model, compute_frame and check_design now ask Highland's learning store by themselves, and answer with `knowledge`: cited guidance for the model, material and process, and after a failure or a safety or function finding, cited fixes for it. Scotty asks you once before the first one: it sends the model's name, the material, the process and what kind of failure it was, in plain words (three at most), without numbers, names with symbols or file paths. Without your yes, or with "Keep my designs on this computer" on at highlandmetal.ca, nothing goes; `SCOTTY_KNOWLEDGE=on` or `off` answers for you. Answers are kept a day in `~/.cache/scotty/knowledge_cache.sqlite`, and a store that can't be reached never stops a build
- search_knowledge asks a second time when the store has a server error, then says plainly that nothing came from it
- Rules for laser powder bed printing by alloy (`scotty/dfm`): thinnest wall, gap, overhang, bridge and powder drain for Ti-6Al-4V, 316L, AlSi10Mg, Inconel 718, CuCrZr, GRCop-42 and Maraging 300, each with its papers. Python only: no tool uses them yet
- blender-assembly skill: final renders take their materials from Poly Haven and ambientCG, never mixed by eye
- New tool: compute_frame grows a limb, link, foot, palm or mounting plate from its loads: the lightest machinable shape that holds them, solved in 3D, with every try in the answer. Cables get grooves led where the metal works least, and a mount that gives off heat pulls metal to it; it says when the frame's own skin can't shed the heat
- check_machining no longer calls a channel milled from its open side a narrow pocket as deep as the part is long
- New tool: make_or_buy says buy, make or still open for each part from its needs and the options looked at. Frame is always made; a bought part that does the job wins unless making it is cheaper at two real prices; no price is guessed
- Field parts (scotty/fields.py): shapes as distance fields on a grid for what a STEP kernel can't hold, used from a build_cad script with `import fields`. Say where the fluid goes and grow the metal round it (offset), so walls are the thickness asked by construction; gyroid, box, cylinder, half-space; its own marching cubes; and measures on the result (separate hollows, least wall, sealed pockets filled, metal that starts in mid-air when printed). A field part is a closed mesh: STL only, no STEP
- Model: heat_exchanger, a water-to-water block for laser powder bed, the first field part: a gyroid core with the two waters a wall apart, sized as the smallest that moves the heat within the pressure drop; 45 degree funnels, tents over the channels and keels under the ports so it prints without support. Heat as a low and a formula estimate (the formula is 3 % off a printed metal gyroid in air and 2 to 3 times high against a plastic one on water); none built or tested
- heat_exchanger corrects what it only warned about: wide ports carry their own roofs, a thin skin no longer crumbles or leaves walls hollow, and a cell too coarse to stand (over 14 mm) or a core of broken cells is answered with the nearest size that prints without support. Measured on 834 blocks
- A model may measure the shape it built: build.py sets `facts`, and an optional verify() turns them into checks after the build
- Five printed metals in the materials table, from makers' data sheets: 316L, Ti-6Al-4V, IN718, IN625 and CuCrZr, as printed and beside the bar rows; rows that print are marked with the process and the thinnest wall, and heat_exchanger takes those only
- Field parts are thinned and written as 3MF beside the STL: the default heat exchanger is 13 MB, not 180. The thinned mesh is kept only if it is closed and measured within 6 % of a wall of the full one. Rented runs send the 3MF back whatever its size
- A field part can carry its outside as a solid, written as a STEP for make_drawing and assemblies; the drawing says the inside is in the print file, and check_machining leaves such a part alone
- make_drawing calls out holes that face each other on one axis (they were dropped), and always gives the distance to the part's far end (a part with more than six steps along an axis lost it)
- run_model's motor: it picks the lightest motor that passes every limit, where it took the first that stayed cool on one path of sizes and could take a thick low-pole one (a 1,077 W robot knee came out at 1,539 g; 577 g now), so a wider envelope never gives a heavier motor, and `set_by` says which limit set the size. With no envelope the lightest is wide and thin: set `max_diameter_mm`. A motor takes 0.1 to 1 s to size, up to 3 s for several kilowatts at low rpm (was 0.05 s)
- New model `actuator`: torque and speed at a robot's joint in, the lightest planetary-geared actuator out, every gear, pin, bearing and motor part its own solid, ready for `assemble_in_blender` ([docs/models.md](docs/models.md#the-actuator)); checked on AGMA's tables and by mass against four actuators on sale (19 to 33 % lighter than they are), none built yet
- Motor model: `peak_nm`, a torque held for 1 s at the design speed, is a limit it sizes for, so a robot joint's motor holds its peak for a few percent more mass; the search is twice as fast
- check_machining: the radius along a pocket's floor or a rib is judged by its depth from the side a cutter comes in, not by its length (an open I section's R2.5 fillets failed as "412 mm deep"); a closed pocket's deep, tight upright corners still fail
- stress_and_modes solves a mesh under 15,000 elements on one core and a bigger or bolted one on four, not on all of them: all ten of a laptop's were slower than four at every size, and slowed every other run beside them (`SCOTTY_CORES` still decides when set)

## 0.45.0 (2026-12-15)

- Install with `uvx highland-scotty@latest`, which gets the newest release each time it starts; an older command with a version in it stays on that version until you change it once ([docs/install.md](docs/install.md))
- Releases wait for the tests on the tag, then update PyPI (`highland-scotty`, as `scotty` there is someone else's) and hosted Scotty by themselves ([docs/releasing.md](docs/releasing.md)); hosted Scotty's `/health` says its version
- flight_sim and plane_sim on Linux: ArduPilot replaced its 4.7.3 files with another build of the same commit on 14 Dec, and Scotty stopped there; it now takes that build, still refuses a file it wasn't checked on, and then builds the pinned commit from source (git is needed, and it takes longer); a build that fails says why
- Claude Desktop: the extension's description no longer offers a machining price
- Signed in, the first tool count of a session goes out at once on a computer started less than two minutes ago too
- run_spice: a netlist or a downloaded model can no longer run a command on your computer (a `.spiceinit` beside it, an include with a space in its name and a `*ng_script` first line each could); ngspice now runs fenced, as build_cad's scripts do
- build_cad refuses the home folder and its settings folders as out_dir; a plot in vibration_check and rotor_dynamics is an .svg, and never overwrites another kind of file; assemble clears only a folder it made
- The sign-in never follows a redirect to another site
- Models: every propeller is a closed solid (3-blade ones had open edges at the tips); small motors get M2 mount bolts where M3 bosses would reach the bearing, and one with no room for them is refused. Every model is now tested across its whole range (`evals/test_design_space.py`)
- airflow with SU2 settles the same on any number of cores (a NACA 0012 never settled on 64 threads), and Scotty counts the cores a container may use, not the whole host's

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
