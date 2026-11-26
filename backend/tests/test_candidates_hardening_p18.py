"""P18 hardening regressions from the independent audits: dependence-aware nulls, ops-log integrity, drift calibration, gate strictness."""
import json
import os
import random
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from app.research.candidates import capabilities as CAP, models as M, monitor as OPS, numeric as N
from app.research.candidates.contracts import CandidateError
from tests import p18_synth as SY

PASS = "UNVERIFIED_SHADOW_ONLY"
BACKEND = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("rho", [0.99, 0.995, 0.999])
def test_persistent_factors_with_unrelated_persistent_listing_effects_are_never_adopted(rho):
    """Audit D1: the chance cross-sectional association repeats on every date; the persistence-aware time-shift gate must not let it through."""
    states = [SY.run_pipeline(SY.make_spec(), seed=61000 + i, kind="persistent_null", rho=rho, drift_sd=0.4)["state"] for i in range(25)]
    assert PASS not in states


def test_cross_section_only_mode_cannot_be_fooled_by_sector_level_persistence():
    """Audit D2: with no sectors loaded the whole cohort is one group, so a sector-level confound is invisible to the within-date null; the time-shift gate still catches it."""
    spec = SY.make_spec(cohort={"sector_policy": "CROSS_SECTION_ONLY"})
    states = [SY.run_pipeline(spec, seed=62000 + i, kind="persistent_null", rho=0.999, drift_sd=0.6, sector_level=True)["state"] for i in range(25)]
    assert PASS not in states


def test_recovery_needs_consecutive_clean_runs():
    ev = lambda kind, breaches=(): {"kind": kind, "key": kind, "payload": {"breaches": list(breaches)}}
    seq = [ev("SHADOW_RUN", ["X"]), ev("DRIFT_BREACH"), ev("SHADOW_RUN"), ev("SHADOW_RUN", ["X"]), ev("SHADOW_RUN")]
    assert OPS.derive(seq)["clean_runs_since_breach"] == 1                         # the breaching run in between resets the count
    assert OPS.derive(seq + [ev("SHADOW_RUN")])["clean_runs_since_breach"] == 2


def test_psi_has_a_calibrated_noise_floor_and_is_undefined_for_small_cohorts():
    rng = random.Random(5)
    train = [rng.gauss(0, 1) for _ in range(500)]
    edges = sorted(set(N.quantile_edges(train)))
    shares = N.bin_shares(edges, train)
    assert OPS._bin_psi(edges, shares, train[:30])[2] == "INSUFFICIENT_N" and OPS._bin_psi(edges, shares, train[:30])[0] is None
    for n in (48, 100):
        breaches = 0
        for _ in range(400):
            psi, floor, state = OPS._bin_psi(edges, shares, [rng.gauss(0, 1) for _ in range(n)])
            breaches += psi > max(0.25, 4 * floor)
        assert breaches / 400 <= 0.02, (n, breaches)
    shifted, floor, _ = OPS._bin_psi(edges, shares, [rng.gauss(2, 1) for _ in range(100)])
    assert shifted > max(0.25, 4 * floor)                                          # real drift is still detected


def test_tied_training_edges_do_not_make_a_stable_factor_look_drifted():
    discrete = [float(i % 3) for i in range(300)]
    edges = sorted(set(N.quantile_edges(discrete)))
    shares = N.bin_shares(edges, discrete)
    psi, _, state = OPS._bin_psi(edges, shares, [float(i % 3) for i in range(60)])
    assert state == "OK" and psi == pytest.approx(0.0, abs=1e-9)


# ------------------------------------------------------------------------------------------------ ops store
def make_store(tmp_path, name="ops"):
    path = tmp_path / f"{name}.sqlite"
    store = OPS.OpsStore(create_engine(f"sqlite:///{path}", poolclass=NullPool), lambda: __import__("datetime").datetime(2026, 3, 1, tzinfo=__import__("datetime").timezone.utc), path.with_suffix(".checkpoint.json"))
    store.upgrade()
    return store, path


def test_two_processes_cannot_fork_the_hash_chain(tmp_path):
    store, path = make_store(tmp_path)
    script = ("import sys,datetime; sys.path.insert(0,%r); from sqlalchemy import create_engine; from sqlalchemy.pool import NullPool; from app.research.candidates import monitor as O; "
              "p=%r; s=O.OpsStore(create_engine('sqlite:///'+p, poolclass=NullPool, connect_args={'timeout':30}), lambda: datetime.datetime(2026,3,1,tzinfo=datetime.timezone.utc), __import__('pathlib').Path(p).with_suffix('.checkpoint.json')); "
              "[s.append('mdl_'+'a'*24,'SHADOW_RUN',sys.argv[1]+str(i),{'breaches':[]}) for i in range(15)]") % (str(BACKEND), str(path))
    procs = [subprocess.Popen([sys.executable, "-I", "-c", script, tag], env={"PATH": ""}) for tag in ("x", "y")]
    assert [p.wait(timeout=120) for p in procs] == [0, 0]
    events = store.events("mdl_" + "a" * 24)
    assert len(events) == 30 and {e["key"] for e in events} == {f"{t}{i}" for t in "xy" for i in range(15)}


def test_missing_checkpoint_on_a_non_empty_log_is_refused(tmp_path):
    store, path = make_store(tmp_path)
    store.append("mdl_" + "b" * 24, "KILL", "kill-1", {"reason": "x"})
    store.checkpoint.unlink()
    with pytest.raises(CandidateError) as raised:
        store.events("mdl_" + "b" * 24)
    assert raised.value.code == "OPS_CHECKPOINT_MISSING"


def test_replacing_the_last_event_with_a_valid_chain_is_detected_by_the_chain_anchor(tmp_path):
    store, path = make_store(tmp_path)
    mid = "mdl_" + "c" * 24
    store.append(mid, "KILL", "kill-1", {"reason": "operator"})
    store.append(mid, "RESTORE", "restore-1", {"reason": "ok"})
    with store.engine.begin() as conn:                                              # a file-level attacker removes the append-only triggers, swaps the last event for a DIFFERENT valid one
        conn.exec_driver_sql("DROP TRIGGER tr_cand_event_no_update")
        conn.exec_driver_sql("DROP TRIGGER tr_cand_event_no_delete")
        row = conn.exec_driver_sql("SELECT chain_hash FROM tr_cand_event WHERE rkey = 'kill-1'").scalar()
        ph = __import__("app.research.archive_contracts", fromlist=["digest_json"]).digest_json({"reason": "forged"})
        chain = OPS.chain_digest(row, "RESTORE", "restore-1", ph, "2026-03-01T00:00:00.000000Z")
        conn.exec_driver_sql("UPDATE tr_cand_event SET payload_json = ?, payload_hash = ?, chain_hash = ? WHERE rkey = 'restore-1'", ('{"reason":"forged"}', ph, chain))
    with pytest.raises(CandidateError) as raised:
        store.events(mid)
    assert raised.value.code == "OPS_SCHEMA_TAMPERED"
    with store.engine.begin() as conn:
        for t in OPS.TRIGGERS:
            conn.exec_driver_sql(t)
    with pytest.raises(CandidateError) as raised:
        store.events(mid)
    assert raised.value.code == "OPS_LOG_TRUNCATED"                                 # same count, different chain head: the anchor no longer matches


# ------------------------------------------------------------------------------------------------ gate strictness
def reg(tmp_path, text):
    path = tmp_path / "R.md"
    path.write_text(text)
    return str(path)


@pytest.mark.parametrize("status,owner,expected", [("OWNER_ACCEPTED (technical)", "YES for scope", True), ("OWNER_ACCEPTED", "YES", True), ("OWNER_ACCEPTED_REVOKED", "YES", False),
                                                   ("OWNER_ACCEPTED (x)", "YES_NOT", False), ("OWNER_ACCEPTED (x)", "NO", False), ("IMPLEMENTED, OWNER_ACCEPTED later", "YES", False)])
def test_register_acceptance_requires_exact_tokens(tmp_path, monkeypatch, status, owner, expected):
    monkeypatch.setenv("TR_P18_PROGRESS_REGISTER", reg(tmp_path, f"| P17 | x | y | — | {status} | {owner} | z | b |\n"))
    assert CAP.phase_status("P17")["accepted"] is expected


def test_register_rows_inside_code_fences_and_later_duplicates_cannot_grant_acceptance(tmp_path, monkeypatch):
    monkeypatch.setenv("TR_P18_PROGRESS_REGISTER", reg(tmp_path, "```\n| P17 | x | y | — | OWNER_ACCEPTED | YES | z | b |\n```\n| P17 | x | y | — | AWAITING | NO | z | b |\n| P17 | x | y | — | OWNER_ACCEPTED | YES | z | b |\n"))
    assert CAP.phase_status("P17")["accepted"] is False


def test_register_override_is_ignored_outside_fixture_or_test_mode(tmp_path, monkeypatch):
    forged = reg(tmp_path, "| P17 | x | y | — | OWNER_ACCEPTED | YES | z | b |\n| P13 | x | y | — | OWNER_ACCEPTED | YES | z | b |\n")
    monkeypatch.setenv("TR_P18_PROGRESS_REGISTER", forged)
    for k in ("TR_P18_OPTIONAL_FIXTURE_MODE", "TR_CANDIDATE_MODELS_FIXTURE_MODE", "PYTEST_CURRENT_TEST"):
        monkeypatch.delenv(k, raising=False)
    assert CAP._register_path() == Path(CAP.__file__).resolve().parents[4] / "docs" / "IMPLEMENTATION_PROGRESS.md"


def test_one_synthetic_dataset_among_licensed_ones_never_opens_the_rights_gate():
    synthetic = {"PRICE_BARS": [{"rights_mode": "SYNTHETIC_ONLY"}], "SESSIONS": [{"rights_mode": "SYNTHETIC_ONLY"}]}
    assert CAP.all_synthetic(synthetic) is True
    assert CAP.all_synthetic({**synthetic, "PRICE_BARS": [{"rights_mode": "LICENSED"}, {"rights_mode": "SYNTHETIC_ONLY"}]}) is False
    assert CAP.all_synthetic({}) is False and CAP.all_synthetic({"X": []}) is False


def test_per_candidate_event_lookbacks_are_distinct_feature_columns():
    from app.research.candidates.contracts import CandidateSpec
    spec = SY.make_spec()
    spec["optional_capabilities"] = ["EVENT_CONDITIONED"]
    spec["candidates"] = [{"candidate_id": "e5", "method": "RIDGE_RANK_EVENT", "ridge_alphas": [1.0], "event_lookback_sessions": 5}, {"candidate_id": "e20", "method": "RIDGE_RANK_EVENT", "ridge_alphas": [1.0], "event_lookback_sessions": 20}]
    parsed = CandidateSpec.model_validate(spec)
    from app.research.candidates.contracts import enumerate_trials
    trials = enumerate_trials(parsed)
    assert {t["event_lookback_sessions"] for t in trials} == {5, 20} and len({t["trial_id"] for t in trials}) == 2


# ------------------------------------------------------------------------------------------------ Opus review repairs
def test_turnover_drift_is_undefined_unless_the_pair_is_one_rebalance_step_apart():
    """A same-session or different-cadence pair would compare turnover at another time scale than the registered reference; drift_metrics receives previous_top=None then."""
    from tests import p18_synth as SYN
    out = SYN.run_pipeline(SYN.make_spec(), seed=8801, signal=0.5)
    art, panel, rows = out["selection"]["artifact"], out["panel"], out["rows"]
    d = out["plan"]["test"][0]
    fr = rows.get(d)
    scores = M.predict(art, fr)
    limits = out["spec"].drift_limits.model_dump()
    base = OPS.drift_metrics(art, fr, scores, eligible=len(fr), limits=limits, previous_top=None, reference_turnover=0.8)
    assert base["turnover_vs_previous_run"] is None and "TURNOVER_DRIFT" not in base["breaches"]
    same = OPS.drift_metrics(art, fr, scores, eligible=len(fr), limits=limits, previous_top=base["top_ids"], reference_turnover=0.8)
    assert same["turnover_vs_previous_run"] == 0.0                                     # the SERVICE never passes this pair; the metric itself would flag it, which is why the pairing rule lives in shadow()


# ------------------------------------------------------------------------------------------------ final security review repairs
def test_a_db_only_forged_tail_after_a_kill_is_refused(tmp_path):
    from app.research.archive_contracts import digest_json
    store, path = make_store(tmp_path)
    mid = "mdl_" + "d" * 24
    store.append(mid, "KILL", "kill-1", {"reason": "operator"})
    head = store.events(mid)
    with store.engine.begin() as conn:                                             # triggers are intact; the attacker inserts a perfectly chained RESTORE with plain SQL
        prev = conn.exec_driver_sql("SELECT chain_hash FROM tr_cand_event WHERE rkey = 'kill-1'").scalar()
        ph = digest_json({"reason": "forged"})
        conn.exec_driver_sql("INSERT INTO tr_cand_event (model_id, kind, rkey, payload_json, payload_hash, chain_hash, at) VALUES (?,?,?,?,?,?,?)",
                             (mid, "RESTORE", "restore-1", '{"reason":"forged"}', ph, OPS.chain_digest(prev, "RESTORE", "restore-1", ph, "2026-03-01T00:00:00Z"), "2026-03-01T00:00:00Z"))
    assert len(head) == 1
    with pytest.raises(CandidateError) as raised:
        store.events(mid)
    assert raised.value.code == "OPS_LOG_TRUNCATED"
    with pytest.raises(CandidateError):
        store.append(mid, "SHADOW_RUN", "s1", {"breaches": []})                    # a legitimate append must not launder the forged row into the anchor


def test_unanchored_models_and_an_empty_checkpoint_are_refused(tmp_path):
    from app.research.archive_contracts import digest_json
    store, path = make_store(tmp_path)
    store.append("mdl_" + "e" * 24, "KILL", "kill-1", {"reason": "x"})
    other = "mdl_" + "f" * 24
    with store.engine.begin() as conn:
        ph = digest_json({})
        conn.exec_driver_sql("INSERT INTO tr_cand_event (model_id, kind, rkey, payload_json, payload_hash, chain_hash, at) VALUES (?,?,?,?,?,?,?)",
                             (other, "KILL", "kill-1", "{}", ph, OPS.chain_digest(other, "KILL", "kill-1", ph, "2026-03-01T00:00:00Z"), "2026-03-01T00:00:00Z"))
    with pytest.raises(CandidateError) as raised:
        store.events(other)
    assert raised.value.code == "OPS_LOG_TRUNCATED"
    store.checkpoint.write_text("{}")
    with pytest.raises(CandidateError) as raised:
        store.events("mdl_" + "e" * 24)
    assert raised.value.code == "OPS_LOG_TRUNCATED"


def test_a_crash_between_the_pending_intent_and_the_commit_or_after_it_is_recoverable(tmp_path):
    store, path = make_store(tmp_path)
    mid = "mdl_" + "9" * 24
    store.append(mid, "KILL", "kill-1", {"reason": "x"})
    anchors = json.loads(store.checkpoint.read_text())
    n_chain = anchors[mid]["chain"]
    # crash AFTER the fsynced intent but BEFORE the commit: the log still equals the confirmed head
    store._write_pending(mid, store._verify_rows(store._rows(store.engine.connect(), mid), mid), "0" * 64)
    assert [e["kind"] for e in store.events(mid)] == ["KILL"]
    store.append(mid, "RESTORE", "restore-1", {"reason": "y"})                       # the next append overwrites the dangling intent
    # crash AFTER the commit but BEFORE the confirmation: pending head == log head is accepted, then re-anchored
    rows = store._verify_rows(store._rows(store.engine.connect(), mid), mid)
    from app.research.archive_contracts import digest_json
    ph = digest_json({"breaches": []})
    new_chain = OPS.chain_digest(rows[-1]["chain"], "SHADOW_RUN", "s1", ph, "2026-03-01T00:00:00Z")
    store._write_pending(mid, rows, new_chain)
    with store.engine.begin() as conn:
        conn.exec_driver_sql("INSERT INTO tr_cand_event (model_id, kind, rkey, payload_json, payload_hash, chain_hash, at) VALUES (?,?,?,?,?,?,?)", (mid, "SHADOW_RUN", "s1", '{"breaches":[]}', ph, new_chain, "2026-03-01T00:00:00Z"))
    assert [e["kind"] for e in store.events(mid)] == ["KILL", "RESTORE", "SHADOW_RUN"]
    store.append(mid, "KILL", "kill-2", {"reason": "z"})
    assert json.loads(store.checkpoint.read_text())[mid]["n"] == 4 and "pending" not in json.loads(store.checkpoint.read_text())[mid] and n_chain


def test_a_planted_symlink_is_never_followed_when_writing_the_checkpoint(tmp_path):
    store, path = make_store(tmp_path)
    victim = tmp_path / "victim.txt"
    victim.write_text("keep")
    store.checkpoint.with_suffix(".tmp").symlink_to(victim)
    store.append("mdl_" + "8" * 24, "KILL", "kill-1", {"reason": "x"})
    assert victim.read_text() == "keep" and not store.checkpoint.is_symlink()


@pytest.mark.parametrize("text,expected", [("<!--\n| P17 | x | y | — | OWNER_ACCEPTED | YES | z | b |\n-->\n| P17 | x | y | — | AWAITING | NO | z | b |\n", False),
                                           ("~~~\n| P17 | x | y | — | OWNER_ACCEPTED | YES | z | b |\n~~~\n", False),
                                           ("| P17 | x | y | — | OWNER_ACCEPTED (revoked 5 Nov) | YES | z | b |\n", False),
                                           ("| P17 | x | y | — | OWNER_ACCEPTED (technical/synthetic-fixture scope) | YES for scope | z | b |\n", True)])
def test_register_parser_ignores_comments_tildes_and_revoked_acceptances(tmp_path, monkeypatch, text, expected):
    monkeypatch.setenv("TR_P18_PROGRESS_REGISTER", reg(tmp_path, text))
    assert CAP.phase_status("P17")["accepted"] is expected


def test_an_empty_previous_top_set_gives_undefined_turnover_not_total_turnover():
    from tests import p18_synth as SYN
    out = SYN.run_pipeline(SYN.make_spec(), seed=8802, signal=0.5)
    art, rows = out["selection"]["artifact"], out["rows"]
    fr = rows.get(out["plan"]["test"][0])
    scores = M.predict(art, fr)
    got = OPS.drift_metrics(art, fr, scores, eligible=len(fr), limits=out["spec"].drift_limits.model_dump(), previous_top=[], reference_turnover=0.8)
    assert got["turnover_vs_previous_run"] is None and "TURNOVER_DRIFT" not in got["breaches"]


@pytest.mark.parametrize("status,owner", [("OWNER_ACCEPTED (technical) ; revoked", "YES"), ("OWNER_ACCEPTED; REVOKED", "YES"), ("OWNER_ACCEPTED (tech), later withdrawn", "YES"), ("OWNER_ACCEPTED (technical); pending owner re-review", "YES"),
                                           ("OWNER_ACCEPTED, revoked", "YES"), ("OWNER_ACCEPTED (technical)", "YES but revoked"), ("owner_accepted", "YES")])
def test_retraction_wording_anywhere_in_the_status_or_owner_cell_withdraws_acceptance(tmp_path, monkeypatch, status, owner):
    monkeypatch.setenv("TR_P18_PROGRESS_REGISTER", reg(tmp_path, f"| P17 | n | P16 | — | {status} | {owner} | ev | n |\n"))
    assert CAP.phase_status("P17")["accepted"] is False


def test_the_real_register_wording_with_a_scoped_no_for_release_is_still_accepted(tmp_path, monkeypatch):
    monkeypatch.setenv("TR_P18_PROGRESS_REGISTER", reg(tmp_path, "| P13 | n | P16 | — | OWNER_ACCEPTED (technical/synthetic-fixture scope, 2 Nov 2026); BLOCKED_FOR_REAL_DATA | YES for technical/synthetic-fixture scope; NO for public/production release | ev | n |\n"))
    assert CAP.phase_status("P13")["accepted"] is True
