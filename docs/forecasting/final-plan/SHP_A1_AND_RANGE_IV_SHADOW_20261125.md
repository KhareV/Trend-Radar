# Quarterly ownership (SHP_A1) and the implied-volatility range shadow (RANGE_IV_v1) · 25 November 2026

## 1. RANGE_IV_v1: a forward-only research shadow, started

**Owner approval:** 25 Nov, after OPT_A1.

**Registration**, frozen before the first record: `docs/forecasting/preregistration-range-iv-v1.json` (body sha256 **`9c5a1080…`**, file `dbd0e44a…`).

| Item | Rule |
|---|---|
| Population | F&O stocks with a computable ATM implied volatility and an EWMA scale |
| Candidate | Q = IV·√(20/252) × frozen residual quantiles **z_iv = [−1.539, −0.536, 0.057, 0.647, 1.571]** |
| Comparator | The EWMA-scaled range with **z_ew = [−1.761, −0.597, 0.063, 0.718, 1.816]** |
| Quantile source | Both sets of quantiles come from 123,388 matured historical stock-dates (2012–2026) and are **fixed** for the evaluation |
| Counted origins | The last regular session of each ISO week, written before the next 09:15 IST open; LATE and midweek records are kept but never counted |
| Evaluation | **Once**, after 52 counted weeks (not before 2027-11-26): relative pinball gain, 97.5% lower bound > 0.5%, plus calibration |

**Tool:** `tools/personal/range_iv_shadow.py` (`dc883779…`), with `emit`, `score` and counts-only `status`.
- It fetches any missing NSE CM, F&O and PR files with the ADR-FC-01 (c) conduct.
- It writes its own hash-chained journal in `private-data/research/range-iv-shadow/`.
- It never reads or writes DIST_RISK_v1.

**First record:** a **pilot** for origin 2026-11-23 (24 Nov is a holiday).
- 215 stocks, entry 2026-11-25, exit 2026-12-22, grade PILOT_MIDWEEK, so not counted.
- Journal `24b0f8cf…`.

**Not done:** adding the shadow to the Friday refresh as a non-blocking step. The edit to `tools/personal/refresh_all.py` was **denied by permission**, so the pipeline is unchanged. Until the owner allows that edit, run these after each Friday's close (before Monday 09:15 IST):
1. `backend/.venv312/bin/python tools/personal/range_iv_shadow.py emit`
2. `backend/.venv312/bin/python tools/personal/range_iv_shadow.py score`

## 2. SHP_A1: quarterly ownership as a ranking input

**Data:** NSE quarterly shareholding patterns, collected with the same conduct (`tools/personal/nse_shp_sync.py`, `b189f213…`).
- **Scope:** 643 symbols (every identity issued in the liquid-250 benchmark from 2021-06), with 10,777 filings from Sep 2021 to Sep 2026 and broadcast timestamps.
- **Parsing:** each filing's XBRL is parsed into category percentages: promoter, FPI, mutual funds, domestic institutions.
- **Defect found and repaired:** filings before 2025 use an earlier taxonomy (contexts `…I`, values in percent; `MutualFundsOrUti`). The first pass read only the 2025+ taxonomy, so 7,520 filings were empty and coverage was 24%.
  - That first run is **superseded** and kept in `shp-a1/superseded-run1-parse-defect/`; it is not a result.
  - The parser now reads both taxonomies and keeps the raw XML. 10,651 filings parse (121 absent at source, 5 unparsable).

**Protocol:** frozen before any filing was parsed. `shp-a1/protocol.json`, body **`2157aae7…`** (file `afe398a5…`). The script is `tools/personal/shp_a1.py` (`bdbd7d1f…`).
- **Features**, as of each origin, using only filings broadcast by 15:30 IST: FPI %, MF %, DII %, promoter %, their quarter-on-quarter changes, and the filing's age.
- **Model:** the OPT_A1 design plus this family, walk-forward.
- **Evaluation:** 251 origins, 2022-01-03 to 2026-10-19.

**Coverage on evaluation rows:** MF 96%, promoter 94%, FPI and DII 80%, quarterly changes 75–95%.

**Results** (outputs: features `ac8718b5…`, predictions `e7f53cd7…`, results `e2d43a1e…`):

| | Mean daily IC [95%] |
|---|---|
| STACK_OPT (comparator) | 0.0327 [0.007, 0.062] |
| STACK_SHP | 0.0298 [−0.001, 0.059] |
| **Gain (primary)** | **−0.0029 [−0.015, +0.003]**, p 0.75 |
| Gain on rows with a filing | −0.0033 [−0.017, +0.004] |
| Univariate IC: ΔFPI / ΔMF / ΔDII / Δpromoter | +0.003 / +0.002 / −0.006 / −0.001 (all intervals include 0) |
| Top-20 net gain | −0.09 pp [−0.43, +0.07] |

**Decision: recorded as tested; no registration.** Quarterly ownership levels and changes carry no measurable 20-session ranking information on this population, even in their own univariate correlations.

## 3. Where the data search now stands

| Source | Status |
|---|---|
| Options / futures (F&O bhavcopy) | Collected; no ranking gain; **range gain +1.1%** → RANGE_IV_v1 shadow started |
| Exchange corporate actions (PR `Bc`) | Collected; available for label repair and dividend-inclusive returns |
| Market cap / issuance (PR `MCAP`) | Collected; only from 2024-02 |
| Quarterly ownership | Collected; **no gain** |
| Mutual-fund monthly portfolios (AMFI / AMCs) | Not collected; per-AMC Excel files. Overlaps with quarterly MF ownership, which showed no signal |
| Analyst revisions | Licensed; not collected (owner's spend decision) |
| Bulk/block deals, NSDL FPI flows, GDELT news | Low expected value (sparse, market-level, or tag-like); not collected |

**What the evidence says:**
- Every dense, independent, timestamped source we could obtain without cost has been tested.
- **The only source that improved a forecast is option-implied volatility, for the range**, and that is now running forward.
- Ranking skill stays at about 0.03–0.05 regardless of input.
