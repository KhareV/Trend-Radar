# Data sources and rights ledger — P00

**P08 rights boundary (1 Nov 2026):** Screening reads only verified synthetic P03/P05 fixture generations under existing P01/P05 rights checks; the POST is disabled without explicit fixture mode. Browser cache/private snapshot evaluation uses the same synthetic-only envelope and a 403 revokes the shared P05 cache even if the rule changed while the request was pending. Export/share contains definitions only, no market rows. Real source collection, historical data, derived-result display/publication, redistribution and cloud/AI transfer remain default-denied pending source-specific grants and owner gates. See [P08](phase-reports/P08.md).


**P07 source decision (31 Oct 2026):** Market/sector analytics accept only checksummed `SYNTHETIC_ONLY` artifacts inside a P03 generation and require P05 fixture rights. `NIFTY_500` fixture evidence is labeled exact index; `^NSEI` is explicitly a Nifty 50 proxy. No real benchmark/classification/calendar vendor, credential, rate limit, paid tier or protected website is integrated; the no-cost path is disposable synthetic fixtures. Real retrieval, retention, calculation, display, public snapshot, redistribution/export, historical research, notification and third-party processing remain default-denied until source-specific agreements and owner gates are recorded. P07 export is disabled.


**P05 serving boundary (31 Oct 2026):** `/api/v2/serving` and private P05 snapshots are disabled for ordinary startup and accept only explicitly enabled `SYNTHETIC_ONLY` P03 fixture generations in disposable storage. The snapshot manifest lists rights for each exported synthetic field; any missing/unknown row rights or undeclared field fails validation, including when local checksums are recomputed. The browser resolver clears complete-generation caches on explicit 403 and records a non-data revocation marker when storage permits. This does not create a grant for yfinance, NSE, the checked-in CSV or the existing public `frontend/public/data`. Public snapshot publication and real-source display/redistribution remain blocked pending source-specific agreements and owner approval. See [P05 report](phase-reports/P05.md).

No entitlement document or owner grant was found. `UNKNOWN` means the corresponding external/public action remains disabled pending documented agreement and owner approval. Discovery of a public page is not permission to bulk ingest, retain, calculate, display, redistribute, snapshot or send to AI. Synthetic fixtures are allowed. See [context ledger](CONTEXT_SOURCES_AND_RIGHTS.md) and [P00](phase-reports/P00.md).

| Dataset/source | Collect | Store/retention | Display | Derived analytics | Redistribute/public snapshot | AI transfer | Historical research | Geography, evidence, revocation |
|---|---|---|---|---|---|---|---|---|
| yfinance Yahoo OHLCV and metadata, current code | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | No provider grant found; owner must inspect Yahoo terms and vendor contract; revoke/withdraw on changed rights |
| NSE market prices and constituent identifiers | REQUIRES_APPROVAL | REQUIRES_APPROVAL | REQUIRES_APPROVAL | REQUIRES_APPROVAL | REQUIRES_APPROVAL | REQUIRES_APPROVAL | REQUIRES_APPROVAL | [NSE policy](https://www.nseindia.com/static/market-data/nse-data-policy) describes agreement-based intended use and redistribution; exact rights and geography require agreement |
| NSE Indices Nifty membership | REQUIRES_APPROVAL | REQUIRES_APPROVAL | REQUIRES_APPROVAL | REQUIRES_APPROVAL | REQUIRES_APPROVAL | REQUIRES_APPROVAL | REQUIRES_APPROVAL | [Subscription page](https://www.niftyindices.com/offerings/data-subscription) directs EOD constituent requests; current CSV provenance/date unknown |
| Current checked-in CSV and static stock snapshot | Already present, origin UNK | Already present, period UNK | Public in repository/site path | Current score derives | Public static data already present; authorization UNK | UNKNOWN | Current membership only, PIT ineligible | Owner must establish source, permitted uses, retention and withdrawal procedure; P01 gate |
| Historical licensed price/membership/corporate actions | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN | No corpus or entitlement found; P15/P16 blocked for real outcomes |
| Synthetic local fixtures | VERIFIED_ALLOWED | VERIFIED_ALLOWED | Local only | VERIFIED_ALLOWED | No public data claim | No AI needed | Test only | Generated, no real securities/proprietary text |

Rights record template for P01/P10: source, dataset/version, contract ID and owner, allowed collection, storage/retention, internal display, derived analysis, end-user display, redistribution, public static export, third-party AI processing, historical/PIT use, geography, attribution, security obligations, expiry/revocation, approval evidence and last review. Unknown rights must not be inferred from software licensing. The 49 MB already under `frontend/public/data` is a current-state risk, not newly approved publication.

## P01 decision contract and activation gate

**P02 fixture boundary (TR-P01-ENV-001):** The new market calendar, bar, action and API contracts use generated local fixtures only. The existing yfinance transport is preserved as legacy behavior and is not granted new ingest, display, redistribution, public snapshot, AI or historical-research rights. `TR_MARKET_FIXTURE_MODE` exposes only an invented no-bars quality preview; it is off by default. Before a live adapter or public snapshot, the owner must provide a reviewed agreement covering each operation, geography, retention, attribution, revocation, provider version and cost; official session/action provenance and Python 3.12 runtime checks are separate gates. No new real-provider access or paid service occurred in P02.

`app/data/rights.py` now evaluates provider, dataset, jurisdiction, operation and asset/field against a reviewed agreement reference/version and expiry, revocation, retention and review dates. Operations are `ingest`, `retain`, `internal_calculation`, `display`, `public_snapshot`, `redistribute`, `third_party_ai`, `historical_research`, `derived_data` and `external_alert`. Unknown or conflicting records deny. No real-provider grant is bundled. The only in-code public grant applies to generated `trendradar_fixture` symbols and is labeled `SYNTHETIC_ONLY`; production-like real-source publishing remains blocked. No contract or subscription is claimed.

Candidate assessment remains: existing yfinance is a legacy transport with unknown new-use rights and no new credential; official NSE/NSE Indices market and membership sources require a specific agreement review, possible subscription, contract/version, geography, rate and retention terms and owner approval before ingestion/publication; generated fixtures require no external credential, data payment or source transfer. Costs and vendor limits are **unknown until a contract is reviewed**. The current local CSV has unknown provenance/effective date and is never advertised as current official membership. Any future rights revocation must disable restricted public/AI operations; the present default-deny route already blocks real data. The existing public snapshot risk remains open for owner review.

**P09 (1 Nov 2026):** the evidence and benchmark artifacts are `SYNTHETIC_ONLY` run-scoped artifacts evaluated by the existing P03/P05 rights gate before every release; a change of any artifact's rights class returns 403 `RIGHTS_BLOCKED` before integrity checks and clears browser caches. No real provider, benchmark index licence, corporate-action feed, financial statement or news source is connected or implied; Nifty index series, corporate actions and volume units for real data require the P01 rights matrix and owner approval (retrieve, retain, calculate, display, redistribute and historical research are separate decisions). Fixture verification is not real-data authorization.


## P10 document sources (1 Nov 2026)

P10 adds *document* sources (filings, statements, ownership, official macro, licensed news) alongside P01/P02 market-data rights. They use the same P01 `RightsRegistry` (absent record = denied) with dataset `documents` and fields `document_metadata`, `document_excerpt`, `document_text`. No real document source has any grant; all seven real candidates are `RIGHTS_BLOCKED` and nothing was requested from any of them. The full per-source record is in [Context sources and rights](CONTEXT_SOURCES_AND_RIGHTS.md#p10-source-inventory-and-per-source-authorization-record-1-nov-2026). The legacy `fundamentals_cache` is unchanged and remains metadata of unknown version and rights.

## P15 (2 Nov 2026)
No real-provider grant ships. A `LICENSED` archive dataset needs ALLOW for RETAIN + HISTORICAL_RESEARCH + INTERNAL_CALCULATION at archive time, and RETAIN + HISTORICAL_RESEARCH + INTERNAL_CALCULATION + DISPLAY at **every read** (re-decided just before a result is released): revocation, expiry and the end of a retention period are immediate. Unknown rights are denial. A `SYNTHETIC_ONLY` label is checked on every record kind (provider, source id allowlist, rights markers, calendar basis), so real data cannot be archived as synthetic. Rights-blocked data discloses only its id, kind and mode. Acquisition checklist for real use (BLOCKED_FOR_REAL_DATA): a licensed historical constituent source proven to include inactive/delisted listings, a real exchange calendar, a corporate-action history with declaration and availability instants, benchmark vintages, and counsel review of redistribution and DPDP obligations.

## P16 rights boundary (3 Nov 2026 recovery)
No licensed historical source is configured or activated. P15 RETAIN/HISTORICAL_RESEARCH/INTERNAL_CALCULATION/DISPLAY are checked now, before persistence and again after response assembly. Licensed exports additionally require REDISTRIBUTE and current COMMITTED dataset/hash bindings after serialization. Rights revocation withholds derived reports, folds, comparisons, reproduction hashes and exports. A historical grant never overrides current revocation. A distinct BACKTEST/DERIVED_DATA permission remains owner-pending (RB-P16-02); no rights-vocabulary approval is inferred. Controlled inference additionally requires EVERY input dataset synthetic; mixing a synthetic calendar with licensed observations cannot enable it. [P16](phase-reports/P16.md).


## 3 November 2026 — P17 technical checkpoint

P17 introduces no provider or licensed dataset. Synthetic sources and disposable databases only demonstrate mechanics; RB-P15-01 still blocks licensed-history empirical evaluation. Source historical/retention/display/calculation and archive rights are checked at reading and release. Current revocation, source/manifest changes and withdrawals scrub results and refuse reproduction/export. Original claim text/metadata export additionally requires current source REDISTRIBUTE for both TEXT and META, full current projection digest equality and a consistent fresh entitlement snapshot before and after serialization. Archive redistribution alone is insufficient. No contract, public redistribution or production approval is inferred.


## 4 November 2026 — P17 final technical gate

Final P17 technical verification adds no licensed source, agreement or real provider. Source projection and redistribution decisions share one fresh entitlement snapshot and full source-digest binding. Exports refuse empty/subset/revoked source projections and require original TEXT/META plus archive redistribution rights. RB-P15-01 and all existing real-data restrictions remain.

## 4 November 2026 — P18 technical checkpoint

P18 introduces no provider, licence or dataset. The independent rights/data gate for optional capabilities requires a non-empty archive in which EVERY loaded dataset is SYNTHETIC_ONLY plus `TR_P18_OPTIONAL_FIXTURE_MODE=1`; real or licensed data never opens it. Release (view, inference, shadow persistence, export) re-checks current rights immediately before the result leaves; a revocation withholds results and disables the model.


## 4 November 2026 — P18 owner-acceptance policy

P18 acceptance opens no real-source right. Controlled observation requires every loaded dataset SYNTHETIC_ONLY and an assertion in each existing PRICE_BARS manifest; a source declaration is not a licence or statistical proof. Current source rights are rechecked at release. No real provider, third-party AI transfer, public redistribution or deployment was activated.

Evidence: [P18 current acceptance](phase-reports/P18.md#10-final-owner-acceptance-audit-and-defensible-fail-closed-disposition), [receipt](phase-reports/P18-evidence/owner-acceptance-20261104.json).


## P19 governed copilot — implementation checkpoint, 4 November 2026

P19 reuses existing per-source/per-use rights decisions and current revocation checks. Retrieval/display permission is separate from THIRD_PARTY_AI, redistribution and external notification permission. All connected inputs remain SYNTHETIC_ONLY; no licensed article or real filing is sent anywhere. External providers remain disabled even if credentials are present. Rights are checked at retrieval and again before restricted answers/citations are served. Historical evidence cutoffs do not authorize reuse of currently revoked material. Optional historical tools read existing authorized results only; they do not register, lock, search, test or reproduce an experiment.

## P19 corrected implementation policy — 5 November 2026

P19 reuses the accepted rights and identity registries. Every allowlisted read enforces the actual use rights, dataset/generation pin, bounds, identity, cutoff and current authorization; optional capabilities require their own phase/store/rights gates. A final fresh pass and release check prevent current or mid-composition revocation from leaving restricted evidence authorized. External processing never occurs; denied THIRD_PARTY_AI rights cannot be bypassed by document/model/client text. Real-data licenses/public redistribution/AI-processing agreements remain unapproved. [P19](phase-reports/P19.md).


## P20 operational hardening — 6 November 2026

P20 preserves operation-specific source rights and current revocation. Ingestion now rechecks trusted authorization immediately before every retry after pacing/backoff; post-fetch checks still protect persistence. Source text cannot supply authorization. Recovery checks native candidate/lab checkpoints, independent latest authority and coupled generation integrity; missing current evidence fails closed. Backup integrity is not a licensing grant. Real providers, public redistribution, external AI processing and notifications remain unauthorized.


## P21 final matrix (9 November 2026)
The complete per-source/per-use matrix is generated from the real evaluator: [`phase-reports/P21-evidence/rights-matrix.md`](phase-reports/P21-evidence/rights-matrix.md). Result: 7 real candidate context sources × 13 uses = **0 allowed**; synthetic sources allow local fixture use only; public snapshot, redistribution, third-party AI and external alerts are denied for **every** source. Market-data rows above are unchanged (UNKNOWN / REQUIRES_APPROVAL). NSE-specific questions for counsel are C-06/C-07 in `REGULATORY_AND_PRIVACY_READINESS.md`. Nothing here is a licence.

**P21 note on the row "Current checked-in CSV and static stock snapshot":** the snapshot is `frontend/public/data/` — 503 tracked files, 49 MB, scan date 19 Oct 2026, in `origin/main`, served at `/data/*` by default and used as the legacy offline fallback. Its rights are UNKNOWN for every use (it derives from the yfinance-based v1 path). It is **excluded from the P21 release candidate and reported as a blocker finding** (R-P21-20, D-13); it is not removed from the working tree, git history or the remote by P21. `backend/data/nifty500.csv` (NSE constituents with ISINs) is likewise a licensing input.
