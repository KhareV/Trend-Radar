# Information gaps and free sources · 25 Nov 2026 (owner run: "free data, official or unofficial")

**Rules:**
- No login, paywall, CAPTCHA or rate limit is bypassed; HTTP 429 `Retry-After` is honoured.
- No outcome is read before a protocol is frozen. Raw responses are kept with SHA-256 manifests.

**Global context:** about 50 registered studies (37 preregistrations + 13 research protocols), covering hundreds of hypotheses, have been run on the same 407 exposed weekly dates. Any new historical result is **exploratory only**. Confirmation needs fresh prospective records.

## Why aggregation did not reach the targets

BR1 combined all 11 saved models:
- best result **+0.0034 pp** against +0.10;
- experts correlate 0.6–0.94;
- every timing component lost.

A +0.10 pp point gain needs a stock-specific signal with rank IC ≈ 0.20. Held information reaches ≈ 0.05 (≈ 0.07 combined). Only **new information** can change that, not recombining old information.

## Gap map: what is missing, and the free routes checked today

| Gap (why returns move) | Already tested (closed) | Free source checked today | Access (25 Nov) | History / point-in-time status | Status |
|---|---|---|---|---|---|
| **Expectation shocks: analyst revisions** (the most-cited missing source) | As-filed earnings, guidance, calls (not surprises) | **Yahoo Finance analysis data** (yfinance; LSEG-derived consensus): EPS trend now and 7/30/60/90 days ago, revisions up/down, number of analysts, monthly recommendation counts, price targets | 225/225 fetched; **211 with estimates, 198 with ≥ 3 analysts (median 17)**; ETFs have none | **Current only** (about 90 days of embedded trend); no free history, so a backtest is impossible | **NEW → REV_FWD_v1 registered (prospective)** |
| **Attention / retail demand** | GDELT news (STOP: name collisions, wraps) | **Wikipedia pageviews** (Wikimedia REST API, daily since 2015-07) + Wikidata/Wikipedia company mapping validated as Indian companies | 229/594 symbols mapped; 50% of rows covered | Daily data published the next day, so usable with a 2-day lag; full history 2015–2026 | **TESTED → FUTILE** (ATTN_A1: univariate IC −0.0007) |
| Short selling (flows) | SLB quantity and fee (FUTILE) | NSE daily short-selling disclosures (`archives/equities/shortSelling/shortselling_DDMMYYYY.csv`) | 200 OK | 2019 sample: "No records"; 2022: 12 names; 2026: 93 names (reported institutional shorts only) | **PROBED → STOP** (too sparse for ranking) |
| Large trades by named parties | Insider/pledge (bounded) | NSE bulk and block deals (`content/equities/bulk.csv`, `block.csv`, daily) | Current-day files listed | 2019–2026 via `api/historicalOR/bulk-block-short-deals` (10,994 deals) | **PROBED → STOP** (2.6% of rows; direction undefined) |
| Market-wide flows | US rates, RBI/Fed, VIX (timing loses) | FII/DII daily cash flows (NSE), AMFI monthly category flows | Public | Aggregate only, i.e. market timing | **Not pursued** (the timing route lost every time) |
| Sector/peer structure | Sector-relative features, relation models | Archived Nifty 500 industry lists (Wayback) | 13 captures, none 2021–23 | No reliable vintage | **BLOCKED** (v2 not registered) |
| Credit | Bonds (4.8% reach), ratings (89% unknown direction) | — | — | — | Closed / parked |
| Search interest | — | Google Trends (unofficial `pytrends`) | Not attempted: strict rate limits; each query is re-normalised (no stable PIT level) | 5 years of weekly data per term | **Not attempted** (lower priority than Wikipedia, which gives absolute daily counts) |
| Consensus history, sell-side notes, transcripts, social media | — | Trendlyne, MarketScreener, Moneycontrol, X/Reddit | History behind login or paywall, or the API is paid | — | **Not free** (owner decision: licensed PIT estimates) |

## Ranked shortlist (expected incremental IC × reach × feasibility)

1. **Analyst revisions (free, current-only):** the broadest genuinely new information (198 names) and only partly momentum (ρ 0.35 with 12-1 momentum; recommendation change ρ −0.22 to +0.18). Registered prospectively as REV_FWD_v1. It can also be read every week alongside STACK.
2. ~~Wikipedia attention~~: tested, FUTILE.
3. ~~Bulk/block deals~~: STOP at feasibility.
4. **Paid (owner budget only):** licensed point-in-time analyst estimates with history, which would allow a historical test of item 1 and possibly avoid three years of waiting.
