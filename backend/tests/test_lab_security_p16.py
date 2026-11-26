"""P16 regressions for the independent security audit: resource bombs, fail-closed rights, exports, atomic lock, tamper chain, exposure ledger, cross-origin posts."""
from __future__ import annotations

import csv
import io
import json
import math
import os
import time
import tracemalloc
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

import app.research.archive as archive_module
from app.main import app
from app.research import archive_builders as B, replay
from app.research.lab import registry as lab_registry, service as S
from app.research.lab.contracts import ExperimentSpec, LabError
from tests import p15_world as W, p16_world as P
from tests.test_archive_p15 import licensed_registry
from tests.test_lab_lifecycle_p16 import RightsDenied, spec_of

UTC = P.UTC


@pytest.fixture
def world(tmp_path):
    w = P.lab_world(tmp_path)
    return w, P.lab_store(tmp_path / "lab", w.clock)


def test_a_grid_with_many_keys_is_refused_before_anything_is_expanded():
    big = {"top_n": [2]} | {f"p{i}": list(range(50)) for i in range(5)}
    sig = {"op": "add", "args": [{"op": "param", "name": f"p{i}"} for i in range(4)]}
    start = time.monotonic()
    tracemalloc.start()
    with pytest.raises(Exception) as exc:
        ExperimentSpec(**P.lab_spec(parameter_grid=big, signal={"op": "add", "args": [{"op": "factor", "name": "rs_raw"}, sig]}))
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert ("at most" in str(exc.value) or "configurations" in str(exc.value)) and time.monotonic() - start < 1.0 and peak < 50_000_000
    with pytest.raises(LabError) as e2:
        S.expand_grid({"a": list(range(50)), "b": list(range(50)), "c": list(range(50)), "d": list(range(50))})
    assert e2.value.code == "TOO_MANY_CONFIGURATIONS"


@pytest.mark.parametrize("patch", [{"signal": {"op": []}}, {"signal": {"op": {}}}, {"signal": {"op": "param", "name": []}}, {"signal": {"op": "const", "value": 10**400}},
                                   {"parameter_grid": {"top_n": [float("nan")]}}, {"parameter_grid": {"top_n": [2], "x": [1e999]}}, {"eligibility": {"min_avg_traded_value": float("inf")}},
                                   {"archive_as_of": "0001-01-01T00:00:00+05:00"}, {"archive_as_of": "9999-12-31T23:59:59-23:59"}, {"title": "abc‮⁦evil\x00\x1b[31m"}])
def test_malformed_input_is_a_typed_refusal_not_an_internal_error(world, patch):
    w, lab = world
    with pytest.raises(Exception) as exc:
        S.register(lab, w.store, ExperimentSpec(**P.lab_spec(**patch))) if "archive_as_of" not in patch else S.register(lab, w.store, ExperimentSpec(**{**P.lab_spec(), **patch}))
    assert isinstance(exc.value, (LabError, ValueError)) and not isinstance(exc.value, (RecursionError, OverflowError, TypeError))


def test_a_signal_nested_hundreds_deep_is_refused(world):
    w, lab = world
    node = {"op": "factor", "name": "rs_raw"}
    for _ in range(600):
        node = {"op": "neg", "arg": node}
    with pytest.raises(LabError) as exc:
        S.register(lab, w.store, ExperimentSpec(**P.lab_spec(signal=node)))
    assert exc.value.code == "INVALID_SIGNAL"


def test_results_are_withheld_when_the_archive_cannot_be_loaded(tmp_path):
    registry = licensed_registry()
    w = P.lab_world(tmp_path, calendar_basis="REAL_EXCHANGE_CALENDAR", licensed=registry)
    lab = P.lab_store(tmp_path / "lab", w.clock)
    replay.registry_provider = lambda: registry
    try:
        eid = P.run_all(S, w, lab, parameter_grid={"top_n": [2]})
        S.run_test(lab, w.store, eid)
        w.store.downgrade()                                                          # the archive is switched off: rights cannot be evaluated at all
        replay.registry_provider = lambda: licensed_registry(revoked=True)
        v = S.get(lab, w.store, eid)
        assert v["validity"]["status"] == "INVALIDATED" and v["validity"]["results_visible"] is False and v["test"] is None and v["selection"] is None and v["trials"] == []
        with pytest.raises(LabError):
            S.export(lab, w.store, eid, "csv")
    finally:
        replay.registry_provider = lambda: RightsDenied()


def test_a_revocation_during_the_search_persists_nothing_after_it(tmp_path):
    box = {"rights": licensed_registry()}
    w = P.lab_world(tmp_path, calendar_basis="REAL_EXCHANGE_CALENDAR", licensed=box["rights"])
    lab = P.lab_store(tmp_path / "lab", w.clock)
    replay.registry_provider = lambda: box["rights"]
    try:
        eid = S.register(lab, w.store, spec_of(parameter_grid={"top_n": [2, 3, 4]}))["experiment_id"]
        S.lock(lab, w.store, eid)
        original = S._trial
        def revoke_after_first(ev, t, plan):
            out = original(ev, t, plan)
            box["rights"] = licensed_registry(revoked=True)
            return out
        S._trial = revoke_after_first
        try:
            with pytest.raises(LabError) as exc:
                S.search(lab, w.store, eid)
        finally:
            S._trial = original
        assert exc.value.code == "RIGHTS_REVOKED_DURING_SEARCH" and not lab.records(eid, "TRIAL") and not lab.records(eid, "SELECTION")
    finally:
        replay.registry_provider = lambda: RightsDenied()


def test_an_invalidated_experiment_cannot_be_exported(world):
    w, lab = world
    eid = P.run_all(S, w, lab, parameter_grid={"top_n": [2]})
    S.run_test(lab, w.store, eid)
    w.store.rollback(w.store.datasets(kind="PRICE_BARS")[0]["dataset_id"], "withdrawn")
    with pytest.raises(LabError) as exc:
        S.export(lab, w.store, eid, "csv")
    assert exc.value.code == "EXPORT_REFUSED_INVALIDATED"


def test_csv_cells_cannot_start_a_formula(tmp_path, monkeypatch):
    evil = "=cmd|' /C calc'!A0+"
    monkeypatch.setattr(W, "lid", lambda name: f"lst_{name.lower()}")
    w = P.lab_world(tmp_path)
    lab = P.lab_store(tmp_path / "lab", w.clock)
    eid = P.run_all(S, w, lab, parameter_grid={"top_n": [2]})
    v = S.run_test(lab, w.store, eid)
    for fill in v["test"]["strategy"]["ledger"]["fills"]:
        fill["listing_id"] = evil + fill["listing_id"]                              # (a hostile identifier that reached the ledger)
    import app.research.lab.service as svc
    monkeypatch.setattr(svc, "get", lambda *a, **k: v)
    _, body = svc.export(lab, w.store, eid, "csv")
    cells = [c for row in csv.reader(io.StringIO(body)) for c in row]
    assert not [c for c in cells if c[:1] in ("=", "+", "-", "@")] and any(c.startswith("'=cmd") for c in cells)


def test_lock_and_its_rejected_configurations_are_one_transaction(world, monkeypatch):
    w, lab = world
    eid = S.register(lab, w.store, spec_of(parameter_grid={"top_n": [-1, 0, 2, 3]}))["experiment_id"]
    original = lab.append_many
    def crash(experiment_id, items):
        raise KeyboardInterrupt("killed between the lock and the rejected rows")
    monkeypatch.setattr(lab, "append_many", crash)
    with pytest.raises(KeyboardInterrupt):
        S.lock(lab, w.store, eid)
    monkeypatch.setattr(lab, "append_many", original)
    assert not lab.records(eid)                                                      # nothing was written, so the retry is complete
    S.lock(lab, w.store, eid)
    S.search(lab, w.store, eid)
    v = S.get(lab, w.store, eid)
    assert v["trials_recorded"] == v["trials_expected"] == 4 and v["selection"]["trials_rejected"] == 2


def test_recomputing_a_row_hash_does_not_hide_an_edit_because_the_chain_breaks(world):
    w, lab = world
    eid = P.run_all(S, w, lab)
    from app.research.archive_contracts import digest_json
    with lab.engine.begin() as conn:
        conn.execute(text("DROP TRIGGER tr_p16_tr_lab_record_update"))
        row = conn.execute(text("SELECT seq, payload_json FROM tr_lab_record WHERE kind = 'TRIAL' ORDER BY seq LIMIT 1")).first()
        forged = json.loads(row[1])
        forged["validation_score"] = 9.99
        conn.execute(text("UPDATE tr_lab_record SET payload_json = :p, payload_hash = :h WHERE seq = :s"), {"p": json.dumps(forged, sort_keys=True, separators=(",", ":")), "h": digest_json(forged), "s": row[0]})
    lab.upgrade()
    with pytest.raises(LabError) as exc:
        S.get(lab, w.store, eid)
    assert exc.value.code == "REGISTRY_RECORD_CORRUPT"


def test_a_removed_record_is_detected(world):
    w, lab = world
    eid = P.run_all(S, w, lab)
    with lab.engine.begin() as conn:
        conn.execute(text("DROP TRIGGER tr_p16_tr_lab_record_delete"))
        conn.execute(text("DELETE FROM tr_lab_record WHERE kind = 'TRIAL' AND seq = (SELECT min(seq) FROM tr_lab_record WHERE kind = 'TRIAL')"))
    lab.upgrade()
    with pytest.raises(LabError) as exc:
        S.get(lab, w.store, eid)
    assert exc.value.code == "REGISTRY_RECORD_CORRUPT"


def test_a_second_experiment_on_a_consumed_test_window_is_marked_not_untouched(world):
    w, lab = world
    a = P.run_all(S, w, lab)
    S.run_test(lab, w.store, a)
    b = S.register(lab, w.store, spec_of(title="A tweaked variant chosen after seeing the first result", research_family="fixture_other", parameter_grid={"top_n": [3]}))["experiment_id"]
    v = S.lock(lab, w.store, b)
    assert v["test_status"] == "PREVIOUSLY_EXPOSED_WINDOW" and v["manifest"]["prior_test_exposure"][0]["experiment_id"] == a
    assert S.get(lab, w.store, a)["test_status"] == "EVALUATED"


def test_the_lab_database_is_not_world_readable(world, tmp_path):
    assert oct(os.stat(tmp_path / "lab" / "lab.sqlite").st_mode & 0o777) == oct(0o600)


def test_a_trial_that_cannot_run_is_a_recorded_failure_not_a_wedged_experiment(world, monkeypatch):
    w, lab = world
    eid = S.register(lab, w.store, spec_of(parameter_grid={"top_n": [2, 3]}))["experiment_id"]
    S.lock(lab, w.store, eid)
    from app.research.lab.evaluate import Evaluator
    original = Evaluator.simulation
    def boom(self, pset, *a, **k):
        if pset["top_n"] == 2:
            raise OverflowError("int too large to convert to float")
        return original(self, pset, *a, **k)
    monkeypatch.setattr(Evaluator, "simulation", boom)
    v = S.search(lab, w.store, eid)
    assert v["state"] == "SELECTED_TEST_PENDING" and {t["status"] for t in v["trials"]} == {"FAILED", "COMPLETED"} and v["selection"]["trials_failed"] == 1


# ---- HTTP
@pytest.fixture
def api(tmp_path, monkeypatch):
    w = P.lab_world(tmp_path)
    P.lab_store(tmp_path / "lab", w.clock)
    for k, v in {"TR_REPLAY_FIXTURE_MODE": "1", "TR_ARCHIVE_DB_PATH": str(tmp_path / "w" / "archive.sqlite"), "TR_ARCHIVE_ROOT": str(w.root), "TR_LAB_FIXTURE_MODE": "1", "TR_LAB_DB_PATH": str(tmp_path / "lab" / "lab.sqlite")}.items():
        monkeypatch.setenv(k, v)
    a0, l0 = archive_module.ArchiveStore.__init__, lab_registry.LabStore.__init__
    monkeypatch.setattr(archive_module.ArchiveStore, "__init__", lambda self, e, r, clock=None, fault=None: a0(self, e, r, clock or (lambda: w.clock.now), fault))
    monkeypatch.setattr(lab_registry.LabStore, "__init__", lambda self, e, clock=None: l0(self, e, clock or (lambda: w.clock.now)))
    return ops_client(app, tmp_path, monkeypatch)


def test_every_post_needs_a_json_content_type_so_a_cross_site_form_cannot_drive_the_lab(api):
    eid = api.post("/api/v2/research/experiments", json=P.lab_spec(parameter_grid={"top_n": [2]})).json()["experiment_id"]
    for url in ("lock", "search"):
        r = api.post(f"/api/v2/research/experiments/{eid}/{url}", headers={"origin": "https://evil.example"})
        assert r.status_code == 403 and r.json()["detail"]["code"] == "ORIGIN_DENIED"
        r = api.post(f"/api/v2/research/experiments/{eid}/{url}")
        assert r.status_code == 415 and r.json()["detail"]["code"] == "JSON_REQUIRED"
        r = api.post(f"/api/v2/research/experiments/{eid}/{url}", content=b"x=1", headers={"content-type": "application/x-www-form-urlencoded"})
        assert r.status_code == 415
        r = api.post(f"/api/v2/research/experiments/{eid}/{url}", content=b"x=1", headers={"content-type": "text/plain"})
        assert r.status_code == 415
    assert api.post(f"/api/v2/research/experiments/{eid}/lock", json={}).status_code == 200


from tests.ops_fixture import ops_client  # Explicit disposable operator capability for actual-main fixtures.
