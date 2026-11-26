# Remaining point-return candidates: outcome-blind screen · 25 November 2026

**Reference:** TR_LIQ250_BENCHMARK_V2, frozen (`BENCHMARK_V2_FREEZE.json`, `2414b82a…`). The endpoint is the price return from the next regular open to the 20th regular close. The population is the as-of liquid-250 union: 407 exposed origins and 95,927 eligible stock-dates.

**Outcome-blind:** no price, return or label was read. The live confirmation stream stays sealed, the four-arm family stays retired, and the Friday scheduler is untouched.

| Item | Value |
|---|---|
| Script | `tools/personal/candidate_screen_20261125.py` (sha256 `3413435481ea664e`) |
| Command | `backend/.venv312/bin/python tools/personal/candidate_screen_20261125.py` |
| Output | `private-data/research/candidate-screen-20261125/screen.json` (sha256 `ebece45b7bdf633e`) |

The order inputs come from `ORDER_AWARDS_FEASIBILITY_20261125.md`.

## Rules applied

**Cap.** An event policy changes forecasts only on identifiable rows. Its cap is fixed **before outcomes** at **2 pp**:
- about twice the largest published 20-session drift of any held headline tag (v8 W20 ≤ 0.93%);
- also the dossier's own draft bound for issuer content.

5 pp is reported as a generous sensitivity.

**Bound A** (the requested stop rule): the equal-date mean of (cap × changed rows / eligible rows), counting unchanged rows as zero. This is the improvement possible with perfect direction on every changed row.

**Bound B** (expected gain, outcome-blind). Model the forecast error as Laplace with scale b = 8.24 pp, the frozen v2 union median MAE:
- a correct location shift δ improves a row's expected absolute error by |δ| − b(1 − e^(−|δ|/b)) ≈ δ²/(2b);
- the bound reports the **true** conditional shift each covered row would need for the date-balanced gain to reach 0.10 pp.

**Market-wide events.** With no issuer exposure, the only possible policy is a common shift c on every row. The per-event paired loss difference is then about ±c, so the **independent events** needed for 0.10 pp at one-sided 5% / 80% power are ((1.645 + 0.84) · c / 0.10)².

**Continuous signals** are judged on coverage, timeliness and redundancy with the frozen features. A sparse-event ceiling alone is not used for them.

## Candidate table

The statuses keep three things apart: **RETIRED** (tested and closed), **MISSING DATA** (the source is not held) and **UNTESTED** (held and never tested).

| Candidate (family) | Closest predecessor | New information | First usable | How long it could act | Liquid-250 reach (exposed) | Bound A at 2 pp (5 pp) | Bound B: true shift needed | Status |
|---|---|---|---|---|---|---|---|---|
| Own-guidance revisions (company) | Guidance census Gate 0, 23 Nov | Issuer's own old/new range | Filing time | One weekly origin | k = 6 of 400 in the census frame | U = 0.0647 pp (census) | n/a | **RETIRED** (STOP) |
| Binding orders / cancellations ÷ revenue (company) | v8/v8.1 headline tags | Amount, binding status, revenue scaling | Notice time; 89% of amounts only in attachments | 1–5 origins | 180 events, 21 issuers, 32 rows | 0.0007 pp (persist 0.003; 0.008) | n/a | **RETIRED today** (`ORDER_AWARDS_FEASIBILITY`) |
| Promoter purchases (company) | v23 | Insider buying | Disclosure (lag median 3 days) | n/a | 605 episodes | Underpowered by its own gate | n/a | **RETIRED** (v23) |
| **Promoter market sales** (company) | v23 (purchases only) | Insider selling, % of equity | Disclosure time; lag median 3 days, p90 7 | First origin, or 20 sessions | 798 episodes, 190 issuers, 272 independent weeks. 440 rows first-origin (0.46%), 1,972 rows persist (2.05%) | First 0.009 (0.023); persist **0.041** (0.102) | **10.9 pp** on covered rows (persist) | UNTESTED; **fails** |
| **Pledge invocation** (company) | None | Forced sale of pledged promoter shares | Disclosure time | Same | 44 episodes, 17 issuers. 21 / 100 rows | 0.0004 / 0.002 | n/a | UNTESTED; **fails** |
| **Pledge creation** (company) | None | New promoter encumbrance | Disclosure time | Same | 832 episodes, 85 issuers. 521 / 1,959 rows. The holding change is usually reported as 0, so there is no size | 0.011 / **0.041** (0.102) | 11.0 pp | UNTESTED; **fails** |
| **Union** of sales, invocations, creations and orders, overlapping caps added | n/a | n/a | n/a | n/a | First origin: 994 rows (1.03%). Persist: 3,971 rows (4.13%) | First 0.021 (0.053); persist **0.087** (0.217) | **7.2 pp** | **fails** at the justified cap |
| **Net promoter selling, trailing 126 sessions** (continuous) | None | Same disclosures as a state variable | Every origin; lag median 3 days | Continuous | Non-zero on **10.6%** of rows. Missing on 11.4% (the feed is held for store names only; missing, not zero) | n/a (continuous) | **4.3 pp** on non-zero rows. Gain at a correct 1 pp: 0.006 pp; at 2 pp: 0.024 pp | UNTESTED. Timely, and **not redundant** (Spearman with mom63 / mom126 / volume trend / turnover / idiosyncratic vol / rev5 between −0.05 and +0.03), but **cannot reach 0.10 pp** without an implausible 4 pp conditional shift |
| Credit-rating actions (company) | v8 CREDIT_RATING tag, direction words (retired) | Notches and outlook | Notice time | n/a | 5,114 notices; direction in text for only 182 (3.6%) | n/a | n/a | Tag **RETIRED**. Magnitude: **MISSING DATA** (in attachments) |
| Monthly sales / provisional business updates (routine issuer information) | Earnings v15/v18b (FUTILE) | Operating numbers before results | Notice time | Monthly or quarterly | 1,027 sales and 1,557 update notices; numbers in the held text for 43 and 15 | n/a | n/a | **MISSING DATA** (numbers only in unheld attachments) |
| Shareholding-pattern changes (routine) | None | Quarterly holder mix | Filing | Quarterly | 1 held notice; numbers only in XBRL, not held | n/a | n/a | **MISSING DATA** |
| RBI policy decisions (domestic event) | v22 NOT_SUPPORTED (static tags) | OIS-based surprise (held, 152 dates) | Announcement time | 20 sessions | **46 independent events** in the window, each exposing every issued stock (~236) | Common shift: needs ≥ 155 events at c = 0.5 pp, ≥ 618 at 1 pp | n/a | Static exposure **RETIRED**; issuer exposure **MISSING DATA** |
| FOMC decisions (global event) | v14 NOT_SUPPORTED | Fed decision and statement | Statement time | 20 sessions | **23 independent events**, each exposing every stock | Same requirement | n/a | **RETIRED**; exposure **MISSING DATA** |
| FX / commodity × firm exposure (global) | v14, v22; exposure screen 25 Nov | Signed issuer exposure × surprise | n/a | n/a | 32 of 594 issuers have any export wording; no structured net exposure; no FX series | n/a | n/a | **MISSING DATA** |
| ADR / overseas price discovery | v21 FUTILE | Pre-open overseas innovation | 08:45 IST | Gap only | No permissible quote panel | n/a | n/a | **RETIRED** / MISSING |
| Firm option surfaces | v24 India VIX (range) | Name-specific implied move | n/a | n/a | Not held | n/a | n/a | **MISSING DATA** (and a range objective) |
| Analyst revisions (D1) | None (D1 unavailable) | Consensus EPS revision | Snapshot time | Continuous | Not held | n/a | n/a | **MISSING DATA** |
| Index rebalance, procurement near-miss, FDA, VAHAN, weather | None | Various | n/a | n/a | Not held | n/a | n/a | **MISSING DATA** |
| More price features, rank slope, objective/weighting variants, larger ensemble | v12, v19, tilt, four-arm | None | n/a | n/a | n/a | n/a | n/a | **RETIRED** |

## Decision: NO HELD CANDIDATE QUALIFIES. No new experiment is registered.

**Why the held candidates fail:**
- Every candidate with verified held inputs is either retired or misses the bound.
- The untested held mechanisms are promoter sales, pledges, their union and the continuous net-selling state. They have verified, timely, point-in-time inputs and enough independent episodes: 798 sale episodes in 272 independent weeks.
- But their reach caps the attainable gain below 0.10 pp at a justified cap: the union is 0.087 pp even with perfect direction and 20-session persistence.
- Under the expected-gain bound they would need true conditional shifts of 4–11 pp on the rows they touch.
- Everything else is retired or missing data.

**The single external dependency most likely to change this conclusion: point-in-time analyst EPS revision history** (for example I/B/E/S Point-in-Time daily snapshots: analyst or broker pseudonym, issuer, fiscal period, measure, original value and currency, timestamps) for the liquid-250 roster.

**Why this one:**
- It is the only candidate class that is **continuous and broad**: most liquid-250 names are covered by analysts. Bound B then asks for a cross-sectional RMS shift of **1.3 pp across all rows**, rather than 4–11 pp on a few rows.
- The existing price-only ridge gains about 0.035 pp, which implies about 0.76 pp RMS. A new source must therefore add roughly 1 pp RMS of orthogonal, correctly signed location information.
- That is demanding, but not implausible for revision drift.
- Its mechanism (D1) has never been tested.

**Smallest sample to assess it before bulk collection:**
1. **Outcome-blind gate (one year of snapshots, about 250 issuers × 52 weekly cutoffs):**
   - verify coverage, meaning the share of liquid-250 rows with at least two active estimates at the cutoff;
   - verify snapshot timestamps against the 15:30 IST cutoff;
   - measure the share of rows with a non-zero 21-session revision.

   Proceed only if coverage is at least 70% of rows and revisions are non-zero on at least 30%, the reach at which a correct 1.3–2 pp RMS shift could matter.
2. **Outcome gate, only if step 1 passes:** at the frozen benchmark's date-level noise (95% half-width 0.034 pp over 407 dates), resolving 0.10 pp with a half-width of 0.04 pp needs about **300 weekly origins (about 6 years)** of point-in-time history. A shorter purchase cannot settle the question.

**Constraint:** any acquisition is new collection from a licensed vendor and waits on ADR-FC-01 and on the owner's spending decision. Nothing was requested or bought.

This documented finding completes the task. TR_LIQ250_BENCHMARK_V2 stays frozen for any future candidate.
