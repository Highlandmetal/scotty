# Installing Scotty in your AI tool

Scotty is an MCP server that runs on your own computer (over stdio). Every tool below starts it with the same
command, pinned to a release so you get exactly the code that was tagged:

```sh
uvx --from git+https://github.com/Highlandmetal/scotty@v0.41.0 scotty
```

ChatGPT and claude.ai on the web can't start a program on your computer: they use hosted Scotty, a smaller set of
tools at `https://scotty.highlandmetal.ca/mcp` ([hosted.md](hosted.md)).

You need [uv](https://docs.astral.sh/uv/). The first start downloads Scotty and its packages (a minute or so); after
that it starts at once. For a newer release, change `v0.41.0` to its tag.

Formats checked against each tool's own documentation on 2026-12-10. The `uvx` command above was checked by
starting the server from the tag and from a clone. The Claude Code `claude mcp add` line was run, and its output is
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

Or just the server, for one project (`.mcp.json`, shared with the repo):

```sh
claude mcp add --transport stdio --scope project scotty -- uvx --from git+https://github.com/Highlandmetal/scotty@v0.41.0 scotty
```

That writes:

```json
{
  "mcpServers": {
    "scotty": {
      "type": "stdio",
      "command": "uvx",
      "args": ["--from", "git+https://github.com/Highlandmetal/scotty@v0.41.0", "scotty"]
    }
  }
}
```

The `--` matters: without it, Claude Code reads `--from` as its own option. Drop `--scope project` to add it for
yourself only. Questions only appear in interactive sessions; under `claude -p` they are cancelled.

## Claude Desktop

The easy way: download [scotty.mcpb](https://highlandmetal.ca/downloads/scotty.mcpb) and double-click it (or drag it
into Claude Desktop, or Settings > Extensions > Advanced settings > Install Extension). Claude Desktop installs Python
and Scotty's packages itself through uv. Build it from this repo with `uv run mcpb/build.py` (it writes
`dist/scotty.mcpb`).

Or by hand: Settings > Developer > Edit Config opens `claude_desktop_config.json`:
- macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`
- Windows: `%APPDATA%\Claude\claude_desktop_config.json`

```json
{
  "mcpServers": {
    "scotty": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/Highlandmetal/scotty@v0.41.0", "scotty"]
    }
  }
}
```

Quit the app fully and open it again. Its docs don't say whether it supports elicitation for local servers, so use
`scotty login` there.

## OpenAI Codex CLI

```sh
codex mcp add scotty -- uvx --from git+https://github.com/Highlandmetal/scotty@v0.41.0 scotty
```

or in `~/.codex/config.toml` (or `.codex/config.toml` in a trusted project):

```toml
[mcp_servers.scotty]
command = "uvx"
args = ["--from", "git+https://github.com/Highlandmetal/scotty@v0.41.0", "scotty"]
```

The CLI, the IDE extension and the desktop app read the same file. Codex turns down MCP questions unless your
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
      "args": ["--from", "git+https://github.com/Highlandmetal/scotty@v0.41.0", "scotty"]
    }
  }
}
```

Or for every workspace:

```sh
code --add-mcp '{"name":"scotty","type":"stdio","command":"uvx","args":["--from","git+https://github.com/Highlandmetal/scotty@v0.41.0","scotty"]}'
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
      "args": ["--from", "git+https://github.com/Highlandmetal/scotty@v0.41.0", "scotty"]
    }
  }
}
```

## Gemini CLI

As an extension (this repo has a `gemini-extension.json`, and it loads `AGENTS.md` as context):

```sh
gemini extensions install https://github.com/Highlandmetal/scotty --ref v0.41.0
```

Or just the server, in `~/.gemini/settings.json` (or `.gemini/settings.json` in a project):

```json
{
  "mcpServers": {
    "scotty": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/Highlandmetal/scotty@v0.41.0", "scotty"]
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
        params={"command": "uvx", "args": ["--from", "git+https://github.com/Highlandmetal/scotty@v0.41.0", "scotty"]},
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
        command="uvx", args=["--from", "git+https://github.com/Highlandmetal/scotty@v0.41.0", "scotty"])))],
)
```

In both SDKs, the program you write is the host. Neither documents elicitation, so sign in with `scotty login`
first, and set sims to Highland's computers on the dashboard if you want them there.

## ChatGPT and claude.ai on the web

Neither can start a program on your computer. Both need an MCP server on a public HTTPS address. Scotty doesn't
offer a hosted address yet, so use one of the tools above.

## Signing in to Highland

You only need this to send parts for a quote, or to use your simulation settings and credit:

1. Run `uvx --from git+https://github.com/Highlandmetal/scotty@v0.41.0 scotty login` in a terminal, or ask your AI
   for something that needs your account: either way your browser opens Highland's "Connect Scotty on this computer?"
   page.
2. Click **Approve** (sign in with the emailed code first if you aren't signed in to the site). The page says Scotty
   is connected and you can close the tab; Scotty finishes by itself. Without a browser (SSH), `scotty login` asks for
   the emailed code instead (`scotty login --code` forces it).
3. Check it with `scotty whoami` or `highland_account`. The connection lasts while Scotty uses it at least every 30
   days, shows in Settings' Connected apps (revoke it there, or with `scotty logout`), and is kept in
   `~/.config/scotty/highland-token.json`, which only you can read.

## Settings

Scotty needs none of these. Set one in the environment your AI app starts Scotty with (its MCP server's `env`).
Scotty doesn't read a `.env` file.

| Setting | What it does |
|---|---|
| `SCOTTY_OFFLINE=1` | Refuse the network; everything runs from what `scotty prefetch` fetched ([offline.md](offline.md)) |
| `SCOTTY_RECORDS` | One folder for every run record, instead of beside each design |
| `SCOTTY_CORES` | Cores a local solver may use (default: all, or the run's `cores`) |
| `SCOTTY_CONFIG` | Where the sign-in and settings live (default `~/.config/scotty`) |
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
