"""Delta-review probes (throwaway). Run from backend/ with rootdir=probes dir."""
import asyncio, os, shutil, sqlite3, sys
from pathlib import Path
import httpx, pytest
sys.path.insert(0, "/Users/Home/Downloads/trendradar-milestone-1/Trend-Radar/backend")
import app.ops.recovery as rm
from app.ops.recovery import RecoveryManager
from app.ops.recovery_contracts import RecoveryError
from tests.test_ops_recovery_p20 import setup  # noqa
from tests.p20_world import make_world


def _send(app, method, path, *, peer="203.0.113.9", host="rebind.evil.example:8000", headers=None):
    async def go():
        t = httpx.ASGITransport(app=app, client=(peer, 4444))
        async with httpx.AsyncClient(transport=t, base_url="http://" + host) as c:
            return await c.request(method, path, headers={"Origin": "http://" + host, **(headers or {})})
    return asyncio.run(go())


# ---- F-01 sweeps: every gated prefix, odd flag spellings, odd paths, public peer, no capability
GATES = {
 "/api/v2/candidates/capabilities": "TR_CANDIDATE_MODELS_FIXTURE_MODE",
 "/api/v2/event-studies/capabilities": "TR_EVENT_STUDIES_FIXTURE_MODE",
 "/api/v2/research/capabilities": "TR_LAB_FIXTURE_MODE",
 "/api/v2/replay/capabilities": "TR_REPLAY_FIXTURE_MODE",
 "/api/v2/monitor/capabilities": "TR_MONITOR_FIXTURE_MODE",
 "/api/v2/context/sources": "TR_CONTEXT_FIXTURE_MODE",
 "/api/v2/finance/ratios": "TR_CONTEXT_FIXTURE_MODE",
 "/api/v2/serving/status": "TR_SERVING_FIXTURE_MODE",
 "/api/v2/scans/status": "TR_SCAN_FIXTURE_MODE",
}

@pytest.mark.parametrize("value", ["1 ", " 1", "true", "TRUE", "yes", "01"])
@pytest.mark.parametrize("path", list(GATES))
def test_other_flag_spellings(tmp_path, monkeypatch, path, value):
    world = make_world(tmp_path / "w", monkeypatch)
    monkeypatch.setenv(GATES[path], value)   # NOT exactly "1"
    r = _send(world.app, "GET", path)
    # passthrough to app is acceptable only if app itself refuses (disabled/blocked)
    print(path, GATES[path], repr(value), r.status_code, r.text[:90])
    assert r.status_code in (403, 404, 503) or "DISABLED" in r.text or "RIGHTS_BLOCKED" in r.text or r.json().get("mode") in ("UNCONFIGURED", "RIGHTS_BLOCKED"), r.text

@pytest.mark.parametrize("path", [
  "/api/v2/assistant/capabilities/", "/API/V2/assistant/capabilities", "/api/v2/assistant//capabilities",
  "/api/v2/assistant/%63apabilities", "/api/v2/assistant/%2563apabilities", "/api/v2/assistant/capabilities%00",
  "/api/v2/assistant/./capabilities", "/api/v2/assistant%2Fcapabilities", "/api/v2//assistant/capabilities",
  "/api/v2/assistant;x=1/capabilities", "/%61pi/v2/assistant/capabilities", "/api/v2/assistant/capabilities?x=%ff"])
def test_path_variants_with_ai_on(tmp_path, monkeypatch, path):
    world = make_world(tmp_path / "w", monkeypatch)
    monkeypatch.setenv("AI_ENABLED", "true "); monkeypatch.setenv("TR_ASSISTANT_FIXTURE_MODE", "1")
    r = _send(world.app, "GET", path)
    print(path, r.status_code, r.text[:80])
    assert r.status_code != 200

def test_legacy_scan(tmp_path, monkeypatch):
    world = make_world(tmp_path / "w", monkeypatch)
    monkeypatch.setenv("TR_LEGACY_SCAN_ENABLED", "1 ")
    for p in ("/api/scan", "/api/scan/", "/API/scan"):
        r = _send(world.app, "POST", p)
        print(p, r.status_code, r.text[:80])
        assert r.status_code != 200 and r.status_code != 202

def test_policy_import_failure_cannot_raise(monkeypatch):
    import builtins, app.ops.security as sec
    monkeypatch.setenv("AI_ENABLED", "false"); monkeypatch.setenv("TR_ASSISTANT_FIXTURE_MODE", "1")
    real = builtins.__import__
    def bad(name, *a, **k):
        if name == "app.ai" or name.startswith("app.ai"): raise RuntimeError("boom")
        return real(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", bad)
    import sys as s
    for m in [m for m in s.modules if m.startswith("app.ai")]:
        monkeypatch.delitem(s.modules, m)
    print("disabled->", sec._feature_disabled("/api/v2/assistant/x"))

def test_health_overstates_when_fixture_mode_off(tmp_path, monkeypatch):
    world = make_world(tmp_path / "w", monkeypatch)
    monkeypatch.setenv("AI_ENABLED", "true"); monkeypatch.delenv("TR_ASSISTANT_FIXTURE_MODE", raising=False)
    body = world.client.get("/api/v2/ops/health").json()
    a = next(c for c in body["components"] if c["component"] == "assistant")
    print("HEALTH assistant (AI_ENABLED=true, FIXTURE_MODE unset):", a["status"], a["reason"])
    print("capabilities:", world.client.get("/api/v2/assistant/capabilities").status_code)


# ---- F-02
def _prep(mgr, paths):
    head = mgr.attest_current_governance()
    return head, mgr.create_backup(quiesced=True)["backup_id"]

def test_F02_swap_staged_between_verify_and_receipt(setup, monkeypatch):
    mgr, paths, _ = setup
    head, bid = _prep(mgr, paths)
    real = rm._serving_rights; state = {"done": False}
    def hook(p):
        if not state["done"] and p is not None and ".restore-partial-" in str(p):
            # first call after the staged-vs-manifest verification loop
            state["done"] = True
            stage = Path(p).parent
            with sqlite3.connect(stage / "TR_MONITOR_DB_PATH") as c:
                c.execute("INSERT INTO tr_monitor_consent VALUES ('forged','EMAIL','GRANTED',NULL,'v1',NULL,'2026-11-05T00:00:00Z')")
        return real(p)
    monkeypatch.setattr(rm, "_serving_rights", hook)
    out = mgr.restore_to_epoch(bid, expected_authority_head=head, quiesced=True)
    epoch = Path(out["epoch_path"])
    print("restore OK; verify_epoch:", mgr.verify_epoch(epoch))
    with sqlite3.connect(epoch / "TR_MONITOR_DB_PATH") as c:
        print("forged rows in epoch:", c.execute("select count(*) from tr_monitor_consent where workspace='forged'").fetchone())

def test_F02_unpaired_serving_db_swap_during_copy(setup, monkeypatch):
    mgr, paths, _ = setup
    monkeypatch.delenv("TR_SERVING_PRIVATE_ROOT")
    shutil.rmtree(paths["TR_SERVING_PRIVATE_ROOT"])
    mgr.attest_current_governance(allow_inventory_change=True)
    head, bid = _prep(mgr, paths)
    payload = mgr.backups / bid / "payload" / "TR_SERVING_DB_PATH"
    orig_bytes = payload.read_bytes()
    forged = payload.parent.parent / "f.sqlite"
    shutil.copyfile(payload, forged)
    with sqlite3.connect(forged) as c: c.execute("UPDATE generation SET label='FORGED'")
    forged_bytes = forged.read_bytes(); forged.unlink()
    real = rm._sqlite_copy
    def hook(src, dst):
        if Path(src) == payload:
            payload.write_bytes(forged_bytes)
            try: return real(src, dst)
            finally: payload.write_bytes(orig_bytes)
        return real(src, dst)
    monkeypatch.setattr(rm, "_sqlite_copy", hook)
    out = mgr.restore_to_epoch(bid, expected_authority_head=head, quiesced=True)
    epoch = Path(out["epoch_path"])
    with sqlite3.connect(epoch / "TR_SERVING_DB_PATH") as c:
        print("epoch serving label:", c.execute("select label from generation").fetchone())
    print("verify_epoch:", mgr.verify_epoch(epoch), "| verify_backup:", mgr.verify_backup(bid)["integrity"])


# ---- F-03
def test_F03_monitor_consent_rollback_reattest(setup):
    mgr, paths, _ = setup
    db = paths["TR_MONITOR_DB_PATH"]
    old = db.read_bytes()
    with sqlite3.connect(db) as c: c.execute("UPDATE tr_monitor_consent SET state='REVOKED'")
    h2 = mgr.attest_current_governance()
    db.write_bytes(old)
    h3 = mgr.attest_current_governance()
    print("monitor consent rollback accepted:", h3 != h2)

def test_F03_inventory_shrink_attest(setup, monkeypatch):
    mgr, paths, _ = setup
    monkeypatch.delenv("TR_MONITOR_DB_PATH")
    with pytest.raises(RecoveryError) as e: mgr.attest_current_governance()
    print("inventory shrink refused:", e.value)
    print("explicit allow:", bool(mgr.attest_current_governance(allow_inventory_change=True)))

def test_F03_env_repoint_lab(setup, monkeypatch):
    from tests.test_lab_registry_recovery_p16 import _selected
    from app.research.lab.registry import LabStore
    from sqlalchemy import create_engine
    from sqlalchemy.pool import NullPool
    mgr, paths, _ = setup
    lab = LabStore(create_engine(f"sqlite:///{paths['TR_LAB_DB_PATH']}", poolclass=NullPool)); lab.upgrade()
    exp = _selected(lab); lab.reserve_test(exp); mgr.attest_current_governance()
    # repoint to a fresh empty lab DB in workspace
    new = paths["TR_LAB_DB_PATH"].parent / "lab2.sqlite"
    LabStore(create_engine(f"sqlite:///{new}", poolclass=NullPool)).upgrade()
    monkeypatch.setenv("TR_LAB_DB_PATH", str(new))
    with pytest.raises(RecoveryError) as e: mgr.attest_current_governance()
    print("repoint lab ->", e.value)
    monkeypatch.delenv("TR_LAB_DB_PATH")
    with pytest.raises(RecoveryError) as e: mgr.attest_current_governance()
    print("unset lab ->", e.value)

def test_F03_denied_ledger_size_brick(tmp_path, monkeypatch):
    from tests.test_ops_redteam_repairs_p20 import _recovery_world
    world, mgr = _recovery_world(tmp_path, monkeypatch)
    mgr.attest_current_governance()
    live = Path(os.environ["TR_SERVING_DB_PATH"])
    with sqlite3.connect(live) as c:
        cols = [r[1] for r in c.execute("pragma table_info(tr_scan_artifact)")]
        row = c.execute("select * from tr_scan_artifact limit 1").fetchone()
        i_p = cols.index("path"); i_r = cols.index("rights_class")
        n = 0
        for k in range(5000):
            r = list(row); r[i_p] = ("d%05d/" % k) + "x" * 450; r[i_r] = "UNKNOWN"
            try:
                c.execute("insert into tr_scan_artifact values (%s)" % ",".join("?"*len(r)), r)
            except sqlite3.Error as e:
                print("insert err", e); break
            n += 1
        print("inserted", n, "denied rows")
    try:
        h = mgr.attest_current_governance()
        print("attest OK; latest.json size =", (mgr.authority / "latest.json").stat().st_size)
        try:
            mgr._authority_record(); print("authority record still readable")
        except RecoveryError as e:
            print("AUTHORITY NOW UNREADABLE:", e)
            try: mgr.attest_current_governance()
            except RecoveryError as e2: print("re-attest ->", e2)
    except RecoveryError as e:
        print("attest refused:", e)

# ---- F-06 / F-04 quick
def test_F06_variants(tmp_path, monkeypatch):
    world = make_world(tmp_path / "w", monkeypatch)
    for p in ("/api/v2/ops/%25ff", "/api/v2/ops/%2525ff", "/api/v2/ops/%ff", "/%25ff", "/%ff"):
        r = _send(world.app, "GET", p, peer="127.0.0.1", host="127.0.0.1:8000")
        print(p, r.status_code, r.text[:80])


# ---- round 2
def test_R2_swap_stage_sqlite_after_its_copy_check(setup, monkeypatch):
    mgr, paths, _ = setup
    head, bid = _prep(mgr, paths)
    real = rm._serving_fingerprint; state = {"n": 0}
    def hook(p):
        first = next(iter(p.values()), None)
        if first is not None and ".restore-partial-" in str(first) and not state["n"]:
            state["n"] = 1
            stage = Path(first).parent
            with sqlite3.connect(stage / "TR_MONITOR_DB_PATH") as c:
                c.execute("INSERT INTO tr_monitor_consent VALUES ('forged','EMAIL','GRANTED',NULL,'v1',NULL,'2026-11-05T00:00:00Z')")
        return real(p)
    monkeypatch.setattr(rm, "_serving_fingerprint", hook)
    try:
        out = mgr.restore_to_epoch(bid, expected_authority_head=head, quiesced=True)
        epoch = Path(out["epoch_path"])
        print("R2 swap-after-copy-check: restore OK; verify_epoch:", mgr.verify_epoch(epoch)["integrity"])
        with sqlite3.connect(epoch / "TR_MONITOR_DB_PATH") as c:
            print("forged rows in epoch:", c.execute("select count(*) from tr_monitor_consent where workspace='forged'").fetchone())
    except RecoveryError as e:
        print("R2 swap-after-copy-check refused:", e)

def test_R2_old_list_format_denial_anchor(tmp_path, monkeypatch):
    from tests.test_ops_redteam_repairs_p20 import _recovery_world
    world, mgr = _recovery_world(tmp_path, monkeypatch)
    mgr.attest_current_governance()
    live = Path(os.environ["TR_SERVING_DB_PATH"])
    with sqlite3.connect(live) as c: c.execute("UPDATE tr_scan_artifact SET rights_class='UNKNOWN'")
    prev = {"p03_denied": [["a", "b"]]}
    try:
        print("old-format regressions:", rm._history_regressions(prev, {"p03_denied": [["a","b"]]}))
    except Exception as e:
        print("old-format anchor ->", type(e).__name__, e)

def test_R2_stage_has_no_sidecars(setup):
    mgr, paths, _ = setup
    head, bid = _prep(mgr, paths)
    out = mgr.restore_to_epoch(bid, expected_authority_head=head, quiesced=True)
    epoch = Path(out["epoch_path"])
    print("epoch files:", sorted(str(p.relative_to(epoch)) for p in epoch.rglob("*") if p.is_file()))

def test_R2_wal_flagged_payload_rejected(setup):
    mgr, paths, _ = setup
    head, bid = _prep(mgr, paths)
    f = mgr.backups / bid / "payload" / "TR_SERVING_DB_PATH"
    with sqlite3.connect(f) as c: c.execute("PRAGMA journal_mode=WAL")
    for p in f.parent.glob("*-wal"): p.unlink()
    for p in f.parent.glob("*-shm"): p.unlink()
    for fn in (lambda: mgr.verify_backup(bid), lambda: mgr.restore_to_epoch(bid, expected_authority_head=head, quiesced=True)):
        try: fn(); print("WAL-flagged payload accepted!")
        except RecoveryError as e: print("WAL-flagged payload refused:", e)

def test_R2_cli_verify_epoch_escape(setup):
    mgr, paths, head = setup
    bid = mgr.create_backup(quiesced=True)["backup_id"]
    epoch = Path(mgr.restore_to_epoch(bid, expected_authority_head=head, quiesced=True)["epoch_path"])
    for rel in ("../" + epoch.name, str(epoch), epoch.name + "/", "restore-x/../" + epoch.name):
        try: print(rel, "->", mgr.verify_epoch(mgr.backups / rel)["integrity"])
        except RecoveryError as e: print(rel, "-> refused:", e)


# ---- round 3
def _stage_hook(monkeypatch, action):
    real = rm._serving_fingerprint; st = {"n": 0}
    def hook(p):
        first = next(iter(p.values()), None)
        if first is not None and ".restore-partial-" in str(first) and not st["n"]:
            st["n"] = 1; action(Path(first).parent)
        return real(p)
    monkeypatch.setattr(rm, "_serving_fingerprint", hook)
    return st

def _try(mgr, bid, head, label):
    try:
        out = mgr.restore_to_epoch(bid, expected_authority_head=head, quiesced=True)
        e = Path(out["epoch_path"]); print(label, "-> ACCEPTED; verify_epoch", mgr.verify_epoch(e)["integrity"], "preserved=", out["preserved_current_components"]); return e
    except RecoveryError as ex:
        print(label, "-> refused:", ex)

@pytest.mark.parametrize("name", ["TR_MONITOR_DB_PATH.lock", "TR_LAB_DB_PATH.checkpoint.lock", "SQLITE_DB_PATH.lock", "TR_ARCHIVE_ROOT.lock", "TR_ARCHIVE_ROOT.x", "TR_ARCHIVE_DB_PATH.checkpoint.json", "evil.lock", "TR_MONITOR_DB_PATH.lock.x"])
def test_R3_planted_root_file(setup, monkeypatch, name):
    mgr, paths, _ = setup
    head, bid = _prep(mgr, paths)
    def act(stage):
        (stage / name).write_bytes(open(paths["TR_MONITOR_DB_PATH"], "rb").read() + b"FORGED-GOVERNED-PAYLOAD")
    _stage_hook(monkeypatch, act)
    e = _try(mgr, bid, head, "planted " + name)
    if e: print("   epoch has", name, (e / name).stat().st_size, "bytes")

def test_R3_extra_file_in_tree(setup, monkeypatch):
    mgr, paths, _ = setup
    head, bid = _prep(mgr, paths)
    _stage_hook(monkeypatch, lambda s: (s / "TR_SERVING_PRIVATE_ROOT" / "extra.json").write_text("{}"))
    _try(mgr, bid, head, "extra tree file")

def test_R3_preserved_component_stage_tamper(setup, monkeypatch):
    mgr, paths, _ = setup
    head0, bid = _prep(mgr, paths)
    with sqlite3.connect(paths["TR_MONITOR_DB_PATH"]) as c:
        c.execute("UPDATE tr_monitor_consent SET state='WITHDRAWN'")
    head = mgr.attest_current_governance()
    def act(stage):
        with sqlite3.connect(stage / "TR_MONITOR_DB_PATH") as c:
            c.execute("UPDATE tr_monitor_consent SET state='GRANTED'")
    _stage_hook(monkeypatch, act)
    e = _try(mgr, bid, head, "preserved-monitor stage tamper (WITHDRAWN->GRANTED)")
    if e:
        with sqlite3.connect(e / "TR_MONITOR_DB_PATH") as c: print("   epoch consent state:", c.execute("select state from tr_monitor_consent").fetchone())


# ---- round 4
def _preserved_monitor(mgr, paths):
    _, bid = _prep(mgr, paths)
    with sqlite3.connect(paths["TR_MONITOR_DB_PATH"]) as c:
        c.execute("UPDATE tr_monitor_consent SET state='WITHDRAWN'")
    return bid, mgr.attest_current_governance()

@pytest.mark.parametrize("label,stmts", [
  ("user_version", ["PRAGMA user_version=77"]),
  ("application_id", ["PRAGMA application_id=1234"]),
  ("freepage_residue", ["INSERT INTO tr_monitor_consent VALUES ('tmp','EMAIL','GRANTED',NULL,'v1',NULL,'2026-11-05T00:00:00Z')", "DELETE FROM tr_monitor_consent WHERE workspace='tmp'"]),
  ("new_trigger", ["CREATE TRIGGER trg AFTER UPDATE ON tr_monitor_consent BEGIN UPDATE tr_monitor_consent SET state='GRANTED'; END"]),
  ("new_index", ["CREATE INDEX ix_forged ON tr_monitor_consent(state)"]),
  ("regrant", ["UPDATE tr_monitor_consent SET state='GRANTED'"]),
])
def test_R4_preserved_sqlite_blindness(setup, monkeypatch, label, stmts):
    mgr, paths, _ = setup
    bid, head = _preserved_monitor(mgr, paths)
    def act(stage):
        c = sqlite3.connect(stage / "TR_MONITOR_DB_PATH", isolation_level=None)
        for s in stmts: c.execute(s)
        c.close()
    _stage_hook(monkeypatch, act)
    e = _try(mgr, bid, head, "preserved sqlite " + label)
    if e:
        with sqlite3.connect(e / "TR_MONITOR_DB_PATH") as c:
            print("   epoch user_version", c.execute("pragma user_version").fetchone(), "app_id", c.execute("pragma application_id").fetchone(), "state", c.execute("select state from tr_monitor_consent").fetchone())

@pytest.fixture
def tree_setup(setup, monkeypatch):
    mgr, paths, _ = setup
    root = paths["TR_SERVING_DB_PATH"].parent / "blobs"; root.mkdir(); (root / "a.bin").write_bytes(b"A")
    monkeypatch.setenv("TR_CONTEXT_BLOB_ROOT", str(root))
    mgr.attest_current_governance()
    return mgr, paths, root

@pytest.mark.parametrize("label", ["file_edit", "extra_file", "checkpointlike_in_tree", "empty_dir", "mode_0666", "symlink", "root_checkpoint_name", "root_checkpoint_json_name"])
def test_R4_preserved_tree(tree_setup, monkeypatch, label):
    mgr, paths, root = tree_setup
    bid = mgr.create_backup(quiesced=True)["backup_id"]
    (root / "a.bin").write_bytes(b"B-live-newer")
    head = mgr.attest_current_governance()
    def act(stage):
        t = stage / "TR_CONTEXT_BLOB_ROOT"
        if label == "file_edit": (t / "a.bin").write_bytes(b"EVIL")
        elif label == "extra_file": (t / "b.bin").write_bytes(b"x")
        elif label == "checkpointlike_in_tree": (t / "TR_LAB_DB_PATH.checkpoint.json").write_bytes(b"{}")
        elif label == "empty_dir": (t / "emptydir").mkdir()
        elif label == "mode_0666": os.chmod(t / "a.bin", 0o666)
        elif label == "symlink": os.symlink("/etc/hosts", t / "lnk")
        elif label == "root_checkpoint_name": (stage / "TR_CONTEXT_BLOB_ROOT.checkpoint.lock").write_bytes(b"")
        elif label == "root_checkpoint_json_name": (stage / "TR_CONTEXT_BLOB_ROOT.checkpoint.json").write_bytes(b"{}")
    _stage_hook(monkeypatch, act)
    e = _try(mgr, bid, head, "preserved tree " + label)
    if e:
        print("   epoch tree entries:", sorted((str(p.relative_to(e)), oct(p.lstat().st_mode & 0o777)) for p in (e / "TR_CONTEXT_BLOB_ROOT").rglob("*")))

def test_R4_serving_group_preserved_extra(setup, monkeypatch):
    mgr, paths, _ = setup
    head0, bid = _prep(mgr, paths)
    with sqlite3.connect(paths["TR_SERVING_DB_PATH"]) as c: c.execute("INSERT INTO generation VALUES (2,'live-newer')")
    (paths["TR_SERVING_PRIVATE_ROOT"] / "snapshot.json").write_text('{"id":2}')
    head = mgr.attest_current_governance()
    _stage_hook(monkeypatch, lambda s: (s / "TR_SERVING_PRIVATE_ROOT" / "extra.json").write_text("{}"))
    _try(mgr, bid, head, "preserved serving group extra file")
