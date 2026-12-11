# Scotty for aerospace, defence and nuclear

Started 9 Dec 2026. The model: the core stays free and open source; firms pay for an install on their own machines,
the proof that the numbers are right, support, and tools built for them.

## What stops these buyers today, and the fix

| Blocker | Fix | Status |
|---|---|---|
| "Show me your validation" | `docs/validation.md`: every tool against published cases, with mesh convergence and the error stated | Started |
| Their parts are STEP files from CATIA, NX, SolidWorks | `import_step`: a STEP assembly becomes a design file plus meshes | Started |
| Controlled data can't leave the building (ITAR, Controlled Goods, nuclear export rules) | Offline mode: fetch every solver once, then a switch that refuses any network call | Started |
| Results need to be evidence | A run record beside every result: inputs, file hashes, Scotty and solver versions, settings | Started |
| Company IT won't install Blender | Blender stays, headless. A dashboard setting (where `assemble` runs: auto, local, rented) sends it to Highland's computers when they don't want to install it, paid from their credit. Controlled work: the customer's own VM, with Blender's portable Linux build in the offline bundle | Started |
| Nuclear needs neutronics, thermal-hydraulics, shielding, seismic | OpenMC and friends, only after one or two nuclear firms say they would pay | Waiting on buyer calls |

## Phases

1. **Ready to show (this work).** The fixes above, merged and tested on Linux, Mac and Windows.
   - Exit: a fresh offline install runs a STEP assembly through stress, airflow and flutter, and every result has a run
     record.
     Passed on a Mac 11 Dec 2026 (fresh caches, prefetch, then offline with the network blocked): a three-solid wing in
     about two minutes, every record beside the design and marked offline. Fixed on the way: joints where one face
     lies wholly on another were missed, airflow's result record sat in the cache, and Scotty still tried Highland's
     site offline. Rerun before a release: `uv run pytest -m nightly evals/test_offline_gate.py`. Linux and Windows
     not yet.
   - Exit: `docs/validation.md` covers every tool.
2. **Enterprise offer.** An install guide for a closed network, sign-on through their company login on the dashboard, an audit log,
   a support plan, a price. A page on the site ("coming soon" with a wait list until the first contract).
3. **First buyers.** Innovative Solutions Canada and DND's IDEaS (the owner applies); one aerospace startup on the
   hosted dashboard; one prime or SMR company for a paid pilot.
4. **Custom tools.** Fixed-price builds for what pilots ask for (nuclear tools here, if they pay).

## Rules for this work

- Highland's computers are for uncontrolled work only. Nothing in the enterprise path may need them.
- Validation states the error honestly, including cases where Scotty is off; nothing is tuned to hit a published number.
- No customer files in tests: validation cases are public benchmarks built from their published geometry.
- Results support an engineer's decision. The run record and report say so.

## Making the sims better (from docs/validation.md, 9 Dec 2026)

In order, safety first. Each fix is checked against its benchmark, never tuned to it.

1. **Airflow on smooth round bodies reads about half the drag** (sphere 0.25 vs 0.47): the turbulence model trips the
   flow at the nose. Add a transition model (k-omega SST LM / gamma-ReTheta) as an option, and warn on smooth bodies
   until then. Sharp-edged bodies are fine (cube -0.5 %).
   Tried 10 Dec: transition (kOmegaSSTLM, the wall resolved) gets the laminar separation but closes the steady wake,
   so the sphere reads lower still (0.05-0.15); it stays opt-in, and smooth bodies under Re 3e5 now get a
   `smooth_body_low_re` finding. The real fix is scale-resolving (DES/LES) on Highland's computers.
2. **Bare-metal heat reads 19 % cold**, the unsafe side. Fix the bare-metal emissivity and film terms against
   Churchill-Chu; until then the tool should add margin and say so.
3. **The mesh check misses errors at holes** (plate Kt 2.4 % low, check says 0.5 %): refine by a fixed factor, not
   by curvature, for the second mesh.
4. **Flutter on swept wings reads 20 % low** (AGARD 445.6, the safe side): add sweep to the strip theory (or a
   doublet-lattice option) so swept wings aren't over-penalised.
5. **SU2 airfoil lift jumps 4-8 % between meshes**: a mesh study built into the tool, as stress_and_modes has, and
   the ONERA M6 wing on Highland's computers.
6. **Rotor power reads 5-18 % low**: calibrate the profile-drag term against UIUC data across more props, and report
   the band.
7. **Every tool through the server in tests** (the validation found four flight tools broken that way): evals/test_server.py
   now covers them; extend it to every tool.

Robotics is mapped in docs/robotics-sims.md: arm, grasp, balance and fall checks run on a laptop (MuJoCo, Pinocchio,
Crocoddyl); RL policy training is a GPU kind on Highland's computers. Isaac Sim's licence bars running it as a service for others.
