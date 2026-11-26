# Remaining leads: outcome-blind feasibility · 25 Nov 2026 (evening)

**Ground rules:**
- Bounded probes only, with honest user agent and pacing; probes stop on refusal. Raw responses and their manifest are in `private-data/research/source-probes-20261125/` (43 MB).
- Nothing was purchased, no vendor was contacted, no closed family was reopened, and no outcome was read except in the one registered exploratory run (SLB_FEE_A1).

**Planning numbers** (TR_LIQ250_BENCHMARK_V2):
- **Point target (+0.10 pp MAE):** a correctly signed shift δ on a share q of rows gains about q·δ²/(2b), with b = 8.24. So δ ≈ √(1.65/q).
- **Ranking target (+0.010 IC):** a flag on a share q with mean shift δ needs δ ≈ 0.010 × 9.4 / √(q(1−q)).

These are concentrated-effect requirements. They replace the universal "IC 0.20" shorthand for this purpose.

| Lead | Genuinely new vs crosswalk? | Rights / access | Timestamps | Reach (liquid-250 rows) | Feasible effect | Verdict |
|---|---|---|---|---|---|---|
| **(a) SLB lending fee** (level, spike, tenor-normalised) | Yes: price of borrowing, not the quantity outstanding (SLB_A1) | NSE public archive (ADR-FC-01 (c)); 814 files held | EOD file of the session before the origin | Fee observed on 20.4% of rows; ≥ 10% a year on 3.5% (345 issuers, 2,238 issuer-months); spikes ≥ 3× on 2.2% | Point: δ 6.9 pp on fees ≥ 10%, implausible. Ranking: δ 0.5 pp, plausible (shorting-premium literature) | **Feasibility passed → SLB_FEE_A1 registered and run once: FUTILE** (below) |
| **(b) Procurement awards** (CPPP / GeM) | Weakly. Material orders already reach the exchange within 24 h (LODR Reg 30); the order-award family is bounded at 0.066 pp even with every amount known | GeM robots.txt allows crawling. CPPP result URLs return 404, and award pages are behind CAPTCHA | Portal publication is not earlier than the exchange disclosure for material orders (no verified case) | Liquid-250 government suppliers only; defence awards are not on these portals | Below the existing 0.066 pp bound | **STOP**: no earlier public time and no new information versus the bounded order-award family |
| **(c) Power generation by plant** (CEA/NPP daily generation report) | Yes, but sector-specific | NPP reports page reachable. Daily reports listed from **2017-09-01 to 2026-11-23** (next-day publication). Grid-India report host unreachable | Next-day provisional reports; a revision policy (monthly final) exists but was not verified | About 8–10 generator issuers, ≈ 3–4% of rows; regulated cost-plus owners (NTPC, NHPC) have a weak volume-to-earnings link | Point: δ ≈ 7 pp, implausible. Ranking: δ ≈ 0.5 pp, but only *within* power names, with about 9 issuers | **PARKED as a sector-specialist study**. Reports load through page JavaScript, so the bulk route is unresolved; the plant-to-owner mapping by date is not built. Not justified for the benchmark objective |
| **(d) Trade statistics** (DGCI&S / Tradestat) | Partly: product and country export flows | Tradestat reachable; robots.txt allows everything; query forms | **No first-release vintage archive**: the databank shows current revised values. Monthly quick estimates come by press release about 2 weeks after month end | Needs a dated firm export-exposure history, which is **not held** | Mostly macro/sector timing, the closed common-timing route | **BLOCKED**: no vintage-correct series and no historical firm exposure |
| **(e) GDELT news / events** | Partly: third-party media coverage, beyond exchange filings (tested NOT_SUPPORTED) | **Open**: "unlimited and unrestricted use … without fee"; redistribution with citation | 15-minute batch time (`DATE`), usable as first-seen time | Sample of eight 15-minute files (10:30 IST, 2019–2026): **1–15 articles per file** name a liquid-250 company by exact normalised name (293 of 383 roster symbols have a store name); no duplicate URLs within a file; coverage concentrated on mega caps | Ranking: needs δ ≈ 0.4–0.6 pp on covered rows. The literature puts news effects mostly at horizons shorter than 20 sessions | **FEASIBLE IN PRINCIPLE, NOT RUN.** The full history (2019–2026) is about **1.2 TB** of transfer, stream-filtered (so storage stays small, but it takes days) |

## (a) SLB_FEE_A1, registered and run once (EXPLORATORY_HISTORICAL)

- **Protocol:** `slb-fee-a1/protocol.json`, sha `a8f319ee…`. It was frozen after the outcome-blind feasibility file (`slb-fee-feasibility-20261125/rows.csv.gz`, hash recorded in the protocol) and before any label was read.
- **Design:**
  - **Comparator:** OPT rank average on identical rows.
  - **Primary FEE_LEVEL:** −0.20 × centred fee rank on fee-observed rows.
  - **Secondary FEE_STRESS:** −0.20 × centred flag for fees ≥ 10% a year.
  - Rows without a fee keep the comparator rank (full-population fallback). Holm over 2. v11 decision rule. 407 exposed origins (400 active).

| Variant | IC gain | 95% CI | One-sided upper | Holm p | Positive origins | Top-20 change | Decision |
|---|---|---|---|---|---|---|---|
| FEE_LEVEL | −0.0001 | [−0.0015, +0.0008] | 0.0007 | 0.61 | 49.9% | −0.05 pp | **FUTILE** |
| FEE_STRESS | +0.0006 | [−0.0015, +0.0020] | 0.0017 | 0.61 | 53.3% | +0.02 pp | **FUTILE** |

**Descriptive:** the univariate −fee IC on fee-observed rows is **+0.029** [0.004, 0.054]. High-fee stocks do underperform, but the options comparator already carries it: the fee correlates −0.13 with the futures basis and −0.17 with the parity spread, and +0.42 with implied volatility.

**Limitation:** the fixed 0.20-weight overlay on a fifth of rows can move rankings only a little. A different weight would be a different study, and none was run (no tuning).

## Other leads (no action taken)

- **Analyst revisions:** only an existing institutional entitlement or an authorised vendor sample. None is held, and nothing was requested.
- **Rating direction:** reopen only with a new protocol whose direction annotations are verified independently on a hand-read sample. The six identified adverse labels are not treated as complete or correct.

## Next dependencies

| Lead | Next step | Needs |
|---|---|---|
| (e) GDELT | A one-month stream-filtered pilot (≈ 13 GB transfer, only matched rows kept) to measure per-issuer daily coverage and hand-check name-match precision | Owner OK for sustained bandwidth (free, open terms) |
| (c) Power | Resolve the NPP report endpoint and build a dated plant-to-owner table | Only if a power-sector specialist study is wanted |
| (d) Trade | A vintage source (dated press-release archive) and a firm exposure history | Neither is held |
| (b) Procurement, (a) SLB | None | Closed as above |
