# Net-of-cost breakeven (20 Nov 2026)

Code: `backend/app/forecast/breakeven.py` (tests `test_breakeven.py`), report `tools/personal/breakeven_report.py`, output `private-data/research/v9/breakeven.json`. Costs: `backend/app/forecast/costs.py` (statutory line items; about 22 bps round trip for a large delivery position; the flat per-scrip depository charge adds about 1.5 bps at a Rs 1 lakh position and about 6 bps at Rs 25k).

**Model:** long-only top 20% by score, excess versus the equal-weight universe per 20 sessions = IC x sigma x 1.40 (normal approximation); cost = turnover x round-trip cost; breakeven IC = cost / (sigma x 1.40). Spread and impact are ASSUMPTIONS (no bid/ask data exists). Shorting is not modelled.

**Measured sigma** (cross-sectional SD of 20-session returns, weekly origins 2012-2026, survivors only so likely understated): ALL median 9.3% (p10 7.5%, p90 12.1%); PIT250 median 9.0% (p10 7.3%, p90 11.7%). This replaces the researcher's assumed 8-12%.

**Breakeven gross rank IC (ALL; PIT250 is within 0.001-0.004 of it):**
| Replaced per 20 sessions | +0 bps spread/impact | +20 | +40 | +80 |
|---|---|---|---|---|
| 30% | 0.006 | 0.010 | 0.015 | 0.024 |
| 50% | 0.009 | 0.017 | 0.024 | 0.040 |
| 100% | 0.018 | 0.034 | 0.049 | 0.080 |

**Reading:** at monthly-ish turnover of 30-50% and 20-40 bps of assumed round-trip spread and impact, the signal must clear a gross IC of about 0.010-0.025; the retrospective 0.04-0.07 would clear that if it were real, but it is survivor-conditioned, decayed after 2023 and not validated. At full monthly replacement the hurdle is 0.034-0.050, which absorbs most of any plausible edge. This is a cost hurdle, not a forecast of profit; the acceptance contract still requires a lower confidence bound of net excess above zero at 1.5x turnover and 2x spread and impact.
