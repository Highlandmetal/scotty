---
name: blender-assembly
description: Assemble a design in Blender one part at a time and look at it, to catch parts that float, pass through each other, or do not meet. Use when building or checking an assembly, rendering a design, matching a reference picture, or before showing any design to its owner.
---

# Blender assembly

Building the design piece by piece in Blender is what catches the missing assembly. A parts list can pass every check
and still describe an object nobody could put together.

## Build it in build order

1. Export every part from CAD as an STL in assembly coordinates, in millimetres.
2. List the parts in `design.json` in the order a person would assemble them.
3. Run `assemble_in_blender`. If it went to Highland's computers (no Blender here, or the user's settings say so), it
   returns a `run_dir`: poll `assemble_status` until the report comes. It places one part at a time and reports:
   - `floating`: touches nothing that leads back to the root part;
   - `passes_through`: two parts occupy the same space;
   - `bond_open`: the design says A is held by B, but they do not touch;
   - `nothing_to_mount_on`: at this step of the build, nothing it touches is in place yet;
   - `not_drawn`: listed, but it has no shape.
4. Fix the design, not the check. Use `overlap_ok` only for a real fit, such as a screw in a hole drawn without threads.

## Look before you show

Open every picture the tool writes: outside, inside (outer skins hidden) and exploded. Faults are red and stand-ins
are amber. Then look for what no check finds:

- a part that reads as drawn on, not built in (a motor stuck on a wing, not blended into it);
- wires or tubes with corners they could not really take;
- anything you could not reach with a screwdriver, a plug or a soldering iron;
- a part whose purpose you cannot name.

If you would have to explain a picture away, the design is not ready.

## Matching a reference picture

When the owner gives a picture to match, measure it before modelling. Write down the proportions: length to width,
where the arms meet the body, how far things overhang, what sits in front of what. Render your model from the same
angle and compare the numbers side by side. Guessing again without measuring takes five rounds; measuring takes one.

## Final renders

Grey pictures come first, every time, and they are free. Final renders come only when asked:

- real materials and real colours per part, from the maker's photos and data;
- never mix a material by eye. Search Poly Haven and ambientCG (both CC0) for every one first, and give each part the
  material and finish its own design names:
  - prefer a photographed surface, at the size its maker measured (every Poly Haven texture; on ambientCG, a
    `creationMethod` other than `PBRProcedural`, which means made in software);
  - clean machined metal and plastic have no photographs there: use the library's surface with a measured metal colour
    (physicallybased.info, CC0), and say that it stands in;
- the same set of shots each time, so revisions can be compared: hero, inside, exploded, wiring only;
- heavy renders belong on Highland's computers, not the owner's computer. Say what it will cost before starting.
