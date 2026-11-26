# Data sources: access method, vintage and point-in-time status

## Scope
The owner declared TrendRadar personal, private, single-user, non-commercial and local-only. No commercial or public-distribution licence is demanded for local analysis. This document separates that from a **concrete access-method restriction**.

## Yahoo (the only price source in the saved data)
* Official terms retrieved 18 Nov 2026 (`legal.yahoo.com/in/en/yahoo/terms/otos/index.html`). The retrieval summary quotes, in the member-conduct section, a prohibition on accessing or collecting data from the Services "using any automated means" "for any purpose without our express, prior permission", with **no personal-use exception in the text read**. The mandate cites the clause as Section 2(d)(4)(ix); the fetch labelled it 2(d)(9) and read only the first 100,000 of 118,872 characters, so the numbering and any later exception are **not independently confirmed**. yfinance documents itself as personal-use and unaffiliated with Yahoo; that is not Yahoo's permission.
* **Decision (no owner intervention needed):** the Yahoo history already saved in the owner's local store is used as an owner-provided dataset (grant `OWNER_PERSONAL_LOCAL`) with its provenance preserved; **no new automated Yahoo request was made in this run** (no `period="max"` probe, no backfill). The restriction is recorded as `SOURCE_TERMS_RESTRICT_AUTOMATION` and applies to new automated Yahoo collection only.
* Consequence: whether `period="max"` would return materially more history is **UNKNOWN**; `potential_first_max_session` / `potential_max_valid_sessions` in `data-coverage.csv` say UNKNOWN. A bounded probe needs an applicable Yahoo permission or another permitted route.
* Pre-existing exposure (not introduced here): the owner's `./trendradar refresh --yes-contact-yahoo` command and the original fetcher are themselves automated Yahoo collection. They were not run or changed. The owner should decide whether to keep using them; this is recorded as a risk, not a legal conclusion.

## Other sources checked
Nifty indices historical-data page, AMFI NAV history and the NSE statutory-levies page were named by the mandate. The NSE page fetch **timed out**; no TRI, ETF-NAV or index series was obtained, so there is **no benchmark TRI and no ETF/fund comparison** in this run (`NOT_RUN`). Acquiring them needs a permitted access method per source; none was attempted.

## Vintages and point-in-time status of what is used
| Item | Basis | PIT status |
|---|---|---|
| Daily OHLCV, 262 sessions | provider-adjusted (`auto_adjust=True`) as fetched 2026-11-10 | `RECONSTRUCTED_PRICE_HINDCAST`: adjustments were applied retroactively by the provider; not TRUE_PIT_REPLAY |
| Universe | today's 499 scored survivors of 504 configured | `CURRENT_SURVIVOR_CONDITIONED`; no delisted names, no historical membership |
| Sector tags, Yahoo ratios | current values | **excluded from every historical feature** (not point in time) |
| Corporate actions | not stored (adjusted series only); overnight moves above 35% inside a window are treated as suspected unadjusted actions and excluded | action coverage UNKNOWN |
| News / events / macro | no historical source; local news store is empty and nothing is fetched | not used |

Realised total-return labels may use later adjustment information; features never do (tests poison future data and require identical features).


## Update 19 Nov 2026 — owner direction to download longer history
The owner directed, in writing in this session, that a larger/older history may be downloaded because the project is personal, local-only and never deployed. That reverses the earlier "no new Yahoo request" decision. What is unchanged: **Yahoo's terms still restrict automated collection without its express permission; the owner's direction is not Yahoo's permission, so the residual terms risk is the owner's** and is recorded here (R-FC-02). Conduct of `tools/personal/history_backfill.py`: serial, one request at a time, a 1 s pause between requests, an immediate stop on any 401/403/429/blocked signal, no retries to get round a block, no identity rotation, resumable, output only to `private-data/research/history-max` (never the published generation). A 16-symbol seeded sector-stratified probe came first (1,400–7,750 daily bars each, back to 1996–2002) with no rate-limit signal, then the full universe plus ^NSEI and ^CRSLDX.

Stored per symbol: RAW Open/High/Low/Close, Adj Close, Volume, Dividends, Stock Splits (`auto_adjust=False, actions=True`), gzip CSV, with a manifest (sha256, rows, first/last date, fetch time, yfinance version, request parameters). Returns use the adjusted series (Adj Close / Close applied to raw OHLC = what auto_adjust=True gives); raw close x volume gives the liquidity proxy. ^NSEI and ^CRSLDX are PRICE indices: no total-return index was obtained, so they are never used as a total-return benchmark. Universe = today's scored survivors (CURRENT_SURVIVOR_CONDITIONED): delisted names and historical constituents are absent, which can bias momentum-type results upward. The adjustment is retroactive: evidence grade RECONSTRUCTED_PRICE_HINDCAST, never TRUE_PIT_REPLAY.
