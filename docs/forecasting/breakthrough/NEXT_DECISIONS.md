# Next decisions after breakthrough cycle 1 · 25 Nov 2026

## Can continue autonomously (₹0, outcome-blind first)

1. **NSE securities-lending (SLB) reports.** **DONE (cycle 3): SLB_A1 FUTILE** (see CYCLE3_SLB_AND_RATINGS.md). Only the open-position ratio was tested; fee features are untested and are not reopened without the conditions in that receipt. Probe the historical field list and depth: is there a lending fee or price, or only quantities? Use a few files across years, under ADR-FC-01 (c). Go to a ranking pilot (+0.010 IC margin vs STACK_OPT) only if a dated fee or borrow-pressure field exists for most F&O names.
2. **Credit-rating actions.** **DONE (cycle 3): PARKED.** Direction is unreadable from metadata for 89% of disclosures, so the number of adverse actions is unknown (6 identified). *(Wording corrected in the closure audit; it first said "adverse events are rare".)* Original plan: (ICRA/CRISIL/CARE/IndRa). Run an outcome-blind census of rating actions on liquid-250 issuers per year, with publication timestamps. Only a specialist downside or range study, never a broad point claim.
3. **Prospective STACK ranking record.** **DONE (cycle 2):** STACK_FWD_v1 is registered and its pipeline tested. It needs a weekly manual `emit`; see the owner table below.

Each needs its own registration before outcomes. None is expected to reach rank IC 0.20 (the point-MAE requirement); their realistic target is ranking.

## Genuine blockers needing the owner

| Blocker | Exact request | Why it matters |
|---|---|---|
| External backup | A destination (external drive or your own encrypted cloud folder). About 8.5 GB in total: 140 MB of source, 7.8 GB of research, 0.55 GB of workspace and backups | The local checkpoint is restore-tested but sits on the same disk |
| Point-in-time analyst expectations | A spend or entitlement decision (LSEG I/B/E/S PIT, FactSet Estimates PIT, or WRDS via an institution), with the sample spec in `ANALYST_REVISIONS_ACCESS_DECISION_20261125.md` | The only dense, information-distinct source not held. Realistic for ranking, not for the +0.10 pp point margin |
| RANGE_IV_v1 Friday steps | Run `emit` / `status` after the Friday close and before Mon 09:15 IST | The prospective range study needs counted weeks |
| STACK_FWD_v1 weekly emit | **After** the Friday refresh has finished **and after the RANGE_IV_v1 emit** (exchange files; corrected in the closure audit), and before Mon 09:15 IST: `backend/.venv312/bin/python tools/personal/stack_fwd.py emit`, then `status`. It takes about 5 minutes and must not run during the refresh | The ranking confirmation needs 156 counted weeks |

## Not worth pursuing (evidence)

- More combinations or architectures over the held experts: futile, hindsight ceiling 0.063.
- Market timing: every attempt loses.
- Clock or label refinements: they move members by about 0.02 pp.

## Closure-audit guardrails (25 Nov 2026)

**Vendor analyst estimates:**
- Seek only a legitimate institutional entitlement (e.g. WRDS or a university/employer licence the owner already holds) or a sample the vendor has authorised.
- No purchase, trial or vendor contact without the owner's written approval of scope and spend.
- The realistic use is ranking (+0.010 IC margin), not the broad point target.

**Untested free leads, in priority order:**
- These are source-feasibility checks only (no label mining).
- Each runs only if it is genuinely new against `RESEARCH_CROSSWALK.md`.
- Each measures, outcome-blind, before any returns are read:
  - history depth with first-publication timestamps;
  - the revision policy;
  - issuer mapping and reach on liquid-250 rows;
  - power for the stated margin.

| Priority | Lead | Why this rank | Main risk |
|---|---|---|---|
| 1 | Daily power-supply position (Grid-India / CEA) | Exposure-specific supply/demand data, published daily with dates; maps to power and coal issuers | Sector-limited (≈ 3% of rows): a specialist sector study at best |
| 2 | DGCI&S trade statistics | Commodity-level export/import data, mappable to exporter sectors | Monthly, released with a lag of about six weeks; weak firm mapping |
| 3 | Government procurement (eProcure/GeM) | Award amounts for listed suppliers | Overlaps the bounded order-award result (bound 0.066 pp even with every amount known) |
| 4 | GDELT news events | Broad and free | Not exposure-specific; Indian-issuer entity matching unverified; announcement studies were NOT_SUPPORTED |

None of these was started in the closure audit.

## Post-night (25 Nov 2026)

- **STACK_FWD_v2:** only with a lawful dated sector classification, at least yearly for 2019–2026 with verified rights, or as a new study with data-derived as-of peer groups. See `POST_NIGHT_ACCEPTANCE_20261125.md`.
- **GDELT successor:** only with two human annotators and fresh frozen gates.

