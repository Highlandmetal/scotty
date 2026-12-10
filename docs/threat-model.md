# Threat model

What Scotty trusts, where data goes, and what stops each way it could go wrong. Updated 2026-12-09 with 0.33.

## The parts

```
 the user ── their AI agent ── Scotty (MCP server, on the user's computer)
                                 │  reads design files, runs solvers locally
                                 │  fetches solvers once (pinned by sha256 or commit)
                                 ├── highlandmetal.ca  (only when signed in: price lists, quotes, rented runs)
                                 │      └── Vast.ai host in CA/US (a rented run: the case, then the result)
                                 └── OpenAlex, Semantic Scholar, Unpaywall (paper searches: the search words only)
```

## What is trusted

- The user, and the computer Scotty runs on.
- The pinned solvers and packages, checked by hash before they run.
- Highland's server, for prices and billing (but not to run code: see the quote engine below).

## What is not trusted

- The text in papers, web pages, shop quotes and rented results. It goes to the agent as data, labelled as such.
- A rented machine's host. The host has root on the machine, so it can read the case and write any result.
- Anything a prompt might make the agent do: tools that spend money or send files check for the user's say-so in
  ways a prompt can't fake.

## Threats and what stops them

| Threat | What stops it |
|---|---|
| A design leaves the user's computer without them knowing | Runs go out only when the user sets a kind to Rented machine or says yes (`where: rented`). The default never sends. `SCOTTY_OFFLINE=1` blocks the network inside Scotty's Python. |
| Controlled data (ITAR, CGP, nuclear) on a foreign host | Rented hosts only in Canada or the US, the country recorded on the job. The dashboard and README say not to send controlled designs. For controlled work, use offline mode. |
| Highland keeps customer files | The case is deleted once the machine has it, or when the job ends. The result is deleted 7 days after the run. |
| A tampered solver or package | Every download is checked by sha256 or by git commit. Rented machines run a fixed Scotty commit with `uv sync --frozen` (hashed lock), and pinned uv and Ubuntu. |
| A bad Scotty release | Releases come from tags only, built by GitHub Actions, with signed provenance and an SBOM. CodeQL and a package audit run on every push. |
| A rented host injects instructions into the agent | Results are reduced to numbers and short one-line text, with control characters removed, and marked `untrusted`. |
| A rented host forges a result | Not prevented: the host computes the result. For work that matters, rerun locally; the run record says where it ran. |
| A compromised highlandmetal.ca runs code on users | Its quote engine runs under Node's permission model: it reads only the pricer and the parts, and can't write or start programs. It can still use the network. |
| A prompt makes the agent send a quote | The send needs a token from the price of exactly those files and options, keyed by a secret on the user's computer. The client also asks the user before any tool that isn't read-only. |
| Records altered after the fact | Each record holds the sha256 of the one before; `scotty check-records` finds a break. Records are readable by the user only. |
| A stolen session | The cookie file is mode 600; `highland_sign_out` ends the session and deletes the file. |
| A spice netlist runs shell commands | `.control`, `shell` and `.exec` are refused, including in included files. |
| A paper fetch reaches private addresses | Only public http(s) addresses, checked again on every redirect. |

## Known gaps

- Child programs (solvers) aren't covered by the offline guard. Offline mode relies on them not needing the network;
  for a hard guarantee, use a machine with no network.
- A rented host sees the case in full. That is the nature of a rented computer; opting in is the control.
- The Highland session can both spend simulation credit and send quotes; it has no narrower scope yet.
- Solver dependencies fetched at first run (gmsh, CalculiX from conda-forge, npm kernels) are pinned by version, not
  all by hash.
