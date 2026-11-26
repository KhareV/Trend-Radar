P16 rights/security/integrity/concurrency audit: 2 HIGH, 4 MEDIUM, 13 LOW findings. No CRITICAL, and no code-execution path.

I edited no source and made no git writes. Scratch scripts are in /tmp/scr/audit_s/ (t1.py to t22.py, h.py, race_*.py), all against disposable synthetic worlds and TestClient or direct service calls. Baseline: `cd backend && .venv312/bin/python -m pytest tests/test_lab_api_p16.py tests/test_lab_lifecycle_p16.py -q` gave 55 passed in 83.56s.

## Findings

**1. HIGH. Grid cartesian-product memory/CPU bomb in the register path.**
- Where: `backend/app/research/lab/service.py:49-54` (`expand_grid`) and `:77` (the `> MAX_TRIALS` check runs after the full product is materialised). Number of grid keys is uncapped in `contracts.py:164-166`; only the values per key (at most 50) are limited.
- Reproduction (`/tmp/scr/audit_s/t3.py N`): POST `/experiments` with `top_n:[2]` plus N extra grid keys, each 50 values, referenced as `param` nodes in an `add` signal (about 24 nodes allowed). The cap is only enforced after the product is built.
  - N=3: rejected in 0.1s.
  - N=4: 1.9s.
  - N=5: my watchdog killed it at 1.95 GB RSS after 2.5s and it was still growing.
  - A 1.3 KB body is enough; `register` is not behind `_slot()`.
- Fix: cap the number of grid keys (6 or fewer). Compute `math.prod(len(v))` and return 422 before any expansion. Make `expand_grid` lazy, using `islice` up to `MAX_TRIALS+1`. Put `register` and `lock` behind a slot or rate limit. Add a regression test with 6 keys that asserts a fast 422 and bounded memory.

**2. HIGH. Rights decision fails open when the archive cannot be loaded.**
- Where: `service.py:421-427` (`_validity_reasons` returns `[exc.code]` on `LabError`/`ArchiveError`) and `:451` (`blocked` only recognises `RIGHTS*` or `REPLAY_DISABLED`). `lab_routes._open()` never checks that the archive is ACTIVE.
- Reproduction (`t7.py`): LICENSED world, run through TEST, then revoke rights. `get` correctly withholds. Then call `w.store.downgrade()` (or tamper the archive triggers). `GET /experiments/{id}` returns validity `INVALIDATED ['ARCHIVE_NOT_ACTIVE']` with `results_visible: True`, and `selection`, `test`, `trials` and `dataset_manifest` are all present. `GET .../trials` returns the full 9.6 KB fold tables. `ARCHIVE_STORE_TAMPERED` behaves the same. Rights could not be evaluated, so the result is shown.
- Fix: `results_visible` should be true only when the load succeeded and no reason is present. Treat any `open_data` failure, and `ARCHIVE_NOT_ACTIVE` / `ARCHIVE_STORE_TAMPERED` / `ARCHIVE_CORRUPT`, as withheld. Have `_open()` or the router dependency require the archive ACTIVE. Test: downgrade the archive, revoke rights, and assert that get, trials and compare withhold.

**3. MEDIUM. The "single-use" held-out window is reusable across experiments, and the family counter is self-declared.**
- Where: `service.py` `register`/`lock`; nothing records which test windows have been consumed.
- Reproduction (`t18.py`): run experiment A through TEST. Then register B with a different grid (chosen after seeing A's result), a different title and a different `research_family`. B locks, searches and tests on the identical window (`2025-06-30` to `2025-08-08`, `status: LOCKED_UNTOUCHED`) and reports `family_experiments: 1`, with no prior-exposure flag.
- A 1-character title change, or `[2]` versus `[2.0]` in a grid, also mints a fresh experiment id with a fresh test.
- Fix: keep a ledger keyed by (universe, benchmark, archive fingerprint cohort, test window). A new lock whose test window overlaps a consumed one must be refused, or flagged `TEST_WINDOW_PREVIOUSLY_EXPOSED` and excluded from any "untouched" claim. Derive the family from the content, not from a client string.

**4. MEDIUM. CSV/formula injection in export.**
- Where: `service.py:577-580` uses a plain `csv.writer`. `listing_id` is written verbatim, and the archive accepts any string (`archive_contracts.py:146-148` checks only that it is a `str`).
- Reproduction (`t11.py`): patch the fixture `lid` to `"=cmd|' /C calc'!A0+"+name`. The export row contains `...,=cmd|' /C calc'!A0+bbb,BUY,500,...`, so the `listing_id` cell starts with `=`. `order_id` starts with `t_`, so it is safe.
- The filename is safe: it comes from the regex-validated experiment id.
- Fix: prefix any text cell that starts with `= + - @ \t \r` with `'` (or a tab). Also validate listing ids against a charset at ingest. Add a CSV test.

**5. MEDIUM. Mid-run revocation is not scrubbed in `search`.**
- Where: `service.py:288-300`. Rights are checked only at the start (`_validity_reasons`) and once before `_select`. The trial loop persists every trial into the append-only table without a re-check.
- Reproduction (`t8.py`, mutable rights box flipped after the first trial): the result is `RIGHTS_REVOKED_DURING_SEARCH 403`, but 4 of 4 trial rows were computed and persisted, 3 of them after revocation. They cannot be deleted, and become "valid" again if rights are re-granted.
- `lock()` has no final `rights_revoked()` check at all. `run_test` is correct (see verified list).
- Fix: call `data.rights_revoked()` before each `lab.append`. Abort without writing. Consider stamping each record with the rights-check instant.

**6. MEDIUM. INVALIDATED experiments still export.**
- Where: `service.py:555-572`. It gates only on `results_visible` and the REDISTRIBUTE decision.
- Reproduction (`t12.py`): LICENSED world with all operations granted. Roll back the PRICE_BARS dataset. Validity becomes `INVALIDATED ['ARCHIVE_CHANGED','DATASET_WITHDRAWN']`, yet CSV and JSON export return 200 with a `LICENSED_DATA_RESULT` watermark and a `result_hash` that is no longer reproducible.
- Fix: require `validity.status == "VALID"` for export. Also decide whether `reproduce` and `get` should keep showing withdrawn-dataset results.

**7. LOW. Body-less state-changing POSTs are CSRF-able, and there is no Origin/Host check.**
- Where: `lab_routes.py:176-205` and the gate in `main.py:163-181`.
- Reproduction (`t2.py`): `POST /experiments/{id}/lock` and `/search` with `Origin: https://evil.example` and no body return 200. They need no CORS preflight and only the response is unreadable. Any web page the operator visits (or DNS rebinding) can freeze an experiment or burn the 2 search slots.
- Register and test are protected only by FastAPI's strict content-type: a `text/plain` body gives 422, which is good.
- Fix: require a custom header or JSON body on every POST, and validate Host/Origin in the gate.

**8. LOW. Several malformed inputs return 503 `LAB_INTERNAL_ERROR` with a logged traceback instead of 422.** Confirmed in `t4.py`, `t17.py` and `t21.py`:
- `{"op":[]}` or `{"op":{}}` (`signals.py:41`, unhashable `in OPS`).
- `{"op":"param","name":[]}` (`signals.py:60`).
- `const` value `10**400` (`signals.py:56`, `math.isfinite` raises OverflowError).
- Grid value `NaN`, `Infinity` or `1e999` (`service.py:53` `int()`).
- `eligibility.min_avg_traded_value: Infinity` (`digest_json` has `allow_nan=False`).
- Signal nesting of about 400 or more levels (`contracts.py:172`, "Circular reference").
- `archive_as_of` of `0001-01-01T00:00:00+05:00` or `9999-12-31T23:59:59-23:59`.
- Fix: `canonical_spec` runs before `signals.validate`; run signal validation first. Use `allow_inf_nan=False` and bounds on grid values and floats. Make the signal validators type-safe, and map `ValueError`/`OverflowError`/`TypeError` to 422.

**9. LOW. A poisoned experiment is permanently wedged.**
- Where: `service.py:303-312`, where `_trial` catches only `LabError`.
- Reproduction (`t5.py`): a grid param value of `10**400` registers (200) and locks (200). Search then returns 503 on every call, because `float(10**400)` raises `OverflowError` and nothing records a FAILED trial.
- Fix: catch `Exception` in `_trial` and record a FAILED trial with a generic reason. Bound grid values.

**10. LOW. A crash between the LOCK row and the rejected-trial rows is unrepairable.**
- Where: `service.py:127-128` returns early once a LOCK exists, and `:158-161` writes the rejected trials as separate commits.
- Reproduction (`t9.py`): with grid `[-1,0,2,3]` and a simulated crash after LOCK, a retried `lock` writes nothing. After search the selection shows `trials_total 2` and `trials_recorded 2` against `trials_expected 4`. The trigger then forbids backfill, so the "every configuration tried" count is permanently short. `manifest.rejected_at_lock` still lists them.
- Fix: write LOCK and the rejected trials in one transaction, or reconcile them before selection.

**11. LOW. Tamper evidence is weak.**
- Where: `registry.py:103-105` (trigger text only) and `:161-171` (an unkeyed per-row `digest_json`).
- Reproduction (`t10.py`): drop the triggers, rewrite a TRIAL payload together with its recomputed hash, delete another TRIAL row, and recreate the identical triggers. `get` reports validity VALID and returns the forged `validation_score` of 9.99.
- Nothing chains the records, and `get` does not check `manifest.spec_hash`, `selection.lock_manifest_hash` or `test.lock_manifest_hash` against the stored rows. Table definitions are not verified.
- Fix: add a `prev_hash` chain rooted in the spec hash and lock manifest hash, with those cross-checks in `get`; use an HMAC keyed outside the database, or an external anchor, if tamper-evidence is a stated goal.

**12. LOW. The lab database is created world-readable.** `lab.sqlite` is mode 0644, while the archive is 0600. It holds results derived from licensed data. `registry.py` has no chmod (the archive does this at `archive.py:157-158`).

**13. LOW. No distinct "backtest" or derived-data right.**
- `Operation` has no BACKTEST value, and `DERIVED_DATA` is never consulted. The lab reuses the P15 `READ_OPERATIONS` (RETAIN, HISTORICAL_RESEARCH, INTERNAL_CALCULATION, DISPLAY).
- It persists listing-level fills and prices in the lab database. CLAUDE.md and the P16 prompt both say backtest and derived-calculation rights are separate.
- Fix: add and require an explicit operation, or document the proxy as an owner decision.

**14. LOW. `code_hash` omits modules whose logic changes numbers or rights decisions** (`service.py:30`). Not hashed: `app/data/rights.py`, `app/data/identity.py`, `membership.py`, `market_calendar.py`, `market_contract.py`, `research/archive.py` and `archive_builders.py`. Editing any of them changes results without raising `METHOD_CHANGED`. The hash is also cached per process.

**15. LOW. Unthrottled amplification and unbounded growth.**
- Every `GET experiment`, `trials`, `compare` (up to 5 times), `capabilities` and `lock` reloads and hash-verifies all archive partitions (`validity` calls `load_view`).
- Only search, test and reproduce use `_slot()`, and it is process-local (`BoundedSemaphore(2)`).
- There is no cap on experiment count, DB size or response size. A single `GET` was 205 KB after 200 KB specs; 30 registrations added 6 MB.
- Search takes 5s with `draws=200` and `resamples=5000`. The time budget (90s) is checked only between trials, and `run_test`, `reproduce` and `_select` are unbudgeted.
- `MAX_PAYLOAD` is checked after the full `json.dumps`. An oversized SELECTION or TEST payload would wedge the experiment (422 forever).

**16. LOW. OpenAPI and `/docs` advertise 11 lab routes when `TR_LAB_FIXTURE_MODE` is unset** (`t19.py`). The gate in `main.py` covers paths only.

**17. LOW. Free-text fields accept control and bidi characters.** `title` and `hypothesis` accepted `abc‮⁦evil\x00\x1b[31m` and echo it in list and compare. A right-to-left override can spoof titles in the UI. Normalise to NFC and reject Cc/Cf characters.

**18. LOW. The fixture server relies on its caller for safe environment.**
- `frontend/tests/v2/serve_lab_fixture.py` binds 127.0.0.1 only, uses `mkdtemp` (0700) and sets only the lab and replay variables. It does not pin `SQLITE_DB_PATH`, `AUTO_SCAN_ON_STARTUP` or `DISABLE_SCHEDULER`.
- Safety depends on `playwright.v2-lab-live.config.ts` passing `AUTO_SCAN_ON_STARTUP=false` and `DISABLE_SCHEDULER=1`. Launched by hand with `AUTO_SCAN_ON_STARTUP=1` in the shell, it would start a real scan from the lifespan.
- The lifespan also opens the v1 database at the relative `market_predictor.db`; `frontend/market_predictor.db` already exists from these runs (gitignored).
- Temp directories are never cleaned. `build_lab_fixture.py` writes to the caller-supplied argv path. Force the safe variables inside the scripts with `os.environ.update`.

**19. LOW. Concurrent losers get 409, not an idempotent result.** See the races in the verified list. This is safe but not idempotent: the loser gets `RECORD_ALREADY_EXISTS` instead of `test_already_evaluated`.

## Verified OK (tried)

**Default-deny**
- With the flag unset, every route returned 403 `LAB_DISABLED` with no-store.
- Bypass attempts all failed: percent-encoded segments, `/./`, `/../`, `%2F`, trailing `#`, HEAD, OPTIONS, TRACE and `X-HTTP-Method-Override`.
- `//api/...` and upper-case paths do not route at all (404).
- Content-Length `abc`, `-1`, `+5`, `1e3`, leading space and 99999999999 gave 400. 262145 gave 413. A missing length or chunked body on POST gave 411. PUT, PATCH and DELETE gave 405.

**Input handling and DSL**
- Path ids with trailing newline or `%0A` give 422 (pydantic uses Rust regex). `compare` uses `fullmatch` and rejects them.
- `Content-Disposition` is built only from a regex-validated id and `Literal["csv","json"]`.
- The signal DSL is a closed vocabulary of 9 ops with exact key sets, a node cap of 24 and a depth cap of 5. There is no eval, exec, subprocess, pickle, network or file access in `app/research/lab/*.py` or `lab_routes.py` (grep).
- All SQL is parameterised; f-strings in DDL use constants only.
- The signal validators' unsafe inputs produce typed errors, not code execution.

**Registry and concurrency**
- Triggers hold: `UPDATE` and `DELETE` abort, a TRIAL needs a LOCK and no SELECTION, a SELECTION needs a LOCK and no TEST, a TEST needs a SELECTION, and LOCK/SELECTION/TEST are single-key.
- Three real OS processes racing `search` produced exactly 1 SELECTION and 2 TRIAL rows (losers 409).
- Three processes racing `run_test` produced exactly 1 TEST row (losers 409).
- `search` racing `run_test` gave `NO_SELECTION_RECORDED` for the test. No double consumption was possible.
- Register is idempotent. The experiment id is the first 24 hex of the server-computed spec hash, so a client cannot choose or forge it.
- Wrong-order and duplicate appends are refused by the database itself.
- Bad ints, huge ints and 1e9 values in the three standard grid keys are recorded as REJECTED trials.

**Rights**
- Against a LICENSED world, revoked, empty and denied registries all withhold selection, test, trials, manifest and `dataset_manifest` in `get`. The `trials` endpoint returns 403, `compare` withholds, export (CSV and JSON) returns 403, and `reproduce` returns `reproducible:false`. Only metadata remains: `spec`, `state`, `trials_recorded`, the validity reasons and titles in the list.
- Export with only RETAIN, HISTORICAL_RESEARCH, INTERNAL_CALCULATION and DISPLAY granted gives 403 `EXPORT_NOT_LICENSED`. It passes only with REDISTRIBUTE granted.
- The REDISTRIBUTE check is fail-closed: an unknown dataset or missing rights falls to dataset `""`, and `decide()` returns DENY.
- The spec has no rights or label field, so synthetic and licensed cannot be relabelled through it.
- A mid-run revocation inside `run_test` raises `RIGHTS_REVOKED_DURING_TEST` (403) and writes 0 TEST rows. The single use stays available (`LOCKED_UNTOUCHED`).

**Other**
- Paths: `configured_lab` rejects relative paths and any path containing a `public` or `static` segment. The lab writes only its own database, nothing to the archive or P03 stores. Export is in-memory.
- Errors: responses carry only `{schema_version, code}`. No SQL, path or trace is returned. Everything is `no-store`, including the 4xx from the gate.
- Frontend: no `localStorage`, `sessionStorage` or `dangerouslySetInnerHTML` in the lab components or `lib/lab`. `saveBlob` sanitises the filename.
- `/test` enforces the confirmation literal.

## Existing tests do not cover
- The grid-product bomb.
- NaN, Infinity, huge-int and unhashable-op inputs.
- Archive-inactive or tampered fail-open.
- Mid-search revocation persistence.
- CSV injection.
- Export of an INVALIDATED experiment.
- Test-window reuse across experiments.
- Lock-crash recovery.
- Multi-process races.
- 429 / `LAB_BUSY`.
- Body-less cross-origin POST.
- OpenAPI disclosure.
- Recomputed-hash tamper.
- Database file permissions.
- Fixture-server environment.

Files audited, all under `/Users/Home/Downloads/trendradar-milestone-1/Trend-Radar/`:
- `backend/app/research/lab/{registry,service,pit,signals,contracts,execution}.py`
- `backend/app/api/lab_routes.py`
- `backend/app/main.py:155-212`
- `backend/app/research/{replay,asof}.py`
- `backend/tests/{p16_world,p15_world}.py`
- `frontend/tests/v2/serve_lab_fixture.py`
- `frontend/tests/v2/build_lab_fixture.py`
- `frontend/playwright.v2-lab-live.config.ts`