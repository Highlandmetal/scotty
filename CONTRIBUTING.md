# Contributing to Scotty

Anyone can copy this repo, change their copy, and open a pull request. A maintainer reviews it and merges or declines.

The most useful contribution is a lesson: a fault a real build had that the checks missed.

1. Add a case to `evals/test_checks.py` or `evals/test_blender.py`: a small made-up design that repeats the fault.
2. Run `uv run pytest` and watch it fail.
3. Make a check catch it, or sharpen a skill.
4. Run the tests again. Every case must still pass.

`scotty/dfm/cad-dfm.js` and `cad-worker.js` are copies of highlandmetal.ca's quote-page checks, kept unchanged so both
give the same answer. Change them on the site first, then copy them here.

Never put a real person's or company's design files in a test case. Rebuild the fault on a made-up part.

A check is never loosened to make a case pass, and a change that makes any existing case fail is not merged.

## Setting up

```sh
git clone https://github.com/Highlandmetal/scotty && cd scotty
uv run pytest -q                      # the whole suite; add -k name for one area
uvx ruff check --select E9,F821,F822,F823 scotty evals    # what CI's lint step runs
```

Tests that need a solver (OpenFOAM, CalculiX, Blender, ArduPilot) fetch it on first run, as a user's install does.
Long validation cases are marked `nightly` and run on CI's schedule, not with every push.

## Pull requests

- One change per pull request, with the test that shows it.
- Say what the change does for a user, in plain words, and how you checked it.
- Add a line under **Unreleased** in [CHANGELOG.md](CHANGELOG.md).
- Security problems go through [SECURITY.md](SECURITY.md), never a public issue or pull request.

Everyone taking part follows the [Code of Conduct](CODE_OF_CONDUCT.md).
