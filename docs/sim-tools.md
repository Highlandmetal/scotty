# Simulation tools for Scotty

Written 7 Dec 2026. This is research only: nothing was installed, run or changed. Prices are from 7 Dec 2026.

Marks used below:
- **(est)**: my own estimate, not a measurement.
- **(unverified)**: I could not confirm it from a primary source.
- **(Highland)**: measured on Highland's own runs, from `Highland/scripts` or the spear CFD log.

Two rules come before the table:
- **Cost on Highland's computers.** "Billed" means the machine's hourly price × 1.4.
- **Free/GPL tools.** Scotty calls them as separate programs that the user installs on demand. They are never copied into Scotty's repo or package. Scotty then stays Apache-2.0, and Highland can run them for paying users (see [Licences](#licences-what-is-safe-and-the-traps)).

## Summary

| Simulation | Pick (runner-up) | Runs where | Licence OK for paid use on Highland's computers? | Rough cost a run (billed) |
|---|---|---|---|---|
| External aero, incl. compressible to Mach 0.6 | **OpenFOAM** v2606 (SU2 for the jet's compressible runs) | Laptop for coarse runs (1–3 M cells); a 64-core CPU on Highland's computers for fine runs and batches | Yes (GPL-3) | Laptop $0. Highland's computers: about $0.14 a coarse run (2.6 M cells), about $1.30 a fine compressible run (7.8 M cells) (Highland) |
| Props and ducted fans | **NeuralFoil + AeroSandbox** blade-element model, with **DuctAPE** (or DFDC) for ducts (OpenFOAM actuator disk / MRF) | Laptop, seconds to minutes | Yes (MIT; DFDC GPL) | $0 |
| Structural FEA, static and modal | **CalculiX** + gmsh (scikit-fem, already used) | Laptop | Yes (GPL-2) | $0; minutes |
| Drop and impact | **MuJoCo impacts + FEA stresses**, the method Highland already uses (**OpenCourant**, the OpenRadioss fork, for true explicit FEA) | MuJoCo on a laptop; OpenCourant on Linux (yours or Highland's computers) | MuJoCo yes (Apache-2.0). OpenCourant yes, but AGPL-3 and a closed input-reader binary: see traps | $0; 10–60 min. OpenCourant about $0.10–1 a drop case (est) |
| Flutter and resonance | **Highland's beam + strip-theory V-g model**, packaged; modes from CalculiX (SHARPy) | Laptop, seconds | Yes (own code; SHARPy BSD-3) | $0 |
| Thermal: ESC, motor, boards, hot section | **Lumped heat network** in Python; **CalculiX** for conduction in parts; OpenFOAM `chtMultiRegionFoam` when airflow decides (Elmer) | Laptop; conjugate CFD on Highland's computers | Yes | $0; conjugate CFD about $1–5 (est) |
| Prop noise | **Compact F1A tonal + Brooks–Burley broadband** on the blade-element loads; **AcousticAnalogies.jl** as the reference (FLOWUnsteady); plus the bench mic | Laptop, seconds | Yes (Apache-2.0). FLOWUnsteady's FW-H uses PSU-WOPWOP, licence unverified | $0. A resolved LES + FW-H case: about $15–60 on Highland's computers (est) |
| Flight dynamics and control | **ArduPilot SITL** (real firmware) on Scotty's Python 6-DOF for multirotors; **JSBSim** for the jet (PX4 SITL) | Laptop | Yes (GPL-3 run as a separate program; JSBSim LGPL) | $0 |
| Antennas in carbon | **openEMS** (Palace; NEC2 for bare wires) | Laptop (Highland ran 0.15–6.3 M cells on the Mac) | Yes (GPL-3; Palace Apache-2.0) | $0; big sweeps about $0.50/h on Highland's computers |
| Magnets and compass | **Magpylib** (Elmer when steel matters) | Laptop | Yes (BSD) | $0 |
| Motors (EM) | Don't simulate bought motors: use KV, Rm and I0 plus the bench. For our own motor: **Elmer** (FEMM, Windows only) | Laptop | Elmer yes. FEMM: running is fine, but it can't be bundled into anything paid | $0 |
| Battery pack, incl. cold | **PyBaMM** | Laptop | Yes (BSD-3) | $0 |
| Turbojet cycle and rotor | **pyCycle** (cycle), **Cantera** (combustion), **ROSS** (rotor critical speeds) | Laptop | Yes (Apache-2.0, BSD-3) | $0 |

**Machine prices, 7 Dec 2026** (per hour, one GPU, before the × 1.4):
- **RTX 4090:** $0.33–0.47/h.
- **RTX 5090:** $0.42–0.67/h.
- **A100 SXM:** $0.42–0.90/h.
- **H100 SXM:** $1.74–2.37/h.
- **Machines with 64 or more vCPU:** from $0.27/h (old Xeon or EPYC 7B13), $0.79/h typical. A CPU job runs on a GPU machine with many cores, as the spear CFD did.

## What Highland has already run, and what worked

| Job | Tool | Where | Result |
|---|---|---|---|
| Spear jet drag, stability and compressibility (82 logged runs) | OpenFOAM v2606: `simpleFoam` k-ω SST, `rhoSimpleFoam` at Mach 0.49, snappyHexMesh | Mac, then remote 64-vCPU EPYC 7B13 machines | **Worked.** Fine 7.8 M-cell runs matched the drag model within 1% (84.8 vs 85.4 N). Cost: $2.37 for about 23 coarse runs, $3.90 and $2.80 for two fine batches. Problems: `rhoSimpleFoam` went to −4,611 K in one cell until the temperature was limited; some steady runs never settled. |
| Speed-quad drag | OpenFOAM, same method | Mac, 6 cores, 15 min mesh + 20–60 min solve | Worked |
| Whoop duct, 21 sections | OpenFOAM, axisymmetric actuator disk | Mac | Worked. The tip-gap penalty matched measured data (58% of the benefit kept against 60% in Martin & Tung / Pereira) |
| Scout airframe and the arm under the rotor | OpenFOAM, actuator disk; an MRF case written, not run | Mac | Worked |
| Prop performance and stress (Scout) | AeroSandbox + NeuralFoil blade-element model | Mac, about 70 s | Worked; it reproduced prop7's hover within 8% |
| Arm and panel modes, flutter of arms (Scout) | scikit-fem solid FEM | Mac, about 25 min | Worked |
| Whole-jet free-free flutter | Own beam FEM + Theodorsen strip theory, V-g | Mac, seconds | Worked. It checks itself against the Goland wing (137 m/s published) |
| Crashes and drops (whoop, Scout) | MuJoCo 4.0.1 rigid bodies + scikit-fem / gmsh FEA | Mac: 10–60 min a study | Worked. The contact law decides the answer: whoop feet gave 1.16 kN under one law and 3.0 kN under another, and only a bench test settles it |
| Throw, wind, failures on the real firmware (Scout) | ArduPilot 4.7.3 SITL, JSON backend + Python 6-DOF | Mac (it needed a local patch for the macOS linker) | Worked |
| Gusts and PID start (whoop); launch to landing (jet) | Own Python 6-DOF + controller | Mac, about 15 min | Worked |
| Antennas inside carbon (Scout) | openEMS FDTD | Mac. A high-Q GPS patch needed "hours a run", so a lossy stand-in was used | Worked. Checked on a dipole against theory (2.11 dBi, η 0.99) |
| Heat in sealed bays; bearings and weld (jet) | Own lumped and 1-D networks | Mac | Worked; every conductance is an estimate |
| Power rails | ngspice | Mac | Worked |
| Final film frames | Blender Cycles on remote RTX 4090/5090 | `film/gpu/`, with a cost cap the owner confirms | Worked. Its machine search, cost guard and watchdog are the pattern for Scotty's runs on Highland's computers |

Tried and dropped, from `whoop/sim/README.md`:
- **CalculiX:** no Homebrew formula and no macOS arm64 binary was found. conda-forge has one now: `calculix` 2.23 for osx-arm64.
- **OpenRadioss:** Linux and Windows only, and it would have to be built from source on the Mac.

## Each simulation

### 1. External aerodynamics (incl. compressible at high subsonic)

**Pick: OpenFOAM (ESI, openfoam.com, v2606).**
- **Why:**
  - Highland already has three working case builders (`fpv/cfd.py`, `scout/cfd8/cfd.py`, `turbojet/cfd.py` on spear-best) and a remote runner (`cfd_remote.sh`).
  - One tool covers incompressible RANS, compressible (`rhoSimpleFoam`), rotating frames (`SRFSimpleFoam`, MRF), actuator disks and conjugate heat.
- **Licence:** GPL-3. Running it for paying users is fine.
- **Platforms:**
  - macOS: the native app (`brew install --cask gerlero/openfoam/openfoam`, which Highland uses).
  - Linux: packages.
  - Windows: WSL, Docker or a MinGW build.
- **Headless from Python:** case files written by Python, then `openfoam -c "..."`. `foamlib` (GPL-3, pip) is a Python library for reading and writing cases.
- **GPU:** v2606 is the first release with GPU offload. It is on a development branch, called early by ESI, and gives slightly different answers from the CPU. Not for production yet.
- **Laptop or Highland's computers:**
  - Laptop for 1–3 M cells (the speed quad: 35–80 min on 6 cores).
  - A 64-vCPU machine on Highland's computers for fine meshes (7.8 M cells: about 45 min per 600 iterations on 36 ranks) and for batches (8–10 coarse cases at once).
- **Validation:**
  - Highland's own: the fine mesh is within 3% of normal, the drag within 1% of the model, the duct gap within measured data.
  - Incompressible solutions read about 15% low on pressure drag at Mach 0.49 (Highland measured ×1.163). The speed jet (700+ km/h, about Mach 0.6) must run compressible.
- **Install:** about 1–2 GB (est).

**Runner-up: SU2 (v8.6).**
- **Why:** it is built for compressible external aero (density-based solvers, SA/SST verified against NASA's turbulence-model cases) and has an adjoint for shape optimisation.
- **Licence:** LGPL-2.1.
- **Platforms:** release zips for Linux x86-64 (OpenMP, static), Windows x86-64 (OpenMP) and macOS (x86-64 only and serial: it runs under Rosetta on Apple silicon). No Linux ARM build. Python wrapper.
- **GPU:** CUDA only for the linear solver. Users call it experimental and currently slower than the CPU. CPU only in practice.
- **Use it for:** a second opinion on the jet's compressible runs. It would avoid OpenFOAM's negative-temperature trouble.

**Quick screens before any CFD:**
- AeroSandbox's vortex lattice (MIT).
- OpenVSP/VSPAERO (NASA Open Source Agreement 1.3: commercial use allowed). Good for stability derivatives and tail sizing in seconds.

**GPU CFD options:**
- **FluidX3D: do not use.** Its licence forbids commercial use (including paid hosting or services built on it) and military use, and forbids training AI on its source.
- **XLB** (Autodesk; GPU lattice Boltzmann; JAX and Warp): Apache-2.0, so licence-clean. It has showcase airfoil and car runs but no turbulent external-aero validation I could find. Watch it, but don't build on it yet.

### 2. Propeller and ducted-fan performance

**Pick: blade-element model with NeuralFoil polars (AeroSandbox).**
- **Licence:** MIT.
- **Platforms:** pure Python on all three OSes; about 50 MB with CasADi (est).
- **Validation:**
  - NeuralFoil is trained on about 8 M XFOIL runs. Its mean error is about 0.012 in CL and about 2% in drag against XFOIL, 30–1000× faster (arXiv 2503.16323).
  - Highland's Scout prop model reproduced the measured-based prop7 hover within 8%.

**Ducts: DuctAPE.jl.**
- **What:** BYU's modern DFDC (MIT). Panel-method duct and centre body, blade-element rotor. Published at AIAA Aviation 2024.
- **Alternative:** DFDC itself (Drela/Youngren, GPL, Fortran, tiny). It models rotor and stator rows, the tip gap and the walls' boundary layer.
- **Cost:** DuctAPE needs Julia, about 1 GB with packages (est).
- **Use them for:** sweeping duct shapes in seconds. OpenFOAM's axisymmetric actuator disk (as in `whoop/cfd`) is then the check on the best few.

**Runner-up for interactions** (rotor over arm, rotor in duct, wing props): DUST or FLOWUnsteady.
- **DUST** (Politecnico di Milano / Airbus A³): MIT, vortex particles.
- **FLOWUnsteady** (BYU): MIT, Julia, single machine (OpenMP). Its validation covers a propeller, a hovering rotor and a ducted fan (slides).
- **Run time:** minutes to hours on a laptop (est).

**Blade-resolved CFD:** OpenFOAM MRF (the template in `scout/cfd8`), on Highland's computers. It is only worth it once a cheaper model disagrees with the bench.

### 3. Structural FEA (static, modal)

**Pick: CalculiX (ccx 2.23) with gmsh meshes.**
- **Licence:** GPL-2 (gmsh GPL-2+).
- **Platforms:**
  - macOS: conda-forge `calculix` (osx-arm64 and osx-64).
  - Linux: packages.
  - Windows: binaries (FreeCAD ships one; unverified).
  - gmsh: pip wheels for all three.
- **Headless:** an Abaqus-style text input file, then `ccx job`.
- **Why over scikit-fem:**
  - It has ready elements: shells, composite layups for the carbon parts, contact, plasticity, buckling, heat transfer and creep.
  - Its direct solvers are fast.
  - scikit-fem (BSD-3, pure Python) stays for small custom models like the ones Highland wrote.
- **Laptop:** yes. Highland's scikit-fem drum (180,000 dofs) took 7 min; CalculiX should be faster (est).
- **GPU:** no.
- **Validation:** a large example suite ships with the source. I found no published NAFEMS benchmark for CalculiX (unverified). Before trusting it, Scotty's first case should be a NAFEMS LE-type plate against its published answer.
- **Install:** about 200 MB with conda dependencies (est).

**Runner-up: FEniCSx/dolfinx.** LGPL-3; conda-forge for macOS, Windows and Linux. A library you write physics in: more work per study than CalculiX.

### 4. Drop and impact (explicit dynamics)

**Pick: Highland's two-stage method, packaged.**
- **How it works:**
  - MuJoCo (Apache-2.0, pip, laptop) drops the rigid assembly with contact springs whose stiffness comes from FEA.
  - FEA then turns the peak loads into safety factors.
  - It ran 22–24 drops in 10–60 min on the Mac for both drones, and it grows naturally out of Scotty's `drop_estimate`.
- **Weak spot:** the contact law. The whoop's feet gave 1.16 kN under the solid-column law and 3.0 kN under the buckling law.

**Upgrade for parts where the crush decides** (TPU feet, printed latches, the pack's cradle): **OpenCourant**.
- **What:** the community fork of OpenRadioss, a true explicit FEA with decades of industrial use as Radioss.
- **Licence:** AGPL-3; see [traps](#licences-what-is-safe-and-the-traps).
- **Platforms (checked 9 Dec 2026):** OpenCourant's own releases (latest `latest-20261011`) are Linux x86-64, Linux arm64 and Windows x86-64 zips, plus Apptainer images and a `ghcr.io/opencourant/opencourant` container. No macOS build, and none can be made: the closed `hm_reader` the Starter needs ships for those three only. A Mac runs it only in a Linux VM or container (Scotty's tests ran the linux64 build in an Ubuntu VM under Rosetta). Building from source: Linux (gfortran) or Windows (Intel oneAPI); its CI builds a Starter in about 3 min and an Engine in 4–8 min on Linux, 13–30 min on Windows. Input is a text deck: the Radioss starter and engine files.
- **Run time (measured 9 Dec 2026, `crush_check`, 4 threads of an M1 Max running the linux64 build under Rosetta):** 8–70 s for a small part of 2,700–3,600 10-node tetrahedra, about 2 min for 37,000. On Highland's computers the machine's boot is added; that is cents a run (est).
- **GPU:** no.
- **Validation:** inherited from Radioss. I found no published open drop test against experiment (unverified).

**Commercial fallback, only if a certifier demands it:** LS-DYNA.

### 5. Aeroelastic flutter (and rotor resonance)

**Pick: package `turbojet/flutter_ff.py`'s method as a Scotty tool.**
- **Method:** a beam FEM of body, wings and tail, with Theodorsen strip aerodynamics and V-g, free-free, fuel full and empty.
- **Why:** it already checks itself against the Goland wing's published 137 m/s and agreed with the clamped-wing models within 5%. It runs in seconds.
- **Complex parts:** feed it modes from CalculiX.

**For the multirotors the real check is resonance, not flutter.** Plot the arm's and frame's modes against 1P and the blade-pass line across the throttle range (a Campbell diagram), as `scout/flutter9.py` does. CalculiX modal gives the modes.

**Runner-up: SHARPy** (Imperial College).
- **Licence:** BSD-3.
- **What:** nonlinear beam + unsteady vortex lattice. Its docs include a Goland wing flutter example.
- **Platforms:** Linux and macOS via conda; Windows not confirmed.
- **Install:** about 1 GB (est).

**NASTRAN-95** (NASA Open Source Agreement) is old and needs source patches to build. I could not confirm its flutter module is in the release (unverified).

### 6. Thermal (ESC, motor, electronics; turbojet hot section)

**Pick for the drones: a lumped heat network in Python**, as `scout/heat112.py` and `prop/motors.py` already do. Each part is a node, each pad, liner or film a conductance. It runs in milliseconds, so Scotty can sweep it. Its weakness is the inputs: every film coefficient is an estimate. Each result therefore needs its bench check (a thermocouple on the ESC in a hover).

**When the geometry decides:**
- **Conduction in parts:** CalculiX heat transfer, the same mesh as the stress run.
- **When airflow decides** (the Scout's fan duct, the jet's bay ventilation): OpenFOAM `chtMultiRegionFoam`, on Highland's computers, about $1–5 a case (est).
- **Runner-up:** Elmer (GPL-2; macOS, Windows and Linux).

**Hot section of the turbojet:**
- **Cycle temperatures:** pyCycle (NASA/OpenMDAO, Apache-2.0, pure Python). It matched NPSS within 0.03% in its paper.
- **Flame temperature and combustor equilibrium:** Cantera (BSD-3, wheels for all OSes).
- **Disc and blade temperature, stress and creep:** CalculiX (Norton creep), checked against `disc.py`'s closed form.

### 7. Aeroacoustics and prop noise (the whoop's next priority)

**Pick: a compact Farassat 1A tonal model plus the Brooks–Burley broadband model, fed by the blade-element loads.**
- **Reference implementation:** AcousticAnalogies.jl (NASA/OpenMDAO, Apache-2.0). It is tested against NASA's ANOPP2.
- **Two ways to use it:**
  - Port the compact form to Python (a few hundred lines; Apache-2.0 allows it with attribution).
  - Call it through `juliacall` (about 1 GB of Julia, est).
- **Speed:** seconds on a laptop, so Scotty can rank blade counts, rpm and tip speeds. That is what the noise evidence in `whoop/supply/noise_evidence.md` asks for.
- **Limit:** it does not predict the arm-interaction and duct tones that probably dominate the whoop. Gojon et al. measured up to +30 dB from a beam under a rotor. So the answer is always "model, then bench": `whoop/bench/noise.py` with the calibrated mic is the truth.

**Runner-up: FLOWUnsteady** (MIT).
- **What:** vortex particles resolve rotor–rotor and rotor–duct interaction, then FW-H and BPM give the noise.
- **Licence catch:** its FW-H step uses Penn State's PSU-WOPWOP. I could not find PSU-WOPWOP's licence or how to get it (unverified). Assume it is not available for commercial use until Penn State says so.

**Highest fidelity:** OpenFOAM LES or DES of the rotor and duct with the libAcoustics FW-H library.
- **Cost:** about $15–60 a case on a 64-vCPU machine on Highland's computers, for 1–3 days (est).
- **Licence:** libAcoustics has no licence file in its repository. It is an OpenFOAM library, so probably GPL, but that is unverified. Its newest branch targets v2412, not v2606.
- **Do it only after** the bench shows which tone matters.

Avoid NASA ANOPP2 and PSU-WOPWOP as dependencies. Their distribution is restricted or unclear (unverified).

### 8. Flight dynamics and control

**Pick for the Scout and other ArduPilot drones: ArduPilot SITL on Scotty's Python 6-DOF.**
- **How:** ArduPilot's JSON backend, with the real firmware, the real parameters and the real Lua scripts.
- **Licence:** GPL-3, run as a separate program.
- **Platforms:** Linux and macOS (Highland: macOS needed a one-line linker patch), Windows via WSL.
- **Install:** about 2–3 GB clone + build (est).

**For Betaflight drones (the whoop):** keep the Python 6-DOF with a Betaflight-like controller (`whoop/sim/gust.py`). Betaflight has a SITL target (GPL-3), but its docs are years stale: a pull request notes the README is about 7 years old and the Gazebo instructions don't match.

**For the jet: JSBSim.**
- **Licence:** LGPL-2.1.
- **Platforms:** pip wheels for macOS arm64, Windows and Linux.
- **Validation:** it was one of the simulators in NASA's NESC 6-DOF check cases. Highland's own `turbojet/sim.py` stays as the stand-and-landing model, since JSBSim has no cradle or fork contact.

**Runner-up: PX4 SITL with Gazebo** (BSD-3 and Apache-2.0).

**Laptop:** all of these, at real time or faster. GPU not needed.

### 9. Electromagnetics

**Antennas and RF: openEMS (FDTD).**
- **Licence:** GPL-3.
- **Platforms:**
  - macOS: the Homebrew formula is called broken and unmaintained, so build from source or use the tap's `--HEAD`.
  - Windows: binaries.
  - Linux: build.
- **Headless:** Python (CSXCAD + openEMS bindings).
- **Compute:** multithreaded CPU with SIMD and MPI; no GPU. Highland's Scout runs (0.15–6.3 M cells) ran on the Mac.
- **Validation:** checked against dipole theory.

**Runner-ups:**
- **Palace** (AWS): Apache-2.0, FEM, CUDA/HIP GPUs, Linux and macOS, Spack build. It is aimed at eigenmodes and S-parameters; I did not confirm far-field pattern output (unverified).
- **NEC2** (`necpp`: GPL, pip wheels): bare wire antennas in seconds.

**Magnets and the compass: Magpylib** (BSD, pure Python). It gives exact analytic fields of permanent magnets and currents. Use it to replace Scotty's own Biot–Savart for the motor magnets near the compass. Use Elmer when nearby steel bends the field.

**Motors:** Highland buys its motors, so simulating the motor's field adds little. The `prop/motors.py` model (KV, Rm, I0) plus a bench sweep is the right level. If Highland designs a motor:
- **Elmer:** GPL, handles rotating machines, all OSes.
- **FEMM** (with Pyleecan's Apache-2.0 front end): free to run, but Windows only. Its Aladdin licence forbids bundling it into anything a company charges for, so Highland could not ship it on its computers' images.

### 10. Others that matter for these products

- **Battery pack and the cold: PyBaMM** (BSD-3, wheels for all OSes).
  - Covers equivalent-circuit through full electrochemical models, with heating.
  - The Scout's paramedics fly in winter. `sitl/cell.py`'s Arrhenius factors are estimates that PyBaMM's published cell parameters can bound.
  - Laptop, seconds.
- **Rotordynamics: ROSS** (Petrobras, Apache-2.0, pure Python; JOSS 2020).
  - Critical speeds and unbalance response of the turbojet's 86,000 rpm shaft on its bearings.
  - Also any motor shaft or long prop shaft.
  - Laptop, seconds.
- **Composite layups:** carbon plates and tubes are in every product. CalculiX's composite shells cover them. A small laminate (CLT) check in Python gives each layup's stiffnesses for the beam models.
- **Tool paths** (on Scotty's list): OpenCAMLib (LGPL, unverified) is the usual open cutter-path library. It is out of scope here.

## Licences: what is safe and the traps

**Safe for Highland to run for paying users on its computers:**
- **Permissive:** MIT, BSD, Apache-2.0 and NASA's Open Source Agreement allow anything.
- **Copyleft:** GPL and LGPL tools are also safe. Running them for customers is not "distribution". The only duty comes if Highland ships a modified copy to someone; then it ships that source too.

**Keep Scotty clean:** call these tools as separate programs, installed on demand. Never vendor them into the Apache-2.0 repo or wheel.

**Traps found:**
1. **FluidX3D: not usable.**
   - Its licence bans commercial use, and that explicitly includes paid hosting or services built on it.
   - It bans military use (a risk for a "tactical" drone even with paramedic users).
   - It bans training AI on its source.
2. **OpenRadioss is gone. OpenCourant is the live fork.**
   - Siemens removed the OpenRadioss repository on 1 Oct 2026 and redirects to Simcenter Radioss.
   - The fork, OpenCourant, keeps AGPL-3. AGPL adds one duty: if Highland modifies it and users reach it over a network, Highland must offer them the modified source. Run it unmodified.
   - It also ships a closed `hm_reader` input-reader binary (and the H3D result writer), Altair's v82 build recovered from a community copy. Their notice (`extlib/LICENSES/hm_reader_license.txt`) reads in full: "Altair Engineering Inc. grants to third parties limited permission to use HMR solely in connection with OpenRadioss software", as is, no warranty. It grants use only, not redistribution, and names OpenRadioss, not OpenCourant (the fork's README calls itself OpenRadioss' continuation and redistributes it on that basis). So `crush_check` never copies it: each machine fetches OpenCourant's own release zip from GitHub at run time (sha256 pinned), and the image on Highland's computers must do the same rather than bake it in.
3. **FEMM (Aladdin Free Public License).**
   - Running it is unrestricted.
   - A company may not distribute it with anything paid. So no FEMM on the images on Highland's computers; let the user install it.
   - Windows only.
4. **PSU-WOPWOP and NASA ANOPP2.** I could not find their terms. Both are believed to be restricted (unverified). FLOWUnsteady's tonal noise path depends on PSU-WOPWOP.
5. **libAcoustics.** No licence file in its repository (unverified; probably GPL as an OpenFOAM library).
6. **OpenVSP and NASTRAN-95 (NASA Open Source Agreement 1.3).** Commercial use is fine. The agreement is not GPL-compatible, so never merge their code into a GPL tool. Calling them is fine.

## Build order

What to wire into Scotty first, given the products:

1. **Props, ducts and a first noise number** (NeuralFoil/AeroSandbox blade-element model, DuctAPE or DFDC, compact F1A + Brooks–Burley).
   - It runs in seconds on any laptop, installs in pip-sized pieces, and every drone needs it for hover power, flight time and blade stress.
   - Noise is the owner's next priority for the whoop.
   - Highland already has working code in `scout/sims11/prop/` to port.
2. **Structural FEA, static and modal** (CalculiX + gmsh).
   - Every product has stressed parts.
   - Modal results feed the resonance check against prop speeds, the drop study and flutter.
   - Laptop, free.
3. **Drop studies** (MuJoCo + FEA, from `drop_estimate` up).
   - Scotty's README lists it next. Both drones' studies already exist to port.
   - The Scout goes into paramedics' hands, where drops are routine.
4. **CFD off the user's computer** (OpenFOAM local or on Highland's computers; machine search, owner-confirmed cost cap and watchdog, from `film/gpu/`).
   - This is the first sim that needs Highland's computers, so the billing at cost + 40% gets built here.
   - The spear's `cfd.py` and `cfd_remote.sh` are the proven template.
   - SU2 for the compressible runs: done as `airflow_compressible` (Euler on a gmsh mesh plus a flat-plate friction estimate; SU2's own release build, fetched on first use).
5. **Flight and control** (ArduPilot SITL harness + Python 6-DOF; JSBSim for the jet). Highland's Scout harness is complete; the work is making it generic.
   - Done for multirotors: `flight_margins` (0.18, the rate loops' margins and start gains) and `flight_sim` (0.19, the real firmware in wind, rc_loss and motor_out).
   - 0.20: the pack (equivalent circuit, cold, self-heating) in every case and a battery case to the failsafe.
   - 0.21: the hand throw (ArduCopter's Throw mode).
   - `fixed_wing` (0.24): static margin, trim and the five modes (AeroSandbox VLM + AeroBuildup), checked in JSBSim.
   - `plane_sim`: ArduPlane SITL closed loop on that model (JSBSim inside flight_sim's lockstep loop): hand launch, loiter in wind, rc_loss, an AUTO circuit and the battery failsafe.
6. **Thermal network** (0.22: `heat_check`), **battery** (PyBaMM; `battery_cells`), **antennas** (openEMS; 0.25: `antenna_check`, built on the machine, local or on Highland's computers) **and magnets** (Magpylib; 0.23: `compass_field`). Each is cheap and laptop-sized. They matter most for the Scout's sealed carbon box and its own boards.
7. **Specialist tools, as each product reaches them:**
   - flutter (0.26: `flutter_check`, each surface clamped at its root; 0.31: `free`, the whole plane free in heave, pitch and roll, the body itself rigid);
   - rotor critical speeds, Campbell, stability and unbalance response (ROSS; `rotor_dynamics`, on any shaft and its bearings);
   - turbojet cycle and combustion (0.27: `turbojet_cycle`, pyCycle + Cantera);
   - rocket combustion and ideal nozzle (`rocket_combustion`, Cantera on NASA's thermodynamic data, checked against NASA's CEA);
   - a plug (aerospike) nozzle's contour and altitude compensation (`plug_nozzle`), and a rocket wall's heat and channel cooling (`rocket_cooling`, Bartz and CoolProp, checked on NASA's and DLR's fired chambers);
   - printed-part crush (`crush_check`, OpenCourant explicit FEA on x86-64 Linux, local or on Highland's computers);
   - resolved LES noise with FW-H, on Highland's computers, once the bench says which tone to chase.

## Not verified

- Install sizes and the run times marked (est) for LES noise and conjugate CFD. None of these was run.
- SU2 on conda-forge (the tool uses SU2's own release zips instead).
- A native Windows CalculiX binary.
- Published NAFEMS results for CalculiX.
- Whether `hm_reader`'s "solely in connection with OpenRadioss software" covers the OpenCourant fork (its wording names OpenRadioss only).
- Palace's far-field output.
- NASTRAN-95's flutter module.
- PSU-WOPWOP and ANOPP2 terms.
- libAcoustics' licence and its v2606 compatibility.
- FEMM 5 (seen only in a LinkedIn post).
- Machine prices change hourly. The figures above are one snapshot. Disk and traffic are extra.

## Sources

**Highland's own runs (read-only):**
- `Highland/scripts/whoop/cfd/README.md`, `whoop/sim/README.md`, `whoop/bench/noise.py`, `whoop/supply/noise_evidence.md`
- `scout/sim/README.md`, `scout/cfd8/cfd.py`, `scout/flutter9.py`, `scout/heat112.py`
- `scout/sims11/prop/README.md`, `sims11/rf/README.md`, `sims11/sitl/README.md`
- `fpv/cfd.py`, `fpv/README.md`, `film/gpu/README.md`
- `turbojet/rotor_heat.py`, `turbojet/disc.py`
- Branch `spear-best`: `scripts/turbojet/cfd.py`, `cfd_remote.sh`, `cfd_runs.json`, `flutter_ff.py`
- Compute costs from the spear CFD project notes (2026-12-01/02)

**CFD:**
- OpenFOAM v2606: https://www.openfoam.com/news/main-news/openfoam-v2606
- OpenFOAM GPU offload: https://www.openfoam.com/node/684
- OpenFOAM downloads: https://www.openfoam.com/download
- macOS app (GPL-3): https://github.com/gerlero/openfoam-app
- foamlib: https://github.com/gerlero/foamlib
- SU2 (LGPL-2.1): https://github.com/su2code/SU2
- SU2 verification: https://su2code.github.io/vandv/Flat_Plate
- SU2 GPU: https://newreleases.io/project/github/su2code/SU2/release/v8.3.0 and https://www.cfd-online.com/Forums/su2/263161-gpu-acceleration.html
- FluidX3D licence: https://github.com/ProjectPhysX/FluidX3D/blob/master/LICENSE.md
- XLB (Apache-2.0): https://github.com/Autodesk/XLB and https://arxiv.org/abs/2311.16080
- OpenVSP (NOSA 1.3): https://github.com/OpenVSP/OpenVSP

**Props and ducts:**
- AeroSandbox (MIT): https://github.com/peterdsharpe/AeroSandbox
- NeuralFoil (MIT): https://github.com/peterdsharpe/NeuralFoil and https://arxiv.org/abs/2503.16323
- DuctAPE.jl (MIT): https://github.com/byuflowlab/DuctAPE.jl and https://scholarsarchive.byu.edu/facpub/7214/
- DFDC (GPL): https://web.mit.edu/drela/Public/web/dfdc/
- DUST (MIT): https://dust.polimi.it and https://www.aero.polimi.it/en/research-projects/dust
- FLOWUnsteady (MIT): https://github.com/byuflowlab/FLOWUnsteady

**Structures, drop, flutter:**
- CalculiX (GPL-2): https://github.com/Dhondtguido/CalculiX
- CalculiX conda-forge: https://github.com/conda-forge/calculix-feedstock
- gmsh: https://pypi.org/project/gmsh/
- scikit-fem (BSD-3): https://github.com/kinnala/scikit-fem
- FEniCSx (LGPL-3): https://github.com/FEniCS/dolfinx
- MuJoCo (Apache-2.0): https://github.com/google-deepmind/mujoco
- OpenCourant (AGPL-3): https://github.com/OpenCourant/OpenCourant (COPYRIGHT.md, INSTALL.md, EXTLIB_VERSION.json)
- The OpenRadioss removal: https://itsfoss.com/news/siemens-openradioss-fork/ and https://phoronix.com/news/openradioss-opencourant
- SHARPy (BSD-3): https://github.com/ImperialCollegeLondon/sharpy
- SHARPy Goland example: https://ic-sharpy.readthedocs.io/en/latest/content/example_notebooks/linear_goland_flutter.html
- NASTRAN-95: https://github.com/nasa/NASTRAN-95

**Noise:**
- AcousticAnalogies.jl (Apache-2.0): https://github.com/OpenMDAO/AcousticAnalogies.jl
- libAcoustics: https://github.com/unicfdlab/libAcoustics

**Flight:**
- ArduPilot (GPL-3): https://github.com/ArduPilot/ardupilot
- PX4 (BSD-3): https://github.com/PX4/PX4-Autopilot
- Betaflight (GPL-3): https://github.com/betaflight/betaflight
- Betaflight SITL docs issue: https://github.com/betaflight/betaflight/pull/12346
- JSBSim (LGPL-2.1): https://github.com/JSBSim-Team/jsbsim and https://pypi.org/project/jsbsim/
- NESC check cases: https://nescacademy.nasa.gov/flightsim/2015 and https://ntrs.nasa.gov/citations/20150001263

**EM:**
- openEMS (GPL-3): https://github.com/thliebig/openEMS
- openEMS install: https://docs.openems.de/install/package.html
- openEMS features: https://docs.openems.de/intro.html
- Palace (Apache-2.0): https://github.com/awslabs/palace
- necpp (GPL): https://github.com/tmolteno/necpp
- Magpylib (BSD): https://github.com/magpylib/magpylib
- Elmer (GPL-2): https://github.com/ElmerCSC/elmerfem
- FEMM licence: https://femm.info/wiki/License
- Pyleecan (Apache-2.0): https://github.com/Eomys/pyleecan

**Other:**
- PyBaMM (BSD-3): https://github.com/pybamm-team/PyBaMM
- pyCycle (Apache-2.0): https://github.com/OpenMDAO/pyCycle and https://www.mdpi.com/2226-4310/6/8/87
- Cantera (BSD-3): https://github.com/Cantera/cantera
- ROSS (Apache-2.0): https://github.com/petrobras/ross and https://joss.theoj.org/papers/10.21105/joss.02120
