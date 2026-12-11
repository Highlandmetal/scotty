# Hosted Scotty (ChatGPT and claude.ai)

ChatGPT and claude.ai on the web can't start a program on your computer, so they can't run Scotty the usual way.
Hosted Scotty is a remote MCP server at `https://scotty.highlandmetal.ca/mcp`. You sign in to it with your
highlandmetal.ca account: the same emailed 6-digit code, then a screen that says what you're allowing.

## Add it

**claude.ai** (Pro, Max, Team or Enterprise): Settings → Connectors → Add custom connector. Use name **Scotty** and
URL `https://scotty.highlandmetal.ca/mcp`. Then choose Connect, sign in with your email code, and choose Allow.

**ChatGPT** (a plan with apps): in Settings, turn on developer mode for apps and create an app (the menu names
change; OpenAI's Apps SDK docs have the current path).
Use name **Scotty**, MCP server URL `https://scotty.highlandmetal.ca/mcp`, and authentication OAuth. Then sign in
with your email code and choose Allow.

The consent screen lists only what the app asked for:

- **quotes:price**: price parts, find machine shops.
- **sims:run**: start sims on Highland's computers, each up to your job cap, paid from your simulation credit.
- **sims:read**: read your sims, credit and settings.

You can disconnect an app at any time from [Settings → Connected apps](https://highlandmetal.ca/settings). Admin
accounts can't connect.

## What it can do

| Tool | Needs | What it does |
|---|---|---|
| `highland_upload` | quotes:price or sims:run | Gives you a link on highlandmetal.ca. You drop one CAD file there; it lasts a day, for this app only. |
| `highland_price` | quotes:price | Gives the instant price and design checks for uploaded STEP or IGES files. |
| `find_shops` | quotes:price | The web search for machine shops near a place, for the app's own web search to run. |
| `highland_account` | sims:read | Shows your credit, where each sim runs, your job cap, and your recent runs. |
| `rented_sim_start` | sims:run | Runs an airflow (OpenFOAM) or assembly (Blender) case on Highland's computers, from an uploaded file. |
| `rented_sim_status` | sims:read | Shows how far a run has got, then its numbers and a 15-minute link to the result. |
| `rented_sim_stop` | sims:run | Stops a run on Highland's computers. |
| `search_papers`, `find_open_pdf`, `read_paper` | (any) | Search and read papers. Links and ids only, never a file path. |
| `show_model` | quotes:price or sims:run | Shows an uploaded STEP, IGES or STL file in 3D in the chat. |
| `request_feature` | (any) | Sends Highland what you'd like Scotty to do, in your words, when you say yes. |

Hosted Scotty runs on Highland's server, which counts each tool call by its name under your account (never what you
asked or a file), to see what Scotty is used for.

A run on Highland's computers goes ahead only when your [dashboard](https://highlandmetal.ca/dashboard#sims) sets
that kind to **Highland's computers**. If it's set to **Ask me**, you must say yes when Scotty asks you directly. The model can't say yes for
you. Highland checks this again on its side. Where the app can't ask you, an Ask me run doesn't start.

## 3D viewer

Some tools show the model in 3D in the chat, with the results painted on it. You can orbit, zoom, fit it to the view
and switch between fields. This uses the MCP Apps standard (a `ui://scotty/viewer` page). The picture's data goes
to the app only; the model reads the same text answer as before.

| Where | Shows it? |
|---|---|
| claude.ai, Claude Desktop | Yes. Claude may ask once to allow the app. |
| ChatGPT (apps / developer mode) | Yes, through its MCP Apps support. |
| Claude Code, Cursor and other hosts without MCP Apps | No. They get the text answer and the files as before. |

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

## What it can't do (use Scotty on your computer)

- Design checks, wiring and routes (`check_design`), KiCad, SPICE.
- Blender on your machine, drop, crush, FEA, flutter, heat, flight and plane sims, rotors, turbojet, antennas,
  compressible airflow. They need your files or local solvers.
- Sending a quote for a firm price, or anything that pays. Send quotes from Scotty on your computer.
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
