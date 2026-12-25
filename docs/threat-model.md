# Threat model

What Scotty trusts, where data goes, and what stops each way it could go wrong. Updated 2026-12-09 with 0.33; hosted mode (docs/hosted.md) added 2026-12-10.

## The parts

```
 the user ── their AI agent ── Scotty (MCP server, on the user's computer)
                                 │  reads design files, runs solvers locally
                                 │  fetches solvers once (pinned by sha256 or commit)
                                 ├── highlandmetal.ca  (only when signed in: account, runs on Highland's computers)
                                 │      └── Highland's computers (a run there: the case, then the result)
                                 └── OpenAlex, Semantic Scholar, Unpaywall (paper searches: the search words only)
```

## What is trusted

- The user, and the computer Scotty runs on.
- The pinned solvers and packages, checked by hash before they run.
- Highland's server, for the account and billing (it sends Scotty no code to run).

## What is not trusted

- The text in papers, web pages, shop quotes and results from Highland's computers. It goes to the agent as data, labelled as such.
- The host of a machine a run goes to. The host has root on the machine, so it can read the case and write any result.
- Anything a prompt might make the agent do: tools that spend money or send files check for the user's say-so in
  ways a prompt can't fake.

## Threats and what stops them

| Threat | What stops it |
|---|---|
| A design leaves the user's computer without them knowing | Runs go out only when the user sets a kind to Highland's computers or says yes (`where: rented`). The default never sends. `SCOTTY_OFFLINE=1` blocks the network inside Scotty's Python. |
| The user's data goes to the learning store without them knowing | `contribute_knowledge` sends only on the user's own yes, asked by their app itself with exactly what would go shown; an app that can't ask sends nothing, and the model can't answer for them. Highland refuses paths and anything file-sized. Papers go only when read from a free public copy (`SCOTTY_SHARE_PAPERS=off` stops that); a PDF on the computer never goes ([learning.md](learning.md)). |
| Scotty's own questions to the learning store say what a user is building | `run_model`, `sweep_model`, `compute_frame` and `check_design` ask the store by themselves only after the user's yes, asked once by their app with what goes; an app that can't ask sends nothing. The site's "Keep my designs on this computer" stops it, and so do settings that can't be read. A failure goes as plain words: no numbers, names with symbols or paths. A plain word can still be a part's name. |
| Highland learns what a user is working on from Scotty's own reports of its use | Signed in, Scotty sends only the names of the tools that ran and how many times, and of those that failed the error's type (`scotty/usage.py`): no argument, file, name, question or result, which a test checks. Not signed in, offline, or with `SCOTTY_USAGE=off`, nothing is sent. The README says all of it. Feedback (`send_feedback`) goes only on the user's yes, in words, and refuses a path. |
| A poisoned paper or entry in the learning store | A paper goes in only when OpenAlex lists it with a free public copy and the text looks like it; its title, DOI and abstract come from OpenAlex. A user's entry is served to others only after Highland approves it. Results are returned as data with their sources. |
| A picture of the design goes further than its numbers did | `show_model`, `build_cad`, `run_model`, `import_step` and `assemble_in_blender` add one small grey picture of the shape to their answer (2026-12-12). It goes only where the text answer already goes: the user's own AI and so that AI's provider. Never to Highland, a run record, the usage count or disk. `SCOTTY_PICTURES=off` stops it; set it for controlled work with a cloud AI. Hosted: the picture is drawn from the upload the user already sent and goes back in the same answer, one at a time so it can't run the server out of memory. |
| A model or sweep on Highland's computers runs something other than the model, or sends files | `run_model` and `sweep_model` send the model's name, the spec and the grid, checked against `model.json` here first; no file goes (`out_dir` is written, never read, and travels as `@files/s0`). On the machine the name must be one of Scotty's own models at the pinned commit, so a changed case can run no code of its own. The CAD that comes back is written only inside the run folder, under the same size and name rules as any rented result, and is as untrusted as a downloaded file: check it before building on it. |
| Controlled data (ITAR, CGP, nuclear) leaves the user's computer | The dashboard and README say not to send controlled designs to Highland's computers. For controlled work, use offline mode. |
| Highland keeps customer files | The case is deleted once the machine has it, or when the job ends. The result is deleted 7 days after the run. |
| A tampered solver or package | Every download is checked by sha256 or by git commit. Highland's computers run a fixed Scotty commit with `uv sync --frozen` (hashed lock), and pinned uv and Ubuntu. |
| A bad Scotty release | Releases come from tags only, built by GitHub Actions, with signed provenance and an SBOM. CodeQL and a package audit run on every push. |
| A run's host injects instructions into the agent | Results and the progress shown while a run goes are reduced to numbers and short one-line text, with control characters, line separators, direction marks and invisible tag characters removed, and marked `untrusted`. A result that unpacks to over 2 GB is refused. |
| A run's result writes where it shouldn't | Only regular files with plain names under the result's `out/files` and `out/run` are written, inside the run's own folder (`highland-runs/` beside the design), each under 200 MB and at most 2,000; links, devices, hidden names, `..` and anything else are refused and listed. The user's own files are never written. |
| A case sends more than the call needs | The case holds the files the call's arguments name and the files a named design, assembly or robot model names, inside the folder it was named from, none hidden; paths go as `@files/...`, never this computer's own. `case.json` in the run folder is exactly what the machine was told. |
| A run's host forges a result | Not prevented: the host computes the result. For work that matters, rerun locally; the run record says where it ran. |
| Records altered after the fact | Each record holds the sha256 of the one before; `scotty check-records` finds a break. Records are readable by the user only. |
| A stolen session | The cookie file is mode 600; `highland_sign_out` ends the session and deletes the file. |
| A spice netlist runs shell commands | The netlist and every file it includes are read by ngspice's own rules first. Refused: `.control`, `shell`, `.exec`, `*#` command lines, `*ng_script`, models that start a program or load a library, and any include Scotty can't find or follow. ngspice then runs with none of the user's keys in its environment, behind the OS fence (no network, writes only in the netlist's folder; on Linux also to files already in `/tmp`, where ngspice's own scratch file has to be) on macOS and Linux; on Windows the check is all there is, and the answer's `sandbox` says so. |
| A CAD file made to break its reader | The programs that read CAD run behind the same OS fence, writing only in their own output folder ([cad.md](cad.md#what-fences-the-script)). On Windows they have a time limit only. |
| A paper fetch reaches private addresses | Only public http(s) addresses, checked again on every redirect and on the address each connection actually reached (a name that turns private after the check is refused). |

## Hosted Scotty (`scotty host`)

Hosted Scotty is a remote MCP server for ChatGPT and claude.ai, run by Highland on Fly.io.

- highlandmetal.ca is its OAuth server. The user signs in with an email code, then sees a consent screen with scopes.
- It serves only tools that need no file or solver on the server.

What is trusted here differs from local Scotty:

- **Trusted:** the server and Highland.
- **Not trusted:**
  - the AI host (ChatGPT, Claude) and its model;
  - anyone on the internet who can reach the endpoint;
  - another customer's token.

| Threat | What stops it |
|---|---|
| A token stolen or replayed | Access tokens last 1 h. Refresh tokens rotate, and a rotated one shown again revokes the whole connection. A code works once, and showing it twice revokes what it made. PKCE S256 is required. Highland stores every code and token as a hash. |
| A code sent to an attacker's site | Callbacks are matched exactly, and only the official ChatGPT and claude.ai callbacks can be registered. Metadata documents are fetched only from chatgpt.com and claude.ai, so a fetch can't be turned against other servers (no SSRF). The consent screen names the app from its callback host, not from the name the client gives itself. |
| A forged consent (CSRF) | The consent form needs the site as Origin. It carries the request signed by Highland and bound to the signed-in customer, for 10 minutes. |
| A token for another service used here, or ours used elsewhere | Scotty accepts a token only when Highland's introspection says it is active, from highlandmetal.ca, for this server (its audience), with a customer (sub) and an expiry. An MCP session works only with tokens of the customer and app that opened it. Highland accepts the user's token only at its `host-*` actions, and only together with the server's secret. |
| The model widens its own permissions | Each tool checks its scope, and Highland checks it again for every action. A refresh can narrow the scope but never widen it. |
| The model spends money | A run on Highland's computers starts only when the dashboard place is set to them (rented), or it is Ask me and the user says yes through the host's own question (MCP elicitation, never a tool argument). Highland checks this again, and the job cap applies. Hosted Scotty can't pay. |
| A revoked connection keeps working | Scotty caches introspection for 60 s, so a revoked or expired token works here for at most a minute. |
| A user path read on the server | No hosted tool takes a path. `read_paper` refuses file paths (`files=False`). Uploaded parts are fetched only from Highland's private store, into a temp folder named by the server, and deleted once read. Uploads belong to one customer and one app, and last a day. |
| An admin account exposed through a chat app | Admin emails can't authorize, and their tokens stop working if they become admin. |
| One customer floods the server | Highland limits registration, consent, token, upload and shop-finder calls, counted per account where all calls come from Scotty's one address. Scotty reads at most two uploaded files at once; more wait, then are told it's busy. Request bodies are capped at 4 MB (the MCP SDK). |

## Known gaps

- Child programs (solvers) aren't covered by the offline guard. Offline mode relies on them not needing the network;
  for a hard guarantee, use a machine with no network.
- A run's host sees the case in full. That is the nature of running on another computer; opting in is the control.
- The local Highland session (a cookie) can spend simulation credit; only hosted Scotty's OAuth
  tokens are scoped.
- Hosted: a stolen `SCOTTY_HOST_SECRET` alone can't act for anyone (each call also needs a user's live token), but it
  can introspect tokens it has; rotate it on both sides if it leaks. Sessions live in one machine's memory.
- `build_cad` runs code the agent wrote. The OS holds its network and writes on macOS (`sandbox-exec`) and on Linux
  (seccomp, and Landlock from kernel 5.13). On Windows and older Linux the audit hook that refuses writes outside out_dir
  is a fence for mistakes: a script written to escape can write wherever the user can. Reading is open on every system
  (on macOS all but Scotty's sign-in). Hosted Scotty doesn't offer it.
- Solver dependencies fetched at first run (gmsh, CalculiX from conda-forge, npm kernels) are pinned by version, not
  all by hash.
