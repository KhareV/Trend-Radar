# Binding order awards and cancellations scaled by revenue: outcome-blind feasibility · 25 November 2026

**Scope:**
- **Target:** TR_LIQ250_BENCHMARK_V2 (frozen). Next regular open to the 20th regular close; price return; the as-of liquid-250 union; 407 exposed weekly origins.
- **Outcome-blind:** no price, return or label was read.
- **Inputs:** held exchange announcement metadata (category, one-line text, announcement and dissemination times), as-filed quarterly sales with publication times, and the frozen issuance.
- **Not touched:** the live confirmation stream (sealed), the Friday scheduler, the frozen benchmark, the four-arm family (retired).

| Item | Value |
|---|---|
| Script | `tools/personal/order_feasibility_20261125.py` (sha256 `3bb61f9532c56ad1`) |
| Command | `backend/.venv312/bin/python tools/personal/order_feasibility_20261125.py` |
| Output | `private-data/research/order-feasibility-20261125/feasibility.json` (sha256 `1fc46f5e9e65b0a0`) |

## 1. Predecessors

**What was tested before:**
- **v8 / v8.1, the announcement studies** (`preregistration-long-v8.json`, sha `9b0a5df8…`; verdict NOT_SUPPORTED; v8.1 re-run under the corrected publication-time rule). They used order information only as **headline tags**:
  - the group ACQ_AGREEMENT, which puts the exchange categories "Awarding of orders/contracts" and "Bagging/Receiving of orders/contracts" in one group with acquisitions, agreements and schemes;
  - the word list POS_LEXICON (stems: bagging, awarded, new order, order win).
- These tags entered as:
  - event-window abnormal returns (W1, W5, W20; ACQ_AGREEMENT W20 +0.83%, POS_LEXICON W20 +0.93%; Holm p 1.0);
  - a count feature (`pos21`) in a cross-sectional **rank** model (+0.003–0.004 RankIC, not significant).

**Proposed but never run:**
- the graph and ensemble mandate (23 Nov): "binding order net of cancellations over trailing sales";
- the decision dossier's increment: "a separately measurable contractual cash-flow change".

**Never tested:** amount, binding status, attribution, cancellation netting, revenue scaling, or a **point-return MAE** target. The quantitative hypothesis is **not closed** by a predecessor on comparable data, so the study proceeded.

## 2. Records traced before counting

**Rule ORDER_Q0**, fixed in the script before any count. A tagged record is scorable only if it is:
- **binding:** an order, work order, purchase order, letter of award or contract won, received, signed or secured. Never a letter of intent, L1 or lowest-bidder status, MoU or bid.
- **an explicit INR amount:** a foreign-currency amount without the issuer's own INR figure is unknown, because no dated FX series is held.
- **attributable:** a consortium or JV award only when the company's own share is stated. A subsidiary's award counts against consolidated revenue.
- **not a repeat:** the same issuer and amount within 30 days is one event.
- **scaled by the trailing four as-filed quarterly sales** published before availability (consolidated where four quarters exist).

**Timing:**
- Availability is the later of the announcement and dissemination time, IST.
- The first eligible origin is the first frozen weekly origin whose 15:30 IST cutoff falls at or after availability.

| Kind | Issuer, publication / dissemination (IST) | First eligible origin | Held text (abridged) | Binding? | Amount for this issuer | Currency, duration | Revenue known at the cutoff | Disposition |
|---|---|---|---|---|---|---|---|---|
| Binding award, scored | AFCONS, 31-Jul-2026 20:57:46 / 20:57:47 (after close) | 2026-08-03 | "…new order of Rs. 900 cr secured by the Company … normal course of business" | Yes ("secured") | ₹900 cr | INR; duration not stated | ₹11,948 cr, consolidated, quarters to 2026-03-31 | **Scored**, z = +0.075 |
| Large award, scored | AFCONS, 09-Jun-2026 17:37:17 / 17:37:19 | 2026-06-15 | "…awarded landmark Breakwater Project for Vadhvan Port. The project award value is Rs 5301 crores" | Yes | ₹5,301 cr | INR | ₹11,948 cr | **Scored**, z = +0.444 |
| Subsidiary award | AIAENG, 07-Oct-2025 12:44:45 | Next origin | "Vega Industries Chile SpA, a Wholly-Owned Step-Down Subsidiary … has received an order of USD 32.90 Mn (Approx. INR 291 Crores)" | Yes | ₹291 cr (the issuer's own conversion), against consolidated revenue | USD, converted by the issuer | Consolidated TTM | **Scored**, subsidiary flagged |
| Letter of intent / L1 | AFCONS, 21-Jul-2025 17:52:23 | n/a | "…Company being declared Lowest Bidder by … HZ Infrastructure Ltd" | **No** (lowest bidder) | n/a | n/a | n/a | **Declined: not binding** (the category tag caught it) |
| Repeat announcement | BHARATFORG, two records (seq 106414279, 106414340) | Same | Same award, same amount | n/a | Counted once | n/a | n/a | **One economic event**, two records |
| Amendment | NEWGEN, 15-May-2025 | n/a | "…revised Disclosure of material event … with reference to our earlier disclosure dated 12th May 2025" | n/a | n/a | n/a | n/a | Kept distinguishable; not an additional award |
| **The tag catches it, the rule rightly declines** | AARTIIND, 29-Apr-2021 10:22:56 / 10:23:08 | 2021-05-03 | Press release "**Awarded Gold EcoVadis Medal**" | Not an order | n/a | n/a | n/a | **Declined: not an order.** POS_LEXICON ("awarded") counted it |
| Category tag, amount undisclosed in the held text | AARTIIND, 12-Mar-2026 15:31:03 / 15:31:04 | 2026-03-16 | "…has informed the Exchange about Bagging/Receiving of orders/contracts" (amount only in the attached PDF, which is not held; XBRL flag true but not held) | Unknown | **Unknown** | Unknown | n/a | **Declined: no order content in the held text** |
| Awarder, not recipient | NBCC, 11-Mar-2021 14:53:01 / 14:53:06 | 2021-03-15 | "…NBCC (India) Limited **has awarded work**…" (an outflow to a contractor) | n/a | n/a | n/a | n/a | Declined. The script's reason was "consortium share unknown"; the substantive reason is that NBCC is the awarder. Recorded as a rule refinement |
| Cancellation | ADANIENT, 13-Jul-2010 | n/a | "…contract with the earlier Registrars … stands terminated" | n/a | n/a | n/a | n/a | Declined (not an order). **No genuine order cancellation exists in the held texts** |

Undisclosed amounts are always treated as unknown, never as zero.

## 3. Feasible reach (exposed window; no returns read)

| Quantity | Value |
|---|---|
| Tagged records (category, word list or cancellation wording) with first eligible origin in the 407 exposed origins | 1,411 (category 768, word list 628, cancellation wording 15) |
| Exchange category "Bagging/Receiving of orders/contracts" in the held store | Only from 2024 (79 in 2024, 358 in 2025, 364 in 2026 records) |
| **Tagged records with usable numbers** | **184 of 1,411 (13.0%)** |
| Declined: no order content in the held text (amount only in the unheld attachment) | 585 |
| Declined: amount undisclosed | 258 |
| Declined: not binding (no award verb) | 221 |
| Declined: not binding (LoI, L1, MoU) | 3 |
| Declined: not an order | 141 |
| Declined: revenue unknown at the cutoff | 15 |
| Declined: consortium share unknown | 2 |
| Declined: foreign currency | 2 |
| Economic events (once each) | **180** (176 single-record, 4 double-record) |
| Cancellation events | **0** |
| Unique issuers | **21**. KEC 78 and KPIL 48 make up 70% of events, then NCC 17, CEMPRO 5, NBCC 5 |
| Distinct event dates | 174 |
| Events whose issuer is an issued benchmark row at the first eligible origin | **32** |
| Scaled size \|z\| | median 0.082; 90th percentile 0.197; max 1.27 |
| Stock-origins per event under the 20-session persistence variant | 0 for 165 events, 5 for 36 |

**Fraction of the full liquid-250 benchmark the policy could change** (95,927 issued stock-dates on 407 origins):
- **First-origin policy:** 32 stock-origins = **0.033%** of rows. The equal-date mean share is 0.034%; the largest single date is 0.44%.
- **Persistence variant** (every origin within 20 sessions): 149 stock-origins = 0.16%.

## 4. Stop rule

The candidate only moves forecasts on covered rows, by at most a cap fixed **before outcomes**:
- **2.0 pp:** about twice the 20-session drift of the very same headline tags published in v8 (+0.83% / +0.93%). It also equals the dossier's own draft bound for an issuer-content adjustment.
- **5.0 pp:** a generous sensitivity.

**Upper bound on the date-balanced MAE improvement, with perfect direction** = equal-date mean of (cap × changed rows / eligible rows), counting unchanged rows as zero:

| Policy | Cap 2 pp | Cap 5 pp | Cap needed to reach 0.10 pp |
|---|---|---|---|
| ORDER_Q0, first eligible origin | **0.0007 pp** | 0.0017 pp | n/a |
| ORDER_Q0, persisting 20 sessions | 0.0031 pp | 0.0078 pp | n/a |
| Ceiling: every held tagged order record had a usable amount (first origin) | 0.0082 pp | 0.0205 pp | 24.4 pp |
| Ceiling, persisting 20 sessions | 0.0264 pp | 0.0661 pp | 7.6 pp |

**Every bound is below 0.10 pp.** That includes the ceiling where the unheld attachments supplied every amount. **The broad weekly claim is closed.**

## 5. Decision: STOP (broad weekly point-return claim)

**Failed condition: the stop-rule bound.** Even with perfect direction, the cap and the coverage cannot reach 0.10 pp. The first-origin bound is 0.0007 pp at 2 pp; the most generous ceiling is 0.066 pp at 5 pp with every amount known.

**Contributing findings:**
- **Provenance:** for 89% of category records the amount exists only in the unheld PDF attachment or XBRL. Fetching them would be new collection under ADR-FC-01, and the ceiling shows it cannot change the decision.
- **Concentration:** two issuers supply 70% of the usable events.
- **Cancellations:** none are held at all.

**No protocol is drafted.** The comparison of numeric content against the headline tag and the frozen baseline is not justified for the broad endpoint.

**An event-only question** would need its own population, comparator and practical margin. It is not part of this decision, for example the 180 events, their own matched comparator, and an event-level margin. It would be outcome-exposed on these years and would need a fresh period.

The four-arm family stays retired. TR_LIQ250_BENCHMARK_V2 stays frozen for the next distinct candidate. The live confirmation stream stays sealed.
