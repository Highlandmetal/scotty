# Hosted Scotty (ChatGPT and claude.ai)

ChatGPT and claude.ai on the web can't start a program on your computer, so they can't run Scotty the usual way.
Hosted Scotty is a remote MCP server at `https://scotty.highlandmetal.ca/mcp`. You sign in to it with your
highlandmetal.ca account: the same emailed 6-digit code, then a screen that says what you're allowing.

## Add it

**claude.ai** (Pro, Max, Team or Enterprise): Settings → Connectors → Add custom connector. Use name **Scotty** and
URL `https://scotty.highlandmetal.ca/mcp`. Then choose Connect, sign in with your email code, and choose Allow.
Start a new chat and send "Use the Scotty connector to show my Highland account". If Claude says Scotty isn't connected,
it may not have looked: in the chat choose +, then Connectors, check that Scotty is on, and ask Claude to search its tools
for Scotty.

**ChatGPT** (a plan with apps): in Settings, turn on developer mode for apps and create an app (the menu names
change; OpenAI's Apps SDK docs have the current path).
Use name **Scotty**, MCP server URL `https://scotty.highlandmetal.ca/mcp`, and authentication OAuth. Then sign in
with your email code and choose Allow.

The consent screen lists only what the app asked for:

- **quotes:price**: upload and view parts, find machine shops (the scope's name is older than the tools).
- **sims:run**: start sims on Highland's computers, each up to your job cap, paid from your simulation credit.
- **sims:read**: read your sims, credit and settings.

You can disconnect an app at any time from [Settings → Connected apps](https://highlandmetal.ca/settings). Admin
accounts can't connect.

## What it can do

| Tool | Needs | What it does |
|---|---|---|
| `highland_upload` | quotes:price or sims:run | Gives you a link on highlandmetal.ca. You drop one CAD file there; it lasts a day, for this app only. |
| `find_shops` | quotes:price | The web search for machine shops near a place, for the app's own web search to run. |
| `highland_account` | sims:read | Shows your credit, where each sim runs, your job cap, and your recent runs. |
| `rented_sim_start` | sims:run | Runs an airflow (OpenFOAM) or assembly (Blender) case on Highland's computers, from an uploaded file. |
| `rented_sim_status` | sims:read | Shows how far a run has got, then its numbers and a 15-minute link to the result. |
| `rented_sim_stop` | sims:run | Stops a run on Highland's computers. |
| `search_papers`, `find_open_pdf`, `read_paper` | (any) | Search and read papers. Links and ids only, never a file path. |
| `show_model` | quotes:price or sims:run | Shows an uploaded STEP, IGES or STL file in 3D in the chat. |
| `send_feedback` | (any) | Sends Highland a bug report, a question, an idea or praise, in your words, when you say yes. |

Hosted Scotty runs on Highland's server, which counts each tool call by its name under your account (never what you
asked or a file), to see what Scotty is used for.

A run on Highland's computers goes ahead only when your [dashboard](https://highlandmetal.ca/dashboard#sims) sets
that kind to **Highland's computers**. If it's set to **Ask me**, you must say yes when Scotty asks you directly. The model can't say yes for
you. Highland checks this again on its side. Where the app can't ask you, an Ask me run doesn't start.

## 3D viewer

Some tools show the model in 3D in the chat, with the results painted on it. You can orbit, zoom, fit it to the view
and switch between fields. This uses the MCP Apps standard (a `ui://scotty/viewer` page). The 3D view's data goes
to the app only; the model reads the same text answer as before, and after it the small grey picture described in
[What the AI sees](#what-the-ai-sees).

| Where | You see the 3D viewer? | The AI is shown the grey picture? |
|---|---|---|
| claude.ai, Claude Desktop | Yes. Claude may ask once to allow the app. | Sent. Not yet checked that the app passes it to the model. |
| ChatGPT (apps / developer mode) | Yes, through its MCP Apps support. | Sent. Not yet checked. |
| Claude Code | No. Text and files as before. | Yes: checked on 2.1.337, the model described the parts from the picture. |
| Cursor and other hosts without MCP Apps | No. Text and files as before. | Sent. Up to the host: MCP image content is standard, but not checked. |

- **Hosted Scotty:** `show_model` with an `upload_id`.
- **Scotty on your computer** (in Claude Desktop):
  - `show_model` with a path (STL, STEP, IGES or a design.json);
  - `stress_and_modes` (von Mises, deflection);
  - `airflow` and `airflow_status` (Cp and pressure on the skin; while it runs, a **Check again** button asks
    `airflow_status` again);
  - `drop_study` (each part's peak g);
  - `heat_check` (each part's peak temperature).

The viewer shows at most 50,000 triangles; finer meshes are thinned, but the peaks keep their values. The page loads
nothing from the internet, because three.js is built into it. To rebuild it, run `cd viewer && npm ci && npm run
build`, which writes `scotty/viewer.html`.

## What the AI sees

The 3D viewer is for you: the model can't look at it. So that the AI can look at what it made, five tools put one
small grey picture after their text answer, as a standard MCP image: `show_model` (hosted and on your computer),
`build_cad`, `run_model`, `import_step` and `assemble_in_blender`. The simulations don't.

- **The picture:** one PNG, 768 px square, four views at one scale: front (from -y) top left, side (from +x) top
  right, top (from +z) bottom left, iso bottom right. Each part of a design has its own grey, with dark lines at
  outlines and creases. No colours: `assemble_in_blender`'s red faults are in Blender's own pictures only.
- **How it's made:** on the processor, from the mesh the tool already has (`scotty/picture.py`: numpy only, no
  graphics card, no Blender), in about half a second. A design's parts are drawn whole up to 400,000 triangles and
  thinned past that; `show_model` of an STL, STEP or IGES file is drawn from what the viewer shows (50,000 at most).
- **What it costs:** about 800 tokens a picture for the model that reads it (Claude counts about width x height /
  750). `SCOTTY_PICTURES=off` turns them off on your computer. Hosted Scotty has no switch for each user yet.
- **The text answer is unchanged.** A host that ignores images loses nothing, and if a picture can't be drawn the
  answer goes out without it.
- **Where it goes:** only where the text answer already goes, to your own AI. It isn't sent to Highland, written to
  disk or put in the run record. It does show your AI's provider the part's shape, where the text held only
  numbers: for work a cloud AI shouldn't see, set `SCOTTY_PICTURES=off`.

## What it can't do (use Scotty on your computer)

- Design checks, wiring and routes (`check_design`), KiCad, SPICE.
- Blender on your machine, drop, crush, FEA, flutter, heat, flight and plane sims, rotors, turbojet, antennas,
  compressible airflow. They need your files or local solvers.
- Design checks on machined parts (`check_machining`).
- Run records and `log_test`. Nothing is kept on the server.

Install the local Scotty from [docs/install.md](install.md).

## How it works

```
 ChatGPT / claude.ai ──(OAuth 2.1, PKCE S256)──► highlandmetal.ca  (authorization server: email code + consent)
        │                                              ▲
        │ Bearer token (1 h, for scotty.highlandmetal.ca/mcp)        │ introspection + host-* actions
        ▼                                              │ (this server's secret + the user's token)
 scotty.highlandmetal.ca/mcp  (scotty host, Fly.io) ───┘
```

- **Discovery.** The server answers 401 with `resource_metadata`, and serves RFC 9728 metadata at
  `/.well-known/oauth-protected-resource` and `/.well-known/oauth-protected-resource/mcp`. Highland serves RFC 8414
  metadata at `https://highlandmetal.ca/.well-known/oauth-authorization-server`.
- **Clients.** Two kinds work:
  - a client ID metadata document from chatgpt.com or claude.ai;
  - dynamic registration (RFC 7591), with callbacks only from `https://claude.ai/api/mcp/auth_callback`,
    `https://chatgpt.com/connector_platform_oauth_redirect` or `https://chatgpt.com/connector/oauth/<id>`, matched
    exactly.
- **Tokens.** Every client is public (PKCE S256, no client secret).
  - Access tokens last an hour. Refresh tokens last 30 days and rotate on each use. A rotated one used again ends
    the whole connection.
  - Codes last 5 minutes and work once. A code used twice ends what it made.
  - Codes and tokens are stored only as sha256 hashes.
- **Tokens at Scotty.** Each token is checked at Highland, and the answer is cached 60 s, so a revoked token works
  here at most a minute longer. It must be active, issued by highlandmetal.ca, and for this server (its audience).
  Each tool checks its scope, and Highland checks the scope again for every action.

## Run it yourself (the owner's deploy)

1. **Database.** Run `node db/migrate.mjs db/oauth.sql` in the Highland repo.
2. **Highland on Vercel.** Set two variables:
   - `SCOTTY_HOST_SECRET`: 32 or more random characters, e.g. `openssl rand -base64 48`.
   - `SCOTTY_HOST_URL=https://scotty.highlandmetal.ca/mcp`.
3. **Fly app**, from this repo's root:
   1. `fly apps create highland-scotty`
   2. `fly secrets set SCOTTY_HOST_SECRET=<the same value> SCOTTY_CONTACT_EMAIL=<an address>`
   3. `fly deploy . --config deploy/fly.toml --dockerfile deploy/Dockerfile`
   4. `fly scale count 1`
4. **Domain.**
   1. Run `fly certs add scotty.highlandmetal.ca`.
   2. Add the CNAME `scotty → highland-scotty.fly.dev` in highlandmetal.ca's DNS.
5. **Check.**
   - `curl https://scotty.highlandmetal.ca/.well-known/oauth-protected-resource` shows the resource and
     `https://highlandmetal.ca`.
   - Connect from claude.ai.

Locally, for testing:

```
SCOTTY_DEV=1 SCOTTY_HIGHLAND=http://localhost:3000 SCOTTY_HOST_URL=http://localhost:8080/mcp \
  SCOTTY_HOST_SECRET=... scotty host
```

Run it against `vercel dev`.
