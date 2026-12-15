# Releasing Scotty

Push a version tag and `.github/workflows/release.yml` does the rest: the tests run on the tag, then the GitHub
release, PyPI (`highland-scotty`) and hosted Scotty (Fly) are updated. If a test fails, nothing is released.

1. Set the new version in `pyproject.toml`, `plugin.json`, `.claude-plugin/plugin.json`, `gemini-extension.json` (twice)
   and `mcpb/manifest.json`, run `uv lock`, and move **Unreleased** in `CHANGELOG.md` under it.
2. Commit, push `main`, then push the tag: `git tag vX.Y.Z && git push origin vX.Y.Z`.
3. When the release is out, put its tag and commit in `.claude-plugin/marketplace.json` and push: that is what Claude
   Code's plugin updates to.

If only PyPI or only the server failed, run that job again from the run's page; the rest stays as it is.

## How each install updates

| Install | Updates |
|---|---|
| claude.ai, Claude's apps and ChatGPT, by link | With the release, by itself |
| `uvx highland-scotty@latest` | The next time the AI app starts Scotty |
| Claude Code plugin | By itself once the user turns on auto-update for the `highland` marketplace (`/plugin`, Marketplaces) |
| Gemini CLI extension | By itself when installed with `--auto-update` |
| `scotty.mcpb`, or a command with a version in it | By hand |

## Setup, once

- **PyPI**: on pypi.org, Publishing, add a pending publisher: project `highland-scotty`, owner `Highlandmetal`,
  repository `scotty`, workflow `release.yml`, environment `pypi`. No key is kept anywhere. A pending publisher does not
  hold the name: it is ours from the first release on, so don't tell anyone to install it before then.
- **GitHub**: Settings, Environments: make `pypi` and `hosted`, and limit both to tags matching `v*`.
- **Fly**: a deploy token for this one app, good for a year, goes into the `hosted` environment without being shown. The
  one there now ends on 15 December 2027; make a new one before then, or the server stops updating:
  `fly tokens create deploy -a highland-scotty -n "github release.yml" -x 8760h | gh secret set FLY_API_TOKEN --env hosted -R Highlandmetal/scotty`
