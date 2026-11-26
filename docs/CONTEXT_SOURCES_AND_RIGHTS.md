# Context sources, capability gaps and rights — P00

## P13 activation boundary (1 Nov 2026)

P13 is implementing a **synthetic-only** macro and economic relationship layer. The P10 catalogue lists `rbi_statistics`, `mospi_catalogue` and `licensed_commodity_feed` as reference candidates, all `RIGHTS_BLOCKED`; no live FX, bond-yield, global benchmark or issuer-relationship source has a reviewed agreement or adapter. A public data page, official release or company filing does not by itself grant ingestion, retention, derived calculation, historical use, excerpt display or redistribution rights. Each real series and issuer edge will require a source/use-specific P01 rights record, release-vintage and identity review, retention terms, and separate owner/legal approval before activation. P13 fixtures make no claim about authentic coverage, actual issuer exposure or effect size. Public snapshots, AI processing, external alerts and paid services remain disabled. See [P13](phase-reports/P13.md) for implementation status.

Status vocabulary: `NOT_IMPLEMENTED`, `PARTIAL`, `IMPLEMENTED`, `VERIFIED`. Source availability below means a reference portal exists, not data use permission. All actual license/action rights remain `UNKNOWN` or `REQUIRES_APPROVAL`; see [market rights](DATA_SOURCES_AND_RIGHTS.md). No context adapter or provider was run.

| Capability/status | Current file or none | Available source | Rights status | Required identity and clocks | Phase | Risk |
|---|---|---|---|---|---|---|
| Exchange filings/disclosures: NOT_IMPLEMENTED | none | [NSE corporate filings](https://www.nseindia.com/companies-listing/corporate-filings-announcements) | UNKNOWN for ingest/retain/display/AI/public | filing ID, issuer, publication/dissemination/retrieval | P10 | High |
| Corporate actions: PARTIAL | `data/fetcher.py` adjusted bars only | Exchange disclosures | UNKNOWN | listing/instrument, announcement/ex/effective/available | P02/P10 | High |
| Annual/quarterly statements and revisions: NOT_IMPLEMENTED | none; `fundamentals_cache` ratios are metadata | Exchange/company filings | UNKNOWN | issuer, period, basis, filing revision, availability | P10/P11 | High |
| Financial fact taxonomy/ownership: NOT_IMPLEMENTED | none; metadata ratios only | Filings/shareholding patterns | UNKNOWN | issuer/instrument, taxonomy, units, revision | P11/P12 | High |
| Primary document ID/evidence spans: NOT_IMPLEMENTED | none | Filings portal | UNKNOWN | source ID, revision hash, offset, clocks | P10/P11 | High |
| Licensed news: NOT_IMPLEMENTED | none | Vendor needed | REQUIRES_APPROVAL | publisher/license, document ID, clocks | P10 | High |
| Official macro vintage: NOT_IMPLEMENTED | none | [RBI releases](https://statistics.rbi.org.in/), [MoSPI catalogue](https://esankhyiki.mospi.gov.in/catalogue-main) | UNKNOWN per series/action | series, release vintage, published/available | P10/P13 | Medium |
| Issuer/listing entity link: PARTIAL | `data/universe.py` ticker/name; ISIN dropped | CSV | UNKNOWN provenance | issuer/instrument/listing, effective aliases | P01/P11 | High |
| Event taxonomy, dedup, cluster: NOT_IMPLEMENTED | none | Filings/news if permitted | UNKNOWN | event and source IDs, available_at | P11 | Medium |
| Contradictory claims/catalysts: NOT_IMPLEMENTED | none | Filings/news if permitted | UNKNOWN | evidence/revision IDs and event clocks | P11/P12/P14 | Medium |
| Sourced relationships and macro transmission: NOT_IMPLEMENTED | none | Filings/official macro | UNKNOWN | dated edge, issuer/sector, source and clocks | P13 | High |
| Watchlist alerts: PARTIAL | `frontend/lib/watchlist.ts` localStorage only | Internal signal snapshots | UNKNOWN for external sends | user, generation, event, available_at | P14 | Medium |
| Historical event study / available_at archive: NOT_IMPLEMENTED | none; `backtest.py` stub | Entitled PIT data needed | REQUIRES_APPROVAL | PIT issuer/listing, price/action vintage | P15–P17 | Critical |
| Source-grounded AI copilot: NOT_IMPLEMENTED | none | Provider and source grants needed | REQUIRES_APPROVAL | citations, tenant, source rights, clocks | P19 | High |

Source/action approval must separately cover bulk download, retained text, excerpts, derived statistics, public snapshots and third-party AI input. The [NSE data policy](https://www.nseindia.com/static/market-data/nse-data-policy) is agreement-specific. [NSE Indices subscriptions](https://www.niftyindices.com/offerings/data-subscription) are separately described. RBI/MoSPI public catalogues do not establish this application's license. yfinance's software license does not grant Yahoo data rights; verify its [legal notice](https://github.com/ranaroussi/yfinance#legal-stuff) and underlying terms. Owner/legal review required before activation or redistribution. Retention, geography, attribution and revocation are UNKNOWN for each real dataset.

## P10 source inventory and per-source authorization record (1 Nov 2026)

**Discovery is not authorization.** The catalogue lives in `backend/app/context/sources.py` and is surfaced read-only at `GET /api/v2/context/sources` and the flagged `/sources` page. No candidate below was contacted, scraped or verified in P10; every "UNKNOWN" is a literal unknown, and the P01 `RightsRegistry` has **no record** for any of them, so each is `RIGHTS_BLOCKED`. The rights vocabulary is the P01 `Operation` set over three document fields (`document_metadata`, `document_excerpt`, `document_text`); thirteen decisions are reported per source (ingest, retain metadata/text, display metadata/excerpt/text, internal calculation, derived data, public snapshot, redistribute, third-party AI, historical research, external alert).

| Source ID | Operator / route | Capability, auth, history, rate limit, cost | Rights status | Mode today | Owner gate before any use |
|---|---|---|---|---|---|
| `nse_corporate_announcements` | NSE corporate filings portal (reference page only; no API or licence verified) | all UNKNOWN; cost UNKNOWN_UNTIL_CONTRACT | UNKNOWN for every operation (governed by the NSE data usage policy and any agreement) | `RIGHTS_BLOCKED` | Reviewed agreement per operation, legal review, and a separately written adapter |
| `bse_corporate_announcements` | BSE announcements portal | all UNKNOWN | UNKNOWN | `RIGHTS_BLOCKED` | same |
| `company_ir_pages` | each issuer's website | terms differ per issuer; none reviewed | UNKNOWN (a public page is not a licence to copy or redistribute) | `RIGHTS_BLOCKED` | per-issuer review |
| `rbi_statistics` | RBI statistical catalogue | public catalogue reference; releases are revised, so vintage must be kept | UNKNOWN | `RIGHTS_BLOCKED` | licence/terms review per series |
| `mospi_catalogue` | MoSPI official statistics catalogue | as above | UNKNOWN | `RIGHTS_BLOCKED` | same |
| `licensed_news_vendor` | vendor not selected | VENDOR_CONTRACT; paid, cost unknown | REQUIRES_APPROVAL | `RIGHTS_BLOCKED` | explicit owner approval of a vendor and contract; a chat subscription does not pay for a runtime API |
| `licensed_commodity_feed` | vendor not selected | VENDOR_CONTRACT; paid | REQUIRES_APPROVAL | `RIGHTS_BLOCKED` | explicit owner approval |
| `synthetic_filings`, `synthetic_financial_reports`, `synthetic_ownership`, `synthetic_macro`, `synthetic_news` | in-memory fixtures at the reserved host `fixtures.trendradar.test` | free; no request, credential (news needs a fixture key `TR_CONTEXT_SYNTHETIC_NEWS_KEY`) or cost | fixture-only grants for ingest/retain/display/internal calculation; **explicit denial** of public snapshot, redistribution, third-party AI and external alerts; derived data and historical research left UNKNOWN (denied) | `SYNTHETIC_ONLY` when `TR_CONTEXT_FIXTURE_MODE=1`, else `DISABLED`; news `UNCONFIGURED` without the key | not evidence about any real source |

Fixture verification is **not** real-data authorization. Retention follows the agreement's `retention_until` when present, else a 30-day fixture default for stored text; metadata retention follows the agreement. Revocation, expiry and denial are enforced both at storage time (`reconcile`) and at read time (the API re-evaluates display, retain and retention on every request).

## P11 derived-data rights (1 Nov 2026)

Deriving events, claims and financial facts from a stored document needs, per source and at the time: `retain` (metadata and text), `derived_data` on `document_text`, and `internal_calculation` for derived figures; showing them needs `display` of metadata and of the excerpt (the evidence passage) and unexpired retention of the text. P10 deliberately left `derived_data` UNKNOWN (denied); the P11 fixture registry (`fixture_registry_with_derived`) adds exactly that grant for the five synthetic sources and nothing else (no AI, redistribution, public snapshot or historical-research grant). Every real source still has no record at all, so deriving anything from a real document is denied. Optional model extraction additionally needs `third_party_ai` on the exact source and field, which no source has.

**Recovery verification:** P11 read-side ratios, persisted derived figures and computed claims now recheck `internal_calculation` on each request, and reconciliation withholds restricted derived content after revocation. Historical as-known access is still evaluated under current rights and retention. Independent security probes passed in disposable databases; this changes no real-source authorization or public audience decision. See [P11](phase-reports/P11.md).

## P13 result (2 Nov 2026)

P13 consumed no real source. Its synthetic macro series and relationship edges reuse the P10 fixture sources and the `HISTORICAL_RESEARCH` fixture grant added only in test fixtures; the production fixture registry still has no historical-research grant, so as-known reads are denied by default. `rbi_statistics`, `mospi_catalogue` and `licensed_commodity_feed` remain `RIGHTS_BLOCKED`. Derived relationship display needs the same retain/display/derived-data grants as P11 and is unauthenticated (RB-P13-01).

## P14 (2 Nov 2026)
Alerts, catalysts and digests re-check P01 rights at read time (retain + display + derived-data for metadata; the technical generation's own rights gate for technical alerts). External notification is a separate right (`EXTERNAL_ALERT`): the fixture registry denies it, so delivery carries only generic text. No real provider or recipient is permitted.


## 3 November 2026 — P17 technical checkpoint

P17's source projection uses P11 evidence access and original spans, not an independent entitlement evaluator. Every archived claim is rebound to the current rights-checked P11 record. Export requires original-source TEXT/META redistribution and archive export rights; empty or partial revoked projections fail full-source digest equality. Synthetic fixture grants are declared explicitly in test scripts and never alter real source policy. Missing licensed history remains BLOCKED_FOR_REAL_DATA. Source withdrawal, retention expiry or rights revocation invalidates derived studies; no AI processing, notification or public export is enabled.


## 4 November 2026 — P17 final technical gate

P17 source-rights/export race repairs were independently verified and regression-tested. Default technical-only views exclude optional context archive kinds, so context denial/withdrawal leaves their fingerprints unchanged. Synthetic fixture grants remain test-only declarations, not legal rights for real material.

## 4 November 2026 — P18 technical checkpoint

P18 reads P17's EVENT_EVIDENCE archive kind only through the lazy synthetic-only optional path; it adds no source and does not weaken P11/P17 original-source rights. P17 owner acceptance is read from the phase register table by an exact-token parser.


## 4 November 2026 — P18 owner-acceptance policy

P18 acceptance changes no contextual source grants or P17/P11 projection rights. P19 remains separately authorized only for local synthetic/mock implementation; all external AI and source-data third-party processing remain closed. A chat subscription is not runtime API credit authorization.

Evidence: [P18 current acceptance](phase-reports/P18.md#10-final-owner-acceptance-audit-and-defensible-fail-closed-disposition), [receipt](phase-reports/P18-evidence/owner-acceptance-20261104.json).


## P19 governed copilot — implementation checkpoint, 4 November 2026

P19 treats retrieved passages as untrusted quoted data. A filing, news passage, analyst question or provider output cannot grant a tool, tenant permission or processing right. Factual citations must come from the actual rights-filtered retrieval inventory, with source/document vintage, excerpt binding and identity. Third-party AI text processing remains independently denied/unapproved. Source secrets and revoked/non-displayable passages must be withheld. Final rights/revocation and negative-corpus verification are required before P19 can be declared independently verified.

## P19 corrected implementation policy — 5 November 2026

Filings/news/financial passages are untrusted DATA in P19, not instructions or permissions. Claims reference only actual accepted-service source/document/revision/span/hash inventory. Missing/sensitive/unlicensed/expired material passages and dependent claims are withheld. Metadata-only reports are explicitly limited and unverified; no fabricated link is rendered from model output. Source-wide operational totals have no historical snapshot contract and are unavailable as-of; issuer document reads retain cutoff filtering. Current retention expiry and rights are checked through final release/citation reads. No unlicensed article processing or third-party transfer is authorized. [P19](phase-reports/P19.md).


## P21 note (9 November 2026)
See [`phase-reports/P21-evidence/rights-matrix.md`](phase-reports/P21-evidence/rights-matrix.md) for the generated 13-use matrix of every catalogued source (default-deny confirmed, now and 10 years ahead). Discovery is not authorisation.
