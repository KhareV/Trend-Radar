#!/usr/bin/env python3
"""Run the P21 release drills: the accepted P20 recovery/integration/outage suites plus the P21 release-layer drills, each group as its own pytest invocation on
disposable state, then the measured P20 recovery rehearsal. Offline; nothing outside temp directories is written except --output.

A group passes only if pytest exits 0 with NO failures or errors, at least its recorded minimum number of tests passed, and no more than its allowed skips/xfails ran
(a pytest `xfail` is reported as skipped). The P20 suite files are hashed and compared with the hashes recorded in the P20 final plan: any difference is listed (the one
known, intentional change is test_ops_boundary_p20.py, R-P21-01). The rehearsal must print its own JSON result with the expected schema, not merely exit 0."""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(os.environ.get("TR_RELEASE_ROOT") or Path(__file__).resolve().parents[1]).resolve()
PY = ROOT / "backend/.venv312/bin/python"
P20_PLAN = ROOT / "docs/phase-reports/P20-evidence/backend-final-r13/backend-execution-plan.json"
EXPECTED_P20_CHANGES = {"backend/tests/test_ops_boundary_p20.py": "R-P21-01: global in-flight cap 4 -> 16 (test generalised to the constant + behavioural burst regression)"}
# name -> (files, minimum passed, maximum skipped-or-xfailed)
GROUPS = {
    "staged_restore_to_inactive_epoch": (["tests/test_ops_recovery_p20.py"], 27, 0),
    "restore_attacks_corrupt_backup_swapped_stage_forged_receipt": (["tests/test_ops_redteam_repairs_p20.py"], 61, 0),
    "cross_system_journeys_corrupt_snapshot_outage_revocation": (["tests/test_ops_integration_p20.py"], 5, 0),
    "provider_outage_and_degraded_service": (["tests/test_ops_providers_p20.py", "tests/test_ops_runtime_p20.py"], 17, 0),
    "job_interruption_and_scheduler_recovery": (["tests/test_ops_jobs_p20.py"], 9, 0),
    "release_gates_and_candidate_identity": (["tests/test_release_gates_p21.py", "tests/test_release_candidate_p21.py"], 398, 0),
    "release_cli_recorder_and_drills": (["tests/test_release_cli_p21.py", "tests/test_release_drills_p21.py"], 39, 0),
    "release_drill_runner_itself": (["tests/test_run_drills_p21.py"], 30, 0),
}
REHEARSAL_SCHEMA = "P20_RECOVERY_DRILL_V1"


def judge(result: dict, minimum: int, max_skips: int) -> tuple[bool, list[str]]:
    why = []
    if result["exit"] != 0: why.append(f"pytest exit {result['exit']}")
    if result["failures"] or result["errors"]: why.append(f"{result['failures']} failures, {result['errors']} errors")
    if result["passed"] < minimum: why.append(f"only {result['passed']} passed, expected at least {minimum}")
    if result["skipped"] > max_skips: why.append(f"{result['skipped']} skipped/xfailed, allowed {max_skips}")
    return not why, why


def candidate_digest() -> str | None:
    """The digest of the tree the drills ran against (None if the release package is unavailable): binds the result to a candidate."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
        from app.release import candidate as C
        return C.build_candidate(ROOT)["source_tree_digest"]
    except Exception:
        return None


def parse_rehearsal(stdout: str) -> tuple[bool, str]:
    """The rehearsal prints an INDENTED multi-line JSON object (possibly followed by log noise): decode the complete object that starts a line; the last one wins."""
    decoder, body = json.JSONDecoder(), None
    for m in re.finditer(r"^\{", stdout, re.M):
        try:
            obj, _ = decoder.raw_decode(stdout[m.start():])
        except ValueError:
            continue
        if isinstance(obj, dict):
            body = obj
    if body is None:
        return False, "no JSON result on the rehearsal's output"
    ok = body.get("schema") == REHEARSAL_SCHEMA and body.get("scope") == "DISPOSABLE_SYNTHETIC_ONLY" and body.get("active_generation_lost_in_this_quiesced_fixture") == 0 and "verified_manifest_sha256" in body
    return ok, "ok" if ok else f"unexpected result body: {sorted(body)[:6]}"


def final_verdict(checks_passed: bool, before: str | None, after: str | None) -> bool:
    """A result that cannot name the candidate it ran against, or whose candidate changed while it ran, is not a result."""
    return bool(checks_passed and isinstance(before, str) and len(before) == 64 and before == after)


ENV_ALLOWED = ("PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LC_ALL", "LC_CTYPE", "TERM", "TZ", "TMPDIR")


def scrubbed_env() -> dict:
    """An ALLOW-list (a deny-list always misses a variable): nothing else is inherited, AI and scans are switched off, and the drills run on a disposable synthetic world only."""
    env = {k: os.environ[k] for k in ENV_ALLOWED if k in os.environ}
    env.update(AUTO_SCAN_ON_STARTUP="false", DISABLE_SCHEDULER="1", AI_ENABLED="false", PYTHONDONTWRITEBYTECODE="1")
    return env


def run_group(name, files, out, timeout=3600):
    junit = out / f"{name}.xml"
    junit.unlink(missing_ok=True)                      # a stale XML from an earlier run must never be read as this run's result
    env = scrubbed_env()
    try:
        r = subprocess.run([str(PY), "-m", "pytest", *files, "-q", "-p", "no:cacheprovider", f"--junitxml={junit}"], cwd=ROOT / "backend", env=env, capture_output=True, text=True, timeout=timeout)
        code, text = r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired as exc:
        code, text = 124, f"TIMEOUT after {timeout}s\n{exc.stdout or ''}"
    (out / f"{name}.log").write_text(text if isinstance(text, str) else str(text))
    t = f = e = k = 0
    if junit.is_file():
        s = ET.parse(junit).getroot()
        s = s if s.tag == "testsuite" else s.find("testsuite")
        t, f, e, k = (int(s.get(x, 0)) for x in ("tests", "failures", "errors", "skipped"))
    return {"group": name, "files": files, "exit": code, "tests": t, "failures": f, "errors": e, "skipped": k, "passed": t - f - e - k}


MIN_P20_SUITES = 8                                 # the accepted P20 operational suites whose recorded hashes must be compared; fewer compared means nothing was checked


def p20_suite_hashes() -> dict:
    plan = json.loads(P20_PLAN.read_text())["source_hashes"] if P20_PLAN.is_file() else {}
    changed, same = {}, 0
    for rel, want in plan.items():
        if not (rel.startswith("backend/tests/test_ops_") and rel.endswith("_p20.py")):
            continue
        have = hashlib.sha256((ROOT / rel).read_bytes()).hexdigest() if (ROOT / rel).is_file() else None
        if have == want: same += 1
        else: changed[rel] = {"recorded": want, "now": have, "explained_by": EXPECTED_P20_CHANGES.get(rel, "UNEXPLAINED")}
    return {"plan_present": P20_PLAN.is_file(), "checked": same + len(changed), "unchanged": same, "changed": changed,
            "unexplained": sorted(k for k, v in changed.items() if v["explained_by"] == "UNEXPLAINED")}


def overall(results: list[dict], hashes: dict, rehearsal_ok: bool, rehearsal_exit: int) -> bool:
    """Every group passed, no unexplained P20 suite change, and the rehearsal both exited 0 AND printed a valid result."""
    compared = bool(hashes.get("plan_present")) and hashes.get("checked", 0) >= MIN_P20_SUITES          # a missing or empty plan compares nothing and must not read as "no change"
    return all(r["verdict"] == "PASS" for r in results) and compared and not hashes["unexplained"] and rehearsal_ok and rehearsal_exit == 0


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--output", type=Path, required=True)
    a = ap.parse_args(); out = a.output.resolve(); out.mkdir(parents=True, exist_ok=True)
    results = []
    digest_before = candidate_digest()
    for name, (files, minimum, max_skips) in GROUPS.items():
        r = run_group(name, files, out)
        ok, why = judge(r, minimum, max_skips)
        r.update(minimum_passed=minimum, max_skipped=max_skips, verdict="PASS" if ok else "FAIL", reasons=why)
        results.append(r)
    hashes = p20_suite_hashes()
    rehearsal = subprocess.run([str(PY), str(ROOT / "tools/rehearse_p20_recovery.py")], cwd=ROOT, capture_output=True, text=True, timeout=1800,
                               env=scrubbed_env())
    (out / "recovery-rehearsal.log").write_text(rehearsal.stdout + rehearsal.stderr)
    reh_ok, reh_note = parse_rehearsal(rehearsal.stdout)
    digest = candidate_digest()
    ok_all = final_verdict(overall(results, hashes, reh_ok, rehearsal.returncode), digest_before, digest)
    reh_ok = reh_ok and rehearsal.returncode == 0
    summary = {"schema": "P21_DRILLS_V2", "scope": "DISPOSABLE_SYNTHETIC_ONLY", "groups": results, "p20_suite_hashes": hashes,
               "recovery_rehearsal": {"exit": rehearsal.returncode, "result_check": reh_note, "verdict": "PASS" if reh_ok else "FAIL"}, "result": "PASS" if ok_all else "FAIL",
               "candidate_digest": digest, "candidate_digest_before_run": digest_before,
               "not_covered": ["production RTO/RPO", "real object storage", "multi-process activation of every store", "hosted infrastructure"]}
    (out / "drills.json").write_text(json.dumps(summary, indent=1))
    print(json.dumps({"result": summary["result"], "groups": [(r["group"], r["passed"], r["verdict"]) for r in results], "p20_changed": list(hashes["changed"]), "rehearsal": reh_note}, indent=1))
    sys.exit(0 if ok_all else 1)


if __name__ == "__main__":
    main()
