# DATA REFRESH AND ANNOUNCEMENTS PLAN

## Existing lifecycle (found in the code)
`./trendradar refresh --yes-contact-yahoo` → `cmd_refresh` (`tools/personal/trendradar.py`) → `refresh_scan.py` (original v1 scanner once; atomic new generation; app must be stopped; instance lock). Nothing else in the product contacts a provider. History, MTO, announcements and the journal were separate manual scripts. **Decision:** no parallel mechanism, no scheduler, no login item. The orchestrator is invoked by `cmd_refresh` after a successful scan, so "latest-data refresh" and "sync everything the forecast needs" are one owner-triggered action.

## Sequence (`tools/personal/refresh_all.py`)
1. **prices** (the scan; already done by `cmd_refresh`). Fail ⇒ stop; nothing else runs; forecast stays on the last good generation and is labelled STALE.
2. **history** (`history_backfill.py --mode backfill --refresh`, full re-fetch because adjusted history can shift): only if the research store's last bar is older than the scan's latest session. Fail ⇒ journal emission skipped (STALE); announcements/MTO still run.
3. **MTO** (new weekdays only, resumable). Fail ⇒ `MTO_STALE`.
4. **announcements** (incremental, below). Fail ⇒ `ANNOUNCEMENTS_STALE`.
5. **journal emit** if the freshness gate passes (research store last bar = origin; origin newer than the last journal origin); then `score` matured origins.
6. write `sync-status.json` (atomic) and print a one-screen summary.

Announcement/MTO failure never blocks the rest and never affects the default model (it uses neither). The UI says exactly which input is stale.

## Announcement incremental sync
* **Source:** the public NSE `corporate-announcements` feed. Probe result (19 Nov 2026): the market-wide date-range query returns every company in one response (4,890 records / 1,624 symbols for 8 days, 6.6 MB, no pagination). So an incremental refresh is **one request per ≤3-day chunk** from `watermark − 3 days` to today; a response with ≥10,000 records is split and retried in smaller chunks; per-symbol fallback (`symbol=`) only for a security whose own watermark is behind.
* **Conduct:** honest User-Agent, ordinary redirect following, no cookies replayed, no browser impersonation, ≥3 s between requests, stop on 401/403/429 or non-JSON, bounded retries with backoff.
* **Store:** `private-data/research/nse-announcements/raw/YYYY-MM.ndjson.gz` — immutable append-only raw records plus a sidecar index `index.sqlite` (or ndjson) with `(symbol, seq_id, content_sha256, first_seen_utc, last_seen_utc, version)`.
* **Idempotency/dedupe:** key `(symbol, seq_id)` (fall back to `(symbol, an_dt, attchmntFile)`); identical sha ⇒ no-op; **changed content ⇒ new version row, original retained, logged as a correction**.
* **Timestamps (all kept):** `event_time` (`an_dt`), `dissemination_time` (`exchdisstime`), `retrieved_utc`, `processed_utc`, `assigned_session` (`announce.assign_session`), feature availability = assigned session close. Rules: later of event and dissemination; after-close and date-only (00:00:00) go to the next session. A record first *retrieved* after its assigned session's close can never enter an origin earlier than its retrieval for **prospective** use (retrieval time governs the journal; the conservative event-time rule governs backtests).
* **Provenance and audit:** source URL template, request params, HTTP status, response sha256, row counts, classifier version (`CLASSIFIER_VERSION` in `announce.py`), manifest per sync run; schema-change detection (unknown/missing keys ⇒ run marked `SCHEMA_CHANGED`, nothing ingested).
* **Failure/partial:** each chunk is committed atomically (temp file + rename) and the watermark advances only past fully stored chunks, so an interrupted refresh loses nothing and the next run resumes.
* **Features:** the six announcement features stay RESEARCH_ONLY and are not in the default model; the sync keeps the data current so shadow candidates (F36 ensemble) can use it. Any new announcement feature needs its own registration (hypothesis, availability rule, incremental test, Holm).
* **Text safety:** nothing is sent to any AI provider; text is read only by deterministic rules (`announce.tag`).

## Freshness reporting
`sync-status.json` (`TR_SYNC_STATUS_V1`): per step `{status: OK|STALE|FAILED|SKIPPED|UNKNOWN, started_utc, finished_utc, rows_added, last_event_time, coverage, error, version}`. `service.py` exposes an allow-listed `freshness` block; the Forecasts page shows a strip (prices date, history last bar, MTO date, announcements last event, journal origins/outcomes). A forecast is never presented as fully refreshed while any required input is STALE/FAILED/UNKNOWN. Required for the default ranking: prices; required for the shadow combination: history; optional: MTO, announcements.

## Monitoring and tests
Counts per run, corrections per run, symbols with no announcements for >90 days (coverage), chunk sizes near the 10,000 cap. Tests: store idempotency, correction versioning, interrupted resume, watermark overlap, cap-split, schema-change refusal, poison test (no announcement before its assigned session), orchestrator failure matrix, API shape, UI wording; mutation-check the causality and idempotency tests.
