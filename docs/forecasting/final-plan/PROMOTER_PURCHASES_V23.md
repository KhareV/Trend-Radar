# Promoter open-market purchases (v23): inventory, power gate, decision (23 Nov 2026)

Status: **UNDERPOWERED under the registered gate; the study stopped BEFORE any model was fitted to real event outcomes; no event return was read.** Registration `preregistration-long-v23-promoter-purchases.json` (hash `df197fc7...`). Code `tools/personal/nse_pit_sync.py`, `tools/personal/insider_events.py` (`inventory`, `power`; the `study` stage refuses to run unless `power.json` says the gate passed). Data and outputs in `private-data/research/news/nse-pit/` (98,111 raw disclosure records for the 499 securities, 492 requests, honest User-Agent, 3.2 s apart, no refusal; one transient network drop retried; `inventory.json`, `power.json`). Sales and pledges remain separate future hypotheses and were not touched.

## 1. Permitted data, inventoried first (counts only)
| | |
|---|---|
| securities with any record / requested | 403 / 499 |
| disclosure records | 98,111 |
| excluded: not a market purchase / not promoter or promoter group / not equity shares / zero quantity or value | 91,260 / 3,129 / 68 / 4 |
| qualifying disclosures (promoter or promoter-group market purchase, annexure 7(2)) | 3,650 |
| groups after duplicates (19 exact duplicates) and amendments (272 later filings of the same acquirer, period and mode: never used) | 3,359 |
| absorbed into an existing 60-session episode of the same issuer | 2,754 |
| **independent issuer-episodes (events)** | **605** |
| distinct issuers / issuer-weeks / calendar weeks with an event | 182 / 605 / 224 |
| events per calendar week: mean / maximum; share of events in a week with another event | 2.7 / 18; **86.3%** |
| concentration: top issuer / top 5 / top 10 / HHI | 2.1% / 9.9% / 17.5% / 0.009 (median 2 events per issuer, maximum 13) |
| overlap of 20-session outcomes | same issuer: none by construction (episodes start at least 60 sessions apart); across issuers: 86% of events share their origin week with another event, so the market-wide move of a week is shared |
| by year of the event origin | 2019: 137; 2020: 157; 2021: 82; 2022: 72; 2023: 50; 2024: 47; 2025: 38; 2026 (to Oct): 22 (**49% in 2019-2020**, the pandemic-crash buying wave) |
| broadcast after 15:30 IST (so usable only at the next session's close) | 68% |
| purchase size, days of normal volume: median / 75th / 90th percentile | 0.11 / 0.44 / 1.84 |
| events with a baseline forecast at their origin (the saved replay forecast) | 530 of 605 (75 stocks were not eligible/forecast at their origin); with an outcome: all 530 |
Heavy repeat buying is the reason for the collapse from 3,359 groups to 605 episodes: a promoter group buys on many days and files each time.

## 2. Power for the actual primary metric (placebo outcomes; no event outcome read)
Metric: the paired reduction in absolute return error against the frozen baseline (replay v18b model without earnings) on event stock-dates, pp of the 20-session simple return; content comparator = baseline plus the median event residual (knows a disclosure occurred, lacks its size); candidate = baseline plus the least-absolute-deviations fit of the residual on ln(1 + days of volume) from prior matured events (warm-up 40 events). Minimum worthwhile improvement fixed in advance: **0.15 pp** (a true expected-return shift of about 2 pp). Simulation: for each real event the "actual" is the realised return of a random non-event stock of the same origin and traded-value decile (so each week's market-wide move is preserved) plus a true effect; the exact estimator, the exact decision rule and a moving-block bootstrap over 4-week calendar blocks (dependence across issuer and time); 300 replications per registered scenario (100 for the shift scan), 1,000 resamples each.
| scenario | what the simulation shows |
|---|---|
| S1: constant +2.0 pp true shift | the average paired gain is 0.151 pp, but its sampling standard deviation is 0.101 pp: the primary condition (gain >= 0.15 pp AND a one-sided 95% lower bound above zero) is met in **5.7%** of replications (needed: 70%) |
| S2: shift 2.0 + 2.0 per standard deviation of size | the content condition (candidate beats the knows-it-occurred comparator, lower bound above zero) is met in **29.7%** (needed: 50%); the full rule in 12.3% |
| S3: no true effect | the full rule is met in 0.0% (needed: at most 10%): the test does not over-reject |
| constant shift scan, power of the primary condition | 0.5 pp: 0%; 1.0: 0%; 1.5: 0%; 2.0: 6%; 2.5: 16%; 3.0: 40%; **4.0: 82%**; 5.0: 99% |
**Registered gate: FAILED. Result: UNDERPOWERED.** What the study could detect: a constant expected-return shift of about **4 pp** over 20 sessions (80% power), about twice the shift that would be worth acting on; the sampling error of the paired gain is about 0.10 pp, as large as the margin. The reasons are structural, not a matter of effort: the MAE gain from correcting a forecast by delta is second order (about delta squared over 28 pp for these errors), so a 2 pp shift is worth only 0.15 pp of MAE; 605 events share only 224 calendar weeks (86% in a week with another event), and half of them fall in 2019-2020, so the effective number of independent clusters is far below 605.
**Decision.** No model was fitted to real event outcomes; no error was computed on the purchase-event stocks or on all stocks the website forecasts, because the registered rule forbids it when underpowered (for scale: the 530 scored events are 0.33% of the roughly 159,000 stock-dates the website forecasts, so even a gain on the event subset equal to the margin would change the all-stocks error by about 0.0005 pp). The claim is closed as UNTESTABLE at this size, not as false. What would change it: roughly 4 times as many independent events for the same effect (the promoter-purchase flow is now about 40-60 episodes a year, so waiting is not a route); pooling other acquirer categories, which is a different hypothesis that would need its own registration; or a rank/event-study design whose metric is not the second-order absolute-error gain (also a different registration). The weekly prospective stream continues unchanged; sales and pledges stay as separate future hypotheses; the buy/hold band stays first in the execution-cost queue.
