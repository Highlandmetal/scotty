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
- **Say where it runs and what it costs.** Small runs go on the owner's machine. Anything long goes on a rented
  machine, with the price agreed before it starts.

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
check it.
