# Tool paths (`toolpaths`)

Written 10 Dec 2026. G-code for one part on a 3-axis mill, from its STEP or IGES, and a simulation of that G-code
before anyone cuts metal with it.

## What it does

1. **Reads the part** with gmsh (OpenCascade) into triangles that stand off its curved faces by at most 5 µm: 180
   to a circle on the edges, each curved face meshed to its tightest radius, and any triangle still off its face by
   more (by a cone's point) split with its midpoints put back on the face. Every cylinder face is fitted, to find the
   holes. A hole is a whole cylinder along Z (a corner's round is not).
   Holes up to 13 mm are drilled to size; bigger ones are milled as pockets. Of a counterbore only the small hole is
   drilled.
2. **Picks the tools** from Highland's standard set (Ø1 to Ø20 carbide end mills, cam-plan.js's flute lengths and
   flute counts by material): the roughing end mill no more than 0.6 of the narrowest closed pocket; the finishing
   one the largest that fits every inside corner with 10 % to spare (the region it can't reach, opened by 1.1 × its
   radius, may not move more than 0.02 mm); a ball end mill of the same size for 3D; a Ø50 face mill; a carbide drill
   per hole size, in the series (3×D to 20×D) that reaches. Any of them can be replaced (`tools`).
3. **Plans**, cut from +Z, with X0 Y0 at the stock's front left corner and Z0 on its top:
   - **Face** the top down to the part's top.
   - **Adaptive rough**: at each level (2 × D deep in aluminium, less in harder groups, plus every floor and 0.5 mm
     steps over curved faces) the region the tool's centre has swept grows ring by ring, by the radial engagement
     (0.2 × D in aluminium, 0.08 × D in stainless and titanium), from the air outside the stock or from a helix
     (3° ramp in aluminium and plastics, 2° in steel and cast iron, 1.5° otherwise: cam-plan.js). So no cut is wider
     than the engagement, a pocket's corners included. Climb milling. Leaves 0.25 mm on walls and floors.
   - **Rest rough** with the finishing tool: the same, on what the big tool left (corners, narrow places), read from
     the planner's own z-map of the stock.
   - **Finish walls** (contours of the part's planar sections, offset by the tool's radius, climb, led in from the air)
     at levels a flute length apart, and **floors** (the same rings, no allowance, 0.5 × D apart).
   - **3D finish** with the ball end mill over curved and sloped faces: a drop cutter on the part's z-map gives the
     tool's lowest point everywhere; **parallel rows** where it is shallower than 45° and **waterline** levels where
     it is steeper, both spaced for the scallop you ask (`scallop_mm`, 5 µm by default).
   - **Drill**: G81, G83 peck past 4 diameters (Q = D, 0.5 D in hard groups), G73 chip-break from 3 diameters in
     hard groups (cam-plan.js). A through hole goes 0.5 mm plus the point past the part into the slab under it.
4. **Speeds and feeds** are Highland's (cam-core.js): rpm from the surface speed by ISO material group, capped at the
   spindle's top with the chip load kept; feed = chip load per tooth (Harvey Tool, by diameter) × flutes × rpm, halved
   past 4.5 diameters of stick-out; raised by Harvey's radial chip thinning (at most 2×) for the light adaptive cuts.
   The power a cut needs (kc1 × h^-mc, typical Sandvik values) is held under 80 % of the spindle's: the feed comes
   down, with a finding, if not.
5. **Posts** the program for **Grbl** (no tool changer: it stops with M0 for you to load the tool and set Z0; no
   canned cycles, so drilling is written out; G4 to let the spindle come up), **LinuxCNC** (T M6 G43 H, G64 P0.01 path
   tolerance, G98 G81/G83/G73, M2) or a **Fanuc-style control a Haas runs** (% and O number, upper case comments, a
   decimal point on every coordinate and feed, T M06, G43 H, G91 G28 Z0. home, M30). All in mm (G21), absolute,
   coolant M8 (M7 mist for plastics, dry for cast iron), the tool list in the header, every op named in a comment.
6. **Verifies the posted program** (below) and writes `<part>.nc` (`.ngc` for LinuxCNC), `<part>-preview.png` and
   `<part>-toolpaths.json` into `out_dir`.

## How accurate the verification is

The G-code is read back as the control would run it (canned cycles expanded) and cut, move by move, into a z-map of
the stock: one column per cell, at `resolution_mm` (0.1 mm by default; coarser on big parts, to keep it under six
million cells). The z-map is offset half a cell from the planner's, so it does not sample the part where the planner
did.

- **Exact at each cell's centre.** A flat or ball end mill's swept bottom is solved in closed form for each straight
  move (a ball's lowest point along a sloped move is the minimum of a convex function, found exactly); a drill's cone
  is swept point by point half a cell apart. Checked against the tool placed 2,000 times along a move: within 2 µm,
  never above it.
- **Gouges** are cells where the tool went under the part's surface by more than `tolerance_mm` (10 µm by default).
  Vertically that is exact. Sideways a z-map knows a wall only to the cell: a cut one cell into a wall could be
  anywhere from 0 to one cell deep, so those are counted apart (`at_walls_below_resolution`) and a cut two or more
  cells in is a gouge at least (cells - 1) × resolution deep.
- **Stock left** is measured square to the surface (the height left over the cell, over sqrt(1 + slope²)), and has
  the same one-cell limit beside walls.
- **The mesh is the reference.** The checker cuts against the same triangles the planner used, so a mesh that is off
  the drawn part is invisible to it; that is why the mesh is held to 5 µm (above), and why the tests also check the
  G-code against the test part's fillet and drill point as drawn.
- The wall cells shrink as the grid gets finer, so they are the grid's, not the tool's: on the test part 2.5 mm² of
  them at 0.1 mm, 1.0 mm² at 0.05 mm and 0.6 mm² at 0.025 mm, none more than 0.016 mm under the part (straight down,
  on the steep foot of the fillet) and no gouge at any of the three. The preview leaves them grey.
- **Holder and shank**: at the end of every move the highest stock within the holder's radius (40 mm across by
  default) is checked against the holder's bottom (the stick-out above the tip), on 0.5 mm blocks, so it errs a block
  wide. **Flutes too short**: any cell a move cuts that stands more than the flute length above the tool's bottom.
  **Rapids** that remove more than 0.01 mm of stock, and any cut under the stock's bottom (the vise or the table).
- **Cycle time**: each move a trapezoid at the machine's acceleration, corners slowed by the junction deviation as the
  control's look-ahead would (Highland's cam-core.js timing), rapids per axis, tool changes and the spindle coming up
  to speed. The machines' accelerations are assumed (no builder publishes one), so treat the time as within 20 %.

On the test part (a 70 × 50 × 20 mm block with filleted top edges, a 30 × 20 × 8 mm pocket with R4 corners, four Ø5
and one Ø3 through holes, a Ø6 blind hole with a drill point): no gouge, at most 0.018 mm left anywhere, 99 % of the
surface within 0.007 mm, in under a minute on a laptop.

## Limits (say them to the user)

- **3-axis, one setup**, from +Z as the part lies in the file (`up` turns it first). No 4th or 5th axis, no undercuts
  (a z-map can't hold one: what's under an overhang is counted as part), no lathe. The underside, and the 5 mm slab the
  part stands on, are for a second setup.
- **The vise, clamps and fixture are not modelled.** Check the holder clears them.
- No threads or taps, no chamfers, no spot drill before the carbide drills, no G2/G3 arcs (lines only; the control's
  look-ahead smooths them), no tool wear or deflection.
- Speeds and feeds are starting values from published tables, not your tools' maker's: check them against the
  maker's data.
- **Always dry-run it on the machine first**: Z raised above the part, then single block through the first moves of
  every tool, with a hand on feed hold.
