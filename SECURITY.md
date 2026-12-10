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

- Everything runs on your computer. A run goes to a rented machine only when you set that kind to Rented machine or
  say yes when Scotty asks; `SCOTTY_OFFLINE=1` refuses the network ([docs/offline.md](docs/offline.md)).
- Rented machines are third-party hosts in Canada or the US. They run a pinned Scotty commit with its locked, hashed
  packages, uv and Ubuntu pinned by hash. What comes back is cleaned and marked untrusted before the agent sees it.
- Downloads are checked against the sha256 Scotty was tested with; git sources against a commit.
- Highland's quote engine, fetched from the site to price parts, runs under Node's permission model: it can read
  only the pricer and the parts, and can't write files or start programs.
- A quote is sent only for the exact files, quantities and options that were priced (a token bound to their bytes).
- Every engineering result has a run record (private to your user, sha256 of its inputs and of Scotty's own code),
  chained to the one before it: `scotty check-records <folder>` shows any record changed, removed or added later.
- Every push runs CodeQL and an audit of every locked package; OpenSSF Scorecard scores the repository weekly.
  Releases are built from tags by GitHub Actions with signed build provenance and a CycloneDX SBOM:
  `gh attestation verify <file> --repo Highlandmetal/scotty`.
- How the parts fit together and what can go wrong: [docs/threat-model.md](docs/threat-model.md).
- The last audit and its fixes: [docs/security-audit.md](docs/security-audit.md).
