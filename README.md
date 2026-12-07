# Scotty

Scotty is Highland's open-source engineering agent: an add-on that makes AI coding tools better at designing
physical things such as drones, machines, boards, enclosures and fixtures. It gives the AI a method to follow, checks it
cannot talk its way past, and a Blender assembly step that shows whether the design could really be put together.

It runs on your own machine. Your design files never leave it.

## What it does (version 0.1)

- **Design checks** (`check_design`): every lead pin by pin and along its route, what holds each part, the parts list
  (real parts, prices, stand-in shapes), and the requirements. It returns findings in three levels (safety, function,
  improve) and a scorecard: parts, grams, cost, stand-ins, leads drawn.
- **Blender assembly** (`assemble_in_blender`): builds the design one part at a time in build order and reports parts
  that float, pass through each other, or do not meet the part that is meant to hold them. It writes grey pictures
  (outside, inside, exploded) with faults in red and stand-ins in amber.
- **Skills**: how to design for real parts and real materials, how to audit a design, how to assemble and look at it,
  and how to run and report a simulation honestly.
- **A reviewer agent** that audits a design from its files alone, so the builder does not mark their own work.

Not in this version yet: running simulations, tool paths for CNC machines, the research library, and rented
machines for heavy jobs. Those are next.

## Install

You need [uv](https://docs.astral.sh/uv/) and, for the assembly step, [Blender](https://www.blender.org/) 4.0 or newer.

**Claude Code** (terminal, VS Code extension, desktop app):

```sh
claude plugin install scotty --marketplace Highlandmetal/scotty
```

**Any other tool that takes an MCP server** (Codex, VS Code with Copilot, Cursor): clone this repo and add this server
command in the tool's MCP settings:

```sh
uv run --project /path/to/this/repo scotty
```

The skills are plain `SKILL.md` folders under `skills/`; copy them to wherever your tool reads skills from.

If Blender is not found, set `SCOTTY_BLENDER` to the full path of the Blender program.

## How a design is described

One file, `design.json`, lists the requirements, the parts in build order, the devices and their pins, and the leads.
The format is in [skills/engineering-design/design-format.md](skills/engineering-design/design-format.md).

You can run the checks without an AI:

```sh
uv run python -m scotty.checks design.json
```

## Your data

- Nothing is uploaded. There is no telemetry in this version.
- The tools read the design file you point them at and write pictures next to it.

## Contributing

Anyone can copy this repo, change their copy, and open a pull request. A maintainer reviews it and merges or declines.

The most useful contribution is a lesson: a fault a real build had that the checks missed.

1. Add a case to `evals/test_checks.py` or `evals/test_blender.py`: a small made-up design that repeats the fault.
2. Run `uv run pytest` and watch it fail.
3. Make a check catch it, or sharpen a skill.
4. Run the tests again. Every case must still pass.

Never put a real person's or company's design files in a test case. Rebuild the fault on a made-up part.

A check is never loosened to make a case pass, and a change that makes any existing case fail is not merged.

## Licence

Apache 2.0. See [LICENSE](LICENSE).
