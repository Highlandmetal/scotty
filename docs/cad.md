# Making parts and drawings

Two tools: `build_cad` makes or changes parts from a build123d script; `make_drawing` turns one part's STEP into a
dimensioned drawing to cut it from. Both run on your computer, in a Python of their own
(`~/.cache/scotty/cad`, made once with uv: build123d 0.14.0, matplotlib 3.11.2 and
fast-simplification 0.2.0; `SCOTTY_CAD_ENV` moves it).

## How the agent uses them

1. Write the script. It is ordinary [build123d](https://build123d.readthedocs.io) that sets `parts`, and reads every
   size that may change from `params` (a dict Scotty passes in):

   ```python
   from build123d import *
   w = params.get("width", 80)
   with BuildPart() as bracket:
       Box(w, 50, 8, align=(Align.MIN, Align.MIN, Align.MIN))
       with Locations((w / 2, 21, 8)):
           with GridLocations(w - 24, 22, 2, 2):
               Hole(3.3)
   parts = {"bracket": bracket}
   ```

2. `build_cad(script_path, out_dir, material="6061-T6")`. It writes `out_dir/cad/<id>.step`, `out_dir/stl/<id>.stl`
   and `out_dir/design.json` (each part's `cad`, `mesh`, `volume_mm3`, `material`, `mass_g`, `script`, `params`; the
   rest of a part's entry, such as `held_by`, is left alone). It returns each part's volume, bounding box and mass, or
   the error with the script's line and code. Each STEP file names its part by its id and states its material and
   density (the standard material property), so a CAD program opens it named and knows what it is made of; a script
   that makes several parts also gets `out_dir/<script name>.step`, all of them in one file where they sit.
3. Edit: `build_cad(script_path, out_dir, params={"width": 100})`. Iterate sizes this way, and rewrite the script only
   for a change of shape. Run `check_design` and `check_machining` on design.json after each change.
4. `make_drawing(out_dir + "/cad/bracket.step", out_dir + "/design.json")`, then look at the PNG. The layout is
   automatic: a crowded part needs a person to tidy it before it goes to a shop.

## What the drawing holds

A3 landscape, third angle, mm. Front, top and right views from OpenCascade's hidden line removal (build123d's
`Drawing`), hidden lines dashed, and an iso view. Then:

- **Datums**: A is the largest flat face, B the largest square to A, C the largest square to both. Each datum symbol
  sits on its face's line carried out past the view.
- **Sizes**: from each datum to every flat-face step along that axis (the plate and wall thickness, the overall
  sizes), up to six each way.
- **Holes**: full round holes (cylindrical faces whose axis is outside the material) grouped by size, axis and depth:
  `4× Ø6.6 THRU` or `2× Ø5 ↧ 8`, in the view they show round in, with a position frame at MMC to A, B, C and boxed
  basic sizes locating each hole from the datums.
- **Flatness** on A, in a frame joined to the A symbol.
- **Tolerances**: the general class is the part's `tolerance_class`, else `requirements.tolerance_class`, else
  ISO 2768-mK. Flatness is the ISO 2768-2 value for A's size; position is twice the ISO 2768-1 linear tolerance for
  the part's size as a diametral zone. When the design's `stacks` have dimensions with `"part": "<id>"`, the tightest
  of their `tol` sets both instead (doubled for position).
- **Title block**: part, material, mass, units, scale, tolerance class, projection, design, sheet.

The SVG keeps its text as text, and each item has an id (`visible-front-3`, `dim-4`, `datum-A`, `hole-1`,
`fcf-position-2`, `title-material`), so a program can read it back.

## What fences the script

The script is code the agent wrote, run on your machine with your user's rights. Scotty fences it against mistakes
and stray code:

| | macOS | Linux | Windows |
|---|---|---|---|
| Separate process, killed with anything it started after `timeout_s` (120 s) | yes | yes | yes (the process) |
| Bare environment (no API keys or tokens), cwd and TMPDIR in out_dir | yes | yes | yes |
| Python audit hook: sockets, starting programs, ctypes, and writes, deletes or renames outside out_dir are refused | yes | yes | yes |
| No network at the OS level | `sandbox-exec` | seccomp (x86-64 and ARM64) | no |
| Writes outside out_dir refused at the OS level | `sandbox-exec` | Landlock (kernel 5.13 or later; emptying a file elsewhere only from 6.2; a file's date and permissions are not held) | no |
| Memory cap (`memory_mb`, 4096) | no (macOS ignores RLIMIT_AS) | RLIMIT_AS | no |

The tool's answer says which applied (`sandbox`), and what the OS does not hold. The audit hook cannot be removed once
set, but it is a fence for mistakes, not a jail for code written to escape: a script could, for example, load a compiled
extension of its own or call OpenCascade's file writers directly. On Windows, and on a Linux with neither Landlock nor
seccomp, the hook is all there is: where that matters, run Scotty in a container or VM with no network. Reading files is not limited, except that on macOS
the script can't read Scotty's own folder (`~/.config/scotty`: the Highland sign-in).

The programs that read CAD files (`import_step`, `make_drawing`, `check_machining`, `toolpaths`, `stress_and_modes`,
the viewer and the Rhino, ACIS and Inventor converters) run behind the same OS fence, each writing only in its own output
folder, because a CAD file from elsewhere is read by large C++ libraries. On Linux each is also capped at three quarters
of the computer's memory.

## Limits

- One part a drawing; assemblies are not drawn yet (a STEP of several solids is drawn as one, with a note).
- GD&T is a starting point an engineer checks: the datums are picked by face size, not by how the part is located in
  its assembly, and the tolerances come from ISO 2768 or the stacks, not from a fit analysis.
- Holes on slanted axes, counterbores and threads are not called out as such (a counterbore shows as two holes;
  threads are not modelled); fillets, chamfers, slots and pockets get no callout beyond the baseline sizes.
- Eight baseline sizes (the farthest face always among them) and six hole positions each way at most; more are left to
  the model (note 1: the STEP is master).
- A field part (a lattice, [models.md](models.md#field-parts)) is drawn from the STEP of its outside, if it has one; note 1 then
  says the inside is in the print file.
- Scale is picked from ISO 5455's list to fit A3; a long thin part may come out small.
