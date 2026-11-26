"""Personal workstation (single owner, one Mac, loopback only): launcher safety logic and the persistent synthetic demo backend.

Unit tests need nothing running. The integration tests start REAL backend processes on random loopback ports against a disposable HOME; nothing touches the owner's
real state directory (TRENDRADAR_HOME is always a pytest temp path), no network is used, and every process they start is stopped by PID in a finalizer."""
import importlib.util
import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
PY = str(REPO / "backend" / ".venv312" / "bin" / "python")
PERSONAL = REPO / "tools" / "personal"


def load(name):
    spec = importlib.util.spec_from_file_location(f"personal_{name}", PERSONAL / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


T = load("trendradar")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def run(*args, home=None, timeout=300):
    env = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "LANG") if k in os.environ}
    env.update({"AUTO_SCAN_ON_STARTUP": "false", "DISABLE_SCHEDULER": "1"})
    return subprocess.run([PY, *args], cwd=REPO, env=env, capture_output=True, text=True, timeout=timeout)


# ---------------------------------------------------------------- launcher logic (no processes)
def test_the_child_environment_is_a_clean_allow_list_with_no_secrets_flags_or_tokens(monkeypatch):
    for k, v in {"OPENAI_API_KEY": "sk-x", "ANTHROPIC_API_KEY": "a", "GITHUB_TOKEN": "g", "AWS_SECRET_ACCESS_KEY": "s", "AI_ENABLED": "true", "TR_ASSISTANT_PROVIDER": "openai",
                 "AUTO_SCAN_ON_STARTUP": "true", "TR_LEGACY_SCAN_ENABLED": "1", "NEXT_PUBLIC_TR_V2_EVENT_STUDIES": "1", "HTTPS_PROXY": "http://x"}.items():
        monkeypatch.setenv(k, v)
    env = T.clean_env({"X": "1"})
    assert set(env) <= set(T.CLEAN_ENV_KEYS) | {"X"}
    assert "OPENAI_API_KEY" not in env and "AI_ENABLED" not in env and "AUTO_SCAN_ON_STARTUP" not in env and "HTTPS_PROXY" not in env


def test_the_workstation_build_flags_are_loopback_only_enable_the_guard_and_leave_event_studies_off():
    flags = T.build_flags(8000)
    assert flags["NEXT_PUBLIC_BACKEND_URL"] == "http://127.0.0.1:8000" and flags["TR_LEGACY_DATA_GUARD"] == "1"
    assert "NEXT_PUBLIC_TR_V2_EVENT_STUDIES" not in flags, "the P17 world cannot be reopened from disk: its route stays disabled"
    assert flags["NEXT_PUBLIC_TR_V2_OPS"] == "1" and flags["NEXT_PUBLIC_TR_V2_ASSISTANT"] == "1", "these two also switch third-party analytics off in the layout"
    assert T.flags_digest(T.build_flags(8000)) != T.flags_digest(T.build_flags(8001)), "a build is tied to its backend port"


@pytest.mark.parametrize("address,loopback", [("127.0.0.1:3000", True), ("[::1]:3000", True), ("127.5.5.5:1", True), ("*:3000", False), ("0.0.0.0:80", False), ("[::]:3000", False),
                                              ("192.168.1.5:3000", False), ("10.0.0.2:8000", False), ("127.0.0.1.evil.com:3000", False), ("localhost:3000", False), ("", False)])
def test_listener_addresses_are_loopback_only_when_they_are_literal_loopback_ips(address, loopback):
    assert T.is_loopback_address(address) is loopback
    assert (not T.non_loopback([(1, "node", address)])) is loopback


def test_a_port_held_by_another_process_is_reported_with_its_owner_and_not_overridden():
    with socket.socket() as held:
        held.bind(("127.0.0.1", 0))
        held.listen(1)
        port = held.getsockname()[1]
        assert T.port_free(port) is False
        check = T.doctor((port,), "lab")
        row = next(r for r in check.rows if r[1] == f"port {port}")
        assert row[0] == "FAIL" and "in use by" in row[2]
    assert T.port_free(port) is True


@pytest.mark.parametrize("argv,code", [(["start", "--backend-port", "80"], 2), (["start", "--frontend-port", "70000"], 2), (["start", "--backend-port", "9000", "--frontend-port", "9000"], 2)])
def test_ports_are_validated_before_anything_starts(argv, code, capsys):
    assert T.main(argv) == code


def test_there_is_no_option_to_bind_a_non_loopback_address():
    server = (PERSONAL / "serve_workstation.py").read_text()
    assert '"--host"' not in server and "host=\"127.0.0.1\"" in server
    refused = run(str(PERSONAL / "serve_workstation.py"), "serve", "--home", "/tmp/x", "--host", "0.0.0.0")
    assert refused.returncode == 2 and "unrecognized arguments: --host" in refused.stderr
    assert "0.0.0.0" not in (PERSONAL / "trendradar.py").read_text().replace("0.0.0.0:80", ""), "the launcher never names a wildcard address except in tests/docs"


@pytest.mark.parametrize("home,profile,fragment", [("relative/dir", "lab", "absolute"), (str(REPO / "state"), "lab", "OUTSIDE the repository"), ("/tmp/tr-x", "nope", "invalid choice")])
def test_the_backend_entry_point_refuses_unsafe_homes_and_unknown_profiles(home, profile, fragment):
    r = run(str(PERSONAL / "serve_workstation.py"), "seed", "--home", home, "--profile", profile)
    assert r.returncode != 0 and fragment in (r.stdout + r.stderr)


def test_terminate_group_survives_the_macos_eperm_quirk_and_never_raises(monkeypatch):
    """Regression: killpg(pgid, 0) raised PermissionError for a group of exiting processes, which escaped the supervisor's cleanup and orphaned the backend."""
    p = subprocess.Popen(["sleep", "60"], start_new_session=True)
    real = os.killpg
    calls = {"n": 0}

    def flaky(pgid, sig):
        calls["n"] += 1
        if sig == 0:
            raise PermissionError(1, "Operation not permitted")
        return real(pgid, sig)
    monkeypatch.setattr(os, "killpg", flaky)
    T.terminate_group(p, timeout=3)                                   # must return, not raise
    monkeypatch.undo()
    assert p.wait(timeout=10) is not None, "the process really did end (it received SIGTERM before the liveness probe misbehaved)"


def test_stale_state_is_reaped_only_for_processes_that_look_like_ours():
    foreign = subprocess.Popen(["sleep", "30"], start_new_session=True)
    try:
        assert T.reap_stale({"backend_pid": foreign.pid, "frontend_pid": foreign.pid}) == [], "an unrelated process must never be killed because a pid was recycled"
        assert foreign.poll() is None
    finally:
        foreign.kill()
        foreign.wait()


def test_state_files_are_private(tmp_path, monkeypatch):
    monkeypatch.setattr(T, "HOME", tmp_path / "home")
    T.write_state({"supervisor_pid": 1, "x": 1})
    assert (T.state_file().stat().st_mode & 0o777) == 0o600 and (T.run_dir().stat().st_mode & 0o777) == 0o700
    assert T.read_state()["x"] == 1
    T.clear_state()
    assert T.read_state() is None


def test_the_state_directory_inside_the_repository_is_a_doctor_failure(monkeypatch):
    monkeypatch.setattr(T, "HOME", REPO / ".trendradar-state-test")
    try:
        check = T.doctor((), "lab")
        assert any(r[0] == "FAIL" and r[1] == "state directory location" for r in check.rows)
    finally:
        import shutil
        shutil.rmtree(REPO / ".trendradar-state-test", ignore_errors=True)


def test_legacy_data_modes_choose_the_documented_source(tmp_path, monkeypatch):
    monkeypatch.setattr(T, "HOME", tmp_path)
    assert T.legacy_source("auto") == ("public", {}) and T.legacy_source("auto", "legacy") == ("public", {})
    assert T.legacy_source("auto", "demo") == ("off", {"TR_LEGACY_DATA": "off"}), "the demo interface is purely synthetic: no real data is reachable through it"
    assert T.legacy_source("off") == ("off", {"TR_LEGACY_DATA": "off"})
    with pytest.raises(RuntimeError, match="adopt-private"):
        T.legacy_source("private")
    T.private_legacy_dir().mkdir(parents=True)
    assert T.legacy_source("auto") == ("private", {"TR_LEGACY_DATA": str(T.private_legacy_dir())})
    assert T.legacy_source("auto", "demo")[0] == "off", "even with a private copy present"
    assert T.legacy_source("public") == ("public", {})


def test_adopting_a_private_copy_copies_verifies_and_changes_nothing_in_the_repository(tmp_path, monkeypatch):
    snapshot = tmp_path / "repo-snapshot"
    (snapshot / "stocks").mkdir(parents=True)
    (snapshot / "status.json").write_text('{"last_completed_at": "2026-10-19 10:15:00"}')
    (snapshot / "stocks" / "AAA.json").write_text('{"stock": {}}')
    monkeypatch.setattr(T, "HOME", tmp_path / "home")
    monkeypatch.setattr(T, "FRONTEND", tmp_path / "fe")
    (tmp_path / "fe" / "public").mkdir(parents=True)
    os.symlink(snapshot, tmp_path / "fe" / "public" / "data")
    before = T.file_hashes(snapshot)

    class A:
        what = "adopt-private"
    assert T.cmd_data(A) == 0
    dst = T.private_legacy_dir()
    assert T.file_hashes(snapshot) == before, "the repository copy is never modified"
    assert (dst / "stocks" / "AAA.json").read_text() == '{"stock": {}}' and (dst / "MANIFEST.sha256").is_file()
    assert (dst.stat().st_mode & 0o777) == 0o700 and ((dst / "status.json").stat().st_mode & 0o777) == 0o600
    assert T.cmd_data(A) == 1, "never overwrites an existing private copy"
    A.what = "verify-private"
    assert T.cmd_data(A) == 0
    (dst / "status.json").write_text("{}")
    assert T.cmd_data(A) == 1, "a modified private copy no longer matches its manifest"


# ---------------------------------------------------------------- the persistent demo backend (real processes)
@pytest.fixture(scope="module")
def workspace(tmp_path_factory):
    home = tmp_path_factory.mktemp("tr-home")
    first = run(str(PERSONAL / "serve_workstation.py"), "seed", "--home", str(home), "--profile", "lab")
    assert first.returncode == 0, first.stdout + first.stderr[-800:]
    return home


class Server:
    def __init__(self, home, profile="lab", copilot="mock"):
        self.home, self.profile, self.port = home, profile, free_port()
        self.cap = (home / "workspaces" / profile / "screen" / ".ops" / "fixture.cap").read_text().strip()
        env = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "LANG") if k in os.environ}
        env.update({"AUTO_SCAN_ON_STARTUP": "false", "DISABLE_SCHEDULER": "1"})
        self.log = home / f"serve-{self.port}.log"
        self.proc = subprocess.Popen([PY, str(PERSONAL / "serve_workstation.py"), "serve", "--home", str(home), "--profile", profile, "--port", str(self.port), "--copilot", copilot],
                                     cwd=REPO, env=env, stdout=open(self.log, "wb"), stderr=subprocess.STDOUT, start_new_session=True)

    def wait(self, seconds=90):
        end = time.time() + seconds
        while time.time() < end:
            if self.proc.poll() is not None:
                return False
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/v2/quant/methodologies", timeout=1)
                return True
            except (urllib.error.URLError, OSError):
                time.sleep(0.3)
        return False

    def call(self, method, path, body=None, headers=None, host=None):
        h = {"x-tr-ops-fixture": self.cap, "content-type": "application/json", "host": host or f"127.0.0.1:{self.port}", **(headers or {})}
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method=method, data=None if body is None else json.dumps(body).encode(), headers=h)
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            return exc.code, (json.loads(raw) if raw else {})

    def stop(self, sig=signal.SIGTERM):
        if self.proc.poll() is None:
            try:
                os.killpg(os.getpgid(self.proc.pid), sig)
            except (ProcessLookupError, PermissionError):
                pass
            try:
                self.proc.wait(15)
            except subprocess.TimeoutExpired:
                os.killpg(os.getpgid(self.proc.pid), signal.SIGKILL)
                self.proc.wait(5)


@pytest.fixture
def serve(workspace):
    started = []

    def make(**kw):
        s = Server(kw.pop("home", workspace), **kw)
        started.append(s)
        assert s.wait(), "backend did not become ready:\n" + s.log.read_text(errors="replace")[-1500:]
        return s
    yield make
    for s in started:
        s.stop()


def experiments(server):
    status, body = server.call("GET", "/api/v2/research/experiments")
    assert status == 200
    return {e["experiment_id"]: e for e in body["experiments"]}


def state_of(server, eid):
    return server.call("GET", f"/api/v2/research/experiments/{eid}")[1].get("state")


def test_seeding_is_idempotent_and_an_incomplete_workspace_is_moved_aside_never_deleted(workspace, tmp_path):
    marker = workspace / "workspaces" / "lab" / ".trendradar-workspace.json"
    stamp = marker.stat().st_mtime_ns
    again = run(str(PERSONAL / "serve_workstation.py"), "seed", "--home", str(workspace), "--profile", "lab")
    assert again.returncode == 0 and "already seeded" in again.stdout and marker.stat().st_mtime_ns == stamp
    home = tmp_path / "half"
    (home / "workspaces" / "lab").mkdir(parents=True)
    (home / "workspaces" / "lab" / "half-built.txt").write_text("evidence of an interrupted seed")
    fresh = run(str(PERSONAL / "serve_workstation.py"), "seed", "--home", str(home), "--profile", "lab")
    assert fresh.returncode == 0 and "moved aside (kept, not deleted)" in fresh.stdout
    aside = [p for p in (home / "workspaces").iterdir() if p.name.startswith("lab.incomplete-")]
    assert len(aside) == 1 and (aside[0] / "half-built.txt").read_text() == "evidence of an interrupted seed"
    assert (home / "workspaces" / "lab" / ".trendradar-workspace.json").is_file()


def test_the_backend_enforces_the_capability_and_host_checks_and_listens_on_loopback_only(serve):
    s = serve()
    assert s.call("GET", "/api/v2/research/experiments", headers={"x-tr-ops-fixture": "wrong-" + s.cap})[1]["detail"]["code"] == "FIXTURE_CAPABILITY_REQUIRED"
    assert s.call("GET", "/api/v2/research/experiments", host="evil.example.com")[1]["detail"]["code"] == "HOST_DENIED"
    assert s.call("GET", "/api/v2/research/experiments", headers={"origin": "http://evil.example.com"})[1]["detail"]["code"] == "ORIGIN_DENIED"
    assert s.call("GET", "/api/v2/research/experiments", headers={"x-forwarded-host": "evil.example.com"})[1]["detail"]["code"] == "UNTRUSTED_PROXY"
    found = T.listeners(T.descendants([s.proc.pid]))
    assert found and not T.non_loopback(found), found
    assert {n for _, _, n in found} == {f"127.0.0.1:{s.port}"}


def test_the_copilot_is_the_deterministic_mock_with_every_external_adapter_disabled(serve):
    s = serve()
    status, caps = s.call("GET", "/api/v2/assistant/capabilities")
    assert status == 200 and caps["ai_mode"] == "MOCK" and caps["provider"]["locality"] == "LOCAL_DETERMINISTIC"
    assert caps["provider"]["external_adapters"] and all(str(v).startswith("DISABLED") for v in caps["provider"]["external_adapters"].values())
    off = serve(copilot="off")
    assert off.call("GET", "/api/v2/assistant/capabilities")[0] != 200 or off.call("GET", "/api/v2/assistant/capabilities")[1].get("state") != "ENABLED_FIXTURE"


def test_user_state_survives_restarts_and_a_consumed_test_window_is_never_re_run(serve):
    from tests import p16_world as L
    s = serve()
    seeded = next(iter(experiments(s)))
    assert state_of(s, seeded) == "TEST_EVALUATED"
    status, new = s.call("POST", "/api/v2/research/experiments", L.lab_spec(title="Registered after the first start"))
    assert status == 200
    eid = new["experiment_id"]
    assert s.call("POST", f"/api/v2/research/experiments/{eid}/lock", {})[0] == 200
    s.stop()
    s2 = serve()                                                      # restart: nothing is re-seeded
    assert set(experiments(s2)) == {seeded, eid} and state_of(s2, eid) == "LOCKED"
    assert s2.call("POST", f"/api/v2/research/experiments/{eid}/search", {})[0] == 200
    status, evaluated = s2.call("POST", f"/api/v2/research/experiments/{eid}/test", {"confirm_single_use": True})
    assert status == 200 and evaluated["state"] == "TEST_EVALUATED"
    s2.stop(signal.SIGKILL)                                           # an unclean shutdown right after the single-use test
    s3 = serve()
    assert state_of(s3, eid) == "TEST_EVALUATED" and state_of(s3, seeded) == "TEST_EVALUATED"
    again = s3.call("POST", f"/api/v2/research/experiments/{eid}/test", {"confirm_single_use": True})
    assert again[0] == 200 and again[1]["state"] == "TEST_EVALUATED", "a repeat returns the recorded evaluation, it does not run a second test"
    assert s3.call("POST", f"/api/v2/research/experiments/{eid}/test", {})[0] == 422, "and the single-use confirmation can never be skipped"


def test_a_damaged_optional_copilot_store_turns_the_copilot_off_but_the_workstation_still_starts(serve, workspace, tmp_path):
    import shutil
    home = tmp_path / "damaged-optional"
    shutil.copytree(workspace, home)
    (home / "workspaces" / "lab" / "screen" / "assistant.sqlite").write_bytes(b"this is not a sqlite database" * 100)
    s = serve(home=home)
    assert "COPILOT UNAVAILABLE" in s.log.read_text(errors="replace")
    state = s.call("GET", "/api/v2/assistant/capabilities")
    assert state[0] != 200 or state[1].get("state") != "ENABLED_FIXTURE"
    assert state_of(s, next(iter(experiments(s)))) == "TEST_EVALUATED", "core data is unaffected"


def test_a_damaged_core_store_fails_with_one_actionable_message_and_modifies_nothing(workspace, tmp_path):
    import shutil
    home = tmp_path / "damaged-core"
    shutil.copytree(workspace, home)
    target = home / "workspaces" / "lab" / "screen" / "serving.sqlite"
    target.write_bytes(b"garbage" * 1000)
    before = target.read_bytes()
    r = subprocess.run([PY, str(PERSONAL / "serve_workstation.py"), "serve", "--home", str(home), "--profile", "lab", "--port", str(free_port())], cwd=REPO, capture_output=True, text=True, timeout=120,
                       env={"PATH": os.environ["PATH"], "HOME": os.environ["HOME"]})
    assert r.returncode == 3 and "WORKSPACE DAMAGED OR INCOMPATIBLE" in r.stderr and "Nothing was modified" in r.stderr
    assert "Traceback" not in r.stderr and target.read_bytes() == before


def test_a_backup_taken_before_a_test_window_was_consumed_can_never_roll_that_exposure_back(serve, workspace):
    """The accepted recovery design keeps every governed store whose live history has moved on; verified here on the lab's append-only history."""
    from tests import p16_world as L
    from app.ops.recovery import _lab_history
    s = serve()
    status, new = s.call("POST", "/api/v2/research/experiments", L.lab_spec(title="Backup scenario"))
    eid = new["experiment_id"]
    s.call("POST", f"/api/v2/research/experiments/{eid}/lock", {})
    s.stop()
    created = run(str(PERSONAL / "backup_workstation.py"), "create", "--home", str(workspace), "--profile", "lab")
    assert created.returncode == 0, created.stdout + created.stderr[-600:]
    old = json.loads(created.stdout)["backup_id"]
    s2 = serve()
    s2.call("POST", f"/api/v2/research/experiments/{eid}/search", {})
    assert s2.call("POST", f"/api/v2/research/experiments/{eid}/test", {"confirm_single_use": True})[1]["state"] == "TEST_EVALUATED"
    s2.stop()
    live = workspace / "workspaces" / "lab" / "screen" / "research" / "lab" / "lab.sqlite"
    live_before = {t: len(r) for t, r in _lab_history(live).items()}
    backup_rows = {t: len(r) for t, r in _lab_history(workspace / "backups" / "lab" / old / "payload" / "TR_LAB_DB_PATH").items()}
    assert backup_rows["tr_lab_record"] < live_before["tr_lab_record"], "the old backup really predates the consumed window"
    rehearsed = run(str(PERSONAL / "backup_workstation.py"), "rehearse", "--home", str(workspace), "--profile", "lab", "--backup-id", old)
    assert rehearsed.returncode == 0, rehearsed.stdout + rehearsed.stderr[-600:]
    info = json.loads(rehearsed.stdout)
    assert info["live_workspace_modified"] is False and info["verification"]["integrity"] == "PASS"
    epoch = Path(info["staged_epoch"]) / "TR_LAB_DB_PATH"
    assert {t: len(r) for t, r in _lab_history(epoch).items()} == live_before, "the staged epoch keeps the CURRENT lab history, including the consumed test"
    assert {t: len(r) for t, r in _lab_history(live).items()} == live_before, "and the live workspace was not touched"
    listed = json.loads(run(str(PERSONAL / "backup_workstation.py"), "list", "--home", str(workspace), "--profile", "lab").stdout)
    assert old in listed["backups"] and Path(info["staged_epoch"]).name in listed["staged_restore_epochs"]
    assert not any(b.startswith("restore-") for b in listed["backups"]), "a staged restore epoch is never offered as a backup to restore from"


def test_a_tampered_backup_fails_verification_and_cannot_be_rehearsed(workspace):
    created = run(str(PERSONAL / "backup_workstation.py"), "create", "--home", str(workspace), "--profile", "lab")
    bid = json.loads(created.stdout)["backup_id"]
    assert run(str(PERSONAL / "backup_workstation.py"), "verify", "--home", str(workspace), "--profile", "lab", "--backup-id", bid).returncode == 0
    payload = next(p for p in (workspace / "backups" / "lab" / bid / "payload").iterdir() if p.is_file())
    payload.write_bytes(payload.read_bytes() + b"tamper")
    assert run(str(PERSONAL / "backup_workstation.py"), "verify", "--home", str(workspace), "--profile", "lab", "--backup-id", bid).returncode != 0
    assert run(str(PERSONAL / "backup_workstation.py"), "rehearse", "--home", str(workspace), "--profile", "lab", "--backup-id", bid).returncode != 0


def test_the_backup_command_refuses_while_the_workstation_is_running(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(T, "HOME", tmp_path)
    script = str(Path(T.__file__).resolve())
    fake_supervisor = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", script, "start"], start_new_session=True)   # its command line names the launcher script
    try:
        T.write_state({"supervisor_pid": fake_supervisor.pid, "supervisor_start": T.proc_start(fake_supervisor.pid)})
        assert T.is_ours(fake_supervisor.pid, T.proc_start(fake_supervisor.pid))

        class A:
            what, profile, backup_id = "create", "lab", None
        assert T.cmd_backup(A) == 1
        assert "Stop TrendRadar first" in capsys.readouterr().err
        T.write_state({"supervisor_pid": os.getpid()})                  # this pytest process is NOT a trendradar launcher: a recycled pid is not trusted
        assert not T.is_ours(os.getpid())
    finally:
        fake_supervisor.kill()
        fake_supervisor.wait()


def test_the_candidates_profile_seeds_reopens_and_serves_the_candidate_models_api(tmp_path, serve):
    home = tmp_path / "cand-home"
    seeded = run(str(PERSONAL / "serve_workstation.py"), "seed", "--home", str(home), "--profile", "candidates", timeout=600)
    assert seeded.returncode == 0, seeded.stdout + seeded.stderr[-800:]
    s = serve(home=home, profile="candidates")
    status, caps = s.call("GET", "/api/v2/candidates/capabilities")
    assert status == 200, caps
    assert s.call("GET", "/api/v2/research/experiments")[0] == 200
    s.stop()
    s2 = serve(home=home, profile="candidates")                         # reopen, no reseed
    assert s2.call("GET", "/api/v2/candidates/capabilities")[0] == 200


def test_a_copied_workspace_is_self_contained_and_serves_the_identical_published_generation(serve, workspace, tmp_path):
    """Regression: world-state.json used absolute paths, so a copied/moved/restored workspace silently read the ORIGINAL's research stores."""
    import shutil
    original = serve()
    first = original.call("GET", "/api/v2/serving/leaderboard")
    assert first[0] == 200, first
    home = tmp_path / "relocated"
    shutil.copytree(workspace, home)
    shutil.rmtree(workspace / "workspaces" / "lab" / "screen" / "research")      # prove the copy does not lean on the original's files
    try:
        original.stop()
        copy = serve(home=home)
        second = copy.call("GET", "/api/v2/serving/leaderboard")
        assert second[0] == 200 and (second[1]["scan_run_id"], second[1]["manifest_sha256"]) == (first[1]["scan_run_id"], first[1]["manifest_sha256"])
        assert copy.call("GET", "/api/v2/research/experiments")[0] == 200
    finally:
        shutil.copytree(home / "workspaces" / "lab" / "screen" / "research", workspace / "workspaces" / "lab" / "screen" / "research", dirs_exist_ok=True)   # leave the shared fixture whole


# ---------------------------------------------------------------- the two interfaces
def test_the_legacy_interface_builds_without_any_v2_flag_and_each_ui_has_its_own_build_identity():
    legacy, demo = T.build_flags(8000, "legacy"), T.build_flags(8000, "demo")
    assert not [k for k in legacy if k.startswith("NEXT_PUBLIC_TR_V2_")], "legacy = the original dashboard: no v2 flag at all"
    assert legacy["TR_LEGACY_DATA_GUARD"] == "1" and legacy["NEXT_PUBLIC_BACKEND_URL"] == "http://127.0.0.1:8000"
    assert legacy["NEXT_PUBLIC_TR_NO_TELEMETRY"] == "1" == T.build_flags(8000, "demo")["NEXT_PUBLIC_TR_NO_TELEMETRY"], "no third-party analytics script in either interface"
    assert T.flags_digest(legacy) != T.flags_digest(demo), "a production build made for one interface is never reused for the other"


def test_a_production_build_is_only_used_when_its_stamp_matches_the_interface_and_port(tmp_path, monkeypatch):
    fe = tmp_path / "frontend"
    (fe / ".next").mkdir(parents=True)
    (fe / ".next" / "BUILD_ID").write_text("x")
    monkeypatch.setattr(T, "FRONTEND", fe)
    (fe / ".next" / "trendradar-build.json").write_text(json.dumps({"built_at": "now", "ui": "demo", "flags_sha256": T.flags_digest(T.build_flags(8000, "demo")), "build_id": "x"}))
    assert T.stamp_matches(8000, "demo") and not T.stamp_matches(8000, "legacy") and not T.stamp_matches(8001, "demo")
    (fe / ".next" / "BUILD_ID").unlink()
    assert not T.stamp_matches(8000, "demo"), "no BUILD_ID means no usable build, whatever the stamp says"


def test_the_legacy_backend_is_loopback_only_never_exports_and_default_denies_its_api(tmp_path):
    port = free_port()
    env = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "LANG") if k in os.environ}
    p = subprocess.Popen([PY, str(PERSONAL / "serve_workstation.py"), "serve", "--home", str(tmp_path), "--profile", "legacy", "--port", str(port)], cwd=REPO, env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        end = time.time() + 90
        while time.time() < end:
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/api/v2/quant/methodologies", timeout=1)
                break
            except (urllib.error.URLError, OSError):
                time.sleep(0.3)
        for path in ("/api/scan/status", "/api/leaderboard", "/api/stock/AAA"):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5)
                raise AssertionError(f"{path} was served without authorization")
            except urllib.error.HTTPError as exc:
                assert exc.code == 403 and b"PRODUCTION_AUTH_UNAVAILABLE" in exc.read()
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/scan", method="POST")
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(req, timeout=5)                         # a scan cannot be started
        found = T.listeners(T.descendants([p.pid]))
        assert found and not T.non_loopback(found)
        assert (tmp_path / "legacy").is_dir() and not any((REPO / "frontend" / "public" / "data").glob("*.tmp")), "state is under the private home; nothing is exported into the repository"
    finally:
        os.killpg(os.getpgid(p.pid), signal.SIGTERM)
        p.wait(15)


def test_a_state_directory_behind_a_symlink_works_because_every_path_is_resolved(tmp_path):
    """Regression: on macOS the temp directory is /var -> /private/var; the worlds report resolved paths, so an unresolved home crashed seeding."""
    real = tmp_path / "real-home"
    real.mkdir()
    link = tmp_path / "linked-home"
    os.symlink(real, link)
    seeded = run(str(PERSONAL / "serve_workstation.py"), "seed", "--home", str(link), "--profile", "lab")
    assert seeded.returncode == 0, seeded.stdout + seeded.stderr[-600:]
    assert (real / "workspaces" / "lab" / ".trendradar-workspace.json").is_file()
    backed = run(str(PERSONAL / "backup_workstation.py"), "create", "--home", str(link), "--profile", "lab")
    assert backed.returncode == 0, backed.stdout + backed.stderr[-600:]


def test_a_production_build_older_than_the_frontend_sources_is_never_served(tmp_path, monkeypatch):
    fe = tmp_path / "frontend"
    (fe / ".next").mkdir(parents=True)
    (fe / "app").mkdir()
    (fe / "public" / "data").mkdir(parents=True)
    monkeypatch.setattr(T, "FRONTEND", fe)
    build_id = fe / ".next" / "BUILD_ID"
    build_id.write_text("x")
    (fe / ".next" / "trendradar-build.json").write_text(json.dumps({"built_at": "now", "ui": "demo", "flags_sha256": T.flags_digest(T.build_flags(8000, "demo")), "build_id": "x"}))
    old = time.time() - 1000
    os.utime(build_id, (old, old))
    page = fe / "app" / "page.tsx"
    page.write_text("v1")
    os.utime(page, (old - 5, old - 5))
    assert T.stamp_matches(8000, "demo") and not T.sources_newer_than_build()
    os.utime(page, (old + 5, old + 5))
    assert T.sources_newer_than_build() and not T.stamp_matches(8000, "demo"), "an edited source file invalidates the build"
    os.utime(page, (old - 5, old - 5))
    (fe / "public" / "data" / "status.json").write_text("{}")                 # a refreshed data snapshot is not a source change
    assert not T.sources_newer_than_build() and T.stamp_matches(8000, "demo")


# ---------------------------------------------------------------- independent security review (process identity, locking, ports, workspaces)
def test_a_foreign_process_that_merely_mentions_trendradar_is_never_trusted_or_signalled(monkeypatch, tmp_path):
    """Review finding: `is_ours` once matched any command line containing the word 'trendradar' (this repository's own path does), so a recycled pid could be SIGTERMed."""
    monkeypatch.setattr(T, "HOME", tmp_path)
    decoy = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", "/x/trendradar-milestone-1/tool"], start_new_session=True)
    try:
        assert not T.is_ours(decoy.pid) and not T.is_ours(decoy.pid, T.proc_start(decoy.pid))
        T.write_state({"supervisor_pid": decoy.pid, "supervisor_start": T.proc_start(decoy.pid), "backend_pid": decoy.pid, "backend_start": T.proc_start(decoy.pid),
                       "frontend_pid": decoy.pid, "frontend_start": T.proc_start(decoy.pid), "home": str(tmp_path), "frontend_port": 3999})

        class A:
            pass
        assert T.cmd_stop(A) in (0, 1)
        assert decoy.poll() is None, "`stop` must not signal a process that is not this launcher's recorded instance"
    finally:
        decoy.kill()
        decoy.wait()


def test_a_recorded_child_needs_the_same_start_time_home_and_port(tmp_path):
    script = tmp_path / "serve_workstation.py"
    script.write_text("import time; time.sleep(60)")
    child = subprocess.Popen([sys.executable, str(script), "serve", "--home", str(tmp_path)], start_new_session=True)
    try:
        start = T.proc_start(child.pid)
        assert T.child_ours(child.pid, start, "serve_workstation", f"--home {tmp_path}")
        assert not T.child_ours(child.pid, "Mon Jan  1 00:00:00 2001", "serve_workstation", f"--home {tmp_path}"), "same pid, different start time = a recycled pid"
        assert not T.child_ours(child.pid, start, "serve_workstation", "--home /somewhere/else"), "another home's backend is not ours"
        assert not T.child_ours(child.pid, None), "no needles, no trust"
        assert T.child_ours(child.pid, None, "serve_workstation", f"--home {tmp_path}"), "state from an older launcher has no start time: the specific home still identifies our process"
        assert not T.child_ours(child.pid, None, "serve_workstation", "--home /somewhere/else")
        assert T.reap_stale({"backend_pid": child.pid, "backend_start": "wrong", "home": str(tmp_path)}) == [] and child.poll() is None
        assert T.reap_stale({"backend_pid": child.pid, "backend_start": start, "home": str(tmp_path)}) == [f"backend (pid {child.pid})"]
        assert child.wait(timeout=15) is not None
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()


def test_terminate_group_never_signals_a_group_the_target_does_not_lead():
    """Review finding: a foreground supervisor shares its shell's process group; killpg on it killed the user's shell and everything else in the group."""
    leader = subprocess.Popen([sys.executable, "-c", "import subprocess, sys, time\n"
                               "d = subprocess.Popen(['sleep', '120']); b = subprocess.Popen(['sleep', '121'])\n"
                               "print(d.pid, b.pid, flush=True); time.sleep(120)"], stdout=subprocess.PIPE, text=True, start_new_session=True)
    decoy_pid, bystander_pid = (int(x) for x in leader.stdout.readline().split())
    try:
        assert os.getpgid(decoy_pid) == leader.pid != decoy_pid
        T.terminate_group(decoy_pid, timeout=3)
        time.sleep(0.5)
        assert not T.pid_alive(decoy_pid) or "Z" in subprocess.run(["ps", "-p", str(decoy_pid), "-o", "stat="], capture_output=True, text=True).stdout
        assert T.pid_alive(bystander_pid) and leader.poll() is None, "the rest of the group must survive"
    finally:
        os.killpg(leader.pid, signal.SIGKILL)
        leader.wait()


def test_the_start_lock_admits_one_operation_at_a_time_and_dies_with_its_holder(monkeypatch, tmp_path):
    import fcntl
    monkeypatch.setattr(T, "HOME", tmp_path / "h")
    assert T.acquire_lock()
    other = os.open(tmp_path / "h" / ".lock", os.O_RDWR)
    with pytest.raises(OSError):
        fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
    os.close(os.dup(T._LOCK_FD))                                       # closing a duplicate does not release it
    os.close(T._LOCK_FD)
    fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)                  # released once the holder's descriptor is closed (as when its process dies)
    os.close(other)


def test_a_wildcard_listener_makes_a_port_unavailable_instead_of_being_shadowed():
    s = socket.socket()
    s.bind(("0.0.0.0", 0))
    s.listen()
    try:
        assert not T.port_free(s.getsockname()[1]), "a loopback bind beside a wildcard listener would silently shadow it"
    finally:
        s.close()


def test_a_missing_store_is_refused_not_silently_recreated(workspace, tmp_path):
    home = tmp_path / "copy"
    import shutil
    shutil.copytree(workspace, home)
    ws = home / "workspaces" / "lab" / "screen"
    victim = ws / "monitor.db"
    assert victim.is_file()
    victim.rename(victim.with_name("monitor.db.moved"))
    r = run(str(PERSONAL / "serve_workstation.py"), "serve", "--home", str(home), "--profile", "lab", "--port", str(free_port()), timeout=120)
    assert r.returncode == 3 and "WORKSPACE INCOMPLETE" in r.stderr and "monitor.db" in r.stderr, r.stdout + r.stderr[-600:]
    assert not victim.exists(), "nothing was re-created: the user's monitor rules would have been reset"
    victim.with_name("monitor.db.moved").rename(victim)
    ok = run(str(PERSONAL / "serve_workstation.py"), "seed", "--home", str(home), "--profile", "lab")
    assert ok.returncode == 0 and "already seeded" in ok.stdout, "with the store back the workspace is whole again"


def test_an_unreadable_state_file_never_displaces_a_populated_workspace(workspace, tmp_path):
    import shutil
    home = tmp_path / "copy2"
    shutil.copytree(workspace, home)
    ws = home / "workspaces" / "lab"
    (ws / "world-state.json").write_text("")
    r = run(str(PERSONAL / "serve_workstation.py"), "seed", "--home", str(home), "--profile", "lab", timeout=120)
    assert r.returncode != 0 and "Refusing to replace a workspace" in (r.stdout + r.stderr), r.stdout + r.stderr[-600:]
    assert ws.is_dir() and not list((home / "workspaces").glob("lab.incomplete-*")), "the workspace stays exactly where it was"


def test_every_spelling_of_the_legacy_data_prefix_is_canonicalised_before_routing():
    """Review finding: /%64ata/x, /data%2Fx, /DATA/x, //data/x skipped the guarded rewrite and reached the static public/data copy."""
    script = ("import('./local-path.mjs').then(m => { const out = {}; for (const u of JSON.parse(process.argv[1])) out[u] = m.canonicalLegacyDataUrl(u); console.log(JSON.stringify(out)); })")
    spellings = ["/data/status.json", "/%64ata/status.json", "/data%2Fstatus.json", "/data%2fstatus.json", "/DATA/status.json", "//data/status.json", "/./data/status.json",
                 "/a/../data/status.json", "/data%252Fstatus.json", "/data\\status.json", "/%44%41%54%41/status.json", "/data/status.json?x=1"]
    others = ["/api/v2/ops/health", "/datax/status.json", "/stock/AAA", "/%zz", "/private-legacy-data/status.json"]
    r = subprocess.run(["node", "-e", script, json.dumps(spellings + others)], cwd=REPO / "frontend", capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout)
    for u in spellings:
        assert got[u] in ("/data/status.json", "/data/status.json?x=1"), (u, got[u])
    for u in others:
        assert got[u] is None, (u, got[u])


def test_the_backup_inventory_includes_the_assistant_governance_store(workspace, tmp_path):
    """Review finding: TR_ASSISTANT_DB_PATH was cleared and never set, so assistant.sqlite was silently missing from every backup."""
    import shutil
    home = tmp_path / "bk"
    shutil.copytree(workspace, home)
    made = run(str(PERSONAL / "backup_workstation.py"), "create", "--home", str(home), "--profile", "lab")
    assert made.returncode == 0, made.stdout + made.stderr[-800:]
    bid = json.loads(made.stdout)["backup_id"]
    manifest = json.loads(next((home / "backups" / "lab" / bid).glob("**/manifest.json")).read_text())
    assert "TR_ASSISTANT_DB_PATH" in json.dumps(manifest), "the assistant store is in the backup manifest"


def test_the_launcher_is_recognised_through_a_symlinked_path(tmp_path):
    """Delta-review residual: argv carries the logical path when the repository is reached through a symlink; identity compares real files."""
    link = tmp_path / "linked-trendradar.py"
    os.symlink(Path(T.__file__).resolve(), link)
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", str(link), "start"], start_new_session=True)
    try:
        assert T.is_ours(p.pid) and T.is_ours(p.pid, T.proc_start(p.pid))
        assert not T.is_ours(p.pid, "Mon Jan  1 00:00:00 2001")
    finally:
        p.kill()
        p.wait()


def test_stop_keeps_the_state_record_when_a_recorded_child_cannot_be_stopped(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(T, "HOME", tmp_path)
    script = tmp_path / "serve_workstation.py"
    script.write_text("import signal, time\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\ntime.sleep(60)")
    child = subprocess.Popen([sys.executable, str(script), "--home", str(tmp_path)], start_new_session=True)
    try:
        time.sleep(0.5)
        T.write_state({"supervisor_pid": 999999, "backend_pid": child.pid, "backend_start": T.proc_start(child.pid), "home": str(tmp_path), "backend_port": None, "frontend_port": None})
        monkeypatch.setattr(T, "reap_stale", lambda state: [])             # simulate a reap that could not stop it

        class A:
            pass
        assert T.cmd_stop(A) == 1
        assert T.read_state() is not None and "state record was kept" in capsys.readouterr().err
    finally:
        child.kill()
        child.wait()


def test_the_build_stamp_vouches_only_for_the_build_it_was_written_for(tmp_path, monkeypatch):
    fe = tmp_path / "frontend"
    (fe / ".next").mkdir(parents=True)
    monkeypatch.setattr(T, "FRONTEND", fe)
    (fe / ".next" / "BUILD_ID").write_text("build-one")
    (fe / ".next" / "trendradar-build.json").write_text(json.dumps({"built_at": "now", "ui": "demo", "flags_sha256": T.flags_digest(T.build_flags(8000, "demo")), "build_id": "build-one"}))
    assert T.stamp_matches(8000, "demo")
    (fe / ".next" / "BUILD_ID").write_text("build-two")                   # some other `next build` (e.g. the gate runner's) replaced the slot
    assert not T.stamp_matches(8000, "demo") and T.build_stamp() is None


def test_a_workspace_outside_the_system_temp_directory_seeds_serves_and_backs_up(serve):
    """Regression (found when the owner first started the REAL default location): every earlier test used a temp home, where the accepted P20 boundary happens to allow the
    fixture root. The default home (~/Library/Application Support/TrendRadar) is not under the temp directory."""
    import shutil
    import tempfile
    home = Path(tempfile.mkdtemp(prefix=".trendradar-nontemp-", dir=Path.home()))
    try:
        assert not home.resolve().is_relative_to(Path(tempfile.gettempdir()).resolve()) and not home.resolve().is_relative_to(Path("/tmp").resolve())
        seeded = run(str(PERSONAL / "serve_workstation.py"), "seed", "--home", str(home), "--profile", "lab")
        assert seeded.returncode == 0, seeded.stdout + seeded.stderr[-800:]
        s = serve(home=home)
        assert s.call("GET", "/api/v2/research/experiments")[0] == 200
        s.stop()
        made = run(str(PERSONAL / "backup_workstation.py"), "create", "--home", str(home), "--profile", "lab")
        assert made.returncode == 0, made.stdout + made.stderr[-800:]
    finally:
        shutil.rmtree(home, ignore_errors=True)





REAL_DATA = REPO / "frontend" / "public" / "data"


def mini_export(tmp_path, tickers=("HFCL.NS", "LAURUSLABS.NS", "ACUTAAS.NS")):
    """A tiny exporter folder built from REAL saved records (the original exporter's layout)."""
    src = tmp_path / "export"
    (src / "stocks").mkdir(parents=True)
    rows = json.loads((REAL_DATA / "leaderboard.json").read_text())
    keep = [r for r in rows if r["ticker"] in tickers]
    (src / "leaderboard.json").write_text(json.dumps(keep))
    for t in tickers:
        (src / "stocks" / f"{t.replace('.', '_')}.json").write_text((REAL_DATA / "stocks" / f"{t.replace('.', '_')}.json").read_text())
    (src / "status.json").write_text((REAL_DATA / "status.json").read_text())
    return src


needs_real = pytest.mark.skipif(not (REAL_DATA / "stocks" / "HFCL_NS.json").is_file(), reason="the saved real scan is not present")


@needs_real
def test_the_unified_workspace_publishes_a_saved_scan_and_serves_the_original_shapes_through_v2(serve, tmp_path):
    src = mini_export(tmp_path)
    home = tmp_path / "unified-home"
    pub = run(str(PERSONAL / "stocks_workspace.py"), "publish-export", "--home", str(home), "--source", str(src), "--min-scored-fraction", "0", timeout=300)
    assert pub.returncode == 0 and "published generation" in pub.stdout, pub.stdout + pub.stderr[-800:]
    grant = json.loads((home / "workspaces" / "stocks" / "owner-grant.json").read_text())
    assert grant["schema"] == "TR_OWNER_HELD_SAVED_DATA_GRANT_V1" and "REDISTRIBUTE" in grant["denied"] and "THIRD_PARTY_AI" in grant["denied"]
    s = serve(home=home, profile="stocks", copilot="off")
    status, body = s.call("GET", "/api/v2/serving/legacy/leaderboard")
    assert status == 200 and body["view"] == "TR_LEGACY_V1_VIEW_V1" and body["rights_mode"] == "OWNER_PERSONAL_LOCAL"
    original = {r["ticker"]: r for r in json.loads((REAL_DATA / "leaderboard.json").read_text())}
    assert {r["ticker"] for r in body["data"]} == {"HFCL.NS", "LAURUSLABS.NS", "ACUTAAS.NS"} and all(r == original[r["ticker"]] for r in body["data"])
    st, one = s.call("GET", "/api/v2/serving/legacy/stocks/HFCL.NS")
    rec, got = json.loads((REAL_DATA / "stocks" / "HFCL_NS.json").read_text())["stock"], one["data"]["stock"]
    drop = lambda d: {k: v for k, v in d.items() if k != "trend_template_criteria"}          # noqa: E731
    assert st == 200 and drop(got) == drop(rec), "the whole 70-field record, unchanged"
    other = lambda c: {k: v for k, v in c.items() if k != "200-day MA rising"}               # noqa: E731
    assert other(got["trend_template_criteria"]) == other(rec["trend_template_criteria"]) and got["trend_template_criteria"]["200-day MA rising"] in (True, False)
    assert bool(rec["trend_template_pass"]) == all(got["trend_template_criteria"].values()), "the one item read back from the recorded score agrees with the recorded pass flag"
    assert s.call("GET", "/api/v2/serving/legacy/stocks/NOPE.NS")[0] == 404
    p05, page = s.call("GET", "/api/v2/serving/leaderboard?limit=10")
    assert p05 == 200 and page["data"]["total_count"] == 3 and all(set(i) <= {"listing_id", "ticker", "name", "sector", "last_price", "rs_rank", "composite_score", "trend_template_pass", "vcp_detected", "rights_mode", "chart"} for i in page["data"]["items"]), "the accepted P05 contract is unchanged: no item carries the legacy detail"
    fc_status, fc = s.call("GET", "/api/v2/serving/forecast/status")
    assert fc_status == 200 and [h["forecast_state"] for h in fc["horizons"]] == ["NO_VALID_FORECAST"] * 3
    s.stop()
    s2 = serve(home=home, profile="stocks", copilot="off")                 # reopen: the same generation, nothing re-published
    assert s2.call("GET", "/api/v2/serving/status")[1]["scan_run_id"] == body["scan_run_id"]


@needs_real
def test_without_a_valid_owner_grant_the_saved_scan_is_not_opened(serve, tmp_path):
    src = mini_export(tmp_path)
    home = tmp_path / "g-home"
    assert run(str(PERSONAL / "stocks_workspace.py"), "publish-export", "--home", str(home), "--source", str(src), "--min-scored-fraction", "0", timeout=300).returncode == 0
    grant = home / "workspaces" / "stocks" / "owner-grant.json"
    kept = grant.read_text()
    for broken in ("", json.dumps({**json.loads(kept), "text": "edited"}), json.dumps({**json.loads(kept), "scopes": ["INGEST", "RETAIN", "LOCAL_DISPLAY", "REDISTRIBUTE"]})):
        grant.write_text(broken)
        r = run(str(PERSONAL / "serve_workstation.py"), "serve", "--home", str(home), "--profile", "stocks", "--port", str(free_port()), timeout=120)
        assert r.returncode == 3 and "OWNER GRANT MISSING OR ALTERED" in r.stderr, (broken[:30], r.stdout + r.stderr[-400:])
    grant.unlink()
    assert run(str(PERSONAL / "serve_workstation.py"), "serve", "--home", str(home), "--profile", "stocks", "--port", str(free_port()), timeout=120).returncode == 3
    grant.write_text(kept)
    s = serve(home=home, profile="stocks", copilot="off")
    assert s.call("GET", "/api/v2/serving/legacy/status")[0] == 200


def test_the_default_interface_is_the_unified_one_and_it_switches_on_no_research_feature_without_data():
    flags = T.build_flags(8000, "unified")
    assert flags["NEXT_PUBLIC_TR_UNIFIED"] == "1" and flags["NEXT_PUBLIC_TR_DATA_SOURCE"] == "v2" and flags["NEXT_PUBLIC_TR_NO_TELEMETRY"] == "1"
    assert not any(k.startswith("NEXT_PUBLIC_TR_V2_") for k in flags), "no v2 research feature is enabled: nothing is switched on without real data behind it"
    assert len({T.flags_digest(T.build_flags(8000, u)) for u in ("unified", "demo", "legacy")}) == 3
    parser = T.build_parser()
    assert parser.parse_args(["start"]).ui == "unified" and parser.parse_args(["start", "--ui", "stocks"]).ui == "stocks"      # `stocks` is mapped to unified by main()
    assert T.legacy_source("auto", "unified") == ("off", {"TR_LEGACY_DATA": "off"})
