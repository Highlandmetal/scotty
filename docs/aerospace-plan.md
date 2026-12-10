# Scotty for aerospace, defence and nuclear

Started 9 Dec 2026. The model: the core stays free and open source; firms pay for an install on their own machines,
the proof that the numbers are right, support, and tools built for them.

## What stops these buyers today, and the fix

| Blocker | Fix | Status |
|---|---|---|
| "Show me your validation" | `docs/validation.md`: every tool against published cases, with mesh convergence and the error stated | Started |
| Their parts are STEP files from CATIA, NX, SolidWorks | `import_step`: a STEP assembly becomes a design file plus meshes | Started |
| Controlled data can't leave the building (ITAR, Controlled Goods, nuclear export rules) | Offline mode: fetch every solver once, then a switch that refuses any network call | Started |
| Results need to be evidence | A run record beside every result: inputs, file hashes, Scotty and solver versions, settings | Started |
| Company IT won't install Blender | Blender stays, headless. A dashboard setting (where `assemble` runs: auto, local, rented) sends it to Highland's rented machine when they don't want to install it; that costs compute from their credit. Controlled work: the customer's own VM, with Blender's portable Linux build in the offline bundle | Started |
| Nuclear needs neutronics, thermal-hydraulics, shielding, seismic | OpenMC and friends, only after one or two nuclear firms say they would pay | Waiting on buyer calls |

## Phases

1. **Ready to show (this work).** The fixes above, merged and tested on Linux, Mac and Windows.
   - Exit: a fresh offline install runs a STEP assembly through stress, airflow and flutter, and every result has a run
     record.
   - Exit: `docs/validation.md` covers every tool.
2. **Enterprise offer.** An install guide for a closed network, sign-on through their company login on the dashboard, an audit log,
   a support plan, a price. A page on the site ("coming soon" with a wait list until the first contract).
3. **First buyers.** Innovative Solutions Canada and DND's IDEaS (the owner applies); one aerospace startup on the
   hosted dashboard; one prime or SMR company for a paid pilot.
4. **Custom tools.** Fixed-price builds for what pilots ask for (nuclear tools here, if they pay).

## Rules for this work

- Rented machines (Vast) are for uncontrolled work only. Nothing in the enterprise path may need them.
- Validation states the error honestly, including cases where Scotty is off; nothing is tuned to hit a published number.
- No customer files in tests: validation cases are public benchmarks built from their published geometry.
- Results support an engineer's decision. The run record and report say so.
