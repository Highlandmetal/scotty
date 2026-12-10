# Security audit: Scotty and Highland's rented-sim service

Date: 2026-12-09. Read-only review. Nothing was changed or committed.

Scope:
- Scotty at `Projects/Scotty`, including the uncommitted `assemble.py`, `record.py`, `offline.py`, `cad_convert.py` and `convert/`.
- The rented-machine side of the Highland site at `~/highland-sims2`, branch `sims-su2`: `api/_lib/sims.js`, `api/portal/[action].js`, `api/site/[action].js`, `api/cron/sims.js`, `api/stripe.js`, `db/sims.sql`, `dashboard.js` and `docs/sims-api.md`.

Method: every confirmed finding below was traced through the code. I also ran one harmless test, on ngspice (finding M6). Findings marked "hardening" are weaknesses that are not a working attack on their own.

Severity is rated for the stated bar: buyers in aerospace, defence and nuclear.

## Status (updated 2026-12-09, after the audit)

| Finding | Status |
|---|---|
| H1 negative cap = free credit | Fixed on Highland `sims-su2` 717bdb4b (capOf, beats refused on `new`, DB checks). **Live on production until deployed**; run the `alter table` lines in `db/sims.sql` |
| H2 where customer CAD goes | Fixed in 0.33 + Highland `sims-su2`: Ask me never sends; rented only by setting or the user's yes; hosts CA/US only, country on the job; case deleted once fetched, result after 7 days; dashboard and README say where files go |
| H3 unpinned code on rented machines | Fixed on `sims-su2`: Scotty by full commit (a branch is refused), `uv sync --frozen`, uv by sha256, Ubuntu by digest, OpenFOAM's apt key by sha256. Found the OpenFOAM image tag didn't exist; now installed from OpenCFD's signed repo |
| M1 case replaces Scotty's package | Fixed on `sims-su2` 717bdb4b (extract `run/` only, `python -I`); still runs as root |
| M2 the host can read the case and forge results | Partly: results cleaned to data and marked untrusted (0.33), case URL 30 min and unset after fetch. Reading and forging stay possible on any rented host (threat model) |
| M3 SU2 and ArduPilot unpinned | Fixed in Scotty 8a5d446 |
| M4 quote engine fetched and run | Fixed in 0.33: runs under Node's permission model (reads only the pricer and parts; no writes, programs or addons), with a test that a hostile engine can't escape |
| M5 offline guard leaks | Fixed in 8a5d446 (proxies, name lookups, UDP); docs now say child programs aren't watched |
| M6 run_spice runs shell commands | Fixed in 8a5d446 |
| M7 stale lists in shared `/tmp` | Fixed in 8a5d446 |
| M8 no rate limit on sim-start | Fixed on `sims-su2`: 4 live, 20 an hour; blobs purged |
| L1 credit race | Narrowed on `sims-su2` 717bdb4b (live caps held against credit) |
| L2 endJob race | Fixed on `sims-su2`: the ledger is written from the row in the database |
| L3 symlinks uploaded | Fixed in 8a5d446 |
| L4 result size and scheme | Fixed in 8a5d446 |
| L5 read_paper fetches anything | Fixed in 8a5d446 |
| L6 Actions by tag, no permissions | Fixed in 8a5d446; 0.33 also replaces CI's `curl | sudo bash` for OpenFOAM with its key checked by sha256 |
| Hardening 3, 4, 5, 6, 7 | Fixed in 0.33: openEMS in Scotty's own folder at a checked commit; `highland_sign_out`; send token bound to the priced files; records private and chained (`scotty check-records`); OpenFOAM case path quoted |
| Checklist 1-7 (Scotty) | SECURITY.md, Dependabot, pinned Actions, CodeQL, pip-audit (0 known), Scorecard, tagged releases with provenance and SBOM: in the repo. Branch protection, private vulnerability reporting and secret scanning are GitHub settings for the owner |

---

## Confirmed findings, ranked

### H1. A negative `cap_cents` skips the credit check and inflates the balance (billing bypass). High

- **Where:** `highland-sims2/api/_lib/sims.js:268-271` (startJob), `:355` (beat), `:387-390` (tick), `:46` (balance). `db/sims.sql:29` has no check on `cap_cents`.
- **How it happens:**
  - `cap = Math.min(Math.round(Number(b.cap_cents) || s.job_cap_cents), s.job_cap_cents)`, and `b.cap_cents` comes from the request body. A body of `{"kind":"airflow","size":1,"cap_cents":-10000000}` gives `cap = -10000000`.
  - `have < cap` is then false even with zero credit, so the job is created and the caller gets a presigned upload URL and the job token.
  - `machineJob` accepts status `new`. So the caller can POST `/api/site/sim-beat` with that token at once. `beat` writes `cost_cents = min(costNow, cap)`, which is -10,000,000.
  - `balance()` subtracts unbilled `cost_cents`, so the account now shows +$100,000 of credit.
  - While that job is live, a second `sim-start` with a positive cap (up to the $100 setting) passes. `sim-go` then rents a Vast machine on Highland's account.
  - `tick` reads the live list once and ends the negative job. But a loop that makes a fresh negative job every few seconds keeps the balance inflated through every tick.
  - Result: any account with a verified email can run many machines in parallel (there is no concurrency limit), each up to its cap. They are paid with Highland's Vast money, and the ledger ends negative with nothing to collect.
  - Even without the beat trick, each negative-cap job rents a machine for up to a minute for free.
- **Fix:**
  - Validate in `startJob`: `cap` must be an integer with `100 <= cap <= s.job_cap_cents`; otherwise 400.
  - Add `check (cap_cents > 0)` and `check (cost_cents >= 0)` in `db/sims.sql`.
  - In `beat`, clamp to `Math.max(0, …)`. Do not accept beats for `new` jobs, which have no machine: allow only `starting` and `running`.
  - Make the credit check atomic: one `select … for update` on the customer, or a reservation row holding `cap` against the balance until `endJob`.
  - Limit live jobs per customer (for example 3) and rate-limit `sim-start`.

### H2. Customer CAD goes to third-party Vast hosts in any country, automatically, and is kept forever. High (data handling)

- **Where:**
  - `sims.js:223-231` (pickOffer): filters on datacenter, verified and reliability, but has no geolocation or jurisdiction filter.
  - `Scotty/scotty/cfd.py:204-228` (place): with the default `auto` and any credit, a run goes out whenever fewer than half the wanted cores are free. `su2.py:160` uses the same logic.
  - `antenna.py:163`: goes rented whenever openEMS is not installed.
  - `assemble.py:76-89`: goes rented whenever Blender is missing and there is credit.
  - The purge in `api/files/[action].js:71-133` covers only the `quotes/` and `calls/` prefixes. Nothing deletes `sims/<customer>/<job>/case.tgz` or `result.tgz`.
- **How it happens:**
  - A defence customer tops up once. Later their laptop is busy during an `airflow` call, so their geometry is uploaded to Vercel Blob and run on a Vast host. The host operator has root on that host and could be in any country.
  - Nothing asks the user at that moment. The tool result only says `where: rented` afterwards.
  - The case and the result are never deleted. That contradicts the site's 30-day file policy.
  - For ITAR, EAR, Canada's Controlled Goods Program or nuclear (10 CFR 810) data, this is an unauthorised export.
- **Fix:**
  - Change the default: `auto` must never mean "send out". Require `where: "rented"` explicitly per call, or a per-account setting the user turns on, with "never for controlled data" as the default.
  - Filter Vast offers by `geolocation` (for example CA/US only, set per account) and record the host's country on the job.
  - Add a purge of `sims/` blobs, for example 7 days after `ended_at` and immediately for `new` jobs over 2 h. Delete the case once the machine has fetched it.
  - State plainly on the dashboard and in the README that rented runs leave the customer's control and run on third-party hosts.

### H3. Rented machines run unpinned code: Scotty from `main`, `curl | sh` for uv, unlocked dependencies, images by tag. High (supply chain)

- **Where:**
  - `sims.js:35`: `SCOTTY_REF || 'main'`.
  - `sims.js:239`: `uv run --with "scotty @ git+…@$SCOTTY_REF"`. This ignores `uv.lock`, so `mcp`, `numpy` and the rest resolve fresh every job.
  - `sims.js:250`: `curl -LsSf https://astral.sh/uv/install.sh | sh`.
  - `sims.js:28-33`: images `opencfd/openfoam-default:2606` and `ubuntu:24.04` by tag.
- **Risk:** whoever can push to `Highlandmetal/scotty` main, or compromise astral.sh, PyPI, or one of those Docker tags, runs code next to every customer's CAD on every rented job. A bad commit to main also reaches every job at once.
- **Fix:**
  - Set `SCOTTY_REF` to a full commit SHA, or a signed tag resolved to a SHA, and refuse a non-SHA ref.
  - Install from a locked requirements file with hashes (`uv export --frozen` then `uv pip install --require-hashes`), or bake a Highland image.
  - Pin uv by version and sha256: download the release tarball and check it, rather than piping the script to `sh`.
  - Pin images by digest (`ubuntu@sha256:…`).

### M1. A customer's case tarball can replace Scotty's code on the rented machine (code execution as root). Medium

- **Where:** `sims.js:247-254`. The script runs `cd /work`, then `tar xzf case.tgz` with no check on member names, then `python -m scotty.<module>` from `/work`.
- **How it happens:**
  - `python -m` puts the current directory first on `sys.path`.
  - Anyone with a session can call `sim-start` and upload their own `case.tgz` that holds `scotty/__init__.py` and `scotty/cfd.py`. Their code then runs as root instead of Highland's.
  - Impact: arbitrary workloads (mining, scanning, attacks) on a machine rented under Highland's Vast account and attributed to Highland. Combined with H1, it is free. They also get the job's token, which they already had.
  - It cannot reach other customers: each job gets its own instance.
- **Fix:**
  - Extract into `/work/run` only, with `tar --no-same-owner --no-overwrite-dir -C /work/run`, after listing the members and refusing anything outside `run/`.
  - Run the module with `python -I -P -m …` or from a directory the case cannot write to.
  - Run as a non-root user.
  - Vast's terms make Highland answerable for the instance, so log the instance and customer for abuse reports.

### M2. Job token and case URL sit in the Vast instance's environment; the host can read the case and forge results that reach the agent. Medium

- **Where:**
  - `sims.js:298-300` (`env: { TOKEN, CASE_URL, … }`).
  - `Scotty/scotty/cfd.py:701-718` (rented_status writes the downloaded tar into the run folder and returns `result.json` to the agent).
- **How it happens:**
  - The host operator can read container env through `docker inspect`, so they can see `TOKEN` and `CASE_URL`.
  - With `TOKEN` they can call `sim-result` and `sim-done` to upload any `result.tgz`.
  - Scotty extracts that tar safely: regular files only, inside the run folder. But the text in `result.json`, including findings, notes and logs, goes straight to the user's agent. That is a prompt-injection channel from an unknown third party.
  - The token's scope is good (one job, dead once the job ends), and the presigned GET lasts 2 h.
- **Fix:**
  - Sign results. Make a per-job Ed25519 key on the server, keep the private half off the machine, have Highland's server check the result's shape, and have Scotty validate `result.json` against a schema (numbers and enums, no free text) before handing it to the model.
  - Mark rented results as untrusted in the tool output.
  - Shorten `CASE_URL` to about 15 min. The machine fetches it at boot.

### M3. SU2 and ArduPilot's prebuilt SITL binary are downloaded and run with no hash check. Medium (supply chain)

- **Where:**
  - `scotty/su2.py:63-72`: it fetches `SU2_v8.6.0_<build>.zip` from GitHub and writes `SU2_CFD`. There is no sha256, unlike Blender (`assemble.py:21,53`) and OpenCourant (`crush.py:36,192`).
  - `scotty/flight_sim.py:279-285`: `curl` of `firmware.ardupilot.org/.../ardu{copter,plane}` and `copter.parm`, made executable and run. No hash.
  - `flight_sim.py:292`: `git clone --branch Copter-4.7.3`. That is a tag, which can be moved; there is no commit check.
- **Risk:** a replaced release asset, or a compromised mirror or maintainer account, runs on the user's machine and on rented machines.
- **Unexpected detail:** the run record (`record.py:19,47`) reports these as pinned (`su2.VERSION`, `flight_sim.AP_TAG`) when only the name is pinned.
- **Fix:**
  - Add `SHA = {build: sha256}` for each SU2 zip and each ArduPilot binary, and check before writing.
  - After cloning, check `git rev-parse HEAD` equals a pinned SHA.

### M4. The site's `quote-engine.js` is fetched at run time and executed in Node's `vm`, which is not a sandbox; on Linux it goes through a shared `/tmp` folder. Medium

- **Where:**
  - `scotty/highland.py:79-87`: writes `tempfile.gettempdir()/scotty_site/quote-engine.js`, using `mkdir(exist_ok=True)` with no ownership check.
  - `scotty/dfm/price.mjs:12-16`: `vm.runInContext` with host objects (`console`, `Promise`, …) in the context.
- **How it happens:**
  - `console.log.constructor('return process')()` escapes `vm`. Node's documentation says `vm` is not a security mechanism.
  - So anyone who can change what highlandmetal.ca serves (a bad deploy or a compromised Vercel account) gets code execution on every user who calls `highland_price` or `highland_send_quote`.
  - On a shared Linux machine, another user can create `/tmp/scotty_site` first. They can then swap the file between the write and Node's read, or plant a symlink so the write overwrites a file the victim owns. Either way they run code as the victim.
- **Fix:**
  - Treat the engine as code. Ship it inside Scotty at a pinned version (it is Highland's own file), or check a detached signature, or a sha256 published next to the Scotty release, before running it.
  - Keep it under `~/.cache/scotty` (mode 700), not `/tmp`.
  - If it must stay dynamic, run it in a separate process with `--experimental-permission` and no fs or child_process access, not in `vm`.

### M5. The offline guard can be bypassed by a local proxy, and it does not cover non-Python traffic. Medium (it is a compliance claim)

- **Where:** `scotty/offline.py:32-62`; the claim is in `docs/offline.md` ("Scotty opens no connection off the machine, and looks up no names").
- **How it happens (confirmed by trace):**
  - `urllib` honours `HTTPS_PROXY` and `HTTP_PROXY`, and on macOS the system proxy too.
  - With a local forwarding proxy (cntlm, px, a corporate agent, `ssh -D`, a dev proxy on `127.0.0.1:3128`), `urlopen("https://highlandmetal.ca/…")` resolves and connects only to `127.0.0.1`. The guard allows that.
  - The proxy then opens the outside connection. So `highland_price`, `read_paper`, `screen_makers` and so on all leave the machine with `SCOTTY_OFFLINE=1`.
- **Gaps (verified as not patched; not shown to be used today):**
  - `socket.gethostbyname`, `gethostbyname_ex` and `gethostbyaddr` are not patched. They leak DNS.
  - UDP `sendto` to an IP literal is not patched.
  - Network code in C, Rust or Julia (rattler, juliapkg, libcurl inside native wheels) is not covered.
  - Child Python processes started with `python -I file.py` (fea, duct, rotor, and the other uv workers) never import `scotty`, so they have no guard. Only the env switches (`UV_OFFLINE`, `JULIA_PKG_OFFLINE`, …) cover them.
- **Fix:**
  - In offline mode, clear `*_proxy` and `ALL_PROXY` from `os.environ` and install `urllib.request.ProxyHandler({})` globally.
  - Patch `gethostbyname*` and `sendto`.
  - Add `PYTHONSAFEPATH` and a `sitecustomize` that applies the guard in every child Python.
  - Change the docs to "Scotty does not try to; only the network can guarantee it", and keep the existing advice to use a machine with no route out.
  - Add a CI test in `offline.yml` that runs every tool under `unshare -n`, or with a proxy set, and asserts no connection.

### M6. `run_spice` is marked read-only, but a netlist can run shell commands. Medium (MCP)

- **Where:** `scotty/server.py:49-55` (`read_only_hint=True`), `scotty/spice.py:31` (`ngspice -b <netlist>`).
- **Test:** with ngspice-47 on this Mac, a netlist containing `.control` / `shell echo … > file` / `.endc`, run as `ngspice -b`, created the file. The test file was deleted afterwards.
- **How it happens:**
  - Some MCP clients approve read-only tools without asking.
  - A vendor model or a netlist from a cloned repo or a download can run any command as the user when the agent "just simulates it". The same applies to text the agent was told to put in a netlist by a document it read.
- **Fix:**
  - Mark it `read_only_hint=False` and `open_world_hint=True`.
  - Before running, refuse netlists that contain `shell`, `exec`, `system`, `.control` blocks with anything but `run`, `meas` and `print`, or `.include`/`.lib` paths outside the netlist's folder (or make the user pass `allow_control=True`).
  - Run ngspice with an empty environment, in a temporary folder.

### M7. The sanctions-list cache never expires and lives in a shared temp folder. Medium (wrong compliance answer)

- **Where:** `scotty/supply.py:33` (`gettempdir()/scotty_lists`), `:43` (refetch only if missing or under 100 kB), `:105-118` (the result does not say how old the lists are).
- **How it happens:**
  - `screen_makers` with the default `refresh=False` screens against whatever was downloaded the first time, possibly months ago. The output looks current.
  - On shared Linux, another user can create `/tmp/scotty_lists` with a doctored list, for example one that keeps the DJI row so the format check passes but drops the maker being screened. The result is a false "clean".
- **Fix:**
  - Cache under `~/.cache/scotty/lists` (mode 700).
  - Refetch when older than 24 h.
  - Return each list's download time and sha256 in the result, and refuse to answer "clean" from lists older than N days.

### M8. Rented-sim storage abuse: unlimited 500 MB private uploads per job, with no rate limit and no purge. Medium

- **Where:** `sims.js:272-283`, the `sim-start` route at `api/portal/[action].js:836`, and no purge (see H2).
- **How it happens:** any account that passes the credit check (with H1, any verified account at zero credit) can create jobs in a loop. Each one gets a 500 MB presigned PUT, and the blobs stay forever. That is a storage bill, and a way to park arbitrary data in Highland's storage.
- **Fix:**
  - Rate-limit `sim-start` (the `allow()` helper already exists).
  - Cap open `new` jobs per customer.
  - Purge `new` jobs' blobs after 2 h, together with the `endJob` path.

### L1. Credit check and spend are not atomic. Low

- **Where:** `sims.js:269-271`.
- **How it happens:** N parallel `sim-start` calls each see the same balance and all pass. Overspend is bounded by about a minute of N machines before `tick` caps them. The ledger can go negative.
- **Fix:** the reservation in H1.

### L2. `endJob` can write the stale cost. Low

- **Where:** `sims.js:323-334`.
- **How it happens:** when `tick` and `sim-done` race, the loser falls back to the stale `j` row. Its ledger insert may land first with the older, lower `cost_cents`; `on conflict do nothing` then keeps it. The result is under-billing.
- **Fix:** insert the ledger row only from the `returning` row (`u`), or recompute in SQL.

### L3. `assemble_in_blender` follows symlinks when it copies meshes out. Low

- **Where:** `scotty/assemble.py:118-123`. Only the destination is checked to be inside `geometry/`.
- **How it happens:** a design folder from someone else (a cloned repo or a zip) with `part.stl -> ~/.aws/credentials` gets that file copied into the case and uploaded to Blob and to a Vast host.
- **Fix:** resolve `src` and require `src.is_relative_to(design.parent.resolve())` and `not (design.parent / f).is_symlink()`. Apply the same containment to mesh paths in `cfd.py:101-104`, `su2.py` and `record.py:66`.

### L4. Rented result download has no size or scheme limits. Low

- **Where:** `scotty/cfd.py:710-715` and `highland.py:73-76`.
- **How it happens:**
  - The whole result is read into memory, then each member is `.read()` in full. A 200 MB gzip bomb can exhaust memory.
  - `fetch()` accepts any scheme the server returns (`file://` included).
- **Fix:** require `https://` and the blob host, stream to disk with a size cap, and cap the total extracted bytes.

### L5. `read_paper` fetches any URL and caches in shared `/tmp`. Low

- **Where:** `scotty/papers.py:73-100` (any http(s) URL), `:46` and `:595-601` (cache in `gettempdir()`, `mkdir(exist_ok=True)` accepts a folder someone else made).
- **How it happens:**
  - A prompt-injected agent can fetch `http://169.254.169.254/…` or `http://localhost:…` on a cloud VM (SSRF), and the answer comes back as "paper text".
  - On shared Linux, cached paper text can be planted.
- **Fix:** refuse private, loopback and link-local addresses after resolution; cache under `~/.cache/scotty` (mode 700).

### L6. CI workflows. Low

- **Where:** `.github/workflows/airflow.yml`, `fea.yml`, `offline.yml`.
- **What I found:**
  - Actions are pinned by tag (`actions/checkout@v4`, `astral-sh/setup-uv@v6`), not by commit SHA.
  - `airflow.yml` does `curl -s https://dl.openfoam.com/add-debian-repo.sh | sudo bash`.
  - There is no `permissions:` block, so the token's rights depend on the repo setting, which I could not see.
  - The triggers are `pull_request`, not `pull_request_target`, which is good.
  - No secrets are used.
- **Fix:** pin actions by SHA (Dependabot keeps them current), add top-level `permissions: contents: read`, and install the OpenFOAM repo key and list by hand with a pinned key fingerprint.

---

## Hardening (not a working attack today)

1. **Releases.** The local clone has no release tags. The plugin marketplace installs whatever is on the default branch, and the rented machine also runs `main`.
   - Cut signed, tagged releases.
   - Point the marketplace and `SCOTTY_REF` at them.
   - Publish SLSA provenance (GitHub `actions/attest-build-provenance`) and an SBOM per release.
2. **Worker packages.**
   - `uv run --with` pins only the top-level package. Transitive dependencies resolve fresh: `numpy`, `pexpect`, `future`, `dronecan`, `lxml` are unpinned outright (`flight_sim.py:43`).
   - CalculiX is `calculix>=2.21` from conda-forge (`fea.py:207`).
   - npm kernels are pinned by version but their dependencies are not locked (`cad_convert.py:14,30`, `machining.py:17,38`).
   - `--ignore-scripts` is already used, which is good.
   - Fix: ship a `requirements-<tool>.txt` with hashes for each tool, and a `package-lock.json` for each kernel set.
3. **openEMS setup** (`antenna.py:33-40`): the commit is pinned, which is good. But it runs the upstream `install_deps.sh` (apt/brew, possibly with sudo) in `~/src`, and reuses any existing `~/src/openEMS-Project`. Use a Scotty-owned folder.
4. **Session handling.** The cookie file is saved under umask 077 and chmod 600, which is good (`highland.py:59-64`). Still:
   - Add a `highland_sign_out` tool.
   - Store the session in the OS keychain (`keyring`).
   - Give Scotty's session a narrower scope than the browser's: today the same 30-day cookie can spend simulation credit and send quotes.
5. **Consent is only in docstrings.** `highland_send_quote` and `add_shop_quote(share=True)` rely on docstring instructions. Bind them to a nonce: `highland_price` returns a token, and `send` requires it with the same file hashes. That way a prompt-injected agent cannot send without the price having been shown.
6. **Run records** (`record.py:98-117`).
   - They are written next to the design with default permissions and full args and results. They can end up committed to repos.
   - They are not tamper-evident. To make them evidence for a quality system, chain or sign them: an HMAC with a local key, or Sigstore for firm-wide setups.
   - `inputs()` hashes any arg that happens to be a path, so name only the declared file args.
7. **`of_run`** (`cfd.py:507`) builds a shell string with the case path. It is safe today because the run dir is built from a cleaned stem. Pass the path as an argument (`cwd=`) so a future `run_dir` option cannot inject.
8. **Positive controls seen, worth keeping:**
   - Every portal sims route checks `customer_id` (no IDOR in `goJob`, `jobFor`, `stopJob`).
   - Machine calls need the job's id plus a hashed token.
   - Stripe webhooks are signature-checked and `unique (kind, ref)` makes them replay-safe.
   - Top-up amounts are an allow-list.
   - `sameOrigin` is enforced on POSTs.
   - The dashboard escapes job names, errors and ledger notes.
   - Blobs are private, with short presigned URLs (30 min PUT, 15 min result GET).
   - The Vast key stays on the server.
   - Blender and OpenCourant are hash-checked.
   - The zip and tar extraction in `crush.py` and `rented_status` refuses paths outside the target.
   - `npm --ignore-scripts` is used.

---

## SOC 2 and the open-source equivalents

**What SOC 2 is.** SOC 2 is an AICPA attestation report. A licensed CPA firm tests an organisation's controls against the Trust Services Criteria: security is required; availability, confidentiality, processing integrity and privacy are optional. There are two types:
- **Type I:** the controls are designed properly at a point in time.
- **Type II:** the controls worked over an observation period, commonly 3–12 months.

**What it covers here.** Highland the organisation, running highlandmetal.ca, the dashboard, the rented-sim service and the people and vendors behind them (Vercel, Neon/Postgres, Stripe, Vast, Resend).

**What it is not.** It is not a code audit. It is not a certification of the open-source Scotty package, which runs on the customer's machine under the customer's own controls. "Scotty is SOC 2" is not a claim Highland can make. "Highland's hosted service has a SOC 2 Type II report" is.

**Defence and nuclear.** These buyers will ask about other things too: ITAR/EAR and Canada's Controlled Goods Program for where data goes (H2), CMMC (US DoD) and NIST SP 800-171 if CUI touches the service, and ISO 27001 as the international equivalent.

**What open-source buyers accept instead, for Scotty itself:**
- **OpenSSF Scorecard.** An automated check of the repo: branch protection, pinned dependencies, token permissions, signed releases, SAST and more. It is a free GitHub Action.
- **OpenSSF Best Practices badge** (bestpractices.dev). Self-attested passing, silver and gold levels, plus the newer OSPS Baseline levels 1–3:
  - Level 1: MFA, no direct commits to main, security contact.
  - Level 2: signed releases, disclosure policy, private vulnerability reporting.
  - Level 3: SBOM, threat model, SCA/SAST remediation policy.
  - I verified the levels on bestpractices.dev. Cost: free as far as I know (the page does not state a price).
- **SECURITY.md** with a disclosure policy and GitHub private vulnerability reporting. The site repo has a SECURITY.md (a controls document); Scotty has none.
- **SBOM** (CycloneDX or SPDX) per release, including the solvers Scotty downloads.
- **Signed releases and SLSA provenance.** The current spec is SLSA v1.2 (verified at slsa.dev). GitHub artifact attestations reach Build L2, and L3 with reusable workflows. Sign tags with Sigstore/gitsign.
- **Dependency and code scanning.** Dependabot (pip, npm, github-actions), CodeQL for Python and JS, `pip-audit`/OSV-Scanner in CI, and secret scanning with push protection.

### Ordered checklist: Scotty (open-source)

1. Fix M6, M3, M4, M5 and L3. Then cut a **tagged release** and stop the plugin installing from `main`. About 2–3 days.
2. Add **SECURITY.md** and turn on GitHub private vulnerability reporting. About 1 hour.
3. Turn on **branch protection** for main (PR plus review, no force push), MFA for all org members, Dependabot, CodeQL and secret scanning. About half a day; free on public repos.
4. **Pin actions by SHA**, add `permissions: contents: read`, and remove `curl | sudo bash` (L6). About 2 hours.
5. Add the **OpenSSF Scorecard** Action and badge, and fix what it flags. About 1 day.
6. Add **hash-locked solver dependencies** (hardening item 2) and an **SBOM** (CycloneDX) for each release. About 2 days.
7. Add **signed releases with SLSA provenance** (`actions/attest-build-provenance`). About 1 day.
8. Earn the **OpenSSF Best Practices "passing" badge**, then OSPS Baseline level 2. About 1–2 days of paperwork; free.
9. Write a short **threat model** in `docs/`, covering the data-flow diagram, offline mode, the rented path and the MCP prompt-injection surfaces. About 1 day.

### Ordered checklist: Highland's hosted service (dashboard and rented sims)

1. Fix **H1, H3, M1, M8 and L1–L2**. About 2–3 days.
2. Fix **H2** (opt-in egress, country filter, purge `sims/` blobs) before selling to defence. About 1–2 days.
3. Get the **policies and inventory** into place: SECURITY.md already maps controls to code. Add:
   - an access review
   - a vendor list with each vendor's SOC 2 report (Vercel, Stripe, Neon, Resend have them; check Vast.ai's, which is unverified)
   - an incident response plan
   - backups and restore tests
   - change management (PR review on the site repo)
   - logging and alerting
4. Get a **compliance automation tool** (Vanta, Drata, Secureframe or similar). It collects the evidence and supplies policy templates. Vendor-published estimates put this at about US$7–25k a year; unverified, so get quotes.
5. Do a **readiness assessment, then a Type I** with a CPA firm. Vendor and consultancy blogs put the audit fee at about US$10–30k and the whole first year at roughly US$20–50k for a small company; unverified, not AICPA figures.
6. Run the **Type II observation period** (3 months minimum, 6 commonly), then the Type II report. Vendor estimates put the fee at roughly 30–50 % more than Type I; unverified. Total readiness to report is commonly 6–15 months.
7. Get an **external penetration test** of the site and the rented-sim API. Auditors and defence buyers expect it yearly; the price is unverified, so get quotes.
8. For defence buyers, decide the **controlled-data position** in writing: either "no controlled data in the hosted service; use Scotty offline", or a CMMC/800-171 scoped enclave with Canadian or US hosting only. The offline path (once M5 is fixed) is the cheaper answer.

Sources for the figures above:
- OpenSSF Best Practices criteria: https://www.bestpractices.dev/en/criteria
- SLSA specification: https://slsa.dev/spec/
- Cost and timeline ranges are vendor estimates (Drata https://drata.com/blog/soc-2-audit-cost, Scrut https://www.scrut.io/post/cost-of-soc-2-audit, soc2auditors.org https://soc2auditors.org/insights/soc-2-type-2-audit-cost/). No AICPA source was found for them, so treat them as unverified.
