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

## Parts

| Field | Meaning |
|---|---|
| `id` | unique short name |
| `kind` | `bought` or `made` |
| `root` | the part everything else is held to (default: the first part) |
| `qty`, `mass_g`, `price` | count, and mass and price of one |
| `maker`, `url`, `checked` | bought parts: who makes it, where to buy it, the date the price and stock were checked |
| `material`, `process` | made parts |
| `placeholder` | true while the shape is a stand-in |
| `features` | what the part provides, matched against `requirements.must_keep` |
| `held_by` | list of `{to, how, count}`; `how` is screw, bond, press, clip, strap, solder, tape. Add `clearance_mm` for a
clip or sliding fit that is meant to have play. A bond may sit up to 0.5 mm off its surface (the paste fills it) |
| `fastener` | true for screws and the like, which need no `held_by` |
| `into` | for a drawn fastener: the parts it must pass into |
| `hot_c` | the part's hottest surface in service (an engine, a nozzle, a motor at full load) |
| `mesh` or `box`, `pos` | an STL in assembly coordinates (or a list of them, one per shell, for a bought part made of
several bodies), or a stand-in box size; optional offset |
| `shell` | true for outer skins, hidden in the inside picture |
| `overlap_ok` | ids this part may share space with (a screw in a hole drawn without threads) |

## Devices and leads

- A pin is a kind (`"uart_tx"`) or `{kind, volts, at, max_leads}`. A pad that can be set to more than one job lists
  them all: `{"kind": ["led", "pwm"]}`. `at` is the pin's position, so a route can be
  checked to end on it.
- UART pins cross (TX to RX). Every other kind joins like for like, and power joins equal volts.
- Every pin of a device is needed unless the device lists `needs`. Give a board with spare pads `"needs": []`.
- A lead has `from` and `to` as `device.pin`, its route `pts`, and `bought_mm` (the length it comes with). Optional:
  `exposed_mm`, `splices`, `r` (its radius), `ties` (points where it is tied down), `rated_c` (its insulation's
  rating, 105 if not given) and `through` (parts it may pass through, such as a grommet drawn without its hole).
- A lead hangs no more than 100 mm between its ends and ties (`requirements.max_free_span_mm` changes it), stays
  10 mm from any part whose `hot_c` is over its rating (`requirements.hot_clear_mm`), and is not drawn through parts.
- A lead may end on another lead, a branch spliced onto it or leaving its bundle: `"to": "lead:<id>"`.
- A device that is a separate part from its pins' board names it: `"part": "fc_board"` (default: the same id).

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
