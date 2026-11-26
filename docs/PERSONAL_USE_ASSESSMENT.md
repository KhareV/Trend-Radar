# TrendRadar — personal-use (LOCAL_PERSONAL_USE) assessment

**Date:** 10 November 2026. **Scope decision (owner):** TrendRadar is for the owner's personal use on one Mac. It will not be publicly deployed, commercially released,
distributed, hosted or offered to others. This is a **separate assessment** from the P21 public tiers. It does not alter `release/gates.json`, the CORE /
FULL_RESEARCH / AI_ENABLED logic, or any gate status, and **no public-release tier was made ELIGIBLE** (all three remain NOT_ELIGIBLE; 17 external approvals UNKNOWN).
It is not a legal opinion, a licence interpretation or a human validation. Day-to-day instructions: [PERSONAL_USE_GUIDE.md](PERSONAL_USE_GUIDE.md).

## 1. Result in one paragraph

A dependable private workstation now exists: one command starts a loopback-only backend and frontend on a persistent, backed-up local workspace, reports real readiness,
stops cleanly and leaves no process behind (`./trendradar start|status|stop|backup|doctor|data`). It works end to end on **synthetic** data (the v2 research interface)
and shows the old real-data dashboard from a **stale, rights-undocumented snapshot** (the legacy interface). **Nothing has been tested with authorized real inputs**, so no
capability is declared operational on real data. The blockers for *personal* use are narrow and are listed in §10; the largest is the unresolved exposure of 503 tracked
scan files in Git (§7).

## 2. Scope reconciliation (categories A–I)

| | Category | Status for personal use | Evidence / note |
|---|---|---|---|
| A | Local technical completion | **Done, verified** | P00–P21 implementation and tests; personal layer adds launcher, persistence, backup rehearsal, browser tests (§11). |
| B | Synthetic research verification | **Done within the fixture scope** | Methods run on deterministic worlds only; no empirical claim (§9). |
| C | Personal workstation usability | **Done for the synthetic demo + legacy snapshot; open items in §10** | Browser-tested at 1280 px and 390 px with axe on key pages. Human usability **NOT_TESTED_WITH_USERS**. |
| D | Real-data availability / lawful use | **BLOCKED** | No licensed or documented-source data; rights matrix **0 of 91** real-source cells allowed; personal use does not by itself grant retention, redistribution, AI processing or backtest rights (§7). |
| E | Public-production authentication / tenancy | **NOT_APPLICABLE_TO_PERSONAL_LOCAL_USE** (as long as it stays loopback, single user) | The accepted P20 boundary default-denies the v1 API and protects v2 with a fixture capability. If the app is ever exposed beyond loopback this becomes a hard blocker again. |
| F | Public / commercial release approval | **NOT_APPLICABLE_TO_PERSONAL_LOCAL_USE** | The 17 external-approval gates (counsel, DPO, licensors, security officer, accessibility auditor, research validator, operator…) concern release to others. They stay UNKNOWN; none is claimed. |
| G | Genuine empirical predictive validation | **NOT_RUN / BLOCKED** (applies to personal use too) | A personal trader can still be misled by an unvalidated signal; no predictive or profitability claim is supported. |
| H | External AI / provider activation | **DISABLED_BY_DEFAULT** | Assistant is a deterministic mock; no provider contacted; no key read. Readiness records in §8. |
| I | Human validation | **NOT_RUN** | No participants; screen-reader/usability `NOT_TESTED_WITH_USERS`. |

Items judged **NOT_APPLICABLE_TO_PERSONAL_LOCAL_USE** (public-production only, and only while the loopback/single-user conditions hold): multi-user authentication, tenant
isolation, public rate limiting/abuse controls, public privacy notice and DPIA, cookie/consent banner for third parties, public terms of service, public accessibility
conformance statement, hosted CI/CD and deployment runbooks, public incident response, redistribution licences. Items that **remain applicable** to a private tool:
secrets hygiene, loopback binding, backups/restore, data correctness, source-terms compliance for the owner's own retention and processing, and honest labelling.

## 3. P21 acceptance and signature status

* P21 is **IMPLEMENTED and technically verified** on candidate digest `b85c6b0868ed78af8d62090e856fc8957d3dc552aa1311ca16016507f536d3b0` (1,537 files; a
  working-tree digest, **not a Git commit**) with manifest digest `3f42d96023f7058efcad1dc94e6d3df5904ffb848e87c98ae7d138d6d95676f8`. It is **not owner accepted**.
* The live tree has since diverged from that digest (personal-use work). An exact copy of the verified candidate and its records is preserved outside the repository at
  `~/Downloads/trendradar-milestone-1/p21-verified-candidate-b85c6b08/` (see its `README_P21_SNAPSHOT.md`); `release/gates.json` and `release/manifest.json` are byte-identical to it.
* Acceptance (`CORE.PHASE.P21`) is a **separately signed external approval**. The assistant does not hold a key and has **not** signed or recorded it. A signing aid is
  prepared and left pending: `tools/p21_owner_sign.py` (`payload` writes an unsigned approval bound to the snapshot digests; `sign` is run only by the owner with a key
  outside the repository; `check` verifies). Exact steps are printed by `payload`. Signing P21 does not make any tier eligible. The verifier's trust root, key pin and sequence
  floor must be the owner's, outside the repo (symmetric-HMAC trust boundary, D-12).

## 4. Personal-use criteria (LOCAL_PERSONAL_USE)

| Criterion | Status | Evidence |
|---|---|---|
| Binds loopback only; audited sockets | **PASS** | `status` reports listeners; tests inspect real sockets; no `--host` option. |
| Foreign `Host` / cross-site `Origin` refused (DNS rebinding) | **PASS** | integration + browser tests (5 forged hosts × 4 paths). |
| No public tunnel, port-forward or admin endpoint; no mutation route without capability | **PASS** (within P20 boundary) | existing P20 tests + launcher tests; README still documents tunnels → fixed (§10). |
| No unexpected egress from the browser or launcher | **PASS for the running app; one DISCLOSED one-time exception** | The browser guard fails on any request/websocket outside the stack's own two loopback origins; Vercel analytics (legacy UI) was found and removed. Independent review found that a **cold-cache first `dev` compile and `./trendradar build` download the IBM Plex fonts from Google** (`next/font/google`); this is now disclosed by `doctor`, `build` and dev `start`, and a production `start` fetches nothing. Self-hosting the fonts was not done (₹ and weight/subset coverage would risk regressions in the original app). |
| Secrets not in bundles/logs/args | **PASS for what was tested** | allow-listed child env; capability file mode 0600; credentials in the shell are reported by `doctor` and not passed on. Reviewed independently (§11). |
| Safe start/stop; no orphans; duplicate-instance prevention | **PASS after independent-review repairs** | Recorded processes are trusted only with the same start time **and** this home/port in their command line; a process group is signalled only if the target leads it; one launcher operation at a time (kernel `flock`); a port with ANY listener (incl. wildcard) is not free; `backup` refuses while any recorded child still runs. |
| No scans, scheduler, notifications, brokerage actions | **PASS** | none exist in the launcher's modes; `POST /api/scan` stays blocked. |
| Data survives restart, kill -9, damaged optional store; backups verified | **PASS** | restart/kill tests, backup create/verify/rehearse, tamper detection. A **missing** recorded store or an **unreadable** state file now stops with a clear message instead of silently re-seeding or moving a populated workspace aside. The assistant's governance store is now in the backup inventory. |
| Old backup cannot undo denials, withdrawals, consumed test windows, kills | **PASS** | high-water authority ledger; proven by lab-history counts. |
| Real-data operation tested | **NOT_TESTED** (no authorized input) | §5. |

## 5. Daily-workflow capability matrix

Statuses: `WORKING_SYNTHETIC`, `WORKING_AUTHORIZED_REAL` (none today), `DISABLED_BY_DEFAULT`, `REQUIRES_SOURCE_RIGHTS`, `REQUIRES_OWNER_APPROVAL`, `BROKEN`, `NOT_TESTED`.

| # | Step | Status | Notes |
|---|---|---|---|
| 1 | Start the app | **WORKING_SYNTHETIC** (infrastructure is data-independent) | `./trendradar start`; real readiness checked; banner states the data kind. |
| 2 | Open in browser | **WORKING** | `http://127.0.0.1:3000`; `--open` optional. |
| 3 | Dashboard | **WORKING_SYNTHETIC** (demo) · stale real snapshot (legacy) | demo has 3 invented listings; legacy snapshot is 19 Oct 2026, not live. |
| 4 | Search | **WORKING_SYNTHETIC** | demo: compare-page listing search (the v2 layout has no global palette); legacy: Ctrl/Cmd+K palette (R-P20-10 repair browser-verified). |
| 5 | Screener filters / sorting | **WORKING** on the legacy snapshot (filters, sort, rows) · demo: synthetic | Not live prices. |
| 6 | Stock detail | **WORKING_SYNTHETIC** / legacy snapshot | |
| 7 | Financial / contextual evidence | **WORKING_SYNTHETIC** | evidence is invented fixtures; real evidence **REQUIRES_SOURCE_RIGHTS**. |
| 8 | Compare | **WORKING_SYNTHETIC** and legacy | |
| 9 | Watchlists / monitoring | **WORKING_SYNTHETIC** (demo, server-side, persisted and restart-tested) · legacy stars in browser storage | Notifications **DISABLED_BY_DEFAULT**. |
| 10 | Historical research / replay | **WORKING_SYNTHETIC** | replay is not a backtest; real history **REQUIRES_SOURCE_RIGHTS**. |
| 11 | Event studies | **NOT_TESTED in the workstation** | accepted in P17 but their world is in-memory and not integrated; not offered. |
| 12 | Candidate models | **WORKING_SYNTHETIC** (`--profile candidates`) | experimental only, no promotion, no performance claim. |
| 13 | Optional AI copilot | **WORKING_SYNTHETIC** (mock) · external **DISABLED_BY_DEFAULT / REQUIRES_OWNER_APPROVAL** | |
| 14 | Close and reopen | **WORKING** | state survives clean stop, kill -9 and restart. |
| – | Live scan / refresh of real data | **REQUIRES_SOURCE_RIGHTS + REQUIRES_OWNER_APPROVAL** | not available. |
| – | Notifications, trading | **DISABLED_BY_DEFAULT** | do not exist in this mode. |

## 6. Local security findings

1. **Model.** Single user, loopback listeners, the P20 boundary (loopback peer, Host/Origin/forwarded checks, server-side capability injected by the frontend proxy). No
   multi-tenant authentication was added, deliberately.
2. **Other local processes/users remain a threat.** Anything on this Mac that can open `127.0.0.1:3000/8000` can use the app; there is no per-user authentication. The
   capability protects against browser-borne and remote attackers, not against local malware or other accounts. Mitigation is operational: single-user Mac, FileVault, no tunnels.
3. **Fixed after the independent security review (round 1 verdict FAIL against three of my claims; none remotely exploitable):** (a) the legacy-data containment was bypassable by
   spelling the path differently (`/%64ata/…`, `/data%2F…`, `/DATA/…`, `//data/…`) → every spelling is canonicalised before routing, with a mutation-checked end-to-end sweep in all
   four data modes; (b) process identity (`"trendradar"` in a command line) could SIGTERM an unrelated process or `killpg` a shared group → start-time + home/port identity and
   leader-only group kills; (c) the undisclosed first-run Google Fonts fetch → disclosed (above); (d) the owner-signing aid signed blind and its in-repo key refusal was case/hardlink
   bypassable → it re-derives and shows the decision, requires `--confirm`, and compares real files; (e) silent re-seeding / displacement of workspaces, a backup guard that trusted only
   the supervisor pid, no instance lock, wildcard-blind port check, assistant store missing from backups, demo `STATIC_EXPORT_DIR` → all repaired with regression tests.
   Also fixed earlier: unprotected Vercel Analytics/Speed Insights scripts in the legacy UI (external requests to `va.vercel-scripts.com`) → now disabled by
   `NEXT_PUBLIC_TR_NO_TELEMETRY=1` set by the launcher; a macOS `killpg` permission quirk that could orphan the backend; a string-prefix loopback test that accepted
   `127.0.0.1.evil.com`; absolute paths that broke relocated workspaces; unresolved `/var`→`/private/var` home paths; a stale production build being served after source edits.
4. **Residual:** the default (non-launcher) ways of running the app (`npm run dev`, README's `uvicorn --host`/tunnel instructions, `AUTO_SCAN_ON_STARTUP=true`) are not governed by
   the launcher; README now warns against them (§10). The repository's legacy v1 `entry_signal` directives and ATR stop remain in the legacy UI (counsel input applies only if shared).
5. **Port conflicts:** `start` identifies the owner of a busy port and never touches a process that is not this tool's.
6. **Recorded residuals (not repaired):** (i) **simulated clock** — the research lab and archive are read with their sealed fixture clock, so records you create there are stamped
   with that simulated instant (e.g. 2026-03-05), not the wall clock; use it as a demo, not as an audit trail (R-PU-03); (ii) the authority ledger and its signing key share the owner's
   account with the data, so they protect against accidents and stale restores, not against another process running as you (known backup-storage trust residual); (iii) the activation of a verified
   restore epoch is manual and describes stores by environment key, so a naive copy can leave a store missing — the workstation now refuses to open such a workspace instead of re-creating it;
   (iv) nothing restricts which local programs may call the loopback ports (see 2); (v) several original-app pages have accessibility findings and legacy wording ("Offline — cached data",
   "Backend unreachable") that reflects the hosted design (R-PU-04).

## 7. Data-source and rights findings

* **What it is:** `frontend/public/data` — 503 tracked files, ~49 MB, last scan 2026-10-19, ~504 NSE tickers (prices, indicators, scores, setups), produced by the legacy
  yfinance scanner. The provider's (Yahoo's) terms for retention and redistribution are **UNKNOWN** in `docs/DATA_SOURCES_AND_RIGHTS.md`; no entitlement or owner grant exists.
* **Tracked and published:** 503 files are in `HEAD` and in `origin/main` (remote `git@github.com:abeer555/Trend-Radar.git`; 5 commits touch the folder since 2026-08-04). The `.gitignore`
  comment shows they were committed on purpose so a deployed frontend could serve the last scan, and the legacy frontend serves them **by default**. Whether the repository is
  public and whether a hosted deployment is serving `/data/*` is **unknown** from here (no `gh` access; nothing was contacted).
* **Referenced/needed:** needed only by the legacy dashboard; the v2 interface does not read it. Not needed for any research test.
* **Personal use does not settle the question.** Viewing a snapshot you generated for yourself is one thing; keeping it in a possibly public Git history, serving it from a
  public site, feeding it to third-party AI or using it for backtests are each separate rights.
* **Containment implemented (non-destructive):** the launcher never serves it to anything but loopback; `./trendradar data adopt-private` makes a **copy** outside the repository;
  `--legacy-data private|off` serves the copy or nothing, through a path-safe route (only `*.json`, ≤3 segments, no traversal/symlink escape, 404 otherwise). The demo UI never
  shows legacy data. The accepted research semantics are unchanged.
* **Owner decision required (not executed).** To stop publishing it, the choice is the owner's because it is externally visible or history-rewriting. Safe order, nothing run:
  1. Check visibility: in GitHub, *Settings → General → Danger zone* shows whether `abeer555/Trend-Radar` is public; check whether any Vercel project still builds from it.
  2. If it is public or deployed, the lowest-risk containment is to make the repository **private** (owner action in GitHub settings) and/or pause the deployment.
  3. Stop tracking without deleting the files (affects future commits only; the history still contains them):
     `git rm -r --cached frontend/public/data` then add `frontend/public/data/` to `.gitignore` — **do not run until you have a private copy** (`./trendradar data adopt-private`
     and `data verify-private`).
  4. Removing it from history needs `git filter-repo --path frontend/public/data --invert-paths` followed by a force-push: destructive, visible to every clone and fork, and it
     cannot recall copies already taken. Only do this deliberately, after a full backup of the repository (`git clone --mirror`).
  Consequences: (3) breaks any deployment that depends on the committed snapshot; (4) rewrites every commit id. Alternatives: leave as is for a private repository only.
* **Rights matrix:** 0 of 91 real-source cells allowed; this is unchanged.

## 8. Optional integrations — readiness records (all NOT_ACTIVATED)

Each needs the fields: account/entitlement · source · licence/terms · permitted personal use · retention/processing/redistribution limits · API availability · cost/limits ·
credential handling · historical availability · point-in-time requirements · test strategy · independent approval. **None is filled with an invented fact.**

| Integration | Known now | Unknown / owner must supply |
|---|---|---|
| Market data (NSE end-of-day / fundamentals) | The legacy scanner used yfinance; its terms are unverified and it offers no point-in-time guarantee. | Which licensed or permitted source, entitlement, cost, retention and backtest rights, historical depth, point-in-time (as-reported) availability, API limits. |
| Research / filings / news | The app has a rights-aware context ingest design (default-deny, per-use rights). | Source, licence and permitted personal use for each; storage limits; whether text may go to an AI. |
| External AI for the assistant | A governed, citation-checked design exists; the runtime uses a mock. | Provider, account, **API credits (a Claude Code/ChatGPT subscription does not grant API credits)**, spend cap, source-terms for sending text out, retention settings. |
| Notifications / brokerage | Not built into this mode. | Any such use requires a new explicit decision. |

Test strategy for any future activation: first a recorded-fixture adapter test, then a single manually triggered call in a disposable home, with the launcher's egress guard
extended to allow only the named host; independent review before enabling.

## 9. Quantitative contracts preserved

No methodology, scoring, rights or governance code was changed. `legacy_v1` stays frozen; point-in-time availability, provenance, missingness, rights/coverage gates, immutable
locked test history, UNVERIFIED inference, experimental-only candidates and no automatic promotion are as accepted in P04/P15/P16/P17/P18. The only product-code edits
are: telemetry opt-out in `layout.tsx`, `TR_LEGACY_DATA` support in `lib/snapshot.ts`, the guarded `/data` rewrite and its route, a loopback Host allow-list in
`local-server.mjs`, and an accessible name for one empty table header in `LeaderboardTable.tsx`.

## 10. Remaining personal-use blockers and open items

1. **Owner decision on the tracked snapshot** (§7): visibility check, then containment choice. Nothing destructive was done.
2. **No authorized real data**: the workstation cannot be used with real markets until a lawful source is chosen (§8).
3. P21 owner signature pending (§3).
4. README still contained public-hosting guidance → a warning was added; the sections remain for history.
5. Event studies are not in the persistent workstation.
6. Human usability and screen-reader validation not performed.
7. Previously open and unchanged: operator-attestation and backup-storage trust boundaries, clock-simulation limits, R-P20-13/14/15 (palette overlay confined to nav; focus after navigation; no live
   regions/IME Escape), 8 moderate npm development-tool findings, hosted CI NOT_RUN.

## 13. The unified product (added 10 Nov 2026, after the recovery audit)

**What it is.** One application: the ORIGINAL v1 pages (leaderboard, stock page, sectors, compare, watchlist, methodology) running on the v2 data architecture, plus Forecasts and Research. The audit
found that the v1 scanner and the v2 generation architecture had never been connected; the missing connection (the planned P03 `scans/orchestrator`) now exists:

`yfinance scan (v1 scanner, frozen scoring)` → `member accounting (every configured security: scored or why not; totals must add up)` → `P01 membership (ISIN-based identity; invalid rows set aside)` →
`orchestrator` → `one atomic, checksummed P03 generation (last good kept on failure)` → `v2 serving (P05 contract unchanged) + LEGACY_V1_VIEW (the original JSON shapes)` → `the original pages`.

**Parity with v1.** The original per-stock record (70 fields) is stored with each listing, validated, and served exactly as the original exporter wrote it (a differential test proves the scoring output equals
the original scanner's record for record; a serving test proves the served records equal the saved originals). The stock page shows every original panel; the end-to-end test compares the displayed price,
52-week range, composite, RS rank and chart to the saved record for five stocks (top, second, middle and bottom of the ranking) at four screen widths. The frozen-source digest in `quant/methods.py` was
**re-pinned** (ADR-RC-01) because `scanner.py` and `universe.py` changed (accounting and ISIN only); the formulas (`signals/*.py`, `fetcher.py`) are byte-identical to the original commit.

**Accounting.** 504 configured rows → 500 P01 members + 4 rows set aside (`DUMMYVEDL1–4`: ISIN country mismatch, placeholder names) → 499 scored + 1 `INVALID_PRICE_DATA` (J.B. Chemicals, ISIN
INE572A01036, 263 price rows with no usable close). No symbol lineage was assumed for J.B. Chemicals; the cause (a symbol or listing change at the provider, or a provider gap) is not established.

**Rights.** `OWNER_PERSONAL_LOCAL` is the owner's own recorded decision about their own saved data (local viewing only); it is a hash-verified grant record, **not** an environment switch and **not** a licence or
provider approval. It is honoured per caller: only the serving read surface, the snapshot and backup integrity checks may read it; analytics, screening, AI tools, monitoring, ops and the research archive fail
closed. A generation cannot mix rights modes. The provider's own terms remain undocumented. A genuinely licensed provider needs its own entitlement record, which does not yet exist.

**P20 root rule.** A personal workspace declares its state directory once (`register_personal_root`: owned by you, mode 0700, outside the repository, no symlink anywhere on the path). This replaces an earlier
runtime monkey patch.

**Forecasting.** Targets are defined (decision at the close, execution at the next open, outcome at the close 5/20/60 sessions later, relative to the universe average). The evaluation harness reports
sufficiency first, then rank IC and quintile spread on non-overlapping dates, labelled exploratory. An immutable, hash-chained prediction log exists, **disabled**, and separates REAL from SYNTHETIC_TEST records.
**Result on the saved year of data:** every horizon is `NO_VALID_FORECAST` (263 aligned sessions against 627–792 needed). Plain price momentum shows rank IC about 0.01–0.02 with t-statistics below 1 over 8–34
non-overlapping dates: no detectable predictive power, and nothing here is evidence of skill. The frozen composite cannot be evaluated historically (its features need a year of look-back at every past date).

**Technical completion is not investment validation.** Passing tests prove the software does what it says. They say nothing about whether any signal predicts returns, and none is claimed.

## 11. Verification summary (final tree, 10 Nov 2026)

| Check | Result |
|---|---|
| Backend, every collected test in isolated groups (`tools/verify_backend_suite.py`) | **3,180 executed of 3,180 expected**, 0 failed/errors/skipped, no missing/duplicate, `backend/app` and `backend/tests` unchanged during the run (previous baseline 3,124 + 56 new personal-use tests). The run preceded three small later edits (symlinked-launcher identity, state retention on a failed stop, build-id-bound stamp) and their 4 new tests; `test_personal_workstation.py` + `test_p21_owner_sign.py` were **re-run on the final tree: 59 passed**. The full suite was not re-run after them (they touch only `tools/personal`). |
| Frontend gates (`tools/verify_frontend_gates.py`, 32 gates) | **all exit 0, sources unchanged**: unit **226**, lint, TypeScript, default build and all-flags build, every browser config, private-snapshot. Browser tests: **574 passed, 2 expected private-snapshot skips, 0 failed** (previously 550 + 2; +22 are the new `playwright.personal.config.ts`: 13 desktop and 9 phone). |
| Personal workstation browser tests | 22 passed in the gate run (also 24/24 on three repetitions of the demo suite earlier). Mutation check: with the `/data` canonicalisation disabled the data-mode sweep fails (`/%64ata/status.json` → 200 in `off`); restored → passes. |
| `pip-audit` (requirements-ci.lock) | 0 known vulnerabilities |
| `npm audit --omit=dev` / full | 0 / **7 moderate development-tool findings** (manifests unchanged; earlier runs reported 8 — advisory data changes; not clean) |
| `git diff --check` | clean |
| Tracked snapshot (`frontend/public/data`) | 0 changes; no orphan processes after any run |
| Hosted CI | NOT_RUN |
| OpenAPI 3.1.0 compatibility | covered by the backend suite (no `backend/app` change) |
| Human usability / screen-reader | NOT_TESTED_WITH_USERS |
| Real-data operation | NOT_TESTED (no authorized input) |

Measured on this Mac (scripted lab measurements, not field INP): demo cold first start incl. seeding ≈ 7 s, production stack ≈ 265 MB RSS, development stack ≈ 790 MB; demo page loads 66–127 ms (dev); legacy cold start ≈ 2 s.

## 12. Independent reviews (model reviews, not human, not counsel)

| Review | Rounds | Outcome |
|---|---|---|
| Security / data integrity / rights (Sonnet security auditor) | 1 → **FAIL** against three of my stated claims (encoded-path bypass of the `/data` containment, unsafe process identity/`killpg`, undisclosed Google Fonts egress), plus signing-aid and workspace-safety findings; none remotely exploitable. All repaired with regression tests. 2 → delta re-review **PASS_WITH_RESIDUALS** (low residuals R1–R7). R1 (symlinked launcher path) and R2 (state kept when children survive) were then also repaired; R3–R7 remain recorded (pre-fix workspaces lack a store list; backups made before the assistant-store fix will not restore into the new inventory; 1-second start-time resolution; the signing aid trusts the snapshot's own digests, so the owner should also run `release_gate.py verify-tree`). |
| UX / accessibility / test quality (Sonnet UX auditor) | 1 → **PASS_WITH_RESIDUALS**. Repaired: mislabelled leaderboard header, legacy empty-state wording, false-positive-prone tests (exact allow-lists that must fire, OS-level listener audit, backend/Origin forgery, orphan checks, palette race with a held response, data-mode content hashes), guide corrections. Recorded, not repaired: R-PU-04 (original-app wording and axe findings on legacy `/docs`, 404 views), 768/1024 px coverage, keyboard-only and offline journeys. |

An interrupted or partial review was never counted as a pass. No human or counsel review exists.

Evidence copies (summaries and ledgers only): `docs/phase-reports/personal-use-evidence/` — `backend-completeness.json`, `backend-execution-results.json`, `frontend-all-ledger.json`, run logs, and the scripted lab measurements (not field INP).
