# TrendRadar — personal workstation guide

TrendRadar is run here as a **private, single-user tool on one Mac**. It is not deployed, hosted, distributed or offered to anyone else. This guide is everything
you need day to day. For what is real, synthetic, disabled or blocked, and why, read [PERSONAL_USE_ASSESSMENT.md](PERSONAL_USE_ASSESSMENT.md).

## 1. Start, check, stop

From the repository root:

```
./trendradar start              # foreground; Ctrl+C stops everything cleanly
./trendradar start --detach     # background; returns when the app is really ready
./trendradar status             # running? healthy? which interface? listeners all loopback?
./trendradar stop               # stops both servers and removes the runtime files; your data is untouched
./trendradar logs backend       # or: frontend | supervisor
./trendradar doctor             # read-only checks with a fix for each problem
```

Then open **http://127.0.0.1:3000**. The banner printed by `start` says which interface and which kind of data you are looking at — read it.

**There is one product.** `./trendradar start` opens it: the original TrendRadar pages (momentum leaderboard with search, filters and sorting, the full stock page, sectors, compare,
watchlist, methodology) running on **verified v2 data**, plus two new pages: **Forecasts** and **Research**.

* **Data:** your own saved scan of the NSE stocks (real data, personal local viewing only). Every value comes from the frozen original scoring; nothing is recomputed in the browser. The header shows
  the latest trading session the data contains ("Data as of 9 Nov 2026 close") and, when the scan is more than 18 hours old, how old it is. Prices are provider-adjusted closes (dividend/split-adjusted),
  not exchange quotes.
* **The stock page** has everything the original had: chart (moving averages, Bollinger bands), setup and signals, the Minervini trend template, VCP / pocket pivot / volume / Mansfield, RSI / MACD / ADX /
  ATR / stochastic, composite score and factor contributions, fundamentals, risk metrics and every signal score, plus a **Forecast** card.
* **Forecasts:** none yet, and none is invented. The page explains the horizons (5, 20 and 60 trading sessions), why no forecast is valid today (not enough history to estimate and test a model), what the
  saved history does and does not show, and what data a real forecast needs. Your technical score is a ranking of past price behaviour, never a forecast.
* **Research:** a plain table of each research tool, whether it works for your real data, and exactly what it needs.

Other options: `--frontend auto|prod|dev` (prod is fast and light; dev is the fallback), `--backend-port`, `--frontend-port`, `--open` (open the browser). There is deliberately **no `--host`
option**: every listener is bound to loopback. (`--ui demo` and `--ui legacy` exist only as internal regression modes for the automated tests; they are not part of normal use.)

Measured on this Mac (scripted, local, not field measurements): a first start publishes your saved scan as a verified generation in under a minute; later starts take a few seconds.

## 2. First-time setup (new machine or fresh clone)

```
cd backend && python3.12 -m venv .venv312 && .venv312/bin/pip install -r requirements.txt     # Python 3.12 required (tested 3.12.14; the macOS system python3 may be older)
cd ../frontend && npm ci                                                                     # Node as pinned in .node-version (tested 26.5.0)
cd .. && ./trendradar doctor
./trendradar build --ui demo      # optional but recommended: a production build (a few minutes). One build slot: building for `legacy` replaces it.
```

`doctor` tells you exactly what is missing. If the sources change after a build (you edit or update code), the build is detected as **stale** and `start` uses the
development server until you run `./trendradar build` again — it never silently serves an old UI.

## 3. Where your data lives

Everything personal is under **`~/Library/Application Support/TrendRadar`** (override with `TRENDRADAR_HOME=/some/dir`), created private (mode 0700):

| Path | Contents |
|---|---|
| `workspaces/stocks/` | Your real data: every published scan **generation** (immutable, checksummed; older ones are kept), the owner grant record (`owner-grant.json`) and the stores around them. Created on the first start, then **reopened on every start**. |
| `legacy/` | The legacy interface's local database (empty; nothing is scanned). |
| `authority/<profile>/` | Independent ledger of rights denials, consent withdrawals, consumed test windows and model kills (high-water marks; protects against restoring an old backup over newer decisions). |
| `backups/<profile>/` | Backups and any staged restore epochs. |
| `private-data/legacy-snapshot/` | Optional private **copy** of the legacy snapshot (§6). |
| `run/` | pid/state/log files while running. |

The browser keeps its own small state (the legacy watchlist stars) in that browser profile's local storage on `127.0.0.1:3000`; clearing site data removes it.

## 4. Backup and restore

Stop the workstation first. Every `backup` action, including the read-only `list` and `verify`, refuses while it runs (they open the live stores).

```
./trendradar backup create               # checksummed backup + verification (default: your real data workspace)
./trendradar backup list
./trendradar backup verify  --backup-id <id>
./trendradar backup rehearse --backup-id <id>     # stages the backup as a NEW inactive epoch and verifies it; touches nothing live
```

The backup also keeps copies of the owner grant and workspace state (`<backup-id>-workspace-records`) next to it; a restored epoch needs them to be reopened.

`rehearse` never changes your live workspace and never switches to the restored copy. A restore **cannot undo** a rights denial, a consent withdrawal, a consumed
locked test window or a model kill that happened after the backup — those stay in force (proven by tests). Activating a verified epoch is a deliberate manual step:
stop the app, then **rename** (do not delete) `workspaces/<profile>/screen` to something like `screen.before-restore`, and copy the epoch's contents into place;
keep the old folder until you are satisfied. If in doubt, copy the whole `TrendRadar` folder aside first.

## 5. Safe by default

* **Loopback only.** Backend `127.0.0.1:8000`, frontend `127.0.0.1:3000`; `status` and the tests audit the actual listening sockets. Requests with a foreign `Host`
  header (DNS rebinding) or a cross-site `Origin` are refused.
* **No scans, scheduler, notifications, brokerage or trading** — none exist in this mode and none can be started from it. The README's older instructions about
  public tunnels, Vercel and `AUTO_SCAN_ON_STARTUP` do **not** apply to personal use; do not follow them.
* **No provider or AI is contacted.** The assistant is a deterministic mock; no key is read. The browser makes no request outside loopback (third-party analytics
  scripts are switched off by the launcher; the browser tests fail on any external request). **One disclosed exception:** the first *development* compile with a cold cache,
  and `./trendradar build`, download the IBM Plex fonts once from Google Fonts; after that (and for every production `start`) nothing is fetched. `doctor` says so.
* **Other things on this Mac are still a threat.** Another local user or a malicious local program can connect to loopback ports. The workstation does not
  authenticate you (it is single-user by design). Do not run it on a shared Mac, and do not forward the ports or expose them with a tunnel.
* It never installs a login item, LaunchAgent or background service, and never touches Git.

If a port is busy, `start` says which process owns it and does not touch a process that is not TrendRadar's. Use `--backend-port/--frontend-port` for another port.

## 6. Your data, and where it came from

The data is the owner's own saved scan: `frontend/public/data` holds the October scan (503 tracked files in Git), and a refresh (below) keeps newer scans in a private folder outside the repository.
A scan is turned into a **generation** by the same pipeline every time: the universe in `backend/data/nifty500.csv` is imported through the P01 identity rules (rows with an invalid ISIN, such as
the four `DUMMYVEDL` placeholders, are set aside and recorded), the frozen original scoring output is attached, **every configured security gets one terminal outcome** (scored, or why not) and the
totals must add up, and the result is published atomically. If anything fails, the previous generation stays active.

The saved scan covers **499 scored stocks** of 504 configured rows: 4 are placeholders and 1 (J.B. Chemicals, a real ISIN) returned price rows with no usable closes, so it has no score. The Status
line of the app and `docs/PERSONAL_USE_ASSESSMENT.md` give the exact accounting.

**Rights.** The data's provider (Yahoo Finance via `yfinance`) has undocumented terms for this use. Your workspace holds an **owner grant** (`owner-grant.json`): your own recorded decision to keep and view
this data locally. It is not a licence. It is hash-verified every time the data is opened (if it is missing or altered the data is not opened), it does not allow redistribution, publication, third-party
AI or commercial use, and it does not resolve the provider's terms. Never publish this data. The 503 tracked files in Git are a separate decision for you (see the assessment).

```
./trendradar data status            # where the saved scan is, how old, tracked or not
./trendradar data adopt-private     # COPIES the repository snapshot to a private folder (never moves or deletes it)
```

## 6b. Getting fresh data (the ONLY command that uses the network)

```
./trendradar stop
./trendradar refresh                      # explains exactly what it will do and stops
./trendradar refresh --yes-contact-yahoo  # runs the scan once (about 20 minutes), then publishes it
./trendradar start
```

`refresh` runs the original scanner **once**: it downloads prices and fundamentals for the stocks in `backend/data/nifty500.csv` from Yahoo Finance (through the `yfinance` library), scores them, and publishes
the result as a **new generation** (the previous one is kept). Everything it writes lives in `~/Library/Application Support/TrendRadar/private-data/fresh-scan`; the tracked `frontend/public/data` is never
touched (the downloader library keeps a small cookie/timezone cache in the git-ignored `backend/cache`); nothing is scheduled or sent anywhere. The "market session" shown is the latest day that really has a price bar (a weekend or exchange holiday has none), not the day the scan ran. Run it after the
market closes (NSE closes 15:30 IST) so the last bar is complete.

## 6c. The optional AI assistant (Ask)

`/ask` answers questions about your saved scan using Groq. It is **off until you set it up**, and nothing is sent without your explicit grant. Setup, what is sent, model facts (Llama is gone from Groq's free
tier), limits and what is and is not verified: [AI_COPILOT.md](AI_COPILOT.md).

```
./trendradar ai status
./trendradar ai setup               # hidden prompt for the key
./trendradar ai allow-data --confirm
./trendradar ai test --yes-contact-groq
```

## 7. If something goes wrong

* `./trendradar doctor` first. Then `./trendradar logs supervisor` / `backend` / `frontend`.
* **"WORKSPACE INCOMPLETE: these recorded stores are missing"** on start: a database file is gone. Nothing was created or reset (re-creating it would erase your monitor rules, consents
  or rights ledger). Put the file back from a backup (`backup rehearse` stages one) or move the workspace aside to re-seed a fresh demo. A workspace whose state file is unreadable is
  likewise never replaced automatically.
* **"workspace damaged"** on start: a core store failed its integrity check. Nothing was changed. Run `backup list`; rehearse a backup into an epoch and verify it.
  A damaged *optional* store (the assistant's) only turns the assistant off.
* **Start interrupted / Mac crashed:** just run `./trendradar start` again; stale processes of this tool are reaped, state is reopened.
* **Browser shows an old layout:** run `./trendradar build` (see the stale-build note), or use `--frontend dev`.
* **Reset the demo world** (loses your demo watchlists/experiments): stop, then *move* `workspaces/<profile>` aside; the next start re-seeds. Never delete `authority/`.

## 8. Updating dependencies safely

Update one side at a time, never mid-run: stop the app → `cd backend && .venv312/bin/pip install -r requirements.txt` or `cd frontend && npm ci` →
`./trendradar doctor` → run the tests you care about (`backend/.venv312/bin/python -m pytest backend/tests/test_personal_workstation.py`, and
`cd frontend && npx playwright test -c playwright.personal.config.ts`) → `./trendradar build`. Keep `package-lock.json` and the Python constraints file in step.
There are 8 moderate npm findings in development tooling only (none in production dependencies); a forced upgrade may break the toolchain, so decide deliberately.

## 9. Turning capabilities on (each needs your explicit decision)

Nothing below is on, and nothing starts it by accident. Each is a separate decision with its own record in the assessment (§8):

* real market data (licence and entitlement first), scans or a refresh,
* an external AI provider for the assistant (credentials, cost cap, and source-terms for sending text out),
* notifications, a login item/background service, any form of remote access.

## 10. Known limitations

* **No forecasts exist yet.** The Forecasts page says why. A real forecast needs at least about 3 years of adjusted daily history for the whole universe (the saved scan has about 1 year), ideally with
  historical index membership and delisted names; until then every horizon is "No valid forecast". The 20-session and 60-session horizons need even more history than the 5-session one.
* **The data is a saved scan, not live.** Refresh from the terminal. Prices are provider-adjusted closes, not exchange quotes.
* **The watchlist is stored in your browser** (this app's address, `127.0.0.1:3000`). It survives restarts of TrendRadar but not clearing site data or changing the port.
* **Research tools** that need licensed point-in-time data, filings or an AI provider are listed on the Research page with exactly what each needs; they are not faked.
* **The research lab, replay, event studies, candidate models and the assistant** run only on invented fixture data inside the automated tests and are not part of the normal product.
* Human usability and screen-reader testing with real users has not been done (`NOT_TESTED_WITH_USERS`); automated accessibility checks (axe) pass on the main pages.
