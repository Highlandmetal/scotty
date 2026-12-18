---
name: simulation
description: Plan, run and report an engineering simulation honestly (airflow, stress, drop, flutter, circuit, antenna, flight). Use when asked to simulate, analyse, size or verify a design by calculation, or to report simulation results.
---

# Simulation

A simulation is worth what its inputs and its checks are worth. These rules apply whatever solver is used.

## Before the run

- **Say what question the run answers** and what result would change the design.
- **Simulate the whole thing.** The geometry in the run is the geometry in the CAD. If something is left out (pods,
  a landing skid, a cover), list it in the report; a drag number without the pods is not the drag.
- **Estimate first by hand.** A one-line estimate tells you whether the answer is believable.
- **Say where it runs and what it costs.** Small runs go on the owner's machine. Anything long goes on Highland's
  computers, with the price agreed before it starts.
- **Freeze the revision.** Copy the committed design files into the run's own input folder and run only from that;
  name the commit in the report. Designs change while long runs go (the Scout's drop study started while its CAD was
  being edited; the frozen copy kept the results tied to one revision).
- **Order the runs by what they decide.** Write a table first: each run, the design choice it settles, the tool.
  Run the ones that change a part before it is ordered or a board before it is routed.

## Tools that cost nothing

| Question | Tool | Used on |
|---|---|---|
| A customer's CAD (STEP or IGES) as a design the other tools read | `import_step`: one STL per solid in mm and a design.json in the file's order; give a material or density for the masses (a bought part's mass is its data sheet's), fill in what holds each part, then `check_design` and `assemble_in_blender` before any run; read `failed` first: a solid left out is a part missing from every result | made-up boxes and a cylinder |
| Power rails: a motor braking into the bus, a plug's turn-on ring, a radio's transmit burst on an LDO | ngspice (`run_spice`; a `.meas` for each number), parts built from their data-sheet numbers when the maker gives no model | Scout boards |
| Antennas inside carbon, one radio deafening another | openEMS | Scout |
| A compass near current-carrying leads | Biot–Savart from the lead routes (`check_design` does it) | Scout |
| Drops: which hits and joints to study | `drop_estimate`, rigid body on a contact spring | any |
| A part's stress, stiffness and resonances | `stress_and_modes` (CalculiX): hold it the way its mount does (a rigid hold makes stress at the hold, so read `peak_away_MPa`); a peak that moves on the finer mesh is a sharp corner, not an answer; then `vibration_check` the modes against the rotors' orders, with the motors as spinning masses (their inertia and the props' spin) and a whole frame unheld; full rpm from the motor's numbers, then a tachometer | any part; Scout arms |
| Will it crack after hours of flight (arms, mounts, clips) | `fatigue_check` on the `stress_and_modes` result (mean from the hover load, alternating from the vibrating one, or a unit-load run scaled), material from materials.json, its surface and size; a spectrum of hours at each rotor order from `vibration_check`; Gerber for ductile metals, Goodman for the rest; plastics' and composites' endurance is an estimate until given | Shigley 10th ed. Ex. 6-2, 6-10 |
| Bolted and bonded assemblies: what each bolt carries, whether a joint opens or slips | `stress_and_modes` on the assembly's STEP with the screws left out and each one given as a bolt (preload from the torque spec, or 60–70 % of the grade's proof load); read each bolt's force and safety factor under the worst load, and `friction_holds`: where it is false the joint slides onto the bolts in service, so add bolts or pins. The preload is the least sure number: rerun at ±25 % | arm to frame, motor mounts |
| Drops: what breaks, at which height and corner | `drop_study` (MuJoCo): give each part that can hit its `drop.k_n_mm` from `stress_and_modes` (a unit load where it lands) and each hold its `strength_n` and, from a tap test, its `k_n_mm`; read the stiffness spread before trusting a number; then `stress_and_modes` on the worst part with its contact force | Scout, whoop |
| Will a printed part crack or crush too far when it hits (TPU feet, latches, a pack's cradle) | `crush_check` (OpenCourant explicit FEA), then `crush_status`: the part's STL with its material, the speed from the drop height, the mass behind it (the whole design for a flat hit, less for a corner), flat and edge; a crack is function (safety when it holds the pack or a prop), a crush past `crush_limit_mm` is improve; give its `k_n_mm` back to `drop_study` and rerun; the failure strains are estimates, so a bench drop of the part decides | synthetic bars and blocks |
| Heat in sealed bays | a lumped thermal network | Scout, speed jet |
| A latch or fit with print tolerances | worst case and root-sum-square (`stacks` in the design), then Monte Carlo | Scout |
| Rate-loop gains before the first hover | `flight_margins` with the drone's ArduPilot params: fix any axis under 45 deg / 8 dB from its start gains, then autotune; give the mix if a Lua script sets it | Scout, speed quad |
| A turbojet's thrust, fuel and temperatures (design point, hot day, altitude) | `turbojet_cycle` with its pressure ratio, efficiencies and T4: the turbine under its limit and the rpm under 105 % everywhere it must run; then the engine stand | pyCycle benchmark |
| A rocket engine's propellants: flame temperature, exhaust gas, c*, specific impulse, flows and throat area | `rocket_combustion` with the fuel, oxidiser, mixture ratio and chamber pressure: sweep the mixture ratio first (`of_sweep`), size with `thrust_N`, and read shifting and frozen as the two bounds; it is ideal, so real efficiencies come from a hot-fire test | NASA CEA, nine propellant pairs |
| An aerospike's shape and what it gains over a bell | `plug_nozzle` with the propellants, chamber pressure, design altitude and thrust: a throat gap over 1 mm, `keep_pct` 20-40, and the gain at the altitudes it flies; `cf_eff` 0.95-0.98. Its contour is the CAD's profile and goes straight into `rocket_cooling` | NASA TN D-3852, DemoP1 |
| Will the rocket's wall survive | `rocket_cooling` along the chamber, throat and plug, with the fuel as coolant: the wall at least 20 % under its alloy's limit (its error on fired chambers; with methane it reads hot), no boiling, the outlet over 1.2 x the chamber pressure; try `gas_factor` 1.5 as the bad case; then a calorimeter or a short hot-fire test | NASA TM-105679, TN D-6638; DLR's methane chamber |
| Will the wing or tail flutter | `flutter_check` with each surface's structure (a tap test's bending and torsion frequencies are enough): flutter over 1.2 x the dive speed, torsion at twice bending; `free: true` once it is assembled (a flying wing's body-freedom flutter); then a ground vibration test | Goland wing |
| Will the shaft hit a critical speed (turbojet spool, motor shaft, long prop shaft) | `rotor_dynamics` with the shaft's sections, its discs (numbers, or the parts) and bearings (the maker's stiffness, or a type to start): no forward critical in the operating range, each one's API 684 margin, no negative log dec; rerun with the bearings at both ends of their stiffness range; then a run-up with an accelerometer | Jeffcott rotor, Friswell 5.9.5 |
| A plane's stability and trim | `fixed_wing` with its surfaces as sections and a fuselage if it has one: static margin 5-15 %, trims at every speed within the elevator's travel, no unstable mode; then the autopilot's tuning in flight | trainer (synthetic) |
| Will it overheat (sealed bays, ESC, boards, pack, sun) | `heat_check` with each part's `heat_W` per phase and its `ratings.temp_c`; take its biggest lever, then a thermocouple in the first hover | Scout |
| Will the pack last, most of all in the cold | `battery_cells` with `flight.pack` and the flight's current profile (or `hover_W`) at the coldest ambient it must fly in: minutes to cut-off, sag, cell temperature; where flight_sim's Pack is more than 10 % off, trust its battery case less; then one cell in a cold chamber at that current | Scout |
| Will the radios reach (carbon body, several radios) | `antenna_check` with each radio's `antenna` block: under 1.5 dB lost at the horizon, no blind side, under -20 dB between radios; then a range test | Scout |
| Will the compass hold its heading | `check_design` first; then `compass_field` with the magnets' shapes and axes, the leads' amps and where it flies (`earth_ut`, `inclination_deg`) | Scout |
| A plane's flight code against the airframe | `plane_sim` (ArduPlane SITL on `fixed_wing`'s model) with the plane's params once `fixed_wing` is clean: the hand launch at its real throw speed, wind at the wind it must fly in, rc_loss, the mission, battery with `flight.pack`; give the ailerons and rudder as built (the defaults are estimates); without an airspeed sensor the trim pitch and throttle it sets matter most | trainer (synthetic) |
| Flight code against the airframe | `flight_sim` (ArduPilot SITL, the real firmware) with the drone's params: wind and gusts at the wind it must fly in, rc_loss, motor_out, battery with `flight.pack` (also cold: `temp_c`), and throw for a hand-launched drone (its slowest, flattest throw); `cda_m2` from `airflow` if you have it; fix what `flight_margins` finds first | Scout, whoop |
| Props: hover power, rpm, a first noise number | `rotor_hover` (NeuralFoil polars, blade element momentum); add 10–20 % to its power; the bench mic for noise | Scout, whoop |
| Ducts: what one saves, how the thrust splits | `ducted_rotor` (DuctAPE); its gap is zero, so it is the best a duct can do: weigh the duct's grams against it, and take most of the gain back if the real gap passes 1 % of the diameter | whoop |
| Wings | XFOIL or NeuralFoil polars | Scout, whoop |
| Drag, lift and the moments that trim it | `airflow` (OpenFOAM on this machine), then `airflow_status`: the design as flown (props left out for top-speed drag, `forward` and `up` given), the normal mesh, then fine if the coarser-mesh check moved more than 5 %; read the drag as its mean with the swing it reports; seams into a closed skin are sealed for the run (the report names the parts inside); above Mach 0.3 it reads low | speed quad, speed jet |
| Drag above Mach 0.3, and whether a shock forms | `airflow_compressible` (SU2 Euler on a gmsh mesh), then `airflow_compressible_status`: at the Mach and altitude it flies, props left out; its friction is a flat-plate estimate and it misses separated drag behind blunt parts, so give the `airflow` run as `airflow_run` and read the ratio; a `shock` finding means round or thin what the air speeds up over; fine mesh if the coarser-mesh check moved more than 5 % | sphere, NACA 0012 (synthetic) |

## Drops

Drop from every height, onto every surface, on every face, edge and corner the thing can land on, folded and open.
Report per part the lowest safety factor and how many runs it failed in ("0.22, 6 of 22 runs"), the worst run named.
Report a hold that must not let go (a battery's) against the worst demand of all runs, not run by run.

## During the run

- **Number every run and log it**, failures included.
- **Never tune a run to get a result.** Change the design or the question, not the knobs.
- **Check the mesh and the time step**: repeat one case finer. If the answer moves, report the spread.
- **Post progress** on long runs.

## The report

- What was run, on what geometry, with which solver and settings.
- The result with its uncertainty: how far the fine and normal runs differ, and how the solver compares with any
  measurement you have.
- What was left out, and readings that rest on a single run.
- What it means for the design, with the trade stated: what you gain and lose by acting on it.
- Plots a person can read: axes named, units given, the limit drawn on the plot.

A result that has never been compared with a measurement is a prediction. Say so, and name the bench test that would
check it, with its pass mark ("240 g a motor at full throttle; the can stays under its limit"). Mark every number as
measured, from a data sheet, or estimated, in the text beside it.
