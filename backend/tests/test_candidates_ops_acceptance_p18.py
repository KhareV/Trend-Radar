"""P18 acceptance repairs M2/M3 (security review 4 Nov 2026): conditional restore (no undoing a newer kill), timestamp bound into the chain, exact trigger definitions, safe v1 refusal.

All synthetic and local: disposable SQLite files only, no providers, no network.
"""
import datetime
import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from app.research.archive_contracts import digest_json
from app.research.candidates import monitor as OPS, service as S
from app.research.candidates.contracts import CandidateError
from tests import p18_world as PW

MID = "mdl_" + "a" * 24
OTHER = "mdl_" + "b" * 24
T0 = datetime.datetime(2026, 3, 1, tzinfo=datetime.timezone.utc)


def make_store(tmp_path, cls=OPS.OpsStore, name="ops"):
    path = tmp_path / f"{name}.sqlite"
    store = cls(create_engine(f"sqlite:///{path}", poolclass=NullPool), lambda: T0, path.with_suffix(".checkpoint.json"))
    store.upgrade()
    return store, path


def code_of(fn, *a, **k):
    with pytest.raises(CandidateError) as raised:
        fn(*a, **k)
    return raised.value.code


def table_dump(store):
    with store.engine.connect() as conn:
        return [tuple(r) for r in conn.exec_driver_sql("SELECT seq, model_id, kind, rkey, payload_json, payload_hash, chain_hash, at FROM tr_cand_event ORDER BY seq")]


def drop_triggers(store):
    with store.engine.begin() as conn:
        for name in OPS.TRIGGER_DEFS:
            conn.exec_driver_sql(f"DROP TRIGGER {name}")


# ----------------------------------------------------------------------------------------------------------- M2 conditional append
def test_a_stale_restore_is_refused_when_a_newer_kill_exists(tmp_path):
    store, _ = make_store(tmp_path)
    store.append(MID, "KILL", "kill-1", {"reason": "first"})
    seen = store.snapshot(MID)                                                      # operator A decides "killed -> restore" on THIS read
    assert seen["count"] == 1 and OPS.derive(seen["events"])["killed"] is True
    store.append(MID, "RESTORE", "restore-1", {"reason": "operator B"})             # B restores, C kills again
    store.append(MID, "KILL", "kill-2", {"reason": "operator C"})
    before, anchors = table_dump(store), store.checkpoint.read_text()
    assert code_of(store.append, MID, "RESTORE", "restore-2", {"reason": "operator A"}, expected_head=seen["head"], expected_count=seen["count"]) == "OPS_HEAD_CHANGED"
    assert OPS.derive(store.events(MID))["killed"] is True                          # the newer kill still stands
    assert table_dump(store) == before and store.checkpoint.read_text() == anchors  # nothing written, no pending anchor left behind


def test_either_expectation_alone_is_enforced_and_runs_before_idempotency(tmp_path):
    store, _ = make_store(tmp_path)
    store.append(MID, "KILL", "kill-1", {"reason": "x"})
    one = store.snapshot(MID)
    store.append(MID, "SHADOW_RUN", "s1", {"breaches": []})
    assert code_of(store.append, MID, "RESTORE", "restore-1", {"reason": "y"}, expected_count=one["count"]) == "OPS_HEAD_CHANGED"
    assert code_of(store.append, MID, "RESTORE", "restore-1", {"reason": "y"}, expected_head=one["head"]) == "OPS_HEAD_CHANGED"
    assert code_of(store.append, MID, "KILL", "kill-1", {"reason": "dup"}, expected_head=one["head"]) == "OPS_HEAD_CHANGED"   # a stale caller does not get a deduplicated 'success' either
    assert len(store.events(MID)) == 2


def test_a_matching_expectation_commits_and_is_chained_normally(tmp_path):
    store, _ = make_store(tmp_path)
    store.append(MID, "KILL", "kill-1", {"reason": "x"})
    seen = store.snapshot(MID)
    event, created = store.append(MID, "RESTORE", "restore-1", {"reason": "ok"}, expected_head=seen["head"], expected_count=seen["count"])
    assert created is True and event["kind"] == "RESTORE"
    after = store.snapshot(MID)
    assert after["count"] == 2 and after["head"] != seen["head"] and OPS.derive(after["events"])["killed"] is False
    assert store.snapshot(OTHER) == {"events": [], "count": 0, "head": OTHER}       # an empty log's head is the model id (the genesis link)
    store.append(OTHER, "KILL", "kill-1", {"reason": "z"}, expected_count=0, expected_head=OTHER)


# ----------------------------------------------------------------------------------------------------------- M3 timestamp + triggers
def test_the_event_timestamp_is_bound_into_the_chain(tmp_path):
    store, _ = make_store(tmp_path)
    store.append(MID, "KILL", "kill-1", {"reason": "operator"})
    store.append(MID, "RESTORE", "restore-1", {"reason": "ok"})
    row = table_dump(store)[0]
    assert row[7] == "2026-03-01T00:00:00.000000Z" and row[6] == OPS.chain_digest(MID, "KILL", "kill-1", row[5], row[7])
    with pytest.raises(Exception, match="append-only"):                              # with the triggers intact a plain UPDATE is impossible
        with store.engine.begin() as conn:
            conn.exec_driver_sql("UPDATE tr_cand_event SET at = '2026-01-01T00:00:00.000000Z' WHERE rkey = 'kill-1'")
    drop_triggers(store)                                                            # a file-level attacker backdates the KILL, then restores the CANONICAL triggers
    with store.engine.begin() as conn:
        conn.exec_driver_sql("UPDATE tr_cand_event SET at = '2026-01-01T00:00:00.000000Z' WHERE rkey = 'kill-1'")
    store.upgrade()
    assert code_of(store.events, MID) == "OPS_LOG_CORRUPT"
    assert code_of(store.append, MID, "KILL", "kill-2", {"reason": "z"}) == "OPS_LOG_CORRUPT"     # and a legitimate write cannot launder it


@pytest.mark.parametrize("noop", ["CREATE TRIGGER tr_cand_event_no_update BEFORE UPDATE ON tr_cand_event BEGIN SELECT 1; END",
                                  "CREATE TRIGGER tr_cand_event_no_update BEFORE UPDATE ON tr_cand_event WHEN 0 BEGIN SELECT RAISE(ABORT, 'append-only'); END"])
def test_a_no_op_trigger_under_the_canonical_name_is_detected(tmp_path, noop):
    store, _ = make_store(tmp_path)
    store.append(MID, "KILL", "kill-1", {"reason": "operator"})
    drop_triggers(store)
    with store.engine.begin() as conn:
        conn.exec_driver_sql(noop)                                                  # same NAME, neutered body
        conn.exec_driver_sql(OPS.TRIGGERS[1])
        conn.exec_driver_sql("UPDATE tr_cand_event SET at = '2026-01-01T00:00:00.000000Z'")
    assert code_of(store.events, MID) == "OPS_SCHEMA_TAMPERED"                      # refused on the trigger text BEFORE any tampered row could be served
    assert code_of(store.append, MID, "SHADOW_RUN", "s1", {"breaches": []}) == "OPS_SCHEMA_TAMPERED"
    store.upgrade()                                                                 # upgrade() must not paper over it (IF NOT EXISTS keeps the neutered trigger)
    assert code_of(store.events, MID) == "OPS_SCHEMA_TAMPERED"


def test_an_extra_trigger_on_the_table_is_refused_and_the_canonical_pair_is_accepted(tmp_path):
    store, _ = make_store(tmp_path)
    store.append(MID, "KILL", "kill-1", {"reason": "operator"})
    assert [e["kind"] for e in store.events(MID)] == ["KILL"]                       # pristine store: exact canonical definitions pass
    with store.engine.begin() as conn:
        conn.exec_driver_sql("CREATE TRIGGER tr_cand_event_extra AFTER INSERT ON tr_cand_event BEGIN SELECT 1; END")
    assert code_of(store.events, MID) == "OPS_SCHEMA_TAMPERED"


# ----------------------------------------------------------------------------------------------------------- versioning
def seed_v1_log(store, model_id, events):
    """What a P18 store wrote before chain format 2: the chain covers kind/key/payload only, ``at`` is unauthenticated."""
    prev = model_id
    with store.engine.begin() as conn:
        for kind, rkey, payload in events:
            ph = digest_json(payload)
            prev = digest_json([prev, kind, rkey, ph])
            conn.exec_driver_sql("INSERT INTO tr_cand_event (model_id, kind, rkey, payload_json, payload_hash, chain_hash, at) VALUES (?,?,?,?,?,?,?)",
                                 (model_id, kind, rkey, json.dumps(payload, sort_keys=True, separators=(",", ":")), ph, prev, "2026-02-01T00:00:00.000000Z"))
    store.checkpoint.write_text(json.dumps({model_id: {"n": len(events), "chain": prev}}, sort_keys=True))


def test_a_v1_log_is_refused_with_a_typed_rebuild_requirement_and_never_rewritten(tmp_path):
    store, _ = make_store(tmp_path)
    seed_v1_log(store, MID, [("KILL", "kill-1", {"reason": "old"}), ("RESTORE", "restore-1", {"reason": "old"})])
    rows, anchors = table_dump(store), store.checkpoint.read_text()
    assert OPS.CHAIN_FORMAT == 2
    for call in (lambda: store.events(MID), lambda: store.snapshot(MID), lambda: store.append(MID, "KILL", "kill-2", {"reason": "new"})):
        with pytest.raises(CandidateError) as raised:
            call()
        assert raised.value.code == "OPS_LOG_V1_REBUILD_REQUIRED" and raised.value.status == 503 and "rebuild" in (raised.value.detail or "")
    assert table_dump(store) == rows and store.checkpoint.read_text() == anchors   # no silent rewrite, no loss, no anchor change


def test_a_v1_log_does_not_block_other_models_and_a_damaged_v1_log_is_corrupt_not_legacy(tmp_path):
    store, _ = make_store(tmp_path)
    seed_v1_log(store, MID, [("KILL", "kill-1", {"reason": "old"})])
    store.append(OTHER, "KILL", "kill-1", {"reason": "fresh"})                      # a new model in the same store is written in format 2
    assert [e["kind"] for e in store.events(OTHER)] == ["KILL"]
    assert code_of(store.events, MID) == "OPS_LOG_V1_REBUILD_REQUIRED"
    drop_triggers(store)
    with store.engine.begin() as conn:
        conn.exec_driver_sql("UPDATE tr_cand_event SET payload_json = '{\"reason\":\"forged\"}' WHERE model_id = ?", (MID,))
    store.upgrade()
    assert code_of(store.events, MID) == "OPS_LOG_CORRUPT"


# ----------------------------------------------------------------------------------------------------------- checkpoint semantics are unchanged
def test_crash_around_the_commit_is_still_recoverable_and_forged_tails_still_fail(tmp_path):
    store, _ = make_store(tmp_path)
    store.append(MID, "KILL", "kill-1", {"reason": "x"})
    def rows():
        with store.engine.connect() as conn:
            return store._verify_rows(store._rows(conn, MID), MID)

    store._write_pending(MID, rows(), "0" * 64)                                     # intent fsynced, commit never happened
    assert [e["kind"] for e in store.events(MID)] == ["KILL"]
    store.append(MID, "RESTORE", "restore-1", {"reason": "y"})                      # the next append overwrites the dangling intent
    ph = digest_json({"breaches": []})
    at = "2026-03-01T00:00:00.000000Z"
    new_chain = OPS.chain_digest(rows()[-1]["chain"], "SHADOW_RUN", "s1", ph, at)
    store._write_pending(MID, rows(), new_chain)                                    # intent fsynced AND committed, confirmation lost
    with store.engine.begin() as conn:
        conn.exec_driver_sql("INSERT INTO tr_cand_event (model_id, kind, rkey, payload_json, payload_hash, chain_hash, at) VALUES (?,?,?,?,?,?,?)", (MID, "SHADOW_RUN", "s1", '{"breaches":[]}', ph, new_chain, at))
    assert [e["kind"] for e in store.events(MID)] == ["KILL", "RESTORE", "SHADOW_RUN"]
    store.append(MID, "KILL", "kill-2", {"reason": "z"})
    anchor = json.loads(store.checkpoint.read_text())[MID]
    assert anchor["n"] == 4 and "pending" not in anchor
    with store.engine.begin() as conn:                                              # a perfectly chained (v2) forged tail without an anchor is still refused
        prev = anchor["chain"]
        fph = digest_json({"reason": "forged"})
        conn.exec_driver_sql("INSERT INTO tr_cand_event (model_id, kind, rkey, payload_json, payload_hash, chain_hash, at) VALUES (?,?,?,?,?,?,?)",
                             (MID, "RESTORE", "restore-2", '{"reason":"forged"}', fph, OPS.chain_digest(prev, "RESTORE", "restore-2", fph, at), at))
    assert code_of(store.events, MID) == "OPS_LOG_TRUNCATED"
    assert code_of(store.append, MID, "SHADOW_RUN", "s2", {"breaches": []}) == "OPS_LOG_TRUNCATED"


def test_replacing_the_last_event_with_a_valid_v2_chain_is_detected_by_the_anchor(tmp_path):
    store, _ = make_store(tmp_path)
    store.append(MID, "KILL", "kill-1", {"reason": "operator"})
    store.append(MID, "RESTORE", "restore-1", {"reason": "ok"})
    drop_triggers(store)
    with store.engine.begin() as conn:
        prev, at = conn.exec_driver_sql("SELECT chain_hash, at FROM tr_cand_event WHERE rkey = 'kill-1'").one()
        ph = digest_json({"reason": "forged"})
        conn.exec_driver_sql("UPDATE tr_cand_event SET payload_json = ?, payload_hash = ?, chain_hash = ? WHERE rkey = 'restore-1'",
                             ('{"reason":"forged"}', ph, OPS.chain_digest(prev, "RESTORE", "restore-1", ph, "2026-03-01T00:00:00.000000Z")))
    assert code_of(store.events, MID) == "OPS_SCHEMA_TAMPERED"
    store.upgrade()
    assert code_of(store.events, MID) == "OPS_LOG_TRUNCATED"                        # same count, different head


# ----------------------------------------------------------------------------------------------------------- service integration (needs service.restore to use snapshot + expected_*)
@pytest.fixture(scope="module")
def adopted(tmp_path_factory):
    w = PW.candidate_world(tmp_path_factory.mktemp("p18opsacc"), signal=0.0, reversal=0.8, saved_every=5, saved_from=250)
    v = S.register(w.lab, w.archive, w.spec_dict())
    S.lock(w.lab, w.archive, v["study_id"])
    S.search(w.lab, w.archive, v["study_id"])
    v = S.run_test(w.lab, w.archive, v["study_id"])
    assert v["adoption_state"] == "UNVERIFIED_SHADOW_ONLY", v["test"]["adoption"]
    w.eid, w.view = v["study_id"], v
    return w


class RacingStore(OPS.OpsStore):
    """Injects ``RESTORE`` by one operator and a newer ``KILL`` by another right AFTER the first read that a restore decision is based on."""
    armed = False

    def snapshot(self, model_id):
        out = super().snapshot(model_id)
        if self.armed:
            self.armed = False
            OPS.OpsStore.append(self, model_id, "RESTORE", "restore-1", {"reason": "operator B"})
            OPS.OpsStore.append(self, model_id, "KILL", "kill-2", {"reason": "operator C"})
        return out


def test_service_restore_cannot_undo_a_kill_that_arrives_between_its_reads(adopted, tmp_path):
    store, _ = make_store(tmp_path, cls=RacingStore)
    mid = adopted.view["model_id"]
    store.clock = adopted.clock
    assert S.kill(adopted.lab, adopted.archive, store, mid, "first")["state"] == "KILLED"
    store.armed = True
    assert code_of(S.restore, adopted.lab, adopted.archive, store, mid, "operator A") == "OPS_HEAD_CHANGED"
    assert [e["key"] for e in store.events(mid) if e["kind"] in ("KILL", "RESTORE")] == ["kill-1", "restore-1", "kill-2"]
    assert S.get(adopted.lab, adopted.archive, adopted.eid)["state"] == "TEST_EVALUATED"
    assert S.model_view(adopted.lab, adopted.archive, store, mid)["state"] == "KILLED"
