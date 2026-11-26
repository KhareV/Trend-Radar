---
status: PROPOSED
owner_acceptance: PENDING
source_sha256: 5efc45f0a7149c9b448afbbcd7f6c383cb10a7e980b9cecb3fb092377c5869a9
---

> Canonical v2.1 roadmap copied from the supplied package; the local baseline and amendments are in [P00](phase-reports/P00.md), [Architecture](ARCHITECTURE.md), and [Progress](IMPLEMENTATION_PROGRESS.md). The package itself is unchanged. Owner acceptance is pending.

# TRENDRADAR — FINAL INTEGRATED MASTER IMPLEMENTATION PLAN
## Quantitative intelligence + contextual/event intelligence + an evidence-first research workstation

**Architecture version:** 2.1 (design-only; supersedes v2.0) · **Date:** 30 October 2026 · **Repository:** https://github.com/abeer555/Trend-Radar · **Public site:** https://stocks.abeer.codes/  
**Prior references:** `TrendRadar_Product_Vision_Quantitative_Blueprint_2026-10-30.md`; previous 17-phase `TrendRadar_Implementation_Programme/MASTER_IMPLEMENTATION_PLAN.md` and its P00–P16 prompt pack; `trendradar-milestone-1.zip`; user-supplied *Market Context & Event Intelligence* expansion (`Pasted text(20261030-072036).txt`); follow-up independent v2.0 critique (`Pasted text(20261030-074622).txt`).  
**Execution protocol:** THIS IS THE MASTER PLAN, NOT an instruction to modify source. All P00–P21 full prompts are packaged with this plan. **Execute one phase at a time**, and require predecessor acceptance; distribution of prompts does not grant permission to skip gates or run future phases automatically. Do not execute the superseded P01–P16 prompt pack blindly.

## 1. Executive decision

**North star:** An India-first, end-of-day equity research workstation that helps users answer **What is happening? Why is this stock interesting? What changed? What may be relevant? What is contradictory? What data can I trust? What could invalidate the idea? Has the method ever been evaluated legitimately?**

TrendRadar is not primarily a portfolio broker, magic prediction engine, or generic AI news aggregator. It is **two interoperable intelligence systems on one evidence layer**:

- **Quantitative intelligence:** exchange/session-aware OHLCV, benchmark data, reproducible formulas, transparent multi-factor ranks, risk and liquidity evidence, scan-to-scan transitions, and carefully gated point-in-time research.
- **Contextual intelligence:** sourced corporate disclosures, announcements, financial results, macro releases, industry developments, event entities, catalysts, evidence-linked company/sector relationships, source disagreements, historical event associations and optional natural-language research.
- **Unified research:** **Market → Discover → Stock evidence → Why Now? → Bull/Bear → Compare → Watch → Replay → Test.** A temporal join brings these systems together without changing the legacy score. Contextual interpretation is **not automatically a quantitative factor**, and proximity in time is **not proof of causation**.

**v2.1 audit outcome:** The 22 phase IDs are retained, but the architecture, dependencies, licensing gates, security identity, corporate-action semantics, financial facts, quantitative risk, regulatory/privacy requirements and product-validation protocols have been amended. Original v2.0 claims are not evidence that any local implementation has passed these gates. See §2.3, §4.2–4.4, §6 and §10.

**Approach:** Conserve useful architecture; strengthen the canonical evidence, identity and publishing contracts; make market/context feeds optional and license-gated; ship genuinely useful workflows; unlock expensive historical/AI work through explicit data, rights and evaluation gates. Keep the existing 10-signal method as frozen `legacy_v1` until independently tested revisions are explicitly approved.

## 2. Source-backed starting state and uncertainty

### 2.1 Inspection scope and evidence vocabulary

**CV** = confirmed by inspected source; **SV** = checked-in artifact; **IN** = inference that needs runtime reproduction; **EX** = external official/reference documentation; **HY** = hypothesis; **UNK** = unknown; **DEC** = architecture decision. This is a read-only public GitHub reference, **not** a check of the user's actual dirty working tree. Branch `main` was observed at `3978dbb79118e08760a55ebfcd6629fb3af69bbb` (commit date 19 October 2026) at the time of inspection. Local tree, secrets, deployment parity, real provider service, browser journeys, CI/build and previous patch application remain UNK until P00.

| Ref | Evidence and implication | Priority / disposition |
|---|---|---|
| E-01 CV/SV | Checked-in `backend/data/nifty500.csv` has 504 non-duplicate input records while `backend/app/exporter.py` requests `limit=500`; Git tree has 500 per-stock JSON assets. Current export is not guaranteed to represent the entire configured universe. Input identity/membership freshness also requires independent checking. | P01/P03/P05 — population reconciliation, full-universe publication |
| E-02 CV | `backend/app/signals/relative_strength.py`, `momentum.py`, `frog_in_pan.py` and `backend/app/scanner.py` use 50/0 fallbacks for some unavailable inputs; valid-looking averages can conceal missing evidence. | P04 — explicit factor eligibility, no silent score rule changes |
| E-03 CV/IN | `backend/app/scanner.py` writes per ticker, `backend/app/database.py` reads latest date; mixed attempts on a day are possible absent a generation-based publication boundary. | P03 — test reproduction, atomic generation |
| E-04 SV/CV | Committed `frontend/public/data/status.json` was generated 19 Oct 2026, with no explicit timezone offset; `frontend/lib/api.ts` uses `Date.parse` on these clock values. | P02/P05 — UTC instants, IST session calendar, honest freshness |
| E-05 CV | Live `backend/app/database.py` applies `trend_template/vcp` only when `true`; offline `frontend/lib/api.ts` treats `false` as inverse selection. Its localStorage population can cache a limited response as if it were a complete universe. | P05 — typed backend/client parity |
| E-06 CV | `backend/app/backtest.py` is explicitly a stub; checked-in up-to-date constituents are not point-in-time membership history. | P15–P17 — no historical claim before PIT licensed corpus |
| E-07 CV/IN | `backend/app/data/fetcher.py` requests `yfinance` prices with `auto_adjust=True`; downstream price-based metrics need a named basis and event adjustment policy. | P01/P02/P04 |
| E-08 CV | `frontend/components/LeaderboardTable.tsx` uses clickable `<th>` sorting; inspect semantic keyboard operation. | P06 |
| E-09 CV | Prior P00–P16 pack has only a P14 generic copilot/no dedicated corporate-event, macro, entity-linking or event-study pipeline. | Replaced with dedicated P10–P13/P17/P19 workstreams |
| E-10 UNK | User's local modifications, integration of earlier patch ZIP, current production behavior, source-data redistribution rights, true indicator predictive performance and notification/AI vendor permissions. | P00/P01 and explicit owner authorization gates |

**Prior milestone ZIP:** the archive contains `apply_milestone1.py`, `frontend/lib/{leaderboard,scan}.ts` and tests. Do **not** run the script merely because it exists. P00 compares its proposed behavior with the current checkout and records **already integrated / safe candidate / superseded**, while preserving all user work.

### 2.2 Corrected assumptions from the previous roadmap

1. **An AI copilot is not a contextual-intelligence backend.** First build permitted source adapters, evidence/identity/time, event grouping and verified company linkage; then contextual user journeys; only then layer optional AI tools.
2. **'Current news' is not automatically market-relevant or reliable.** A primary exchange disclosure and speculative opinion are different evidence types. Store claim status and quoted evidence offsets without assuming sentiment, importance or causal impact.
3. **'Occurred at' ≠ 'published at' ≠ 'available to the researcher'.** Preserve event time, first public dissemination, retrieval time and system observation; historical features may use only a conservatively proven available timestamp.
4. **An event timeline is useful without predictive AI.** Company timelines, confirmed catalysts, signal movements, bull-vs-bear evidence, provider health and research links should function without an LLM.
5. **Relationship edges must be sourced.** 'Oil costs may matter for airlines' is a general exposure hypothesis; a specific company's confirmed supplier/customer/revenue relationship needs dated documentary evidence and uncertainty labels.
6. **Historical event studies are a separate scientific phase** after event provenance, PIT price history and research machinery—not an inference generated from a chart and a headline.
7. **The unapproved old prompt pack is superseded.** Preserve it as a reference, but do not execute its P01–P16 sequence after P00 without reconciliation.

### 2.3 Verified follow-up critique: adoption and qualifications (v2.1)

| Critique | Decision | Phase / critical nuance |
|---|---|---|
| AI and advanced quantitative research chained to history/event studies | **ACCEPT; improve the dependency split** | Base P19 uses P08/P09/P11/P12; its Monitor, relationship, event-study and historical tools are independent capability gates. P18's **non-event** model work depends on P16, **not P17 or P19**; contextual/event candidates require P17 and relevant rights. AI remains optional. |
| Absence of first-class fundamental statements | **ACCEPT** | P10 source entitlements/ingestion; P11 typed revisioned financial-fact normalization and provenance; P12 financial statements, growth, ownership and financial-risk UI; P13 adds only cross-sector/macro interpretations, not the primary financial UI. Free metadata-only / fixtures mode if rights unavailable. |
| Issuer versus instrument versus listing identity conflated | **ACCEPT** | P01 defines distinct stable `issuer_id`, `instrument_id`, `listing_id` and effective-dated source-specific aliases. Filings associate with issuer; price bars to listing; valuations must join at appropriate as-of dates. No assumption a symbol or ISIN is sufficient for every mapping. |
| Historical retroactive corporate-action adjustments | **ACCEPT with nuanced rule** | P02 captures raw, adjusted vendor vintage, action announcement/effective/availability times, transformation version and `as_known_at`. P15 excludes later-known actions from historical **input evidence**, while allowing fully adjusted ex-post realized outcome calculations **only with explicit outcome labeling**. Not all historical return ratios are necessarily distorted by a common adjustment factor; test cases decide. |
| Vague `100% readable generations` scan target | **ACCEPT** | P03 separates *membership accounting*, *factor eligibility*, *scan execution outcome*, *publication readiness thresholds* and *artifact integrity*. Every expected member must have a disposition; not every member needs a valid score. Thresholds must be selected from P00/P02 measurements and an explicit owner-approved policy; samples alone do not license arbitrary thresholds. |
| Stock-risk profile and grounded macro transmission | **ACCEPT** | P09 covers volatility, drawdown, beta, liquidity, gaps, estimation windows and limitations; P13 labels general mechanism, sector hypothesis and issuer-documented exposure separately. |
| Product validation and legal/privacy readiness | **ACCEPT** | P00 defines task baseline; P06 usability testing; P21 outcome-based readiness. P00 records current official SEBI amendments and DPDP phased commencement, not a legal determination of registration or compliance. |
| Broader permitted-use distinctions | **ACCEPT** | P01 and P10 record **ingest, store, display, derived analytics, distribute, public snapshot, external AI processing, historical research**, retention, geography, source obligations and revocation **separately**. |

**Additional correction beyond the critique:** Do not require licensed contextual/event studies (P17) before **ordinary** quantitative modelling (P18). Requiring P17 for all P18 work would recreate the same optional-dependency blockade in another form. Conversely, *event-conditioned* experiments cannot be activated without P17 and rights. Likewise, base P19 must not require external alert delivery or authenticated accounts. Research methods should be activated per verified capability, not by a blanket all-or-nothing phase label.

**Regulatory reference freshness (as checked 30 Oct 2026, not legal advice):** SEBI lists the Research Analysts Regulations, 2014 as last amended **10 Oct 2026** and LODR Regulations, 2015 as last amended **15 Oct 2026**. The 2026 Research Analysts amendment has its own commencement provision: do not equate an amended-listing date with the date every provision takes effect. DPDP Act/Rules were notified in November 2025 with staged commencements; track exact applicable sections and effective dates, and obtain qualified legal advice before advice-like/personalized/paid/public research functionality. API usage is ordinarily separately billed from ChatGPT subscription; optional AI needs a specific API account/budget approval. Primary links are collected in §5 and the attached CHANGELOG.

### 2.4 Two conflicting 22-phase drafts — canonical sequence and phase-ID crosswalk

**Critical source reconciliation:** Two separate artifacts both describe themselves as a 22-phase v2 programme, but their **P10–P21 labels are not interchangeable**:

- **Shorter v2.0 draft** — `TrendRadar_Final_Plan/FINAL_MASTER_PLAN.md` (roughly 21 KB), previously linked directly to the user. Its graph makes short-v2 `P19` depend on `P17/P18` and short-v2 `P20` depend on `P19`; the new critique correctly detects that coupling. In this draft `P17` means *relationships*, `P18` means *event studies*, `P20` means *experimental modelling* and `P21` combines all hardening/release tasks.
- **Expanded v2.0 draft** — `TrendRadar_Final_Programme_2026-10-30/MASTER_PLAN_V2.md` (roughly 55 KB), accompanied by `PHASE_MANIFEST_V2.json` and an expanded self-contained P00 prompt. Its `P19` copilot **already lacks** an unconditional P17 dependency; `P18` advanced modelling **still** requires P17 event studies, an unnecessary coupling. In this draft `P13` means *macro/relationship intelligence*, `P17` means *event studies*, `P18` means *advanced models*, `P20` means *hardening* and `P21` means *release*.

**Canonical resolution:** **This v2.1 master plan + `PHASE_MANIFEST_V2_1.json` are the sole proposed P00–P21 numbering and dependency contract.** The expanded plan supplies the base numbering; the shorter plan remains only a historical source. **No P10+ Codex prompt may be taken from either v2.0 draft without regeneration and approval.** A previous P00 already executed from either draft must be compared and reconciled, not blindly repeated or overwritten. The original 17-phase pack is also non-executable historical reference.

| Short v2.0 phase | Subject in shorter draft | Canonical v2.1 destination |
|---|---|---|
| P00–P09 | Foundation, UX, market, screener, stock | Broadly same IDs, with stronger contracts and acceptance gates |
| P10 | Watchlists and alerts | **P14** |
| P11 | Authorized context ingestion | **P10** (now includes financial statements/ownership) |
| P12 | Entity resolution, event extraction | **P11** (now includes revisioned financial facts) |
| P13 | Corporate/context UI | **P12** (financial statements and event UX) and **P13** (macro relationships) |
| P14 | Why Now / convergence / briefs | **P12** + **P14** |
| P15 | Historical PIT archive | **P15**, stronger corporate-action vintage rules |
| P16 | Quantitative research lab | **P16** |
| P17 | Relationship graph / ripple map | **P13** |
| P18 | Event-study laboratory | **P17** |
| P19 | AI copilot | **P19**, with independent optional-tool gates |
| P20 | Experimental quantitative models | **P18**, **not** a dependency of P19 |
| P21 | Security/performance/final release | **P20** hardening + **P21** release/handover |

**P00 action:** Identify which exact plan/prompt, if any, is already present in the user's repository. Record plan fingerprint/path and phase-ID semantics in `docs/IMPLEMENTATION_PROGRESS.md`, then migrate only the *documentation tracking schema* in P00; no application changes. This crosswalk is a safety control against phase-number collision.

## 3. Product modules and boundaries

| User module | Scope and defining interaction | Core dependencies | Phase |
|---|---|---|---|
| **Market overview** | Last valid NSE session, benchmark / participation, breadth denominators, sector and relative leadership, scheduled macro context | Validated price and cohort data | P07 |
| **Discover/screener** | Boolean rule AST, liquidity and quality eligibility, saved screens, columns, comparable ranks, reproducible share URLs | v2 contracts, factor states | P08 |
| **Stock and risk research** | synchronized charts, breakdown, disagreement, setup invalidation, rank changes; realized volatility, drawdown, beta, benchmark correlation, liquidity/turnover and gap evidence with sample periods and missing-data states | published generation, versioned factors, aligned benchmarks | P09 |
| **Company and fundamental intelligence** | sourced issuer-level filings; annual/quarterly standalone or consolidated income, balance sheet and cash flow; comparable derived ratios, ownership/governance and revision history; event timelines, results progression, verified/estimated catalysts, contradiction panel and Why Now? | authorized documentary/financial sources, timestamped financial facts, effective-dated identity, event extraction | P10–P12 |
| **Sector/macro relationships** | verified company-sector/commodity exposures, official macro releases, relevance pathways and uncertainty, no causal overstatement | temporal event graph and effective-dated identities | P13 |
| **Compare** | 2–5 peers on equivalent basis, context & signals with N/A/unknown propagation | unified generation and event evidence | P09/P12 |
| **Watchlists/alerts** | locally saved stocks and hypotheses, rank/setup/event changes, deduplicated alerts, optional external opt-in delivery | durable generations and event pipeline | P14 |
| **Historical explorer** | market/stock snapshot replay, as-known-then membership and information cuts | licensed and effective-dated PIT corpus | P15 |
| **Research lab** | preregistered queries, factor-forward outcome analysis, walk-forward, transaction-cost-aware paper simulation | P15 and versioned factor engine | P16 |
| **Event research** | cohort and control-window abnormal return analysis, delayed-publication treatment, confounders, uncertainty, event-study manifests | P11 + P15/P16 | P17 |
| **Advanced analytics** | rank persistence, factor redundancy, regime hypotheses and optional candidate models; event-conditioned models separately gated, never untested default scores | P16 for non-event candidates; P17 only for event-conditioned candidates; descriptive-only mode is allowed earlier | P18 |
| **Ask TrendRadar** | optional natural-language query and context, Discover/Investigate/Explain with sourced read-only tools; Monitor/relationships/history only when their own gates are met | P08/P09/P11/P12 base; P14 Monitor, P13 relationships, P16/P17 historical/event tools optional; AI vendor permission for live API | P19 |
| **Data / methodology / governance** | sources, permissions, timestamps, versions, missingness, coverage and observed vs inferred claims | every phase | P00 onward |
| **Operations** | admin scan status, provider health, failed jobs, backfills, integrity/cost budgets, restore | guarded mutations, diagnostics | P03/P20 |

**User journey example — 'crude impact':** Ask to investigate companies potentially exposed to crude changes. A deterministic screener obtains the stocks, contextual layer retrieves dated commodity observations and *sourced* exposure edges; results distinguish confirmed direct exposure vs sector-level hypothesis; every event shows source and available-at, while quantitative rankings remain as computed. A user can save an investigation and create a future alert. No unsupported claim that falling crude 'caused' any rise.

**Product priority:** Source facts and timelines / Why Now? / Bull vs Bear / Catalyst Radar are likely daily-use features. Historical event response analysis and complex dependency graphs are conditional research investments. Do not ship ungrounded 'impact scores', auto-generated buy calls or a headline sentiment weight into the production composite.

## 4. Target technical architecture

### 4.1 System topology and dependency ownership

```mermaid
flowchart TB
  A[Authorized EOD OHLCV / actions / membership] --> B[Market adapter & quality gate]
  C[Authorized exchange filings / licensed news / official macro releases] --> D[Context source adapter & rights gate]
  E[Effective-dated security master + exchange calendar] --> B
  E --> F[Entity resolver]
  D --> G[Document store metadata + content rights / claim history]
  G --> F
  F --> H[Deduplicated event clusters / evidence links / timestamps]
  B --> I[Immutable scan generation + v1 factor evidence]
  I --> J[Atomic published pointer & v2 API]
  H --> K[Context-query API / timelines / graph]
  J --> L[Unified Next.js research UI]
  K --> L
  J --> M[Versioned signed / hashed static bundle, only if licensed]
  M --> L
  I --> N[PIT archive + factor research]
  H --> O[PIT event research]
  N --> O
  J --> P[Read-only typed tools]
  K --> P
  P --> Q[Optional governed LLM service]
  Q --> L
  R[Observability / jobs / rights / auth / rate limits] --> B
  R --> D
  R --> J
  R --> K
  R --> Q
```

### 4.2 Data clocks, identity and provenance

- Three stable identities: `issuer_id` = legal issuer/company; `instrument_id` = share class/instrument with verified identifiers (ISIN where applicable); `listing_id` = exchange/series-specific traded instrument linked to its calendar and market-data series. None of symbol, display company name or ISIN alone may be treated as a universal permanent ID. `security_id` may survive only as a documented v1 compatibility alias with an explicit migration map. Issuer-to-instrument and instrument-to-listing relationships, corporate succession and provider-specific symbol aliases are effective-dated; uncertain matches remain explicitly unresolved.
- `session_date`: exchange-local trading session (`Asia/Kolkata` for NSE), distinct from `generated_at_utc` and `observed_at_utc`. Determine trading calendar using verified exchange sessions including special sessions.
- Price source fields: `data_source_id`, `provider_record_id`, `price_basis` (`RAW`/`SPLIT_ADJUSTED`/`TOTAL_RETURN_ADJUSTED` with documented exact semantics), `actions_revision`, `bar_observed_at`, `bar_available_at`, `quality_status`, `raw_hash` and `revision_id`.
- Document/event clocks: `event_occurred_at` (nullable), `source_published_at` (nullable), `source_disseminated_at` (nullable), `source_updated_at` (nullable), `retrieved_at_utc`, `first_seen_at_utc`, `available_at_utc` (nullable unless established), `time_precision` and `time_conflict_reason`.
- **PIT safety rule:** historical replay may include evidence only if availability is proven **at or before** the decision timestamp, using both source delivery and system observation policies. Unknown, conflicting or subsequently edited availability means `PIT_INELIGIBLE`, not synthetic old knowledge.
- Rights fields: `rights_record_id`, `permitted_uses` (internal analysis; retained raw; stored excerpt; public links; public summary; derived feature; AI processing; redistributed snapshot), expiration, geographic/user restrictions, approval evidence and revocation policy. **No right is inferred from public HTML access.**

### 4.3 Proposed entities (not currently existing; names subject to P00 schema audit)

| Aggregate | Candidate entities, important fields and invariants |
|---|---|
| Identity / universe | `issuer(issuer_id)`, `instrument(instrument_id, issuer_id, instrument_type, isin_if_verified)`, `listing(listing_id, instrument_id, exchange, series, calendar, trade_status)`, `listing_alias(listing_id, provider, symbol, valid_from, valid_to, known_at)`, `issuer_relationship(valid_from, valid_to, source)`, `universe_membership(listing_id, effective_from, effective_to, published_at, known_at, source)`; enforce temporal uniqueness and explicit ambiguous-mapping states; v1 `security_id` compatibility mapping |
| Market observation | `market_bar`, `corporate_action`, `benchmark_observation`, `source_revision`, `quality_issue`, `calendar_session`; source, basis, version |
| Scan | `scan_run(scan_id, state, session_date, method_version, expected_count, processing_count, eligible_count, publication_policy_version)`, `scan_member(scan_id, listing_id, outcome, reason)`, `factor_observation(scan_id, listing_id, factor_id, status, raw, normalized, contribution)`, `published_scan_pointer`; publish only after explicit accounting/readiness/artifact gates |
| Serving | `snapshot_manifest(generation, schema_version, source_versions, hashes, size, rights)`, `cache_entry(generation, complete, timestamps)`, `api_contract_revision` |
| Source and rights | `source_registry`, `source_entitlement(operation, asset_class, jurisdiction, permitted, source_proof, expiry, retention_limit)`, `ingestion_job`, `document_record(issuer_id if verified)`, `document_revision` (withheld payload where unlicensed), `evidence_span` (licensed quote or pointer), `source_health` |
| Financial reporting | `statement_filing(issuer_id, period_start, period_end, fiscal_year, period_kind, standalone_or_consolidated, publication, available_at, source, version)`, `financial_fact(filing_id, taxonomy_version, metric, raw_line_item, value, units, currency, scale, reported_or_derived, revision_id, value_status)`, `ownership_fact`, `share_count`, `financial_revision_link`; preserve restatements rather than overwrite; join valuation ratios to time-valid listed security prices and denominator |
| Events | `event(event_id, category, occurred_at, available_at, verification_state, novelty)`, `event_claim(claim_id, statement, source_ref, evidence_ref, classification, version, contradictions)`, `event_document_link`, `event_security_link(match_status, reviewed, evidence)`, `event_cluster(fingerprint/version)` |
| Relationships | `entity`, `entity_alias`, `relationship_edge(source, kind, valid_from, valid_to, claim_state, evidence_ref)`, `macro_series(obs_at, released_at, revised_at, unit, vintage)`, `sector_exposure` |
| User-local | `saved_screen(schema_version, AST, generation_policy)`, `watchlist`, `research_thesis`, `alert_rule`, `alert_event` (client-local default, persistent server only if separately approved) |
| Market history / research | `raw_bar`, `vendor_adjusted_bar(vendor, basis, vintage, as_known_at)`, `corporate_action(announced_at, available_at, ex_date, effective_at, action_type, factors, source)`, `adjustment_reconstruction(as_known_at, method_version)`, `pit_snapshot`, `event_study`, `hypothesis`, `experiment_run`, `method_registry`, `research_manifest`; hashes, rights, availability cuts, financial-filing vintages and OOS plan |

**Event lifecycle:** `DISCOVERED → NORMALIZED → LINKED → VERIFIED/UNVERIFIED/CONTESTED → PUBLISHED_IF_ALLOWED → SUPERSEDED/WITHDRAWN`. An extracted claim must preserve its original source identity. Contradictory reports stay represented; they are not fused into invented certainty. Version events rather than overwriting history.

**Quantitative scan lifecycle:** `CREATED → INGESTING → COMPUTING → VALIDATING → READY → PUBLISHED` or `FAILED/ABORTED`; a single atomic pointer identifies the complete generation. A failed attempt cannot modify the previously published generation.

### 4.3.1 Financial facts, historical adjustments, scan accounting and privacy contracts (v2.1)

**Issuer-level financial facts:** `financial_fact` is issuer/document/period/vintage evidence. Preserve `(period_start, period_end, reported_at, first_public_at, available_at, retrieved_at)` separately from `corrected_at` and `superseded_at`; annual vs quarterly, standalone vs consolidated, restated vs originally reported, local units/currency/scale, accounting changes, fiscal calendar and original line-item label. A derived metric has its own method version, constituent fact IDs, date-aligned shares/market value and explicit missing denominator. Ownership, promoter pledges and governance events retain their independently sourced first-available dates. No unsupported consensus or analyst estimates.

**Corporate action / PIT contract:** Capture raw exchange OHLCV when lawfully available, vendor-adjusted observations with explicit vendor/vintage, action announcement/diffusion/effective/ex dates, instrument/listing succession, adjustments and dividend conventions. For feature reconstruction at historical decision time **T**, a later-announced action must never enter the `as_known_at=T` dataset. For outcome measurement after T, future corporate actions may be incorporated as *realized total-return outcome* with a separate methodology and explicit `label_available_at`; never leak that adjusted outcome backwards as a feature. Numeric price/return parity, round-trip splits, reverse splits, rights issues, cash dividends and same-day announcement-time tests must be preregistered.

**Generation publication accounting:** Five separate measures must be emitted: (1) all expected universe members have one terminal disposition; (2) input and factor eligibility/coverage per factor and security; (3) processed vs failed members/retries; (4) policy-defined population/quality/readiness thresholds and reasons; (5) every advertised artifact hash/size/schema/rights passes validation. A generation can be complete *as an accounted-for scan* without every security producing a valid signal. Publication may be blocked if measured coverage fails owner-approved thresholds; previous generation stays authoritative. P00 captures baseline distribution; P02 provides representative measurements; P03 freezes thresholds under named publication-policy version. **Do not fabricate a 100% signal coverage target.**

**Privacy and AI processing:** P00 starts data-flow and purpose inventory for browser watchlists, future accounts, alert subscriptions, research histories, optional model prompts and log/telemetry contents; P01/P10 record each permission class independently. For each source/dataset distinguish access/ingest, retain, display, derived analysis, redistribution, public snapshots, third-party/AI processing and PIT retention; record consent/data-subject controls as applicable, revocation, deletion and export strategies before any identity-bearing cloud storage. Keep every legal conclusion as a requested counsel review, not engineering self-certification.

### 4.4 Data ingestion and context processing

```mermaid
flowchart LR
  A[Provider entitlement & license] --> B[Adapter fetch]
  B --> C[Schema, payload size, rate & content validation]
  C --> D[Revision hash + source/provenance]
  D --> E[Timestamp normalization & freshness]
  E --> F[Deterministic identifier/entity linking]
  F --> G[Document duplicate grouping]
  G --> H[Rule event extraction + optional bounded LLM candidate]
  H --> I[Fact/evidence verification gate]
  I --> J[Queryable context event store]
  I --> K[Quarantine / unresolved / reprocess]
```

An AI extraction candidate is **unverified** until source-span and schema validation pass. News story repetition is not independent corroboration. Prefer document metadata and a link where full-text storage is unlicensed; never implement unapproved scraping or anti-bot circumvention.

### 4.5 Unified query, contextual intelligence and copilot

```mermaid
flowchart TB
  U[User query + optional research context] --> T[Intent router]
  T --> S[Deterministic AST filter service]
  T --> C[Read-only context / event / timeline retrieval]
  T --> X[Methodology + data quality + evidence locator]
  S --> E[Source-qualified evidence bundle]
  C --> E
  X --> E
  E --> V[Deterministic claim/evidence validation]
  V --> A[Optional LLM: narration, not math]
  V --> R[No-AI structured research display]
  A --> O[Verified references + uncertainty + unsupported claim blocker]
  R --> O
```

**Copilot modes:** Discover (query→typed screen), Investigate (source-linked company/market facts), Explain (factor and event context with counter-evidence), Monitor (read-only preview of *local* alert rules; an ordinary UI confirmation outside the AI tool gateway is required to save). User provides **primary question** plus **optional additional context** such as horizon, source preferences, sectors, exclusions and depth. Context instructions are untrusted input, cannot override policy, choose an unlicensed source or change numeric scoring. Tool registry is strict read-only, bounded, budgeted and auditable; no arbitrary SQL, web automation or code execution via model text. Report inability if rights/data are missing. Model provider is optional and disabled by default.

### 4.6 Historical and event study design

**Research stages (do not conflate):** (1) reproducible current/past published scans; (2) point-in-time screen replay with licensed historical membership and data vintages; (3) factor→forward-outcome observational research; (4) paper-only strategy simulation with executable timing and costs; (5) event studies using event `available_at`, security and benchmark alignment, announced/realized calendar dates, pretrend controls, multi-event clusters and cluster-robust uncertainty where justified. A post-event rise **does not** demonstrate the event caused it, or that future events can be predicted. Never use corrected historical filings as if they existed prior to their revision date.

**Evaluation contract:** For each candidate predeclare target, sampling, calendar, treatment/control, negative controls, OOS horizon and locking, data and license versions, multiple-trial policy, covariance/overlap treatment, cost assumptions and rejection criteria. Include null/negative studies. Descriptive event timelines do not require licensed historical backtesting; research performance claims do.

### 4.7 Delivery, infrastructure and no-rewrite policy

- **Keep** Next.js 14/React/TypeScript + FastAPI/Python initially. Upgrade independently when necessary for security and compatibility, with baseline tests; do not default to a wholesale framework migration.
- **Keep** SQLite for a single-writer transactional API until measured concurrency/locking or multi-user operations justify PostgreSQL. Use repository abstractions and recorded migration ADR for portability. Do not add a graph DB just for a bounded relationship graph; indexed relational edge tables suffice initially.
- **Use** on-disk Parquet + DuckDB for licensed/bounded historical research and experiment outputs; do not put huge document text or embedding blobs into `frontend/public`. For context search start with indexed relational fields/SQLite FTS if lawful and sufficient; vector retrieval is a benchmark-gated enhancement, not a prerequisite.
- **Use** immutable content-addressed document references and evidence IDs; object storage only when rights, load and deployment needs justify it. Auth, access and feature flags are independent of model provider availability.
- **Preserve** v1 API and existing offline product while building typed `/api/v2` and manifest-backed snapshot resolution. **Licensing can veto public caching**; if the provider terms forbid a payload, keep it internal, return metadata/derived permitted views, or hide feature with an accurate explanation.
- **Observe** provider status, job durations, database locks, scan coverage, event extraction precision/recall, entity-link ambiguity, cited-claim coverage, alerts dedup, inference tokens/cost, UI performance and research PIT violations. Minimize logs and secrets. CI must use synthetic fixtures, no market network downloads.

## 5. External source/provider options and approval matrix

The purpose of this list is a **decision register**, not authorization to open accounts or reuse public data. Confirm product-specific contract language, not just API availability. Document licenses for retrieval, retention, public display, redistribution, AI model input and derived analytics separately.

| Candidate | Proper role | Alternative / free fallback | Cost class / credential | Rights / next action | Earliest phase |
|---|---|---|---|---|---|
| Existing `yfinance` | Local research prototype for OHLCV and issuer fields | licensed NSE provider / sandbox fixture | no API key; provider usage terms restrictive | yfinance itself warns Yahoo data personal use; not a blanket public license | P01–P02 |
| NSE Data & Analytics (or approved reseller) | EOD bars, benchmark/reference and possibly corporate-action feeds | mock and lawful internally-owned samples | negotiated; entitlement | **owner approval** of terms for stored, displayed and redistributed data | P01, P02, P15 |
| NSE Indices historical product | historical Nifty constituents, index histories | synthetic PIT membership examples | licensed negotiated | required for claims about historic index membership | P01, P15 |
| Official NSE corporate filing portal | authoritative disclosure discovery and dissemination timestamps | human curated links/mock metadata | site access; commercial feed contract may be needed | public viewing != bulk extraction/retention/AI-processing license | P01, P10 |
| BSE/company investor relations and filing archives | alternate primary filing source | linked source metadata | variable rights/feeds | entity ID/duplicate handling and rights confirmation | P01, P10 |
| RBI official data releases / DBIE | rates, policy, currency, banking series and release dates | manual reviewed sample; synthetic release-vintage fixture | public reference; automated access terms to verify | source/vintage, availability and onward reuse validation | P01/P10/P13 |
| MoSPI eSankhyiki/CPI | India inflation/macroeconomic releases | manual approved series fixture | public reference; API terms to verify | revision and timestamp handling | P10/P13 |
| Licensed news provider (TBD, not auto-selected) | broader sector/company reporting | filings-only context; linked external search permitted by rights | often paid + API key | public display / short excerpts / LLM training or processing separate negotiations | P01/P10/P19 |
| Sector/commodity data supplier (TBD) | USD/INR, crude, bond yields etc. | officially permitted releases or synthetic | negotiated or permitted reference | units, timezone, instruments and rights | P02/P13 |
| DuckDB + Parquet | historical research store | SQLite + local exports | open-source library; storage | confidential license-constrained datasets stay private | P15–P17 |
| SQLite FTS / relational events | keyword/relation lookup | existing SQL filters | open-source, no credential | avoid storing text beyond rights | P10–P13 |
| Hosted LLM API (optional) | schema-bound extraction/narration | deterministic rule parser and no-AI pages | metered; owner key/budget | private-source transmission approval, source rights and retention/privacy review | P11/P19 |
| Error monitoring / notification providers | operational errors and opt-in alerts | structured logs, in-app alerts | free-tier/metered; owner secrets | opt-in, data minimization, notification rights | P14/P20 |

**2026 policy and billing update (v2.1):** [SEBI Research Analysts regulations, last amended 10 Oct 2026](https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=1&ssid=3); [SEBI LODR regulations, last amended 15 Oct 2026](https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListingLegal=yes&sid=1&ssid=3); [MeitY DPDP Rules and commencement documents](https://www.meity.gov.in/documents/act-and-policies/digital-personal-data-protection-rules-2025-gDOxUjMtQWa?pageTitle=Digital-Personal-Data-Protection-Rules-2025%3B); [OpenAI help: ChatGPT and API billing are separate](https://help.openai.com/en/articles/9039756-managing-billing-for-chatgpt-and-the-api-platform). Track rule-specific effective dates and Indian product-classification counsel gate rather than claiming a blanket exemption/compliance.

**Official reference links:** [NSE data policy](https://www.nseindia.com/static/market-data/nse-data-policy); [NSE Indices subscription](https://www.nse.in/static/nse-indices/index-data-subscription); [NSE corporate announcements](https://www.nseindia.com/companies-listing/corporate-filings-announcements); [RBI statistical releases](https://statistics.rbi.org.in/); [MoSPI data](https://esankhyiki.mospi.gov.in/); [yfinance project legal note](https://github.com/ranaroussi/yfinance); [SEBI LODR current regulations listing](https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListingLegal=yes&sid=1&ssid=3). Reviewed for planning on 30 October 2026; terms can change and must be rechecked at activation. This is not legal advice.

## 6. Ordered phase programme: 22 meaningful phases (P00–P21)

**Acceptance statuses:** `NOT_STARTED → IN_PROGRESS → IMPLEMENTED → TESTED → VERIFIED → AWAITING_OWNER_ACCEPTANCE → ACCEPTED`, or `BLOCKED`, `DEFERRED`, `REJECTED`. The owner accepts after reviewing diffs and evidence. For gated features, `IMPLEMENTED_IN_SYNTHETIC_MODE` must **not** be represented as publicly activated or scientifically validated.

```mermaid
flowchart TD
 P00[P00 Evidence baseline] --> P01[P01 Rights + issuer / instrument / listing]
 P01 --> P02[P02 Market data + PIT action/time provenance]
 P02 --> P03[P03 Accounting + atomic scans]
 P03 --> P04[P04 Quant validation / eligibility]
 P03 --> P05[P05 v2 API / offline / manifest]
 P05 --> P06[P06 UX / accessibility]
 P04 --> P07[P07 Market / sector intelligence]
 P06 --> P07
 P07 --> P08[P08 Discovery / saved screens]
 P08 --> P09[P09 Stock evidence / risk / compare]
 P01 --> P10[P10 Approved context + financial sources]
 P02 --> P10
 P05 --> P10
 P10 --> P11[P11 Events + revisioned financial facts]
 P11 --> P12[P12 Company financial + event research UX]
 P09 --> P12
 P12 --> P13[P13 Macro + sourced relationships]
 P07 --> P13
 P12 --> P14[P14 Watchlists / catalysts / monitoring]
 P13 --> P14
 P01 --> P15[P15 Licensed PIT archive / replay]
 P02 --> P15
 P03 --> P15
 P04 --> P15
 P15 --> P16[P16 Quant research lab]
 P16 --> P17[P17 Event studies / incremental context]
 P11 --> P17
 P16 --> P18[P18 Independent quant candidates]
 P17 -.->|only event-conditioned models| P18
 P08 --> P19[P19 Optional governed copilot]
 P09 --> P19
 P12 --> P19
 P13 -.->|relationship tools only| P19
 P14 -.->|monitor tools only| P19
 P16 -.->|historical quant tools only| P19
 P17 -.->|event-study tools only| P19
 P14 --> P20[P20 Core + conditional hardening]
 P05 --> P20
 P17 -.->|if event studies activated| P20
 P18 -.->|if candidates activated| P20
 P19 -.->|if AI activated| P20
 P20 --> P21[P21 Release by tier / handover]
```

**Parallelization:** P10 source-adapter work can start once P01/P02/P05 contracts are accepted, in parallel with P07–P09 frontend work; integration uses agreed `issuer_id`/`instrument_id`/`listing_id` and UTC clocks, no parallel competing entity registry. P15 PIT data entitlement research can proceed from P01; importing production data is blocked until rights are verified. P19 read-only interface prototypes can run against synthetic evidence while LLM authorization is pending. *For user simplicity, actual Codex sessions are normally sequential and only one phase prompt is issued at a time*; parallel work is an architecture option, not a mandate.

### Wave A — Trust foundations and quantitative correctness (P00–P05)

**P00 — Baseline and governance** (S/M; prerequisites none). Inspect local worktree, current code, tests, previous milestone ZIP, old roadmap, v2.0 and independent v2.1 critique, new context expansion and rights. Establish reproducible non-mutating baseline, fact ledger, ADRs, progress/status system, risk/rights registers, phase contracts; record proposed issuer/instrument/listing identity, financial facts and PIT price-adjustment invariants; product task-completion baseline and current SEBI/DPDP legal-review register. **Gate:** exact current branch/SHA/status captured, baseline tests run or honestly blocked, source-grounded defects and patch disposition, 22-phase master plan recorded, preexisting files preserved. **No application behavior change.**

**P01 — Source permissions and three-level effective-dated identity** (L; P00 accepted). Build per-operation source entitlement register covering OHLCV, fundamentals and ownership, corporate filings, news, macro, historical membership, caches, derived analytics, text/LLM use and alerts. Implement testable `issuer_id`/`instrument_id`/`listing_id`, corporate succession and effective-dated provider/exchange aliases; migrate current symbols with conflict quarantine and compatibility; reconcile 504 vs 500 without assuming official current Nifty members. **Gate:** all source rights explicitly ALLOWED/RESTRICTED/UNKNOWN, nothing silently publicly redistributed; symbol rename/split/ambiguous issuer fixtures and full membership accounting.

**P02 — Market ingestion, historical price vintages and canonical time** (XL; P01). Separate provider adapter from validated observations, market calendar, raw OHLCV, provider-adjusted vintages, time-qualified corporate actions and `as_known_at` reconstruction policy, UTC availability and revisions. Do not backfill later-known adjusted history into an earlier decision-time feature. Quarantine malformed/duplicate/stale bars; test market holiday, corporate actions and special sessions. **Gate:** no ambiguous v2 instants or silent basis mix; synthetic split/dividend, bad OHLC, delayed source and late correction fixtures pass.

**P03 — Immutable scan generations and accountable publication** (L; P02). Stage generation, issue one terminal outcome per expected listing (eligible/ineligible/failure with reason), compute coverage, factor availability and policy-defined publish readiness, validate artifact integrity and atomically publish without same-date mixed results. Protect scan endpoints, idempotency, crashes and retries. **Gate:** every member accounted for; prior good generation survives forced partial failure or policy failure; concurrent readers see one version; schema/rights/hash manifest validates; coverage thresholds approved and versioned, not fabricated as 100% valid factors; migration dry-run/rollback.

**P04 — Quantitative golden oracles, eligibility and versioned scoring** (L; P03). Audit 10 indicators independently, distinguish missing vs true neutral, prove formula and ranking parity, register `legacy_v1` and disabled candidate v2; test price/benchmark alignment, score attribution and defaults. **Gate:** no unapproved v1 ranking drift, valid finite factor outputs, explicit missing reasons and shadow impact report.

**P05 — Serving, static bundles and truthful offline** (L; P03/P02; P04 factor state if ready). Typed `/api/v2` with versioned envelopes and compatibility; same-generation availability, checksummed snapshots, consistent client filters, accurate freshness and offline fallback, upload/redistribution rights. **Gate:** deterministic client/backend parity; partial/hung/stale snapshot cannot masquerade as live; target payload and cache budget measured, browser smoke on backend unavailable.

### Wave B — Professional product and interpretable workflows (P06–P09)

**P06 — Design system, accessibility and product validation** (M; P05). Create shared truth ribbon, navigation, state vocabulary, responsive data tables, keyboard-accessible sorting/actions, design tokens, charts, reduction of motion, mobile fallback. Conduct structured Market → Discover → Research → Compare user tasks with representative users (or document recruitment blocker) and compare to P00 baseline; record task completion, time, score interpretation, missing-data understanding and qualitative trust failures. **Gate:** 390/768/1024/1440 UX, no clipped core action; automated a11y and human keyboard smoke; empty/stale/partial/error screens have distinct content.

**P07 — Market/sector intelligence** (M; P04/P05/P06). Session-based breadth denominators, sector leaderboards, benchmark participation, coverage quality and comparable generation trends; reserve dedicated macro/context slots without implying context availability. **Gate:** reproducible cohort denominator and timestamp reconciliation; no fake figures; sector/benchmark joins valid.

**P08 — Advanced discovery and saved screens** (L; P05–P07). Typed safe AST (`AND/OR/NOT`, value type/unit, nullable quality conditions, deterministic sorting), URL and local storage serialization, column presets, rank dimensions and shareable reproducible screens. **Gate:** API/snapshot parity for null, ties, booleans and combined rules; anti-injection property tests; no unconstrained dynamic SQL.

**P09 — Stock evidence, risk profile and compare** (L; P04/P05/P06/P08). Stock-level formula attribution and limits, setup invalidation, rank movement, stock/chart generation consistency, 2–5 peers and accessible synchronized time basis. Add clearly descriptive volatility, drawdown/recovery, beta/correlation (aligned benchmark samples), gap frequency, liquidity/turnover, concentration/sector comparability, price/MA distance, methods and insufficiency labels; no individualized trade sizing. Reserve context tab with honest `NOT_CONNECTED` state until P12. **Gate:** factor sums and numerical explanations agree with backend; every comparison same generation, no invented technical values; keyboard and mobile journeys pass.

### Wave C — The mandatory contextual intelligence engine (P10–P14)

**P10 — Authorized contextual AND financial source ingestion** (L/XL; P01/P02/P05; may run independently of P07–P09). Build rights-aware adapters and fixture-driven discovery for exchange announcements, company IR, issuer filings / statements, ownership/governance disclosures, macro releases and licensed news (if approved). Canonical document metadata, publication/retrieval clocks, revision/withdrawal, rate limits/backoff, raw-text storage rules and quarantine. **Gate:** zero unlicensed ingestion/public text; idempotent reprocessing, wrong clock, deleted source and provider outage tests; user-facing source coverage/health; no production scraping.

**P11 — Event extraction, typed financial facts, entity resolution and revisions** (XL; P10/P01). Normalize issuer financial-statement reports and ownership/governance facts with original filings, period type, unit/currency, consolidation scope, raw versus derived metrics, restatement links, publication and first-available clocks; unknown lines stay unclassified, revisions never rewrite historical vintages. Add independent golden fixtures for accounting identities, units, time and revisions. Implement a versioned event taxonomy (earnings, corporate action, contract, guidance, management, promoter, policy, macro, commodity etc); deterministic IDs/aliases, duplicate story clusters, source-backed claims/evidence offsets, confidence as *verification state* rather than numerical prediction, contradictions and ambiguous links. Optional LLM extraction candidate is feature-disabled pending approval and must pass deterministic evidence validation. **Gate:** fixture precision/recall and unresolved-entity error rates measured; repeated sources don't count as corroboration; no claim without retrievable evidence.

**P12 — Company financial, governance and event research UX** (L/XL; P09/P11). Build sourced company news/filing timeline; period-consistent revenue, profit, margins, assets/debt, cash flows, ownership/governance, valuation with eligible denominator, corrections/restatement as-of toggles, explicit standalone vs consolidated; earnings/results comparison, confirmed vs estimated catalysts, event/price/signal co-timeline, 'Why Now?', and two-sided Bull/Bear evidence. Unavailable licensed source produces honest no-coverage state. **Gate:** evidence-linked every material factual sentence, timeline ordering and no fake causality, source revision handling, responsive/keyboard scenarios.

**P13 — Macro, sector, financial transmission and relationship intelligence** (L; P11/P12/P07). Store official macro series with release vintages; explicitly distinguish industry-level mechanism, source-backed issuer exposure and measured numerical sensitivity (only if supported). Evidence-backed relationships (supplier/customer/competitor/commodity/sector/geographic); graph edges carry source, time, scope and status. 'Sector Ripple Map' explores **possible** pathways with separate verified vs inferred layers. **Gate:** unit/currency/revision tests; deliberately ambiguous company/commodity edges stay unresolved; no unsupported financial exposure values or synthetic causal labels.

**P14 — Watchlists, catalyst calendar, contextual alerts, thesis monitor** (L; P03/P08/P09/P12/P13). Local-first research collections and saved theses, technical and verified-event transitions, dated/uncertain catalyst calendar, 'What changed today?', deterministic digest and alert dedup. Optional external notifications need consent, rights and provider approval. **Gate:** alert triggers only on comparable published generations/new event revisions; duplicate suppression and retraction handling; no unapproved external messages.

### Wave D — Defensible research and candidate intelligence (P15–P18)

**P15 — Licensed point-in-time archive and replay** (XL; P01/P02/P03/P04; P11 only for contextual PIT enrichment; external data gate). Historized universe, delistings, issuer/instrument/listing mapping, financial-filing vintages where licensed, corporate actions and as-known-adjusted price reconstructions; immutable Parquet/DuckDB local research (or adapter alternative). Prove historical feature construction does not ingest future-known splits, dividends, restatements or constituent changes; outcome-return adjustments must be distinctly labelled. If P11 is available, incorporate document/news vintage and event `available_at` cuts without blocking market-only PIT on news-provider rights. **Gate:** deliberate future-known document exclusion; historical cohorts include delistings; rights/coverage metadata; if data unavailable, synthetic demo only and claimed results `BLOCKED`.

**P16 — Hypothesis lab and paper strategy evaluator** (XL; P15). Preregistered screening/return outcomes, benchmark baseline, rolling OOS, overlapping horizon treatment, corrections, survivorship/selection and realistic costs, immutable manifests, rejection rules. **Gate:** toy vectors reproduce independent outputs; negative controls; no same-close fill/after-close lookahead; no 'profitable' claims without lawful PIT evidence.

**P17 — Event research and cross-intelligence evaluation** (XL; P11/P15/P16). Event-time alignment, issuer/sector benchmark abnormal returns, event-date dissemination delays, clustering, confounders and multiple-trial corrections. Assess whether context adds incremental value to numeric signals in LOCKED OOS tests. **Gate:** null event effect tests, deliberately misdated event rejected, source revisions, clustered samples and credible uncertainty; descriptive association never marketed as causation.

**P18 — Advanced statistical candidates and regime diagnostics** (L; P16 for baseline quant models; P17 and P13 only for event/relationship-conditioned models, each optional and rights-gated; independent of P19). Factor redundancy, sector-relative ranks, risk/volatility regimes, limited candidate models and drift/rollback. **Gate:** preregistered target/baseline/method, reproducible OOS and meaningful measured incremental gain; failure leads to `REJECTED`, not a forced advanced feature. Default scoring unchanged without a separate approved promotion.

### Wave E — Governed AI and release readiness (P19–P21)

**P19 — Ask TrendRadar: optional AI research copilot** (L/XL; base P08/P09/P11/P12; P13 for relationship tools, P14 for Monitor, P16 for PIT tools, P17 for event-study tools, each independently gated; provider, privacy, source AI processing and budget approval before external activation). Primary research input + optional additional context; four modes Discover/Investigate/Explain/Monitor, typed read-only tool gateway, deterministic query plan, source/quote verified answer, contradictory facts and explicit uncertainty; strict tenant/user isolation if accounts are ever introduced, injection defenses, budget/rate limiting and telemetry. **Gate:** no arbitrary SQL/code/trading/score edits, no citations to absent docs, spend cap and off-switch, graceful no-AI mode. Cannot imply future market movement certainty.

**P20 — Cross-system hardening, performance, security and operations** (L; core P03–P14; optional P15–P19 either accepted or truthfully flagged off). Auth on mutating endpoints, dependency/security audit, job locks, provider failure/retry monitoring, backup/restore, offline and stale correctness, CI, full UX/a11y checks, performance profiles and cost/rights telemetry. **Gate:** security regression and restore drill, performance nonregression against measured P00 baseline, zero mixed-generation and unlicensed public data, failure-mode test matrix.

**P21 — Final integration, adoption/regulatory readiness and operator handover** (M; P20). Release candidate, cross-module journeys, full evidence packet, migration/rollback runbook, permission matrix, docs/ADR/provenance, staged production checklist and approvals. **Gate:** P00–P14 and P20 accepted for core release; P15–P19 accepted for full scope *or marked separately disabled/blocked*, with independently enabled tools verified. Product user-journey task results, data-entitlement audit, current SEBI regulatory-classification counsel review, and applicable DPDP privacy/consent/retention/data-rights readiness are explicit non-waivable gates for the relevant features. Owner approval required for actual deployment, push, schema mutation on production or paid activation. Never call a gated mock a real feature.

## 7. Quantitative and contextual quality specification

**Distinct evaluations, never one generic 'accuracy':**

| System | Unit of evaluation | Suggested metrics/fixtures | Promotion requirement |
|---|---|---|---|
| Market data | one bar/stock/session/price basis | missing/duplicate ratios, violations, delay, source reconciliation, corporate action invariants | zero unexplained critical corrupt bars in published cohort; explicitly excluded otherwise |
| Formula | one deterministic indicator result | golden oracle, invariance/property tests, 10 signal method docs, finite/null tests | reproduce `legacy_v1` fixtures; alternative method gets separate version |
| Ranking | one published comparable cohort | tie/null/eligibility parity, denominator, rank persistence | no silent cohort drift or late generation mixing |
| Event document | one source revision | schema, identity, four timestamps, rights, content hash, traceable source | 100% public claims link to allowed evidence |
| Event extraction | one labeled claim and entity link | precision/recall/F1 by taxonomy, ambiguity abstention, duplicate rate, contradiction preservation | predeclared quality threshold from reviewed labeled fixtures; no blind materiality score |
| Event study | an event / sample / horizon | event-time alignment, abnormal return baseline, clustered uncertainty, placebo tests, coverage | PIT source eligibility; locked OOS and missing confounders disclosed |
| Copilot answer | material factual claim & tool action | supported-claim precision, citation validity, prompt-injection cases, latency/cost | no unsupported financial assertion; no unapproved provider or action |
| User experience | a task and session | time-to-understand stock, time-to-reproduce screen, completion/errors, keyboard and field performance | measured improvement or no regression vs P00 and representative users |

**First principles:** (1) indicator mathematical correctness, (2) pattern rule validity, (3) association in historic observations and (4) out-of-sample tradable usefulness have separate evidence levels. Unavailable data, missing entitlement, insufficient history or unknown publication times must cause an explicit ineligible/unsupported outcome. Prevent spurious AI confidence percentages. Record all negative studies. Separate *news relevance*, *source verification*, *economic materiality* and *predictive usefulness*; no single fabricated 'news score' replaces these.

## 8. Product design and accessibility contract

**Navigation:** Market · Discover · Stocks · Intelligence · Compare · Watchlists · Research (gated) · Methodology/Data Quality. `Ask TrendRadar` is an integrated workbench panel rather than a separate opaque universe; in **no-AI mode** a user can still navigate sources and build typed screens manually.

**Stock view:** sticky issuer/instrument/exchange identity + canonical NSE session, score **with version and availability**, primary chart, factor decomposition, counter-evidence, invalidation criteria, 'Why Now' changes, descriptive **Risk** panel (lookback, vol, drawdown, beta, liquid turnover, gap-risk and limitations), events & corporate filings (verified/unverified), **Financials** panel (reported vs derived, fiscal periods, standalone/consolidated selector, normalized statements, ownership and revision/uncertainty labels), macro/sector relationships, source/rights disclosures. Technical context and document context have their own timestamps.

**Context view:** date-aware tabs for Corporate · Financial statements · News · Macro · Catalysts · Sector Ripple · Contradictions. Every issuer fact and ratio shows which filing, period and vintage it represents. Avoid comparing standalone quarters to consolidated years without a prominently documented transformation. Source badges show *source type* (exchange, issuer, official macro, news, hypothesis), not fake prediction certainty. One fact can have several evidence links with shared underlying publisher clearly grouped.

**Use visual density judiciously:** crisp sans text + tabular numerals, semantic colors with labels, muted contextual accents, accessible sort buttons, sticky table columns only when usable, responsive charts and source timelines, no overly glossy 'AI glow'. Show `NO DATA`, `NO RIGHTS`, `UNKNOWN DATE`, `CONTESTED`, `STALE`, `PARTIAL`, `UNVERIFIED`, `LOADING`, `FAILED` as distinct. Tables and graphs must remain usable at 390/768/1024/1440, keyboard interaction, reduced motion and accessible date/text rendering. Automated accessibility tooling alone is not proof of WCAG compliance.

**Illustrative user flows:**

1. **Morning briefing:** market session coverage → benchmark/sector moves → validated disclosure changes → today's watchlist events → click into opposing evidence. If live macro data absent, display as unavailable.
2. **Signal + event coincidence:** screener flags volume/RS → company filings timeline exposes dated announcement → user reads original source and counter-evidence → saves thesis; no causal claim.
3. **Research an oil-cost hypothesis:** typed filters + evidenced exposure edges → macro observation with units/vintage → user explores possible pathways and source references; sector-only inference labeled.
4. **Thesis monitor:** record validation and invalidation conditions → compare later generated rank / disclosure events → deduplicate and explain changes; preview before optional external notification.
5. **Historical event analysis:** eligible event source `available_at` → PIT issuer/benchmark → matched outcome with confounder caveat → experiment provenance; unknown rights means `BLOCKED`.

## 9. Engineering governance, session isolation, permissions and cross-phase integration

### 9.1 Permanent documents established in P00

- `docs/MASTER_IMPLEMENTATION_PLAN.md` (copy/update this v2.1, status `PROPOSED` until owner acceptance).
- `docs/IMPLEMENTATION_PROGRESS.md`: P00–P21 statuses, exact SHA, owner acceptance, prereqs, blockers, artifact and test links.
- `docs/ARCHITECTURE.md`: canonical issuer/instrument/listing identity, financial statements/revisions, corporate-action as-known/time/rights/version decisions and ownership.
- `docs/DECISION_LOG.md`: numbered ADRs and alternatives, including any superseded existing decisions.
- `docs/API_CONTRACTS.md` and `docs/DATA_MODEL.md`: v1 compatibility and proposed v2 schema, including issuer/instrument/listing, financial facts and revision identifiers, publication accounting states and PIT adjustment semantics.
- `docs/DATA_SOURCES_AND_RIGHTS.md` and `docs/CONTEXT_SOURCES_AND_RIGHTS.md`: each source's permission matrix for ingest/store/display/derived/redistribution/snapshot/third-party-AI/historical uses and activation status; maintain `REGULATORY_AND_PRIVACY_READINESS.md` when relevant.
- `docs/QUANTITATIVE_METHODOLOGY.md` and `docs/CONTEXTUAL_INTELLIGENCE_METHOD.md`: mathematics and evidence epistemology.
- `docs/TESTING_STRATEGY.md`, `docs/RISK_REGISTER.md`, `docs/RELEASE_CHECKLIST.md`, `docs/PRODUCT_VALIDATION.md` and `docs/REGULATORY_AND_PRIVACY_READINESS.md` (phase-appropriate, with evidence vs proposed labels).
- `docs/phase-reports/Pxx.md`: actual per-phase tests, diffs, limitations, decisions and owner signoff.

If a file already exists, **merge safely**; do not overwrite user work. No duplicated competing documents; use canonical internal links. Each Codex prompt will tell Codex to inspect these but will independently include architecture, scope and verification requirements.

### 9.2 Shared release contract (repeated in each future prompt)

- Start with `pwd`, branch, SHA, staged/unstaged/untracked work and instructions `AGENTS.md`; never reset, clean, stash, cherry-pick or overwrite pre-existing work without explicit authorization.
- Establish **actual** baseline: inspect manifest before assuming test command; distinguish code inspection from runtime verification; use disposable synthetic data and non-network tests. `AUTO_SCAN_ON_STARTUP=false`, `DISABLE_SCHEDULER=1` for safe backend smoke where applicable.
- Agree data meaning before adding APIs: identity, `session_date`, UTC `available_at`, provider, rights, quality, scan_generation, methodology version, claim/evidence provenance and error/missing states.
- Never make unauthorized production scans, production DB changes, public source redistribution, paid subscriptions, external alert sends, commit/push/deploy, credential exposure, or brokerage trades.
- Maintain both baselines and candidate behavior; no silent formula tuning, training on unavailable data or fabricated historical success. Every new feature has a safe degraded/off state.
- Verify test fixtures, frontend lint/type/build, backend tests, API contracts, representative browser/keyboard/a11y/performance where relevant; record exact commands and PASS/FAIL/BLOCKED.
- Each phase ends with a source diff summary, tests, migration/rollback, rights and secrets review, remaining risk and `AWAITING_OWNER_ACCEPTANCE` status. **STOP.** No next phase automatically.
- If the user shares logs, inspect actual evidence and issue either (a) an exact same-phase remediation prompt for missing gates, or (b) the next phase's one standalone prompt **only after the predecessor acceptance criteria are met**. User remains final approver.

### 9.3 Migration and rollback governance

Canonical v2 contracts are additive until stable, v1 is backward-compatible. SQLite schema changes use versioned migrations and backup/dry-run plus reversible transitions where possible. Scans/snapshots are immutable and content-hashed; never delete a previous good generation before new one is validated. Document/provider revisions must retain old claims and explicit supersession, subject to data retention rights. Disable experimental modules independently via flags; retain audit logs and their associated method revisions. Production changes require separate operator permission and rollback checklist.

### 9.4 External block handling

**No market data rights:** restrict live/public data and build adapter mocks, full derived-only feature if permitted, or explicit disabled state; do not bypass terms. **No PIT data:** ship a useful descriptive product and synthetic test harness; do not publish a backtest with historically unbiased labels. **No paid news feed:** official permitted source links + metadata-only timeline; no copied unlicensed article text. **No AI authorization:** functional deterministic filters, source browsers and human-readable evidence view remain intact. **No communication provider:** in-app only alerts; no external sends. **No production authorization:** provide a release candidate and manual deployment plan; do not silently deploy.

## 10. Global verification gates and definition of done

**Targets, not measured baseline values (P00 establishes measurements):** Product evaluation baselines (completion time, failure rate, interpretation accuracy) are first measured in P00/P06; compare with a consistent task script in P21, never invent improvement percentages. Regulatory controls are gated by counsel and per-rule effective dates.

- 100% input membership accounted as included, excluded or failed with reason (NOT 100% numeric signal coverage); publish only under explicit per-policy thresholds selected after observed baselines, with manifest hash/schema/rights integrity; no fixed 500 truncation; exactly one published generation per snapshot/API response.
- No published invalid calendar/bar/basis/timestamp combinations; UTC-aware v2 time and NSE session dates; no unknown observations silently assigned a neutral factor score.
- Every published scan and every material event/AI claim traces to source/method/time/rights; event article duplicates and contradictions treated distinctly; no unlicensed public text or AI-input flow.
- Deterministic old scoring fixture parity; new scoring and event-model candidates keep distinct method IDs, explicit acceptance or rejection, and never self-promote.
- Offline/API/snapshot parity for comparable generations, including error, stale, no-data, rights denied and partial states. **No fake freshness.**
- User journeys on 390, 768, 1024 and 1440 px pass browser, keyboard and screen-reader smoke (where tools present); zero critical/serious automated a11y findings on sampled routes; manual review records caveats.
- Performance tests report actual P00 and final consistent lab/field conditions. Provisional LCP <=2.5s/INP <=200ms are design aspirations, not falsely observed metrics; set finalized budgets after baseline.
- Quant/event experiments use licensed PIT membership, **as-known features versus realized outcomes**, explicit vendor adjustment vintages, action/filing timestamps, appropriate controls, corrections, chronological validation and adverse/negative outcomes; no purported predictive power from an unvalidated study.
- Copilot uses read-only typed allowed tools, citeable evidence and optional context, tested negative prompts, privacy and separately authorized API spend controls; base copilot does not depend on P17/P18, optional tools check their own accepted prerequisites; works in no-AI mode.
- Restore drill, dependency/security review, CI, documented source entitlement, current SEBI and phased DPDP obligations reviewed with qualified professionals where required, consent/retention/deletion/right-to-access tests where applicable, product task-completion validation and production release controls; complete per-phase reports and explicit user acceptance.

**Release tiers:** `CORE` = P00–P14 + P20–P21 accepted with P15–P19 separately declared `DISABLED/BLOCKED/EXPERIMENTAL` where lawful. `FULL_RESEARCH` = core plus P15–P18 genuinely validated on entitled data. `AI_ENABLED` = whichever tier plus P19 privacy/provider approval. *Never conflate these tiers*. Full promise only when all intended rights and evidence gates are satisfied.

## 11. How the user should execute one phase at a time

1. Take **only** `CODEX_PHASE_PROMPTS/P00_EVIDENCE_BASELINE_AND_GOVERNANCE.md` from the complete package. Run it in the actual TrendRadar checkout; provide the existing blueprint, earlier 17-phase plan, milestone ZIP and this master plan **if accessible to Codex**. The prompt is self-contained if those files are not accessible.
2. Codex works **only P00**, writes `docs/phase-reports/P00.md`, actual checks and local documents, and then stops, without committing/deploying.
3. Send me its full final answer and `docs/phase-reports/P00.md` (ideally status, test logs, diffs and blockers). I will audit P00, reconcile any changes from original remote, and review the P00 evidence; for P00 deficiencies, fix P00; only after acceptance use the packaged **P01 standalone prompt**.
4. Do not treat Codex self-report as acceptance; inspect evidence and agree the phase gate. A user explicitly requesting P01 early can receive it with risk disclosed, but the Codex prompt will refuse unsafe progression if prerequisites are genuinely unmet.
5. Repeat: **one phase, review, acceptance, next prompt**. The packaged independent phase prompts include complete v2.1 context; verify the latest accepted local ADRs and phase reports on each run, and adapt safely if current reality differs.

## 12. Decisive exclusions and research kill rules

Do not add broker trading/orders, unsourced 'bullish news sentiment' to the production score, autonomous external scanning of protected websites, arbitrary AI execution, invented supply-chain graph edges, predictive probabilities without a defined target, personal financial advice, unlicensed news mirroring, opaque paywall scraping, or backtests on current index survivors presented as historical live results. Do not select managed PostgreSQL, a graph database or vector DB merely because the product sounds ambitious; choose them when measured workload/quality needs justify a migration. Stop a model or feature when source rights are absent, entity-matching error is too high, cost exceeds demonstrated value, or locked OOS assessment fails.

**Single strongest recommendation:** **Make every discovery explainable and challengeable, and make every contextual claim traceable to a rights-cleared source and valid information time.** Then use design and AI to accelerate research, never to disguise unavailable evidence.


## 13. Complete prompt pack distribution and execution authority (2026-10-30 amendment)

All 22 independent, canonical phase prompts are now distributed in `CODEX_PHASE_PROMPTS/`. This **changes only distribution**, not the approval model. The owner may read every prompt in advance, but Codex must implement one phase only per session and confirm prerequisite acceptance, data rights and feature activation gates. In case of conflict, the phase manifest, this v2.1 master and accepted on-repo ADRs control over older short 22-phase or 17-phase materials. The supplied all-in-one prompt file is a review/search artifact; it is not intended to be executed in one Codex session.
