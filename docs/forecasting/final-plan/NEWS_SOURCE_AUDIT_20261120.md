# News source and historical-coverage audit (20 Nov 2026)

Scope: the news amendment of 20 Nov 2026 (company facts, global/Indian official releases, sector/global context, broader publisher text). Probes were one paced request per URL with an honest User-Agent, no cookies and no bypass (`tools/personal/news_source_audit.py`, raw results `private-data/research/news/source-audit.json`). A probe shows what a URL serves **today**; it does not show historical completeness, rights or revision behaviour.

| Source | Probe result (20 Nov 2026) | Historical depth | Time semantics | Caps / limits | Status |
|---|---|---|---|---|---|
| NSE corporate announcements (existing store) | 514,924 records, 99% of panel symbols active in last 90 days | 2007-2026 | `an_dt` always; `exchdisstime` **missing for all of 2007-2019 and 56% of 2020** | one request returns all companies for a date range; split at 10,000 | IN USE; timing grade AN_ONLY before 2020 |
| NSE quarterly-results filing list (`corporates-financial-results`) | 200, one symbol returned 130 filings | **2005 onward**, consolidated and standalone, old (HTML) and new (XBRL) formats | `broadCastDate` and `exchdisstime` per filing (an exchange dissemination time, not available in the announcement feed before 2020) | per-symbol request; no values | PILOT tool written (`nse_results_listing_sync.py`) |
| NSE results values (`results-comparision`) | 200, 5 most recent quarters with revenue, total income, net profit, EPS and many more | **latest 5 quarters only** per request | filing create date | per-symbol; deeper history needs per-filing XBRL (new format) or HTML (old format) fetches (about 30 quarters x 499 symbols = 15,000 files) | STAGED, not started |
| RBI press-release / notification / speech RSS | 200 each | **latest 10 items only** (press releases back to 18 Nov 2026) | `pubDate` in IST without a zone | none (tiny feeds) | prospective collection only |
| RBI press-release archive page | 200 (149 KB listing page) | unknown; needs page-by-page collection | publication date on page | coverage unverified | NOT_RUN |
| Federal Reserve FOMC historical and calendar pages | 200 | 2007-2027 scheduled meeting dates parsed exactly (8 per year; 2020 = 7, one cancelled; unscheduled calls excluded) | meeting end date; statement about 14:00 US Eastern; the effect on the Indian session is computed | none | ADAPTER BUILT and pilot run (v10) |
| Federal Reserve monetary press RSS | 200, small | recent only | RFC date | none | not used |
| GDELT DOC API | **HTTP 429 on the very first request** from this machine | unknown | `seendate` (discovery date, not publication date; pre-April-2013 archive files are organised by occurrence date) | rate-limited; article-list cap 250; DOC API covers a rolling window | BLOCKED today; no rate-limit workaround attempted; GDELT static files not probed |
| Broader publisher text | none identified with free, rights-clear, historical full text | - | - | rights and coverage bias unknown | NOT_RUN |

**Concrete dependencies / blockers:** (1) numeric earnings history before the latest 5 quarters needs per-filing XBRL/HTML collection (about 15,000 files); (2) RBI history needs archive-page collection with unknown coverage; (3) GDELT is rate-limited for this client today; (4) exposure data (company-level or coarse sector channels with effective dates) does not exist, so ranking use of any global event is NOT_RUN; (5) every source's terms of use prohibit or are silent on automated collection; the owner's residual-risk decision (ADR-FC-01) covers local derived tables only.

**Evidence-versus-context separation (as the amendment requires):** the Forecasts page may show scheduled global events as *context* now (no predictive claim); the pilot below is a registered *exploratory* test; nothing here is a validated predictive contribution.

## Pilot results so far
* v10 (`preregistration-long-v10-news-risk.json`, hash `cc1b5e9a...`): scheduled-FOMC proximity features added to the v9 risk ridge. **NOT_SUPPORTED**: G better than B1 at 47.6% (ALL) / 47.8% (PIT250) of origins, winsorised mean difference -0.0011 / -0.0007, positive in 36% of calendar years; the small positive raw mean (+0.004) comes from the crash origins. This says nothing about news content or about ranking.
