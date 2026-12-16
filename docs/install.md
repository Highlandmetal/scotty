# Installing Scotty in your AI tool

Scotty is an MCP server that runs on your own computer (over stdio). Every tool below starts it with the same
command, pinned to a release's wheel so you get exactly the code that was tagged (no git needed):

```sh
uvx --from https://github.com/Highlandmetal/scotty/releases/download/v0.44.0/scotty-0.44.0-py3-none-any.whl scotty
```

Always use the full `--from` command: `scotty` on PyPI is an unrelated project, so `uvx scotty` runs someone else's code.

ChatGPT and claude.ai on the web can't start a program on your computer: they use hosted Scotty, a smaller set of
tools at `https://scotty.highlandmetal.ca/mcp` ([hosted.md](hosted.md)).

You need [uv](https://docs.astral.sh/uv/). The first start downloads Scotty and its packages (a minute or so); after
that it starts at once.

**Updating:** change the version in the command or config, in both places (`v0.44.0` and `scotty-0.44.0`), to the
[latest release](https://github.com/Highlandmetal/scotty/releases/latest), and restart your AI tool.

Formats checked against each tool's own documentation on 2026-12-10. The `uvx` command above was checked by
starting the server from the release wheel and from a clone. The Claude Code `claude mcp add` line was run, and its output is
the snippet below. The other snippets were not run in their tools.

**Questions asked straight to you.** Scotty sometimes needs to ask you something without the AI seeing it: the
6-digit sign-in code, and whether to pay for a run on Highland's computers. Tools that support MCP elicitation show these as a
form. Claude Code, VS Code with Copilot, Cursor and Codex support it (Codex needs it turned on, below). If your tool
can't ask, sign in with `scotty login` in a terminal, and set those sims to **Highland's computers** on
[highlandmetal.ca/dashboard#sims](https://highlandmetal.ca/dashboard#sims) instead.

## Claude Code

The plugin brings the skills and agents too:

```sh
claude plugin marketplace add Highlandmetal/scotty
claude plugin install scotty@highland
```

**Updating by itself:** in Claude Code type `/plugin`, open **Marketplaces**, choose `highland` and turn on auto-update.
You do this once; it is off until you do.

**Updating by hand:** `claude plugin marketplace update highland`, then `claude plugin update scotty@highland`, and restart
Claude Code.

Or just the server, for one project (`.mcp.json`, shared with the repo):

```sh
claude mcp add --transport stdio --scope project scotty -- uvx --from https://github.com/Highlandmetal/scotty/releases/download/v0.44.0/scotty-0.44.0-py3-none-any.whl scotty
```

That writes:

```json
{
  "mcpServers": {
    "scotty": {
      "type": "stdio",
      "command": "uvx",
      "args": ["--from", "https://github.com/Highlandmetal/scotty/releases/download/v0.44.0/scotty-0.44.0-py3-none-any.whl", "scotty"]
    }
  }
}
```

The `--` matters: without it, Claude Code reads `--from` as its own option. Drop `--scope project` to add it for
yourself only. Questions only appear in interactive sessions; under `claude -p` they are cancelled.

## Claude Desktop

The easy way: download [scotty.mcpb](https://github.com/Highlandmetal/scotty/releases/latest/download/scotty.mcpb) and double-click it (or drag it
into Claude Desktop, or Settings > Extensions > Advanced settings > Install Extension). Claude Desktop installs Python
and Scotty's packages itself through uv. Build it from this repo with `uv run mcpb/build.py` (it writes
`dist/scotty.mcpb`). To update, download and open the newer one.

Or by hand: Settings > Developer > Edit Config opens `claude_desktop_config.json`:
- macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`
- Windows: `%APPDATA%\Claude\claude_desktop_config.json`

```json
{
  "mcpServers": {
    "scotty": {
      "command": "uvx",
      "args": ["--from", "https://github.com/Highlandmetal/scotty/releases/download/v0.44.0/scotty-0.44.0-py3-none-any.whl", "scotty"]
    }
  }
}
```

If the file already has an `"mcpServers"` object, add the `"scotty"` entry inside it rather than pasting a second
`"mcpServers"`. On macOS, if Claude Desktop says it can't find `uvx`, put the full path from `which uvx` in
`"command"` (it doesn't read your shell's PATH).

Quit the app fully and open it again. Its docs don't say whether it supports elicitation for local servers, so use
`scotty login` there.

## OpenAI Codex CLI

```sh
codex mcp add scotty -- uvx --from https://github.com/Highlandmetal/scotty/releases/download/v0.44.0/scotty-0.44.0-py3-none-any.whl scotty
```

or in `~/.codex/config.toml` (or `.codex/config.toml` in a trusted project):

```toml
[mcp_servers.scotty]
command = "uvx"
args = ["--from", "https://github.com/Highlandmetal/scotty/releases/download/v0.44.0/scotty-0.44.0-py3-none-any.whl", "scotty"]
```

The CLI, the IDE extension and the Codex app read the same file. Codex turns down MCP questions unless your
approval policy allows them (`approval_policy.granular.mcp_elicitations = true`). Codex reads this repo's
`AGENTS.md`.

## GitHub Copilot in VS Code

`.vscode/mcp.json` in the workspace (note `servers`, not `mcpServers`):

```json
{
  "servers": {
    "scotty": {
      "type": "stdio",
      "command": "uvx",
      "args": ["--from", "https://github.com/Highlandmetal/scotty/releases/download/v0.44.0/scotty-0.44.0-py3-none-any.whl", "scotty"]
    }
  }
}
```

Or for every workspace:

```sh
code --add-mcp '{"name":"scotty","type":"stdio","command":"uvx","args":["--from","https://github.com/Highlandmetal/scotty/releases/download/v0.44.0/scotty-0.44.0-py3-none-any.whl","scotty"]}'
```

That line is for macOS and Linux shells. In PowerShell on Windows (5.1 and 7), `--%` passes the rest as typed, so
the escaped quotes reach VS Code intact:

```powershell
code --% --add-mcp "{\"name\":\"scotty\",\"type\":\"stdio\",\"command\":\"uvx\",\"args\":[\"--from\",\"https://github.com/Highlandmetal/scotty/releases/download/v0.44.0/scotty-0.44.0-py3-none-any.whl\",\"scotty\"]}"
```

Copilot asks Scotty's questions only during an active turn, and cancels them in Autopilot.

## Cursor

`.cursor/mcp.json` in the project, or `~/.cursor/mcp.json` for every project:

```json
{
  "mcpServers": {
    "scotty": {
      "type": "stdio",
      "command": "uvx",
      "args": ["--from", "https://github.com/Highlandmetal/scotty/releases/download/v0.44.0/scotty-0.44.0-py3-none-any.whl", "scotty"]
    }
  }
}
```

## Gemini CLI

As an extension (this repo has a `gemini-extension.json`, and it loads `AGENTS.md` as context):

```sh
gemini extensions install https://github.com/Highlandmetal/scotty --auto-update
```

With `--auto-update` it updates itself. By hand: `gemini extensions update scotty`.

Or just the server, in `~/.gemini/settings.json` (or `.gemini/settings.json` in a project):

```json
{
  "mcpServers": {
    "scotty": {
      "command": "uvx",
      "args": ["--from", "https://github.com/Highlandmetal/scotty/releases/download/v0.44.0/scotty-0.44.0-py3-none-any.whl", "scotty"]
    }
  }
}
```

Gemini CLI's docs don't list elicitation support, so use `scotty login` and the dashboard setting for runs on Highland's computers.

## OpenAI Agents SDK (Python)

```python
import asyncio

from agents import Agent, Runner
from agents.mcp import MCPServerStdio


async def main():
    async with MCPServerStdio(
        name="scotty",
        params={"command": "uvx", "args": ["--from", "https://github.com/Highlandmetal/scotty/releases/download/v0.44.0/scotty-0.44.0-py3-none-any.whl", "scotty"]},
        client_session_timeout_seconds=60,      # the default is 5 s; the first start fetches Scotty
    ) as scotty:
        agent = Agent(name="Engineer", instructions="Use Scotty's tools.", mcp_servers=[scotty])
        print((await Runner.run(agent, "Check design.json")).final_output)


asyncio.run(main())
```

## Google ADK (Python)

```python
from google.adk.agents import LlmAgent
from google.adk.tools.mcp_tool import McpToolset
from google.adk.tools.mcp_tool.mcp_session_manager import StdioConnectionParams
from mcp import StdioServerParameters

root_agent = LlmAgent(
    model="gemini-flash-latest",
    name="engineer",
    instruction="Use Scotty's tools.",
    tools=[McpToolset(connection_params=StdioConnectionParams(server_params=StdioServerParameters(
        command="uvx", args=["--from", "https://github.com/Highlandmetal/scotty/releases/download/v0.44.0/scotty-0.44.0-py3-none-any.whl", "scotty"])))],
)
```

In both SDKs, the program you write is the host. Neither documents elicitation, so sign in with `scotty login`
first, and set sims to Highland's computers on the dashboard if you want them there.

## ChatGPT and claude.ai on the web

Neither can start a program on your computer: they use hosted Scotty at `https://scotty.highlandmetal.ca/mcp`
([hosted.md](hosted.md)). There is nothing to update; Highland keeps it current.

## Signing in to Highland

You only need this to use your simulation settings and credit:

1. Ask your AI for something that needs your account: Scotty opens Highland's "Connect Scotty on this computer?"
   page in your browser. Or run the full command in a terminal: `uvx --from https://github.com/Highlandmetal/scotty/releases/download/v0.44.0/scotty-0.44.0-py3-none-any.whl scotty login`.
2. Click **Approve** (sign in with the emailed code first if you aren't signed in to the site). Your browser goes on
   to your Highland dashboard, which says Scotty is connected; Scotty finishes by itself.
3. Where there's no browser (SSH, a server), sign in with the emailed code instead: `scotty login` asks for it in the
   terminal (`scotty login --code` forces it), or the AI calls `highland_sign_in`.
4. Check it with `scotty whoami` or `highland_account`. The connection lasts while Scotty uses it at least every 30
   days, shows in Settings' Connected apps (revoke it there, or with `scotty logout`), and is kept in
   `~/.config/scotty/highland-token.json` (`%APPDATA%\scotty` on Windows), which only you can read.

## Settings

Scotty needs none of these. Set one in the environment your AI app starts Scotty with (its MCP server's `env`).
Scotty doesn't read a `.env` file.

| Setting | What it does |
|---|---|
| `SCOTTY_OFFLINE=1` | Refuse the network; everything runs from what `scotty prefetch` fetched ([offline.md](offline.md)) |
| `SCOTTY_RECORDS` | One folder for every run record, instead of beside each design |
| `SCOTTY_CORES` | Cores a local solver may use (default: all, or the run's `cores`; stress_and_modes takes 1 for a small mesh, 4 from 15,000 elements or with bolts) |
| `SCOTTY_CONFIG` | Where the sign-in and settings live (default `~/.config/scotty`; `%APPDATA%\scotty` on Windows) |
| `SCOTTY_BLENDER` | Blender to use, when it isn't on the PATH |
| `SCOTTY_KICAD_CLI`, `SCOTTY_NGSPICE` | kicad-cli and ngspice, when they aren't on the PATH |
| `SCOTTY_ARDUPILOT` | An ArduPilot tree you built, instead of the one Scotty fetches |
| `SCOTTY_OPENEMS_PYTHON` | A Python that imports openEMS (antenna) |
| `SCOTTY_OCCT`, `SCOTTY_CACHE` | The OpenCascade reader for machining checks, and its cache folder |
| `SCOTTY_CONVERT_KERNELS`, `OPENCOURANT_PATH` | Folders for the CAD converters and OpenCourant (crush) |
| `SCOTTY_CAD_ENV` | Where `build_cad` keeps its own Python with build123d (default `~/.cache/scotty/cad`; [cad.md](cad.md)) |
| `OPENALEX_API_KEY`, `SEMANTIC_SCHOLAR_API_KEY`, `SCOTTY_CONTACT_EMAIL` | Paper search: higher rate limits, and the contact address those services ask for |
| `SCOTTY_HOST_URL`, `SCOTTY_HOST_SECRET` | Hosted Scotty only ([hosted.md](hosted.md)) |
| `SCOTTY_HIGHLAND`, `SCOTTY_DEV=1`, `SCOTTY_SITE_DIR` | Testing against a copy of the site on this computer |
