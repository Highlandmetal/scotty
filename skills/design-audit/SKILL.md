---
name: design-audit
description: Audit a physical design and report what is unsafe, what will not work as drawn, and what could be lighter, cheaper or simpler. Use when asked to review, audit or check a design, to find what is missing or not modelled, to cut weight, cost or part count, or after any design revision.
---

# Design audit

Run this after every revision without being asked. Change nothing during an audit; report, then let the owner pick.

## What to check

1. Run `check_design` and `assemble_in_blender`. Look at every picture.
2. **Wiring, system first, then pin by pin.** Write the `links` the system needs (pack to ESC, GPS to the flight
   computer, every antenna to its radio) from the requirements and the manuals before reading the leads, then let
   `check_design` trace each one through plugs and junctions. On the speed jet only 6 of 33 links turned out drawn.
   Take each device's pins from its maker's manual and compare them with the leads drawn. Then grade each route:
   length against the length the part comes with, length against the straight line, bends, ties at least every
   100 mm, distance from hot parts against the insulation's rating, length outside the body, splices, and whether an
   iron or a plug can reach the pad.
3. **Fastening.** Fill in a "held by" line for every part. A bond counts only where the two surfaces meet within the
   paste's gap (0.5 mm). A drawn screw lists the parts it goes `into`, and must reach them. Hundreds of parts and a few
   dozen fasteners means parts are floating.
4. **Real parts.** Read each board's pins from its schematic (`board_from_kicad`) and its fill (`check_board`).
   List every stand-in, every bought part without a current price, every made part nobody could make
   as drawn (a tube drawn with a kink it cannot take, a pocket no tool reaches).
5. **Where the parts come from.** Run `screen_makers` before any order, with each maker's group (parent, brands): a
   listed parent can stand behind an unlisted maker. Then by hand: each radio a certified module with its antenna on
   the grant, stock and lead times for the long-lead parts, export permits (a thermal camera over 9 Hz needs one in
   Canada), the flying rules at the design's mass, and whether the buyers follow NDAA-style rules.
6. **Loads.** For each load-carrying part, write the load, how you got it, and the margin. Check a first estimate a
   second way before trusting it. Stack the tolerances of every fit that must lock, seat or clear (`stacks`).
7. **Requirements.** Read the sheet again. Is every `must_keep` still there? Is it still for the right user?

## The simplify pass

For each of these, give the three best changes with what each saves and what it costs:

- parts that can become one part;
- parts that can be removed because another part can do the job;
- lighter material or thinner section where the load allows;
- a cheaper part or process with the same performance;
- one part doing two jobs.

State the trade plainly: grams, cost, part count, performance lost. Never trade away a required feature.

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
