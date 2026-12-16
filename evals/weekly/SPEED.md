# Twice as fast, or better: the plan

Two things are measured every week: how long the robot takes, and how good it is. A change counts only when the score
holds. `progress.json` keeps the score against the clock, so the figure to halve is **minutes to 50 of 100** (`to_half`
in `history.json`), next to the whole run's minutes and where they went (`timing.json`).

## What was measured first (15 Dec 2026, a 10-core Mac, other work running on it)

| What | Before | After | Faster |
|---|---|---|---|
| 14 frame parts in FEA, one after another, every core each | 72.7 s | | |
| the same, six at once, every core each | | 63.9 s | 1.1x |
| the same, six at once, **one core each** | | 22.8 s | **3.2x**, same answers |
| 14 open, filleted frame parts, at Scotty's own mesh | 575 s | | |
| the same, coarse first and fine only where it is close | | 95 s | **6x** |
| one thigh, mesh twice as coarse | 86 s | 20 s | 4.4x; first mode 0.5 % off, stress 11 % |

So running side by side was nearly worthless until each solver kept to one core, and small radii, not big parts, are
what makes a mesh slow. Scotty's time predictions were within 6 % for heat, 3 % for motors and 33 to 37 % off for stress.
Of Scotty's 81 logged airflow runs the mean was 27 minutes, nearly all of it in the solver.

## In use from the first version

1. **Checks beside the design.** A copy of the robot is graded every few minutes while the designer works, and the open
   checks land in `CHECKS.md`, the most points first. Parts that haven't changed aren't solved again.
2. **One core a solver, six at once.**
3. **Coarse, then fine.** The fine mesh runs only when a part is within 1.5x of its safety factor or 2 % of its frequency.

## Next, in this order, one a week so each can be seen in the numbers

| | What | Why it should pay | Counts when |
|---|---|---|---|
| A | Scotty picks a solver's cores by the size of its mesh | 3.2x on any batch of small parts | the 14-part batch is under 30 s through Scotty's own tools |
| B | `stress_and_modes` takes a list of parts and cases in one call | 14 asks and 14 answers become one | one call, every limb's answer |
| C | Screen, then confirm, inside `stress_and_modes` | 6x on filleted parts | same pass or fail as the fine mesh on all 14 |
| D | Models in place of fresh scripts: an actuator (motor, gearbox, bearings, housing), a limb, a hand | the same shape of part is written 37 times over; a model is a spec and an answer | actuators for all 37 joints in under 5 minutes |
| E | A crew: after one agent fixes the skeleton and the interfaces, four design at once (legs and frame, arms and hands, electronics, power and heat), then one joins them | the only step that can halve Claude's own time | `to_half` halves and the score doesn't drop |
| F | Predict before running: time from elements, using the run log | a solve that won't fit the time left is made coarser or left out | stress predictions within 20 % |

E is the one most likely to give the 2x. It waits for the first version's `timing.json`: if most of the minutes are
Claude thinking and writing, E comes first; if they are in solvers, A to C do.

## Missing from Scotty, found while building this

- **No topology optimiser.** The frame asks for metal only where the stress runs, and the designer can only guess, solve
  and cut. A density method on the same mesh and solver would be the biggest gain for the frame.
- **No heat in solid parts.** `heat_check` joins whole parts in a network; it can't show a hot spot in a housing or size fins.
- **`corner_radius` fails good parts**: it takes the radius round a pocket's floor for a corner as deep as the part is
  long. The grader leaves the rule out until it is fixed.

## Not in the plan

Rented computers: nothing here needs one, and each run would spend credit. Blender stays, for the pictures and for parts
touching each other; every shape that is solved or cut is CAD (STEP).
