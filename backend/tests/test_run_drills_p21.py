"""P21: the drill runner must not report PASS for a hollow run (skips, xfails, too few tests, a rehearsal that only exits 0)."""
import importlib.util
import json
import os
import stat
import sys
from pathlib import Path
import pytest

REPO = Path(__file__).resolve().parents[2]


def tool():
    spec = importlib.util.spec_from_file_location("drills", REPO / "tools/run_p21_drills.py"); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m



def fake_root(tmp_path, tests_dir):
    """A throwaway repository layout whose `python` is a wrapper around the interpreter running this test (a bare symlink would lose the venv's site-packages)."""
    (tmp_path / "backend").mkdir(exist_ok=True)
    (tmp_path / "backend/tests").symlink_to(tests_dir)
    py = tmp_path / "backend/.venv312/bin/python"; py.parent.mkdir(parents=True)
    py.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n'); py.chmod(py.stat().st_mode | stat.S_IEXEC)
    return py


def res(**kw):
    base = dict(exit=0, failures=0, errors=0, skipped=0, passed=10, tests=10)
    base.update(kw)
    return base


def test_judge_passes_only_a_complete_clean_group():
    j = tool().judge
    assert j(res(), 10, 0) == (True, [])
    for kw, text in ((dict(exit=1), "pytest exit"), (dict(failures=1), "failures"), (dict(errors=1), "errors"), (dict(passed=9), "only 9 passed"), (dict(skipped=1), "skipped/xfailed")):
        ok, why = j(res(**kw), 10, 0)
        assert not ok and any(text in w for w in why), kw


def test_a_hollow_group_of_stubs_with_skips_and_xfails_fails(tmp_path):
    t = tool()
    stub = tmp_path / "tests"; stub.mkdir()
    (stub / "test_stub.py").write_text("import pytest\ndef test_ok(): pass\n@pytest.mark.xfail\ndef test_x(): assert False\n@pytest.mark.skip\ndef test_s(): pass\n")
    t.ROOT = tmp_path; t.PY = fake_root(tmp_path, stub)
    out = tmp_path / "out"; out.mkdir()
    result = t.run_group("stub", ["tests/test_stub.py"], out, timeout=120)
    assert (result["passed"], result["skipped"]) == (1, 2)
    ok, why = t.judge(result, 1, 0)
    assert not ok and "2 skipped/xfailed" in why[0]


def test_a_timeout_is_a_failure_not_a_pass(tmp_path):
    t = tool()
    slow = tmp_path / "slowtests"; slow.mkdir(); (slow / "test_slow.py").write_text("import time\ndef test_slow(): time.sleep(30)\n")
    t.ROOT = tmp_path; t.PY = fake_root(tmp_path, slow)
    out = tmp_path / "out"; out.mkdir()
    result = t.run_group("slow", ["tests/test_slow.py"], out, timeout=3)
    assert result["exit"] == 124 and not t.judge(result, 1, 0)[0]


@pytest.mark.parametrize("stdout,ok", [
    ('noise\n{"schema":"P20_RECOVERY_DRILL_V1","scope":"DISPOSABLE_SYNTHETIC_ONLY","active_generation_lost_in_this_quiesced_fixture":0,"verified_manifest_sha256":"a"}\n', True),
    ("FAIL\n", False), ("", False), ('{"schema":"OTHER"}\n', False),
    ('{"schema":"P20_RECOVERY_DRILL_V1","scope":"DISPOSABLE_SYNTHETIC_ONLY","active_generation_lost_in_this_quiesced_fixture":3,"verified_manifest_sha256":"a"}\n', False),
    ('{"schema":"P20_RECOVERY_DRILL_V1","scope":"PRODUCTION","active_generation_lost_in_this_quiesced_fixture":0,"verified_manifest_sha256":"a"}\n', False),
])
def test_the_rehearsal_must_print_its_own_valid_result_not_just_exit_zero(stdout, ok):
    assert tool().parse_rehearsal(stdout)[0] is ok


def test_p20_suite_files_match_their_recorded_hashes_except_the_one_explained_change():
    h = tool().p20_suite_hashes()
    assert h["unexplained"] == [], h["changed"]
    assert set(h["changed"]) <= set(tool().EXPECTED_P20_CHANGES) and h["unchanged"] >= 8


def test_a_tampered_p20_suite_file_is_reported_as_unexplained(tmp_path, monkeypatch):
    t = tool()
    (tmp_path / "backend/tests").mkdir(parents=True)
    plan_dir = tmp_path / "docs/phase-reports/P20-evidence/backend-final-r13"; plan_dir.mkdir(parents=True)
    (tmp_path / "backend/tests/test_ops_x_p20.py").write_text("changed\n")
    (plan_dir / "backend-execution-plan.json").write_text(json.dumps({"source_hashes": {"backend/tests/test_ops_x_p20.py": "0" * 64}}))
    monkeypatch.setattr(t, "ROOT", tmp_path); monkeypatch.setattr(t, "P20_PLAN", plan_dir / "backend-execution-plan.json")
    assert t.p20_suite_hashes()["unexplained"] == ["backend/tests/test_ops_x_p20.py"]


def test_the_overall_verdict_needs_every_group_clean_p20_hashes_explained_and_a_rehearsal_that_both_exits_zero_and_prints_a_valid_result():
    t = tool()
    good = [{"verdict": "PASS"}, {"verdict": "PASS"}]
    clean = {"unexplained": [], "plan_present": True, "checked": 8}
    assert t.overall(good, clean, True, 0) is True
    assert t.overall([*good, {"verdict": "FAIL"}], clean, True, 0) is False
    assert t.overall(good, {"unexplained": ["backend/tests/test_ops_x_p20.py"], "plan_present": True, "checked": 8}, True, 0) is False, "an unexplained change to an accepted P20 suite fails the run"
    assert t.overall(good, clean, True, 1) is False, "valid JSON alone is not enough: the rehearsal must also exit 0"
    assert t.overall(good, clean, False, 0) is False, "exit 0 alone is not enough: the rehearsal must print its own valid result"


def test_a_stale_junit_file_from_an_earlier_run_is_never_read_as_this_runs_result(tmp_path):
    t = tool()
    stub = tmp_path / "tests"; stub.mkdir(); (stub / "test_a.py").write_text("def test_a(): pass\n")
    t.ROOT = tmp_path; t.PY = fake_root(tmp_path, stub)
    out = tmp_path / "out"; out.mkdir()
    (out / "g.xml").write_text('<testsuite tests="99" failures="0" errors="0" skipped="0"></testsuite>')
    t.PY.write_text('#!/bin/sh\nexit 0\n'); t.PY.chmod(0o755)                              # a "pytest" that exits 0 and writes no junit
    result = t.run_group("g", ["tests/test_a.py"], out, timeout=60)
    assert result["tests"] == 0 and result["passed"] == 0, "the stale XML claiming 99 tests was deleted before the run"
    assert not t.judge(result, 1, 0)[0]


def test_a_result_without_a_candidate_digest_cannot_pass_R7():
    t = tool()
    assert t.final_verdict(True, "a" * 64, "a" * 64) is True
    for digest in (None, "", "short", 12345):
        assert t.final_verdict(True, digest, digest) is False, digest
    assert t.final_verdict(True, "a" * 64, None) is False
    assert t.final_verdict(True, "a" * 64, "b" * 64) is False, "a candidate that changed while the drills ran is not the candidate that was drilled"
    assert t.final_verdict(False, "a" * 64, "a" * 64) is False


def test_drills_and_the_rehearsal_run_in_a_scrubbed_environment_R7(monkeypatch):
    t = tool()
    for k, v in {"TR_OPS_FIXTURE_MODE": "1", "NEXT_PUBLIC_TR_X": "1", "AWS_SECRET_ACCESS_KEY": "k", "GITHUB_TOKEN": "g", "NPM_TOKEN": "n", "SOME_API_KEY": "a", "AUTO_SCAN_ON_STARTUP": "true"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("AI_ENABLED", "true"); monkeypatch.setenv("STRIPE_KEY", "k"); monkeypatch.setenv("CI_JOB_TOKEN", "t")
    env = t.scrubbed_env()
    assert set(env) <= set(t.ENV_ALLOWED) | {"AUTO_SCAN_ON_STARTUP", "DISABLE_SCHEDULER", "AI_ENABLED", "PYTHONDONTWRITEBYTECODE"}, "an allow-list: no variable outside it is inherited"
    assert env["AUTO_SCAN_ON_STARTUP"] == "false" and env["DISABLE_SCHEDULER"] == "1" and env["AI_ENABLED"] == "false"


REAL_REHEARSAL_OUTPUT = """{
  "schema": "P20_RECOVERY_DRILL_V1",
  "scope": "DISPOSABLE_SYNTHETIC_ONLY",
  "backup_ms": 56.456,
  "backup_bytes": 1292400,
  "verified_scan_run_id": "7eaa9fa56c5648beab8e775325887006",
  "verified_manifest_sha256": "319a8810b2d22c110d9d22926dc98fe537c1e40e653e9f8e863219257f146bb6",
  "active_generation_lost_in_this_quiesced_fixture": 0,
  "backup_integrity": "PASS",
  "outage_status": 503,
  "recovered_status": 200
}
2026-11-09 22:25:51,328 [INFO] httpx — HTTP access method=UNKNOWN status=UNKNOWN [address/path/query redacted]
"""


def test_the_rehearsals_real_indented_multi_line_output_is_parsed_not_just_one_line_json_R15():
    """The first end-to-end run on the real rehearsal failed with 'no JSON result' because the parser only accepted a single-line object."""
    t = tool()
    assert t.parse_rehearsal(REAL_REHEARSAL_OUTPUT) == (True, "ok")
    assert t.parse_rehearsal("warning\n" + REAL_REHEARSAL_OUTPUT)[0] is True, "noise before the object is fine"
    assert t.parse_rehearsal(REAL_REHEARSAL_OUTPUT.replace('"active_generation_lost_in_this_quiesced_fixture": 0', '"active_generation_lost_in_this_quiesced_fixture": 2'))[0] is False
    assert t.parse_rehearsal(REAL_REHEARSAL_OUTPUT.replace("DISPOSABLE_SYNTHETIC_ONLY", "PRODUCTION"))[0] is False
    assert t.parse_rehearsal("{\n  \"schema\": \n")[0] is False, "a truncated object is not a result"
    assert t.parse_rehearsal("[1, 2]\n")[0] is False


# ---------------------------------------------------------------- final test-quality review (M5, M6): main() end to end against a stub repository
import hashlib
import subprocess

VALID_BODY = json.dumps({"schema": "P20_RECOVERY_DRILL_V1", "scope": "DISPOSABLE_SYNTHETIC_ONLY", "active_generation_lost_in_this_quiesced_fixture": 0, "verified_manifest_sha256": "a" * 64}, indent=2)


def stub_world(tmp_path, monkeypatch, *, group_passes=True, minimum=1, rehearsal_body=VALID_BODY, rehearsal_exit=0, with_plan=True, plan_suites=8, digest="a" * 64):
    t = tool()
    tests = tmp_path / "stubtests"; tests.mkdir()
    (tests / "test_stub.py").write_text("def test_stub():\n    assert %s\n" % ("True" if group_passes else "False"))
    suites = {}
    for i in range(plan_suites):
        f = tests / f"test_ops_{i}_p20.py"; f.write_text(f"# suite {i}\n")
        suites[f"backend/tests/test_ops_{i}_p20.py"] = hashlib.sha256(f.read_bytes()).hexdigest()
    root = tmp_path / "root"; root.mkdir()
    py = fake_root(root, tests)
    (root / "tools").mkdir()
    (root / "tools/rehearse_p20_recovery.py").write_text("import sys\nprint(%r)\nsys.exit(%d)\n" % (rehearsal_body, rehearsal_exit))
    plan = root / "plan.json"
    if with_plan:
        plan.write_text(json.dumps({"source_hashes": suites}))
    monkeypatch.setattr(t, "ROOT", root); monkeypatch.setattr(t, "PY", py); monkeypatch.setattr(t, "P20_PLAN", plan)
    monkeypatch.setattr(t, "GROUPS", {"stub_group": (["tests/test_stub.py"], minimum, 0)})
    monkeypatch.setattr(t, "candidate_digest", lambda: digest)
    return t


def run_main(t, monkeypatch, out):
    monkeypatch.setattr(sys, "argv", ["run_p21_drills.py", "--output", str(out)])
    with pytest.raises(SystemExit) as exc:
        t.main()
    return exc.value.code, json.loads((out / "drills.json").read_text())


def test_main_passes_only_when_everything_is_really_clean_FQ5(tmp_path, monkeypatch):
    t = stub_world(tmp_path, monkeypatch)
    code, body = run_main(t, monkeypatch, tmp_path / "out")
    assert code == 0 and body["result"] == "PASS" and body["groups"][0]["verdict"] == "PASS" and body["recovery_rehearsal"]["verdict"] == "PASS"
    assert body["candidate_digest"] == body["candidate_digest_before_run"] == "a" * 64 and body["p20_suite_hashes"]["checked"] == 8


@pytest.mark.parametrize("kwargs,why", [
    (dict(group_passes=False), "a failing group"),
    (dict(minimum=5), "a group that ran fewer tests than its minimum"),
    (dict(rehearsal_exit=1), "a valid rehearsal result but a non-zero exit"),
    (dict(rehearsal_body="all fine, trust me"), "an exit-0 rehearsal that printed no result"),
    (dict(rehearsal_body=json.dumps({"schema": "P20_RECOVERY_DRILL_V1", "scope": "DISPOSABLE_SYNTHETIC_ONLY", "active_generation_lost_in_this_quiesced_fixture": 0})), "a result without the verified manifest digest"),
    (dict(rehearsal_body=json.dumps({"schema": "P20_RECOVERY_DRILL_V1", "scope": "DISPOSABLE_SYNTHETIC_ONLY", "active_generation_lost_in_this_quiesced_fixture": 1, "verified_manifest_sha256": "a"})), "a rehearsal that lost a generation"),
    (dict(with_plan=False), "a missing P20 hash plan (nothing compared)"),
    (dict(plan_suites=3), "a plan that compares fewer suites than expected"),
    (dict(digest=None), "no candidate digest"),
])
def test_main_fails_for_each_way_the_verdict_could_be_hollow_FQ5(tmp_path, monkeypatch, kwargs, why):
    t = stub_world(tmp_path, monkeypatch, **kwargs)
    code, body = run_main(t, monkeypatch, tmp_path / "out")
    assert code == 1 and body["result"] == "FAIL", why


def test_main_fails_when_the_candidate_changes_while_the_drills_run_FQ5(tmp_path, monkeypatch):
    t = stub_world(tmp_path, monkeypatch)
    digests = iter(["a" * 64, "b" * 64])
    monkeypatch.setattr(t, "candidate_digest", lambda: next(digests))
    code, body = run_main(t, monkeypatch, tmp_path / "out")
    assert code == 1 and body["result"] == "FAIL" and body["candidate_digest_before_run"] != body["candidate_digest"]


def test_a_changed_p20_suite_is_reported_and_an_unexplained_one_fails_the_run_FQ5(tmp_path, monkeypatch):
    t = stub_world(tmp_path, monkeypatch)
    (tmp_path / "stubtests/test_ops_3_p20.py").write_text("# silently edited\n")
    code, body = run_main(t, monkeypatch, tmp_path / "out")
    assert code == 1 and body["p20_suite_hashes"]["unexplained"] == ["backend/tests/test_ops_3_p20.py"]


def test_the_p20_hash_check_cannot_pass_hollow_FQ6(tmp_path, monkeypatch):
    t = stub_world(tmp_path, monkeypatch, with_plan=False)
    hashes = t.p20_suite_hashes()
    assert hashes["plan_present"] is False and hashes["checked"] == 0
    assert t.overall([{"verdict": "PASS"}], hashes, True, 0) is False
    t2 = stub_world(tmp_path / "again", monkeypatch) if (tmp_path / "again").mkdir() is None else None
    assert t2.overall([{"verdict": "PASS"}], t2.p20_suite_hashes(), True, 0) is True


def test_each_groups_pinned_minimum_equals_its_collected_test_count_FQ5():
    """A minimum below the real count would let a group quietly lose tests; above it the run could never pass."""
    t = tool()
    py = [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider"]
    for name, (files, minimum, _) in t.GROUPS.items():
        r = subprocess.run([*py, *files], cwd=REPO / "backend", capture_output=True, text=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        collected = int(r.stdout.strip().splitlines()[-1].split()[0])
        assert collected == minimum, f"{name}: minimum {minimum} but {collected} collected"
