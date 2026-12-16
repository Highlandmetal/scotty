# design.json

One JSON file per design. Lengths in millimetres, mass in grams, in assembly coordinates.

```json
{
  "name": "sensor pod",
  "requirements": {
    "for": "who uses it and what for",
    "must_keep": ["tilt"],
    "mass_limit_g": 60,
    "cost_limit": 200
  },
  "parts": [
    {"id": "frame", "name": "carbon plate", "kind": "made", "root": true,
     "material": "2 mm carbon plate", "process": "CNC routed", "mass_g": 14.0,
     "mesh": "build/frame.stl"},
    {"id": "gps", "name": "GPS with compass", "kind": "bought",
     "maker": "...", "url": "https://...", "price": 25.0, "checked": "2026-12-01", "mass_g": 6.0,
     "mesh": "build/gps.stl",
     "held_by": [{"to": "frame", "how": "bond"}]},
    {"id": "servo", "kind": "bought", "features": ["tilt"], "placeholder": true, "box": [23, 12, 22], "pos": [40, 0, 11],
     "held_by": [{"to": "frame", "how": "screw", "count": 2}]}
  ],
  "devices": {
    "fc":  {"needs": [], "pins": {"5V": {"kind": "power", "volts": 5, "max_leads": 2}, "GND": {"kind": "gnd", "max_leads": 2},
                                   "TX3": "uart_tx", "RX3": "uart_rx"}},
    "gps": {"pins": {"5V": {"kind": "power", "volts": 5}, "GND": "gnd", "TX": "uart_tx", "RX": "uart_rx"}}
  },
  "leads": [
    {"id": "gps_tx", "from": "gps.TX", "to": "fc.RX3", "pts": [[0, 0, 0], [40, 0, 0], [40, 15, 0]], "bought_mm": 150}
  ]
}
```

## Clean

What `check_clean` holds the shapes to: `"clean": {"gap_mm": 0.5, "gaps": [{"parts": ["esc", "camera"], "mm": 3, "why": "heat"}]}`.
`gap_mm` is how near two parts that are not joined may come; `gaps` sets a pair's own. Take the numbers from how the parts
are made and how they move, and say why.

## Parts

| Field | Meaning |
|---|---|
| `id` | unique short name |
| `kind` | `bought` or `made` |
| `root` | the part everything else is held to (default: the first part) |
| `qty`, `mass_g`, `price` | count, and mass and price of one |
| `cad` | made parts: the STEP or IGES file `check_machining` reads (a mesh has no faces or holes to measure) |
| `clear_holes_mm` | made parts: the diameters of holes a screw passes through, e.g. `[2.7]` for M2.5 (the shape can't say: 2.7 is also a 6-32's tap drill) |
| `script`, `params` | made parts `build_cad` wrote: the build123d script and the params it was last run with |
| `tolerance_class` | the general tolerance `make_drawing` puts in the title block (else `requirements.tolerance_class`, else `ISO 2768-mK`) |
| `quotes`, `price_from` | made parts: machine shops' quotes (`add_shop_quote`: shop, city, region, country, quoted_on, currency, qty, unit_price, lead_days, material, process, finish), and which one set `price` |
| `maker`, `url`, `checked` | bought parts: who makes it, where to buy it, the date the price and stock were checked |
| `maker_group` | the maker's parent and brands, for `screen_makers`: `["Wingtech"]` for Nexperia. Write full names ("Maxim Integrated", not "Maxim"): a bare first name matches every listed Maxim |
| `radio`, `cert` | a part that transmits, and its certification (`"FCC ID 2AHMR-ELRS"`, `"IC 26467-..."`) |
| `material`, `process` | made parts |
| `placeholder` | true while the shape is a stand-in |
| `features` | what the part provides, matched against `requirements.must_keep` |
| `held_by` | list of `{to, how, count}`; `how` is screw, bond, press, clip, strap, solder, tape. A joint holds both its parts, so list it on either one; every part must join back to the `root` part. Add `clearance_mm` for a
clip or sliding fit that is meant to have play. A bond may sit up to 0.5 mm off its surface (the paste fills it). Add
`strength_n` for the drop estimate, `area_mm2` for the face the joint needs (`check_clean` measures what really meets), `W_K` for the heat it carries (a thermal pad: its W/K) |
| `flexible` | true for a hose, a lead or a flexible board: `check_clean` doesn't ask that it slides in straight |
| `fastener` | true for screws and the like, which need no `held_by` |
| `into` | for a drawn fastener: the parts it must pass into |
| `heat_W`, `thermal` | the heat a part makes (W: one number, or `{phase name: W}`), and for `heat_check`: `limit_c` (when `ratings.temp_c` has none), `cp_J_kgK`, `air_ms` (the air it sits in: a motor's prop wash), `absorptance` (0.9), and on an enclosure `fan` (stirred inside) or `vent_m2` |
| `hot_c` | the part's hottest surface in service (an engine, a nozzle, a motor at full load) |
| `approach` | the way the part comes in from, as a direction (`[1, 0, 0]`: from +x). The assembly sweeps it in and names what blocks it |
| `step` | parts with the same step go in together, as a sub-assembly: they don't block each other's way in |
| `ratings`, `worst` | each rating (`volts`, `amps`, `rpm`, `temp_c`...: a number, or `{"max", "peak", "source", "verified"}`) and the worst the part sees (`{"value", "source"}`): full-charge volts, accelerating amps, dive rpm. Within 5 % is no margin; `"verified": false` is reported until confirmed |
| `at` | the part's centre (mm), for the compass check |
| `magnet` | a magnet's shape for `compass_field`: `{shape: disc [diameter, height] / block [x, y, z] / ring [outer, inner, height], dim_mm, Br_T (1.4 N52), axis (its north)}` |
| `engine` (top level) | a turbojet for `turbojet_cycle`: `{thrust_N, PR, T4_K, eta_c, eta_t, rpm, ..., points: [{name, thrust_N or thrust_frac, alt_m, mach, dT_C}]}` |
| `antenna` | a radio's antenna for `antenna_check`: `{freq_MHz, at [x, y, z] mm (default pos), axis x/y/z, length_mm (a half wave)}` |
| `rf` | what a part is to radio waves when its `material` doesn't say: `pec`, `carbon`, `air`, `{eps_r, tan_d}` or `{sigma}` (S/m) |
| `magnet_am2`, `steel`, `moves` | a magnet's moment (A m2: Br x volume / mu0, about 0.04 for a 5 x 2 mm N52 disc), a part in magnetic steel, and whether it moves in flight (a folding arm's pin or magnet) |
| `mesh` or `box`, `pos` | an STL in assembly coordinates (or a list of them, one per shell, for a bought part made of
several bodies), or a stand-in box size; optional offset. A sealed hollow inside a part is its own shell with its faces pointing in, as CAD exports it: Scotty keeps it hollow |
| `shell` | true for outer skins, hidden in the inside picture |
| `overlap_ok` | ids this part may share space with (a screw in a hole drawn without threads) |

## Devices and leads

- A pin is a kind (`"uart_tx"`) or `{kind, volts, at, max_leads}`. A pad that can be set to more than one job lists
  them all: `{"kind": ["led", "pwm"]}`. `at` is the pin's position, so a route can be
  checked to end on it.
- UART pins cross (TX to RX). Every other kind joins like for like, and power joins equal volts.
- Every pin of a device is needed unless the device lists `needs`. Give a board with spare pads `"needs": []`.
- A lead has `from` and `to` as `device.pin`, its route `pts`, and `bought_mm` (the length it comes with). Optional:
  `exposed_mm`, `splices`, `r` (its radius), `bend_r` (its least bend radius, from the wire's sheet; 3 x r if not
  given), `ties` (points where it is tied down), `rated_c` (its insulation's
  rating, 105 if not given) and `through` (parts or leads it may pass through: a grommet drawn without its hole, the
  conduit it is sleeved in).
- A lead hangs no more than 100 mm between its ends and ties (`requirements.max_free_span_mm` changes it), stays
  10 mm from any part whose `hot_c` is over its rating (`requirements.hot_clear_mm`), and is not drawn through parts
  or, away from its last 3 mm at each end, through other leads.
- `pts` is the lead's centreline. A route taken off a swept tube's surface reads its bends up to r tighter or looser.
- A lead may end on another lead, a branch spliced onto it or leaving its bundle: `"to": "lead:<id>"`.
- A device that is a separate part from its pins' board names it: `"part": "fc_board"` (default: the same id).

## Wires, for `route_wires`

`route_wires` works out every lead's `pts` and `ties` from the parts: do not type them. Tell it what the wires are.

- A lead's `cores` are what is in it: `[{"wire": "silicone_16", "n": 2, "colour": ["red", "black"]}]`. The wires are in
  `scotty/wires.json` with their makers' diameters, bends and ratings; one that is not there is given as `{"od_mm",
  "bend_mm", "insulation", "colour"}` from its own data sheet. `"sleeve": true` puts a braid on it (four conductors and
  up get one).
- `plugs` say what is on each end: `{"from": "jst_gh", "to": "xt30u"}` (connectors in `wires.json`, drawn at their
  makers' size), `"solder"`, or `"own"` (the part's own plug, drawn already).
- Every pin has `at` and `dir`, the way a lead leaves it: `{"kind": "gnd", "at": [20, 5, 12], "dir": [1, 0, 0]}`.
  Without them the lead keeps the ends it was drawn with.
- Optional on a lead: `keep` (leave it as drawn), `flexes` (it moves in use: not tied), `held_along` (a conduit or slot
  holds it all its length), `tie_to` (the only parts it may be tied to), `through` (a slot it runs in: only there),
  `dirs` (`{"from": [x, y, z]}`, instead of the pin's `dir`). On a part: `moves` and `no_ties` (nothing is tied to it).
- It writes a copy, `<design>-routed.json`: each lead's route, its `tied` mounts (the part each stands on, and where),
  and the plugs. A lead whose note says `blocked_by` has no way round those parts: move one, or open a hole in it.

## Plugs, junctions and links

- A connector names its `mate`: pin "1" carries through to the mate's pin "1". Give both halves their contacts as pins
  (`{"1": "contact", "2": "contact"}`); leads run to the contacts like any other pin.
- A junction (a bus block, a harness board, a patch panel) lists the pins joined inside it:
  `"joins": [["IN+", "OUT1+", "OUT2+"], ["IN-", "OUT1-", "OUT2-"]]`.
- Circuits are traced through connectors and junctions end to end, so + crossed to - behind a plug is a short.
- `links` are what the system must have wired, written before the leads are drawn:

```json
"links": [
  {"id": "P1", "from": "battery", "to": "esc", "what": "pack to the ESC"},
  {"id": "S2", "from": "fc", "to": ["servo_l", "servo_r"], "what": "PWM to the servos"},
  {"id": "P2", "from": "bec.5V", "to": "fc.5V"}
]
```

A device stands for any of its pins except ground; name a pin to be exact. `to` as a list means any of them. A link
that no circuit carries is reported with what its leads reach instead.

## Compass, tolerances, centre of mass

- A compass device has `"compass": true` and `at` (its sensor's position). Give each lead that carries real current
  its `amps` at full load, flowing from its `from` to its `to`. What swings in flight (the leads, magnets and steel
  that move) is checked against 30 % of the Earth's field (`requirements.compass_limit_ut`, default 15 uT); fixed
  magnets against the 180 uT offset a calibration accepts. Fixed steel calibrates out.
- `stacks` are the fits that must lock, seat or clear. Each dimension has `nom`, `tol` (±) and `sign` (+1 if it adds
  to the gap, -1 if it takes away); the stack has `min` and/or `max`. A dimension's `part` (a part id) ties it to
  that part's drawing: `make_drawing` takes the tightest `tol` named for the part as its flatness and (doubled, as a
  diametral zone) its hole position tolerance:

```json
"stacks": [{"id": "latch_seat", "what": "the pin's seat over the servo's target",
            "dims": [{"name": "drum notch", "nom": 5.0, "tol": 0.15}, {"name": "pin tip", "nom": 4.6, "tol": 0.1, "sign": -1}],
            "min": 0.2}]
```

- `requirements.cg_mm` limits the centre of mass, axis by axis: `{"x": [-5, 0]}`. Blender works it out from each
  drawn part's `mass_g` at its solid's centroid.

## FMEA and requirements

- `fmea` (top level): your edits to the `fmea` tool's rows, by row id: `{"servo:screws_loosen": {"S": 8, "O": 3, "D": 2,
  "action": "Loctite 243, torque stripe"}}`. Each run keeps them and marks the row edited.
- `requirements_report` reads every key of `requirements`: `must_keep`, `mass_limit_g` and `cost_limit` (check_design),
  `cg_mm` and `hot_clear_mm` (assemble_in_blender), `drop` (drop_study or drop_estimate), `compass_limit_ut`
  (compass_field). Any other key is listed as unproven until a test proves it.
- A made part's `material` that names a row of `scotty/materials.json` (or one of its aliases: "Aluminum 6061 T6") gets
  that row's machining note from `check_machining`.

## Drops and boards

- `requirements.drop`: `{"height_m": 2, "k_n_mm": {"face": ..., "edge": ..., "corner": ...}}`, the contact stiffness
  of each kind of hit. Without it the Scout's carbon box on concrete is used, which reads far too hard for guards,
  skids or foam.
- `board_from_kicad` returns a device to paste into `devices`: its connector pins ("J3-2") with kinds from the net names,
  its `needs`, and `unverified`, the parts whose pin numbers are not the datasheet's (each is reported until it is
  redrawn). Check the kinds: a net named from the far side ("GPS_TX" on the board's RX pin) reads backwards.
