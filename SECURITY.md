# Security

## Reporting a problem

Please don't open a public issue for a security problem. Report it privately through GitHub: the repository's
**Security** tab, **Report a vulnerability**. We answer within 3 working days and say what we will do and when.

Please include what an attacker could do, the steps to show it, and the Scotty version (`pyproject.toml`).

## What is in scope

- Scotty itself: the MCP server, its tools, and the solvers and files it fetches (each pinned by version, commit or
  sha256; see the run record's `solvers`).
- The rented-machine path: what Scotty sends to highlandmetal.ca and what comes back.

Highland's hosted service (highlandmetal.ca) has its own report address on the site.

## How Scotty is kept safe

- Everything runs on your computer unless you choose a rented machine; `SCOTTY_OFFLINE=1` refuses the network
  ([docs/offline.md](docs/offline.md)).
- Downloads are checked against the sha256 Scotty was tested with; git sources against a commit.
- Every engineering result has a run record with the sha256 of its inputs and of Scotty's own code.
- The last audit and its fixes: [docs/security-audit.md](docs/security-audit.md).
