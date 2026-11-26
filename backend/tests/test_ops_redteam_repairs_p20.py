"""Regressions for the Opus red-team review of P20 (F-01..F-06), disposable fixtures only."""
import asyncio
import logging
import os
from pathlib import Path
import shutil
import sqlite3

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

import app.ops.recovery as recovery_module
from app.ops.recovery import RecoveryManager
from app.ops.recovery_contracts import RecoveryError
from app.research.lab.registry import LabStore
from tests.p20_world import make_world
from tests.test_ops_recovery_p20 import setup  # noqa: F401  (accepted recovery fixture)


def _send(app, method, path, *, peer="203.0.113.9", host="rebind.evil.example:8000", headers=None):
    async def go():
        transport = httpx.ASGITransport(app=app, client=(peer, 4444))
        async with httpx.AsyncClient(transport=transport, base_url="http://" + host) as client:
            return await client.request(method, path, headers={"Origin": "http://" + host, **(headers or {})})
    return asyncio.run(go())


def _recovery_world(tmp_path, monkeypatch):
    root = tmp_path / "actual"
    world = make_world(root, monkeypatch)
    backups, authority = tmp_path / "backups", tmp_path / "authority"
    backups.mkdir(mode=0o700)
    authority.mkdir(mode=0o700)
    return world, RecoveryManager(root, backups, authority)


# F-01 — one AI_ENABLED parser; non-canonical spellings never skip the boundary.
@pytest.mark.parametrize("value", ["true", "true ", " true", "TRUE\t", "1 ", "yes\n", " Yes "])
@pytest.mark.parametrize("auth_mode", [None, "PRODUCTION"])
@pytest.mark.parametrize("path", ["/api/v2/assistant/capabilities", "/api/v2/assistant/usage"])
def test_assistant_flag_spelling_never_bypasses_boundary_for_public_peers(tmp_path, monkeypatch, value, auth_mode, path):
    world = make_world(tmp_path / "w", monkeypatch)
    monkeypatch.setenv("AI_ENABLED", value)
    if auth_mode:
        monkeypatch.setenv("TR_OPS_AUTH_MODE", auth_mode)
    else:
        monkeypatch.delenv("TR_OPS_AUTH_MODE", raising=False)
    r = _send(world.app, "GET", path)
    assert r.status_code == 403, (value, auth_mode, r.text[:120])
    assert r.json()["detail"]["code"] in ("PUBLIC_ACCESS_BLOCKED", "PRODUCTION_AUTH_UNAVAILABLE")


@pytest.mark.parametrize("value", ["true ", " 1", "YES\t"])
def test_health_and_boundary_agree_with_the_application_on_the_ai_flag(tmp_path, monkeypatch, value):
    from app.ai import policy
    world = make_world(tmp_path / "w", monkeypatch)
    monkeypatch.setenv("AI_ENABLED", value)
    assert policy.ai_enabled() is True
    body = world.client.get("/api/v2/ops/health").json()
    assistant = next(c for c in body["components"] if c["component"] == "assistant")
    assert assistant["status"] != "DISABLED"


# F-04 — an ops write during maintenance is refused like every other write.
def test_ops_job_enqueue_is_refused_while_maintenance_lock_is_held(tmp_path, monkeypatch):
    world, mgr = _recovery_world(tmp_path, monkeypatch)
    mgr.attest_current_governance()
    with mgr._locked():
        r = world.client.post("/api/v2/ops/jobs/verify", json={"idempotency_key": "redteam-fence-key-0001"})
        assert r.status_code == 503 and r.json()["detail"]["code"] == "MAINTENANCE_ACTIVE"
        assert world.client.get("/api/v2/ops/health").status_code == 200  # health stays observable
    mgr.create_backup(quiesced=True)  # no unfenced governed write happened


# F-06 — an undecodable path is a typed 400, never a 503 plus an error log.
def test_undecodable_path_is_a_typed_refusal_without_error_logs(tmp_path, monkeypatch, caplog):
    world = make_world(tmp_path / "w", monkeypatch)
    with caplog.at_level(logging.ERROR):
        r = _send(world.app, "GET", "/api/v2/ops/%25ff", peer="127.0.0.1", host="127.0.0.1:8000")
    assert r.status_code == 400 and r.json()["detail"]["code"] == "AMBIGUOUS_PATH"
    assert not [x for x in caplog.records if x.levelno >= logging.ERROR]


# F-02 — restored bytes are the verified bytes, and the published epoch is checkable.
def test_payload_swapped_after_verification_cannot_enter_an_epoch(setup, monkeypatch, tmp_path):
    mgr, paths, head = setup
    with sqlite3.connect(paths["SQLITE_DB_PATH"]) as c:
        c.execute("UPDATE source_rights SET granted=0")
    head = mgr.attest_current_governance()
    backup_id = mgr.create_backup(quiesced=True)["backup_id"]
    member = mgr.backups / backup_id / "payload" / "SQLITE_DB_PATH"
    forged = tmp_path / "forged.sqlite"
    shutil.copyfile(member, forged)
    with sqlite3.connect(forged) as c:
        c.execute("UPDATE source_rights SET granted=1")
    original, calls = RecoveryManager._authority_record, {"n": 0}

    def swapping(self):
        calls["n"] += 1
        if calls["n"] == 1:  # first call is immediately after backup verification
            member.unlink()
            shutil.copyfile(forged, member)
        return original(self)

    monkeypatch.setattr(RecoveryManager, "_authority_record", swapping)
    with pytest.raises(RecoveryError, match="staged component differs"):
        mgr.restore_to_epoch(backup_id, expected_authority_head=head, quiesced=True)
    assert not list(mgr.backups.glob("restore-*"))


def test_published_epoch_is_signed_and_tampering_is_detected(setup):
    mgr, paths, head = setup
    backup_id = mgr.create_backup(quiesced=True)["backup_id"]
    epoch = Path(mgr.restore_to_epoch(backup_id, expected_authority_head=head, quiesced=True)["epoch_path"])
    assert mgr.verify_epoch(epoch)["integrity"] == "PASS"
    with sqlite3.connect(epoch / "TR_MONITOR_DB_PATH") as c:
        c.execute("INSERT INTO tr_monitor_consent VALUES ('forged','EMAIL','GRANTED',NULL,'v1',NULL,'2026-11-05T00:00:00Z')")
    with pytest.raises(RecoveryError, match="epoch differs"):
        mgr.verify_epoch(epoch)


def test_epoch_receipt_forgery_and_foreign_paths_are_refused(setup, tmp_path):
    mgr, paths, head = setup
    backup_id = mgr.create_backup(quiesced=True)["backup_id"]
    epoch = Path(mgr.restore_to_epoch(backup_id, expected_authority_head=head, quiesced=True)["epoch_path"])
    receipt = epoch / "restore-receipt.json"
    receipt.write_text(receipt.read_text().replace('"inactive":true', '"inactive":false'))
    with pytest.raises(RecoveryError, match="epoch receipt invalid"):
        mgr.verify_epoch(epoch)
    with pytest.raises(RecoveryError, match="epoch missing or unsafe"):
        mgr.verify_epoch(tmp_path)


# F-03 — attestation can only extend anchored history.
def test_reattesting_a_rolled_back_p03_serving_db_cannot_lift_a_denial(tmp_path, monkeypatch):
    world, mgr = _recovery_world(tmp_path, monkeypatch)
    mgr.attest_current_governance()
    backup_id = mgr.create_backup(quiesced=True)["backup_id"]
    live = Path(os.environ["TR_SERVING_DB_PATH"])
    with sqlite3.connect(live) as c:
        c.execute("UPDATE tr_scan_artifact SET rights_class='UNKNOWN'")
    denied_head = mgr.attest_current_governance()
    live.unlink()
    shutil.copyfile(mgr.backups / backup_id / "payload" / "TR_SERVING_DB_PATH", live)
    with pytest.raises(RecoveryError, match="regress anchored history: P03 rights denial"):
        mgr.attest_current_governance()
    assert mgr._authority_record()["head"] == denied_head
    # A deliberate, explicit operator re-grant stays possible and is recorded as a new head.
    assert mgr.attest_current_governance(allow_rights_regression=True) != denied_head


def test_reattesting_a_rolled_back_lab_registry_pair_is_refused(setup):
    from tests.test_lab_registry_recovery_p16 import _selected
    mgr, paths, _ = setup
    database = paths["TR_LAB_DB_PATH"]
    checkpoint = Path(str(database) + ".checkpoint.json")
    lab = LabStore(create_engine(f"sqlite:///{database}", poolclass=NullPool))
    lab.upgrade()
    experiment = _selected(lab)
    mgr.attest_current_governance()
    backup_id = mgr.create_backup(quiesced=True)["backup_id"]
    assert lab.reserve_test(experiment)
    lab.append(experiment, "TEST", "test", {"status": "FAILED"})
    consumed = mgr.attest_current_governance()
    payload = mgr.backups / backup_id / "payload"
    for sidecar in database.parent.glob(database.name + "-*"):
        sidecar.unlink()
    database.unlink()
    shutil.copyfile(payload / "TR_LAB_DB_PATH", database)
    checkpoint.unlink()
    shutil.copyfile(payload / "TR_LAB_DB_PATH.checkpoint.json", checkpoint)
    checkpoint.chmod(0o600)
    with pytest.raises(RecoveryError, match="regress anchored history: P16 registry"):
        mgr.attest_current_governance()
    assert mgr._authority_record()["head"] == consumed


def test_attestation_cannot_drop_a_governed_store_that_existed(setup):
    mgr, paths, _ = setup
    paths["TR_MONITOR_DB_PATH"].unlink()
    with pytest.raises(RecoveryError, match="drop a governed store: TR_MONITOR_DB_PATH"):
        mgr.attest_current_governance()


def test_a_legitimate_extension_of_anchored_history_is_still_attested(setup):
    from tests.test_lab_registry_recovery_p16 import _selected
    mgr, paths, _ = setup
    lab = LabStore(create_engine(f"sqlite:///{paths['TR_LAB_DB_PATH']}", poolclass=NullPool))
    lab.upgrade()
    experiment = _selected(lab)
    first = mgr.attest_current_governance()
    assert lab.reserve_test(experiment)
    assert mgr.attest_current_governance() != first


# F-05 — a configured path is a file name, never URL syntax.
@pytest.mark.parametrize("name", ["q?x", "a#b", "c%41"])
def test_configured_paths_with_url_syntax_are_refused(setup, monkeypatch, name):
    mgr, paths, _ = setup
    bad = paths["TR_LAB_DB_PATH"].parent / name / "lab.sqlite"
    monkeypatch.setenv("TR_LAB_DB_PATH", str(bad))
    with pytest.raises(RecoveryError, match="unsafe configured path"):
        mgr.attest_current_governance()
    assert not bad.parent.exists() and not (bad.parent.parent / "q").exists()


def test_native_registry_check_does_not_parse_the_path_as_a_url(tmp_path):
    odd = tmp_path / "q?x"
    odd.mkdir()
    database = odd / "lab.sqlite"
    LabStore(create_engine(recovery_module._engine(database).url)).upgrade()
    recovery_module._verify_native_checkpoint("TR_LAB_DB_PATH", database, Path(str(database) + ".checkpoint.json"))
    assert not (tmp_path / "q").exists()


# Delta-review repairs (N-1, R-2a, R-2b, inventory shrink, health flag agreement).
def test_a_very_large_denial_ledger_cannot_brick_the_authority_record(tmp_path, monkeypatch):
    world, mgr = _recovery_world(tmp_path, monkeypatch)
    mgr.attest_current_governance()
    live = Path(os.environ["TR_SERVING_DB_PATH"])
    with sqlite3.connect(live) as c:
        run = c.execute("SELECT scan_run_id FROM tr_scan_artifact LIMIT 1").fetchone()[0]
        c.executemany("INSERT INTO tr_scan_artifact (scan_run_id,path,sha256,size,rights_class,content) VALUES (?,?,?,?,?,?)",
                      [(run, "x" * 450 + str(i), "0" * 64, 1, "UNKNOWN", b"x") for i in range(5000)])
    head = mgr.attest_current_governance()  # must stay readable however long the stored paths are
    assert mgr._authority_record()["head"] == head
    assert (mgr.authority / "latest.json").stat().st_size < 1024 * 1024


def test_an_oversized_authority_record_is_refused_before_it_is_written(setup, monkeypatch):
    mgr, paths, head = setup
    monkeypatch.setattr(recovery_module, "MAX_MANIFEST_BYTES", 600)
    with pytest.raises(RecoveryError, match="exceed its size limit"):
        mgr.attest_current_governance()
    monkeypatch.undo()
    assert mgr._authority_record()["head"] == head  # the previous record is untouched


def test_attestation_cannot_shrink_the_configured_inventory_without_an_explicit_override(setup, monkeypatch):
    mgr, paths, head = setup
    monkeypatch.delenv("TR_MONITOR_DB_PATH")
    with pytest.raises(RecoveryError, match="shrink the configured inventory"):
        mgr.attest_current_governance()
    assert mgr._authority_record()["head"] == head
    assert mgr.attest_current_governance(allow_inventory_change=True) != head


def test_unpaired_serving_db_swapped_during_staging_and_reverted_is_refused(setup, monkeypatch, tmp_path):
    mgr, paths, head = setup
    backup_id = mgr.create_backup(quiesced=True)["backup_id"]
    member = mgr.backups / backup_id / "payload" / "TR_SERVING_DB_PATH"
    genuine, forged = tmp_path / "genuine.sqlite", tmp_path / "forged.sqlite"
    shutil.copyfile(member, genuine)
    shutil.copyfile(member, forged)
    with sqlite3.connect(forged) as c:
        c.execute("UPDATE generation SET label='FORGED'")
    real, state = recovery_module._copy_regular, {"done": False}

    def swapping(source, destination):
        if Path(source) == member and not state["done"]:
            state["done"] = True
            member.unlink()
            shutil.copyfile(forged, member)
            try:
                return real(source, destination)
            finally:
                member.unlink()
                shutil.copyfile(genuine, member)  # reverted before the post-copy re-hash
        return real(source, destination)

    monkeypatch.setattr(recovery_module, "_copy_regular", swapping)
    with pytest.raises(RecoveryError, match="staged component differs"):
        mgr.restore_to_epoch(backup_id, expected_authority_head=head, quiesced=True)
    assert state["done"] and not list(mgr.backups.glob("restore-*"))


def test_staged_file_changed_between_verification_and_publish_is_refused(setup, monkeypatch):
    mgr, paths, head = setup
    backup_id = mgr.create_backup(quiesced=True)["backup_id"]
    real, state = recovery_module._serving_rights, {"done": False}

    def tampering(database):
        if database is not None and ".restore-partial-" in str(database) and not state["done"]:
            state["done"] = True
            stage = Path(database).parent
            with sqlite3.connect(stage / "TR_MONITOR_DB_PATH") as c:
                c.execute("INSERT INTO tr_monitor_consent VALUES ('forged','EMAIL','GRANTED',NULL,'v1',NULL,'2026-11-05T00:00:00Z')")
        return real(database)

    monkeypatch.setattr(recovery_module, "_serving_rights", tampering)
    with pytest.raises(RecoveryError, match="staged epoch changed"):
        mgr.restore_to_epoch(backup_id, expected_authority_head=head, quiesced=True)
    assert state["done"] and not list(mgr.backups.glob("restore-*"))


def test_health_reports_the_assistant_disabled_unless_the_application_would_serve_it(tmp_path, monkeypatch):
    world = make_world(tmp_path / "w", monkeypatch)
    monkeypatch.setenv("AI_ENABLED", "true")
    monkeypatch.delenv("TR_ASSISTANT_FIXTURE_MODE", raising=False)
    body = world.client.get("/api/v2/ops/health").json()
    assert next(c for c in body["components"] if c["component"] == "assistant")["status"] == "DISABLED"


def test_staged_sqlite_swapped_after_its_copy_check_is_refused(setup, monkeypatch):
    mgr, paths, head = setup
    backup_id = mgr.create_backup(quiesced=True)["backup_id"]
    real, state = recovery_module._serving_fingerprint, {"done": False}

    def tampering(named):
        stage = next((Path(p).parent for p in named.values() if ".restore-partial-" in str(p)), None)
        if stage is not None and not state["done"]:
            state["done"] = True
            with sqlite3.connect(stage / "TR_MONITOR_DB_PATH") as c:
                c.execute("INSERT INTO tr_monitor_consent VALUES ('forged','EMAIL','GRANTED',NULL,'v1',NULL,'2026-11-05T00:00:00Z')")
        return real(named)

    monkeypatch.setattr(recovery_module, "_serving_fingerprint", tampering)
    with pytest.raises(RecoveryError, match="staged component differs"):
        mgr.restore_to_epoch(backup_id, expected_authority_head=head, quiesced=True)
    assert state["done"] and not list(mgr.backups.glob("restore-*"))


def test_an_authority_record_with_a_foreign_denial_anchor_format_is_a_typed_refusal(setup):
    mgr, paths, head = setup
    record = mgr._authority_record()
    content = {k: v for k, v in record.items() if k not in ("head", "signature")}
    content["history"] = {"p03_denied": [["scan", "path"]]}
    content["head"] = recovery_module._sha(recovery_module._canonical(content))
    content["signature"] = mgr._signature({k: v for k, v in content.items() if k not in ("head", "signature")})
    recovery_module._atomic_json(mgr.authority / "latest.json", content)
    with pytest.raises(RecoveryError, match="history anchor incompatible"):
        mgr.attest_current_governance()


def test_cli_exposes_verify_epoch_and_the_explicit_attestation_overrides(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from app.ops import cli
    make_world(tmp_path / "w", monkeypatch)
    (tmp_path / "backups").mkdir(mode=0o700)
    (tmp_path / "authority").mkdir(mode=0o700)
    shared = {"backup_root": str(tmp_path / "backups"), "authority_root": str(tmp_path / "authority")}

    def command(name, **kw):
        return cli.execute(SimpleNamespace(command=name, **shared, **kw))

    head = command("attest")["authority_head"]  # callers that predate the new flags keep working
    backup = command("backup", quiesced=True)
    command("restore", backup_id=backup["backup_id"], authority_head=head, quiesced=True)
    epoch = next((tmp_path / "backups").glob("restore-*")).name
    assert command("verify-epoch", epoch=epoch)["integrity"] == "PASS"
    with pytest.raises(RecoveryError, match="epoch missing or unsafe"):
        command("verify-epoch", epoch="../backups")
    assert command("attest", allow_rights_regression=True, allow_inventory_change=True)["authority_head"] != head


def _hook_stage_before_snapshot(monkeypatch, mutate):
    """Run ``mutate(stage)`` once, after every component is staged and before the digest snapshot."""
    real, state = recovery_module._serving_fingerprint, {"done": False}

    def hooked(named):
        stage = next((Path(p).parent for p in named.values() if ".restore-partial-" in str(p)), None)
        if stage is not None and not state["done"]:
            state["done"] = True
            mutate(stage)
        return real(named)

    monkeypatch.setattr(recovery_module, "_serving_fingerprint", hooked)
    return state


@pytest.mark.parametrize("name,payload", [
    ("TR_MONITOR_DB_PATH.lock", b"smuggled"), ("SQLITE_DB_PATH.lock", b"x"),
    ("TR_LAB_DB_PATH.lock", b"not-empty"), ("TR_CANDIDATE_OPS_DB_PATH.checkpoint.lock", b"not-empty"),
    ("unlisted-file", b""), ("TR_ARCHIVE_ROOT.x", b"")])
def test_unexpected_or_nonempty_stage_root_members_are_refused(setup, monkeypatch, name, payload):
    mgr, paths, head = setup
    backup_id = mgr.create_backup(quiesced=True)["backup_id"]
    state = _hook_stage_before_snapshot(monkeypatch, lambda stage: (stage / name).write_bytes(payload))
    with pytest.raises(RecoveryError, match="staged component differs|unexpected staged member"):
        mgr.restore_to_epoch(backup_id, expected_authority_head=head, quiesced=True)
    assert state["done"] and not list(mgr.backups.glob("restore-*"))


def test_staged_copy_of_a_preserved_withdrawal_cannot_be_regranted_in_the_epoch(setup, monkeypatch):
    mgr, paths, _ = setup
    backup_id = mgr.create_backup(quiesced=True)["backup_id"]
    with sqlite3.connect(paths["TR_MONITOR_DB_PATH"]) as c:
        c.execute("UPDATE tr_monitor_consent SET state='WITHDRAWN'")
    head = mgr.attest_current_governance()

    def regrant(stage):
        with sqlite3.connect(stage / "TR_MONITOR_DB_PATH") as c:
            c.execute("UPDATE tr_monitor_consent SET state='GRANTED'")

    state = _hook_stage_before_snapshot(monkeypatch, regrant)
    with pytest.raises(RecoveryError, match="staged component differs from live governance"):
        mgr.restore_to_epoch(backup_id, expected_authority_head=head, quiesced=True)
    assert state["done"] and not list(mgr.backups.glob("restore-*"))


def test_an_untampered_restore_with_preserved_and_backup_sourced_components_still_publishes(setup):
    mgr, paths, _ = setup
    backup_id = mgr.create_backup(quiesced=True)["backup_id"]
    with sqlite3.connect(paths["TR_MONITOR_DB_PATH"]) as c:
        c.execute("UPDATE tr_monitor_consent SET state='WITHDRAWN'")
    head = mgr.attest_current_governance()
    result = mgr.restore_to_epoch(backup_id, expected_authority_head=head, quiesced=True)
    assert "TR_MONITOR_DB_PATH" in result["preserved_current_components"]
    assert mgr.verify_epoch(result["epoch_path"])["integrity"] == "PASS"
