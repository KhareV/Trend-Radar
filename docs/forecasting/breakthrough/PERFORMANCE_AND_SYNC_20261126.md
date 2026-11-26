# Performance and data sync · 26 Nov 2026 (00:20–01:40 IST, Thursday)

## 1. Data sync (what actually happened)

| Data | Before | After | How |
|---|---|---|---|
| Exchange daily files (NSE bhavcopy, F&O, corporate actions) | to 23 Nov | **to 25 Nov** (24 Nov holiday) | `range_iv_shadow.ensure_files`, the official NSE archive |
| NSE delivery data | to 20 Nov | **OK** (current) | `refresh_all.py` mto step |
| NSE announcements | 21 Nov | **OK** (current) | announcements step |
| Earnings filings | stale (2025-04) | **OK** | earnings step |
| Yahoo price scan (the app's v1 rankings) | scan of 21 Nov | **unchanged: not published** | Scan ran but scored only 365/504 stocks. **Cause:** at 00:20 IST Yahoo held a 25 Nov row with volume but **no close price**. The frozen v1 volume signal drops missing closes but not volumes, so the two series misaligned (134 pandas IndexingErrors); the 365 "scored" rows were also computed on misaligned data. The safety rule (< 95% scored → keep the old generation) correctly refused to publish |
| Yahoo research history (`history-max`) | to 20 Nov | **not refreshed (deliberately)** | Same missing 25 Nov closes; refreshing now would store NaN closes. Still missing at ~01:30 IST |
| Stock-page context | — | rebuilt (as of 20 Nov, limited by the history) | `stock_context.py` |
| Forward journals (DIST_RISK_v1, RANGE_IV_v1, STACK_FWD_v1, REV_FWD_v1) | — | **untouched** | The journal step was skipped on purpose: a Thursday run would write midweek records |

**The app** was stopped for the scan and restarted: healthy, still showing the 21 Nov scan.

**Friday risk found by this run:** if Yahoo is similarly late at Friday 18:30 IST, the automatic refresh will record prices FAILED and DIST_RISK_v1 will not issue at 18:30. STACK_FWD and REV_FWD would refuse with STALE_INPUTS. This is fail-safe: nothing wrong is written. The remedy is a manual `./trendradar refresh --yes-contact-yahoo` later inside the window (latest start Mon 06:30 IST); the 20 Nov issue was itself made on Saturday. No frozen code was changed.

## 2. Performance: what can honestly be said today

**Forward (prospective) records:** none has matured. The earliest exit is about 18 Dec 2026. DIST_RISK_v1 outcomes are sealed until its confirmation date by contract. So **no live accuracy figure exists yet**, for any study.

**Historical, on 407 exposed weekly dates (2019–2026), already measured:**

| What | Result | Plain meaning |
|---|---|---|
| Point forecast of a stock's 20-session return | Typical miss **8.24 pp** with the simple historical median; no model beats it by the 0.10 pp target (best +0.003) | Nobody, us included, predicts a single stock's month return precisely |
| Ranking stocks against each other | STACK rank IC **0.052** (exploratory; qualified: labels non-point-in-time) | Slightly better than chance: the top of the list beats the bottom on average, with a lot of noise |
| Price ranges | Option-implied ranges beat volatility-based ranges by ~1% pinball on F&O names | Real but modest skill at saying how far a stock might move |
| Probability a stock goes up | No skill | — |

## 3. New-data analysis: the first never-exposed date (origin 26 Oct 2026)

The 26 Oct weekly origin (entry 27 Oct open → exit 25 Nov close; holidays 10 and 24 Nov) matured with tonight's exchange file. No study had touched it.

**Method:**
- The STACK model was rebuilt **as it could have been on 26 Oct**: data cut at 26 Oct, and ridge + GBT refitted on rows matured by then.
- It was scored with the registered target on all 240 roster names (`tools/personal/fresh_origin_check_20261126.py`).

| Measure | Value |
|---|---|
| Market over the window | Median stock **+9.2%**, mean +7.6%, 76% of stocks up; cross-sectional SD 11.5 pp |
| STACK rank IC | **−0.065** (ridge +0.062, GBT −0.075) |
| 12-1 momentum rank IC | **−0.146** (past losers led the rally) |
| STACK top-20 vs average | −3.0 pp |
| STACK bottom-20 vs average | −5.6 pp |
| STACK typical miss | 9.5 pp (zero forecast 11.6 pp: STACK's positive drift helped in a rally) |

**Reading:**
- **One date is not evidence.** The standard error of one date's rank IC is about ±0.065. A −0.065 date is about 1.8 standard errors below the historical mean of +0.052, which is unremarkable over hundreds of dates (the historical IC series has many negative weeks).
- **The momentum crash explains most of it.** The month was a broad rally led by past losers: momentum −0.15. STACK, which leans partly on momentum, lost less. The ridge component, more diversified, was positive.
- **No conclusion or change** follows from this, by design. The registered evidence comes from STACK_FWD_v1, REV_FWD_v1, RANGE_IV_v1 and DIST_RISK_v1 as their weeks mature.

## 4. Friday 27 Nov (updated)

1. **18:30 IST, automatic refresh.**
   - Afterwards check `backend/.venv312/bin/python tools/personal/schedule_install.py status`, `backend/.venv312/bin/python tools/personal/shadow_run.py ops` and `./trendradar status`.
   - **If prices FAILED** (e.g. Yahoo closes missing), rerun `./trendradar refresh --yes-contact-yahoo` later (Friday night or Saturday). Latest start Mon 06:30 IST.
2. Then `range_iv_shadow.py emit`, `score`, `status`.
3. Then `stack_fwd.py emit`, `status`.
4. Then `rev_fwd.py emit`, `status`.

All of these run before Mon 30 Nov 09:15 IST. A STALE_INPUTS refusal means step 1 or 2 isn't complete yet.
