# Running Scotty offline

For work that can't leave the building (ITAR, Controlled Goods, nuclear export rules). The real guarantee is the network:
run Scotty on a machine or VM with no route out. Scotty's offline switch makes sure it never tries to reach anything,
and tells you what is missing instead of hanging.

## 1. Fetch everything once, on a connected machine

Use the same operating system and CPU as the offline machine (for example x86-64 Ubuntu 24.04).

```sh
git clone https://github.com/Highlandmetal/scotty && cd scotty
uv run scotty prefetch            # everything but openEMS; or name steps: uv run scotty prefetch uv calculix su2 blender
uv run scotty prefetch --list     # what each step fetches
```

It prints a line per step and, at the end, the folders to copy. Usually:

| Folder | What is in it |
|---|---|
| `~/.cache/scotty` | CalculiX, SU2, Julia and DuctAPE, ArduPilot, OpenCourant, the OpenCascade reader and the CAD converters' kernels, Blender's portable build |
| uv's cache (`uv cache dir`) and Pythons (`uv python dir`) | gmsh, MuJoCo, PyBaMM, pyCycle, ROSS, Magpylib, NeuralFoil, JSBSim, pymavlink |
| `~/opt/openEMS` | openEMS, if you use antenna checks: only when named (`scotty prefetch openems`), because it installs build tools with apt or brew |

OpenFOAM (airflow) is your own install: install its package on the offline machine from your internal mirror.

## 2. Copy and switch it on

Copy the Scotty folder and those folders to the same paths on the offline machine, then run Scotty with
`SCOTTY_OFFLINE=1` in its environment (in your MCP client's server settings, or the shell that starts it).

With the switch on:
- Scotty's own Python opens no connection off the machine (TCP or UDP), looks up no names, and ignores proxies (only
  localhost, which the flight sims use).
- uv, npm and Julia run in their own offline modes.
- A tool whose solver was not fetched answers with what is missing and how to fetch it.
- Tools that need Highland or the internet (sign-in, runs on Highland's computers, paper search) answer with an error.
- The tool counts a signed-in Scotty sends Highland (the README's Your data) stop: offline, nothing is counted or sent.

What the switch does not do: the solvers Scotty starts as separate programs (gmsh, CalculiX, SU2, OpenFOAM, Blender,
Julia...) are not watched by it. They make no network calls in normal use, but only a closed network guarantees it.

## Blender

Blender stays required for assembly checks and pictures and runs headless. Offline, use your own Blender install
(`SCOTTY_BLENDER=/path/to/blender`) or the portable Linux build that `scotty prefetch blender` fetched. Mesa's GL
libraries draw the pictures without a GPU (Ubuntu: `libegl-mesa0 libgl1-mesa-dri libglu1-mesa libxkbcommon0 libsm6
libxi6 libxxf86vm1`).

## Run records

Every engineering tool writes a run record beside its result (`records/` next to the design, or `SCOTTY_RECORDS` for
one central folder). It holds the request, the sha256 of every input file and of Scotty's own code, every solver
version Scotty pins, the machine, whether it ran offline, and the result. Keep them with the design's quality records.
Results support an engineer's decision; they do not replace one.

## Reports

`report` (or `scotty report <record.json> [--issue]` in a terminal) turns a run record into a report: one HTML file in
`records/reports/`, with the model, the setup, the result's numbers, findings and uncertainty bands, the run's
pictures, the record's hashes and a sign-off block. It is the page the dashboard's Documents shows, drawn here by the
same code (`scotty/report-core.js`, the site's file copied unchanged, run under Node), so it needs Node and nothing
else: no network, no script in the file, pictures inside it. Print it from a browser for a PDF. `index.html` beside
the reports lists them all by month, with a search box (title, model, simulation, number or date).
An airflow report shows the same numbers, by the same names, as one run on Highland's computers.

- The numbers come from the record and can't be edited. The title, summary, conclusions and notes are yours (or the
  agent's, for you to check); they are kept in `reports/reports.json` with each report's number and revision.
- `issue` writes the next revision (`…-rev-A.html`, B, …): a file that is never written again. The draft beside it
  is redrawn each time.
- The look is `~/.config/scotty/report-brand.json` (`%APPDATA%\scotty` on Windows; `SCOTTY_CONFIG` moves the folder), the same fields as Document
  settings in the dashboard:

  ```json
  {"company": "Acme Aero Ltd.", "lines": "1200 Harbour Road\nVictoria BC", "logo": "/path/to/logo.png",
   "accent": "#2f6fed", "font": "sans", "page": "light", "paper": "letter", "prefix": "AA",
   "prepared": "J. Doe", "checked": "", "approved": "", "footer": "", "disclaimer": ""}
  ```

`report_look_from_highland` (or `scotty report --look [--replace]`) fetches the look you set in the dashboard's
Document settings and saves it as that file, logo included, so both places draw the same report. It only reads, and
it leaves a brand file you already have alone unless you say replace.

`save_report_to_highland` is separate and is the only part that sends what a run found: it sends one report's numbers,
findings, settings, hashes and pictures (never the CAD, a path or the record) to your Documents at highlandmetal.ca,
when you say so. Offline it refuses.
