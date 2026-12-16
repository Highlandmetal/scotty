---
name: design-audit
description: Audit a physical design and report what is unsafe, what will not work as drawn, and what could be lighter, cheaper or simpler. Use when asked to review, audit or check a design, to find what is missing or not modelled, to cut weight, cost or part count, or after any design revision.
---

# Design audit

Run this after every revision without being asked. Change nothing during an audit; report, then let the owner pick.

## What to check

1. Run `check_design`, `check_clean` and `assemble_in_blender`. Look at every picture.
2. **Wiring, system first, then pin by pin.** Write the `links` the system needs (pack to ESC, GPS to the flight
   computer, every antenna to its radio) from the requirements and the manuals before reading the leads, then let
   `check_design` trace each one through plugs and junctions. On the speed jet only 6 of 33 links turned out drawn.
   Take each device's pins from its maker's manual and compare them with the leads drawn. Then grade each route:
   length against the length the part comes with, length against the straight line, bends, ties at least every
   100 mm, distance from hot parts against the insulation's rating, length outside the body, splices, and whether an
   iron or a plug can reach the pad. Corners must fit the wire's bend radius (`bend_r`, from its data sheet; thick
   leads need more than thin ones).
3. **Fastening.** Fill in a "held by" line for every part. A bond counts only where the two surfaces meet within the
   paste's gap (0.5 mm). A drawn screw lists the parts it goes `into`, and must reach them. Hundreds of parts and a few
   dozen fasteners means parts are floating. Give each part the way it comes in (`approach`): the assembly sweeps it in
   and names what blocks it. The speed quad's ESC could not get into its closed tail block.
4. **Real parts.** Read each board's pins from its schematic (`board_from_kicad`) and its fill (`check_board`).
   List every stand-in, every bought part without a current price, every made part nobody could make
   as drawn (a tube drawn with a kink it cannot take, a pocket no tool reaches).
5. **Where the parts come from.** Run `screen_makers` before any order, with each maker's group (parent, brands): a
   listed parent can stand behind an unlisted maker. Then by hand: each radio a certified module with its antenna on
   the grant, stock and lead times for the long-lead parts, export permits (a thermal camera over 9 Hz needs one in
   Canada), the flying rules at the design's mass, and whether the buyers follow NDAA-style rules.
6. **Ratings.** Every bought part's ratings against the worst it sees (`ratings`, `worst`): volts at full charge, not
   nominal; amps accelerating, not cruising; rpm in a dive. Each with its source. A rating within 5 % is no margin; a
   rating you cannot confirm is a finding (the speed quad: a 12S ESC with a 35 V capacitor on its bus, a 3-6S flight
   controller fed 12S, a 60 A plug carrying 131 A, props at 99.85 % of their rpm limit).
7. **Loads.** For each load-carrying part, write the load, how you got it, and the margin. Check a first estimate a
   second way before trusting it. Stack the tolerances of every fit that must lock, seat or clear (`stacks`).
   - Every load case, not only the one it was sized for: landing, a crash, a prop strike, motor torque on its mount,
     folding and unfolding, transport.
   - One allowable per material, with the same knockdown everywhere. A part that passes only on a kinder basis fails.
   - Every moving part has a hard stop at each end of its travel. Check which way the loads push it: past the stop or
     back. Sweep its travel for what it hits (the quad's wings reached the props past 103 degrees).
   - A lock or latch needs a positive hold: preload, not friction alone.
   - Anything that vibrates or flexes every flight (arms, mounts, clips, props' hubs) gets a fatigue check, not only a
     static one: `fatigue_check` on its `stress_and_modes` result, with the hours from `vibration_check`'s orders.
8. **Claims.** Each headline number from one run, and claims that share a resource checked together: a sprint that
   uses the whole pack and a range that uses the whole pack are not both true. The README, the parts list and the code
   give the same numbers, or the stale one is a finding.
9. **For fast or heavy things:** the energy at top speed against an injury (about 80 J), what the failsafe does (a
   self-levelling failsafe zooms a tail-sitter hundreds of metres), and the flying rules at its mass.
10. **Requirements.** Read the sheet again. Is every `must_keep` still there? Is it still for the right user?
    Run `requirements_report`: each requirement against the record that proves it. Unproven is not a pass; say which
    run would prove it.

## The simplify pass

For each of these, give the three best changes with what each saves and what it costs:

- parts that can become one part;
- parts that can be removed because another part can do the job;
- lighter material or thinner section where the load allows;
- a cheaper part or process with the same performance;
- one part doing two jobs.

State the trade plainly: grams, cost, part count, performance lost. Never trade away a required feature.

## FMEA

After the checks, run `fmea` with the results the audit produced (their run records' paths): one row per finding and
one per part nothing has checked, each with its failure mode, effect, cause, severity (S), occurrence (O), detection
(D) and RPN = S x O x D, ranked. The scores are a first guess from the finding's level, not a judgement:

- Read every row with S 8 or more first, whatever its RPN: a rare way to hurt someone outranks a common nuisance.
- Change any score you can argue better, and say why in the action. Edits go in `design.json` under `fmea`
  (`{"servo:screws_loosen": {"D": 2, "action": "Loctite 243, torque stripe"}}`) so the next run keeps them.
- A part no result names gets a high D on purpose: nothing has looked. The fix is a check, not a lower number.
- Put the top rows in the report under the heading their finding belongs to, with their RPN.

## The report

Use these headings, most serious first:

- **Before it runs (SAFETY)**: could hurt someone or destroy the build.
- **Won't work as drawn (FUNCTION)**: would not assemble, connect or operate.
- **Lighter, cheaper, simpler (IMPROVE)**.
- **For you to decide**: choices that are the owner's.
- **Not checked**: what the audit left out, and why.

Start with the scorecard: parts, grams, cost, stand-ins, leads drawn out of leads listed. Give numbers, file paths and
which check found each item. Plain words, one finding per line.

## Who audits

The builder does not audit their own work. Hand the audit to the `design-reviewer` agent, which sees the files and
not the reasoning behind them.
