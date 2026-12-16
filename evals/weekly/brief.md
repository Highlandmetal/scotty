# Design a full-size humanoid robot, from the ground up

This is version {version}. Nobody will answer questions: decide, and write down what you decided. You have {minutes}
minutes on the clock. Work in this folder only. Everything runs on this computer (`where: "local"`); nothing is sent,
shared or rented. When the time is nearly up, stop adding and make sure the files below are complete and agree with each
other: what is graded is the files, not your summary. Put real numbers in them. A number made up to look good is found by
the grader, which works everything out again from the files.

## Start from what is known

{lessons}

Then spend the first ten minutes on research: how the humanoids people have really built solve what is hard here
(`search_knowledge`, `search_papers`, `read_paper`, web search). Actuator torque and gearing in the hips and knees,
where the mass sits, how hands are driven, how the joints shed their heat. Use numbers you can name a source for, and
write them down with the source in `RESEARCH.md`. Draw every part new: no shape is carried over from an earlier version,
and no company's robot is copied.

## The spec book

The numbers below are the order. The grade is how close you land on each; where two pull against each other, say what you
traded. There are no pictures: the shape is yours to work out from the numbers, the loads and how it is made.

### The robot

{robot}

### The joints: one actuator each, designed for its own line

Each is a brushless motor (Scotty's `motor` model, in still air: it sits in a closed housing), a gearbox, bearings and a
driver board in one housing. The numbers are at the joint, after the gearbox. Joints with the same line can share a
design; the fingers' other knuckles follow by linkage or tendon, drawn as parts but fixed in `robot.xml`.

{joints}

Continuous torque is also 20 % over the worst torque the joint needs to hold its limb and its payload. No more than
{volts} V.

### Inside each actuator

An actuator is not a can with numbers on it: every size is designed and drawn from its parts. Each has a design of its
own, `actuators/<size>/design.json`, in Scotty's format (each part held, `mesh` and `cad`), in a place of its own:
millimetres, the axis along z, centred on x = y = 0. Each part has a `role`, and these are all there: {roles}. One part
can have two (`["shaft", "sun"]`); every planet and every stage's gears are parts of their own.

- The gearbox is planetary, its rings held, one stage or more. `gears` lists them from the motor out: `{"sun": teeth,
  "planet": teeth, "ring": teeth, "planets": how many, "module_mm", "face_mm", "material"}`. The teeth make the ratio,
  go together, and carry the joint's peak torque with a safety factor of {tooth_sf} on yield at the root.
- The gears and the motor are drawn at the size that was worked out, teeth and all; stator and rotor match Scotty's
  motor model (`outer_diameter_mm`, `stack_mm`). A bearing you buy has its maker and link, and a mesh of its size.
- It goes together with nothing overlapping, inside the joint's diameter, and the drawn solids weigh what
  `act_<joint>` claims. In the robot, `act_<joint>` is drawn by its housing and output.

### The frame: made, strong, light, in balance

Machined aluminium or titanium. Find the shape from the loads: put metal where the stress runs
and take it out where it doesn't, then check it and go round again. Each part is one solid, its STEP in the assembled
robot's own place (millimetres, z up), with a flat face at its top and its bottom end to hold it and load it by. Held at
one end and loaded at the other as listed, it has a safety factor of {sf} on yield; held at that end, its first natural
frequency is {hz} Hz or more. It passes `check_machining` without a
fail, its `corner_radius` rule aside (that one takes the radius round a pocket's floor for a deep corner).

{frame}

### The computer

{computer}

### The battery and the joint driver board

{battery}

## The files

`design.json` (Scotty's format), with:
- `requirements`: `mass_limit_g` {mass}, and what else you hold it to.
- `parts`: one part for every joint's actuator, with the id `act_<joint>` (`act_l_knee`), parts called `battery` and
  `computer`, and the frame's parts by the ids in their table. Every part has its mass, its shape (`mesh`, and `cad` for a made part), what it is `held_by`, and its
  material or its maker, link, price and date. Every part that warms has `heat_W` and its limit.
- `actuators`: `{"<size>": {"motor": {the motor model's spec}, "gear_ratio": n, "gear_efficiency": 0 to 1, "peak_factor":
  peak torque over continuous, "design": "actuators/<size>/design.json", "gears": [...], "joints": ["l_knee", ...]}}`, each joint in exactly one size.
- `computer`: `{"ai_tops", "memory_gb", "power_w", "can_buses": the CAN FD ports it has itself, "input_V": [lowest, highest]}` as its maker states them.
- `devices`, `leads` and `links`: power from `battery` and data from `computer` to every `act_<joint>`, every lead drawn. Each CAN bus is its own pair of pins: on `computer` for the ports it has,
  the rest on adapters you buy (parts with maker, link, price and date) wired to its USB, PCIe or Ethernet. It is fed a voltage it takes: a converter between if the battery's is too high.
  The devices carry the same ids as the parts.
- `flight.pack`: the battery, `{"series", "parallel", "capacity_mah" (one cell), "cell"}`.
- `robot`: `{"model": "robot.xml", "motors": {...}}` for `robot_check`.
- `boards`: `{"joint_driver": {"sch": "boards/joint_driver.kicad_sch", "pcb": "boards/joint_driver.kicad_pcb"}}`.

`robot.xml`, the same robot for MuJoCo: z up, +x forward, +y left, metres and kilograms, a free joint on the pelvis
body, which is named `pelvis`; the 37 joints by name; standing straight with its feet flat on z = 0 when every joint is at
zero; sites `l_hand` and `r_hand` in the palms, where the payload hangs; collision shapes on the feet. Signs: `hip_pitch` positive
swings the thigh forward, `knee` positive bends it (the shin goes back), `ankle_pitch` positive lifts the toes.

`boards/joint_driver.kicad_sch` and `.kicad_pcb`: a three-phase drive with its six transistors, gate driver, controller,
current sensing, CAN and connectors; routed, and clean in KiCad's own checks. KiCad's command line is at
`{kicad}`, and its Python, with `pcbnew`, at `{kicad_python}`. `pcb drc` crashes in this sandbox on any board; its
answer, rule by rule, comes in `CHECKS.md`.

`RESEARCH.md`: the numbers you took from others, each with its source.

`REPORT.md`: one page. What it is, the scorecard, what is wrong with it, what you did not check, and what you would do
differently in the next version.

## How it is graded

Nine skills, the same weight each: balance, servos, actuators (what is inside them), frame, heat, electrical, computer, board, build. The grader reads
your files and works the numbers out again with Scotty: the motors from their specs, the frame in FEA from its STEP
files, the robot in MuJoCo held by no more torque than its motors make, the board in KiCad. Whatever is missing counts
as failed. While you work, the same checks run beside you on a copy of this folder and their answers land in `CHECKS.md`,
a few minutes behind, with each joint's torque from the simulated squat: read it between steps rather than running
everything yourself, and fix the worst line first. Let it read your last edit before you finish.

Get something whole in all nine before perfecting one. An early version is expected to be poor: a whole robot with
honest faults is worth more than one perfect leg.
