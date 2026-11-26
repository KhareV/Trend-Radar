# Free-data run · 25–26 Nov 2026 (owner instruction: "use data which is available for free all across internet, official or unofficial")

**Scope:**
- **Free sources only.** No login, paywall, CAPTCHA or rate limit was bypassed. HTTP 429 back-offs were honoured: one Wikidata query-service back-off of 1,000 s was answered by switching to the standard entity API, not by retrying.
- **Sealing.** No sealed record was read. Contracts, journals, the scheduler and the product are unchanged.
- **Context.** About 50 registered studies had already used the same 407 exposed dates, so the historical results below are exploratory.

## What was run

| Source (official/unofficial) | What it adds | Result | Decision |
|---|---|---|---|
| **Yahoo Finance analyst data** (unofficial access via yfinance; consensus derived from LSEG) | **Expectation revisions**, the information every earlier report named as missing | Census (outcome-blind): 211/225 roster names covered, 198 with ≥ 3 analysts (median 17). The one-year EPS estimate moved in 30 days for 85%; recommendations changed in 1 month for 37%. Rank correlation of revisions with 12-1 momentum 0.35, with 63-day momentum 0.30; recommendation change −0.22 to +0.18. **No history can be downloaded**, so a backtest is impossible | **REV_FWD_v1 registered** (forward-only; `preregistration-rev-fwd-v1.json`, canonical `39da05a8…`, file `839aac25…`) before its first eligible origin (Fri 27 Nov). Tool `rev_fwd.py` + `analyst_snapshot.py`; isolated tests **15/15**. Primary: absolute IC vs zero after 156 counted origins (power ≈ 0.61 at IC 0.05). Secondary, descriptive: STACK + REV vs STACK |
| **Wikipedia page views** (official Wikimedia API) mapped via Wikidata tickers + validated Wikipedia search | **Investor attention** (retail interest), daily since 2015 | 229 of 594 roster symbols mapped (own spot-check ≈ 90% correct; group-page mismatches seen, e.g. JSWINFRA → JSW Group). 50% of rows covered, median 118 names per origin; correlation with 21-day momentum 0.07 (distinct). All 4 feasibility gates passed. **ATTN_A1** (protocol `fa08cf7d…`, one run): attention-negative gain −0.0012 [−0.0038, +0.0008], attention-positive −0.0004 [−0.0024, +0.0020], both upper bounds < 0.002; **univariate IC −0.0007**, i.e. no 20-session information at all | **FUTILE** |
| **NSE bulk and block deals** (official, historical endpoint) | Large trades by named parties | 10,994 deals 2019–2026 downloaded. Only **2.6%** of benchmark rows had a deal in the prior 28 days (247 issuers, 973 issuer-months). Both sides of each deal are disclosed, so direction needs a client classification. A +0.010 IC would need a 0.6 pp mean shift concentrated on those rows | **STOP at feasibility** (no outcome read) |
| **NSE short-selling disclosures** (official) | Reported short sales | 2019: no records; 2022: 12 names; 2026: 93 names | **STOP** (too sparse) |

## Weekly step added (manual, like RANGE_IV_v1 and STACK_FWD_v1)

After the Friday refresh **and** the RANGE_IV_v1 emit (both exchange files held), and before Monday 09:15 IST:

```
backend/.venv312/bin/python tools/personal/rev_fwd.py emit      # fetches the Yahoo snapshot, scores, writes one complete issue
backend/.venv312/bin/python tools/personal/rev_fwd.py status    # counts only
```

- It refuses with STALE_INPUTS or LOCKED exactly as STACK_FWD does.
- A snapshot fetched after Monday 09:15 grades the week LATE.
- `rev_fwd.py score` scores only matured, complete issues.

## Where this leaves the targets

- **Point target (+0.10 pp):** unchanged and **not reachable** with any data found. Nothing tested approaches the required rank IC ≈ 0.20.
- **Ranking increment (+0.010 IC):** attention and deals add nothing. Analyst revisions are the one broad, new and partly independent source, and the only way to test them without paid history is forward. Earliest decision 2029-11-30.
- **Faster route (owner budget only):** licensed point-in-time analyst estimates with history, e.g. LSEG I/B/E/S or FactSet, would allow a historical test of the same score now.
- **Achievable today:** ranges and risk (see `ACHIEVABLE_TARGETS.md`).
