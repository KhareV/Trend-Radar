# GDELT preflight · 25 Nov 2026 (outcome-blind; decision **STOP**)

**Question:** can third-party news from the GDELT Global Knowledge Graph (GKG) give a company-specific, timely and novel signal for the liquid-250 benchmark, with enough reach and independent events to justify a scored exploratory study?

**Answer from the frozen gates:** no. Precision, reach and concentration all fail. The data are open and well timestamped, but the company matches are dominated by parent/subsidiary name collisions, passing mentions and syndicated market wraps.

## Access route checked first

| Route | Evidence | Status |
|---|---|---|
| BigQuery `gdelt-bq.gdeltv2.gkg_partitioned` | GDELT blog (fetched 25 Nov, raw saved): partitioned tables, `_PARTITIONTIME` pruning, a 15-day example scanning ~15 GB. Google's sandbox page (fetched 25 Nov): no credit card or billing account, 1 TiB processed per month, 10 GiB lifetime storage, 60-day expiry | **Not queried**: no `bq`/`gcloud` client and no authorised Google account on this Mac, so no dry run was possible and none was faked. Reproducible SQL for the owner: `gdelt_bq_preflight.sql` (sha `9d976ad3…`; schema query + one partition-pruned five-column day). Planning estimate from the sample: ~0.06 GB per day, ~20 GB per year, ~0.16 TB for 2019–2026 for the five columns |
| Direct archive (`data.gdeltproject.org/gdeltv2/…gkg.csv.zip`) | Open terms: "unlimited and unrestricted use … without fee"; redistribution with citation | **Used for a small stratified sample**: 127 of 128 frozen files (one translation file 404), 988 MB, manifest with SHA-256 per file |

## Protocol and sample

- **Protocol:** `research/gdelt-preflight-20261125/protocol.json`, sha `52156c1d…`, frozen before any file was fetched.
- **Amendment 1** (`405cbf7d…`): recorded before any analysis. The 600 MB cap, applied in chronological order, had stopped at 2023, so the cap was raised to 1,000 MB to complete the **same** file list. No design, definition or gate changed.
- **Sample:** 2019–2026, the second Wednesday of March and of September, 4 times of day (07:00, 10:30, 14:45 and 21:30 IST), English and translated feeds. 267,701 GKG records.
- **Earlier pilot:** the eight 10:30 IST files from earlier in the day informed the design and are excluded.

**Definitions (frozen):**
- **Aliases:** store name, current exchange name, and names seen in the dated SLB files. Normalised; aliases mapping to more than one symbol are dropped. Today's names are not taken as proof of earlier use.
- **Match:** exact organisation-name match, valid only when the issuer was in the liquid-250 roster at the latest origin on or before the article date.
- **Event time:** the GKG batch time, i.e. when GDELT first saw the article. Publisher timestamps are not in GKG, which is a recorded gap. A feature may only use articles before the origin's 15:30 IST cutoff.
- **Precision proxy:** the page title or URL names the issuer.
- **Recall proxy:** a title naming the issuer leads to an organisation match.
- **Dedup:** canonical URL, plus story clusters by identical title.
- **Novelty:** no same-issuer exchange announcement in the prior 48 hours.
- **Prior move:** a move of at least 4% on the last session before the article.

## Results

| Measure | Value |
|---|---|
| DATE parseable | 100% of rows; every year 2019–2026 present in both feeds |
| Matched (article, issuer) pairs | 1,192 (124 distinct issuers; English 924, translated 268) |
| Aliases | 807 usable, 0 ambiguous; 691 of the 811 roster symbols ever have an alias |
| **Top issuers** | **PFIZER 430**, SIEMENS 90, INFY 69, RELIANCE 65, WIPRO 49, IOC 40 |
| **Top-10 share** | **0.72** |
| **Precision proxy** (title or URL names the issuer) | **0.17** overall; 0.22 for multi-token aliases. PFIZER 0.09 and SIEMENS 0.06 (global parent-company news on the Indian subsidiary); AXISBANK 0/23, where matches are card-offer and market-wrap mentions |
| Recall proxy | 0.51 (114 titles naming an issuer) |
| Duplication | 8,861 duplicate canonical URLs within the sample; 220 matched articles in title clusters, e.g. one IANS wire story on caribbeanherald, russiaherald, thailandnews and others |
| Novelty | 34% of matched articles follow a same-issuer exchange filing within 48 h (66% do not) |
| Prior ≥ 4% move | 10% of matched articles |
| Burstiness | median variance/mean of per-file counts 0.99 (no clear overdispersion in this sparse sample) |
| Planning: 28-day roster coverage | **0.378** (inflated by the collisions) |
| Planning: issuer-weeks 2019–2026 | ~35,000 (inflated likewise) |
| Planning: mean shift needed for +0.010 IC | 0.19 pp at this coverage (would be larger at true coverage). For the point target, 2.1 pp across the covered rows |

**Gates (frozen):**

| Gate | Result |
|---|---|
| G1 provenance | **PASS** |
| G2 precision (≥ 0.60 / 0.70) | **FAIL** (0.17 / 0.22) |
| G3 reach (≥ 0.40) | **FAIL** (0.378) |
| G4 concentration (≤ 0.60) | **FAIL** (0.72) |
| G5 novelty (≥ 0.40 not after a filing) | **PASS** (0.66) |
| G6 effect | **PASS** |
| G7 events | **PASS** |

**Decision: STOP.** No scored protocol was frozen, and no outcome was read.

**Post-hoc diagnostics** (`post_hoc_diagnostics.json`; these do not change the decision):
- Precision excluding PFIZER and SIEMENS is 0.24 (587 titled pairs).
- The low precision therefore runs through the whole roster, not only the collisions. Most organisation-field matches are incidental mentions rather than articles about the company.

## What a future attempt would need (not started)

A new protocol, recorded before any data, with all of the following:
1. **Issuer disambiguation:** exclude parent/subsidiary collisions, or require Indian location and source context (V2Locations, source country).
2. **Subject relevance:** the company named in the title or lede, or an organisation-mention position and count threshold. Validated on an **independently hand-read** sample with stated precision and recall.
3. **Syndication clustering** across sites and days.
4. **Fresh gates.** The full history would come from the owner's BigQuery sandbox (≈ 0.16 TB for five columns), not a raw archive pull.

Even then, the relevance-filtered coverage would be far below 0.38 by construction. A GDELT feasibility pass would also not guarantee the +0.010 IC or 0.10 pp targets.

## Comparison with earlier families

**Distinct from earlier failures:** exchange announcement tags (v8, v8.1), as-filed earnings, earnings calls (CALLX_E1) and the order-award tags all used the companies' own disclosures. GDELT is third-party media.

**Same failure mode:** this preflight shows the third-party layer for liquid-250 issuers is mostly market wraps and wire syndication. About a third of the matched articles follow a filing within 48 hours.
