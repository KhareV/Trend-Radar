"""P21: the operator CLI end to end on a throwaway git repository (TR_RELEASE_ROOT): candidate, recorder, manifest, evaluate, preflight, assemble, verify-tree and the
owner-anchor rules. These are the commands an operator actually runs, so their exit codes and refusals are tested, not assumed."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
import pytest
from app.release.approvals import sign
from app.release.canonical import sha256_file
from app.release.contracts import Approval, EvidenceRef, ReleaseManifest
from app.release.evaluator import load_gate_definitions
from tests.release_world import KEYS, NOW, PEOPLE, ROLE_PERSON, trust_root

REPO = Path(__file__).resolve().parents[2]
PY = sys.executable
TOOL = REPO / "tools/release_gate.py"
REC = REPO / "tools/p21_record.py"


def run(tool, root, *args, env=None, cwd=None):
    e = {**{k: v for k, v in os.environ.items() if not k.startswith(("TR_", "NEXT_PUBLIC_TR_"))}, "TR_RELEASE_ROOT": str(root), "PYTHONDONTWRITEBYTECODE": "1", **(env or {})}
    return subprocess.run([PY, str(tool), *map(str, args)], cwd=cwd or root, env=e, capture_output=True, text=True, timeout=300)


def git(root, *a):
    subprocess.run(["git", *a], cwd=root, check=True, capture_output=True, env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})


@pytest.fixture(scope="module")
def cli(tmp_path_factory):
    root = tmp_path_factory.mktemp("cli-repo") / "repo"
    keydir = tmp_path_factory.mktemp("owner-anchors")                      # OUTSIDE the worktree, like the real owner's keyring
    (root / "release").mkdir(parents=True); (root / "docs/phase-reports").mkdir(parents=True); (root / "backend/app").mkdir(parents=True)
    shutil.copy2(REPO / "release/gates.json", root / "release/gates.json")
    rows = []
    for i in range(21):
        p = f"P{i:02d}"
        rows.append(f"| {p} | name | x | — | OWNER_ACCEPTED (technical/synthetic-fixture scope) | YES; NO for public release | e | n |")
        (root / f"docs/phase-reports/{p}.md").write_text(f"# {p}\n")
    rows.append("| P21 | Tiered release | P20 | — | NOT_STARTED | NO | — | n |")
    (root / "docs/IMPLEMENTATION_PROGRESS.md").write_text("\n".join(rows) + "\n")
    (root / "backend/app/x.py").write_text("X = 1\n")
    (root / "release/trust_root.json").write_text(trust_root().model_dump_json())
    git(root, "init", "-q", "-b", "main"); git(root, "add", "-A"); git(root, "commit", "-qm", "base")
    digest = run(REC, root, "digest").stdout.strip()
    assert len(digest) == 64, run(REC, root, "digest").stderr
    ev = root / "docs/phase-reports/P21-evidence"
    for g in load_gate_definitions(root / "release/gates.json"):
        if g.kind == "TECHNICAL_EVIDENCE" and g.gate_id == "CORE.TECH.CANDIDATE_IDENTITY":
            r = run(REC, root, "reproduce", "--candidate-digest", digest, "--evidence-dir", ev, "--run", f"{PY} -c \"import sys; sys.exit(0)\"")
            assert r.returncode == 0, r.stderr + r.stdout
        elif g.kind == "TECHNICAL_EVIDENCE":
            r = run(REC, root, "record", "--gate", g.gate_id, "--candidate-digest", digest, "--result", "PASS", "--evidence-dir", ev, "--count", "tests=5")
            assert r.returncode == 0, r.stderr
    (ev / "approval-evidence.txt").write_text("signed opinion placeholder\n")
    m = run(TOOL, root, "manifest", "--evidence", ev, "--generated-by", "assistant:claude-code")
    assert m.returncode == 0, m.stderr[-600:]
    manifest = ReleaseManifest.model_validate_json((root / "release/manifest.json").read_text())
    tr = trust_root()
    (keydir / "keyring.json").write_text(json.dumps({k: v.hex() for k, v in KEYS.items()}))
    (keydir / "trust_root.json").write_text(tr.model_dump_json())                       # the owner's copy, OUTSIDE the worktree
    return SimpleNamespace(root=root, digest=digest, manifest=manifest, ev=ev, keydir=keydir, pin=tr.digest(), gates=load_gate_definitions(root / "release/gates.json"))


def signed(cli, gate, role, **kw):
    ref = EvidenceRef(path="docs/phase-reports/P21-evidence/approval-evidence.txt", sha256=sha256_file(cli.ev / "approval-evidence.txt"))
    person = ROLE_PERSON[role]
    a = Approval(approval_id="ap-" + hashlib.sha256(f"{gate.gate_id}{role}".encode()).hexdigest()[:16], gate_id=gate.gate_id, tier=gate.tier, decision="APPROVE", approver_id=person, role=role,
                 candidate_digest=cli.digest, criterion_digest=gate.criterion_digest(), manifest_digest=cli.manifest.manifest_digest if gate.bind_manifest else None, scope="REAL",
                 evidence=[ref], issued_at=datetime.now(timezone.utc) - timedelta(days=1), expires_at=datetime.now(timezone.utc) + timedelta(days=60), sequence=1, key_id=PEOPLE[person][1])
    return sign(a, KEYS[a.key_id])


def write_all_approvals(cli, adir):
    adir.mkdir(exist_ok=True)
    for g in cli.gates:
        if g.kind == "EXTERNAL_APPROVAL":
            for r in g.required_roles:
                (adir / f"{g.gate_id}.{r}.json").write_text(signed(cli, g, r).model_dump_json())


def evaluate(cli, *extra, env=None, approvals=None):
    args = ["evaluate", "--manifest", cli.root / "release/manifest.json", *extra]
    if approvals is not None:
        args += ["--approvals", approvals]
    return run(TOOL, cli.root, *args, env=env)


def out(r):
    assert r.returncode == 0, r.stdout + r.stderr[-600:]
    return json.loads(r.stdout)


def test_a_bare_candidate_evaluates_to_not_eligible_with_the_anchors_printed(cli):
    d = out(evaluate(cli))
    assert d["integrity"] == ["TRUST_ROOT_IN_WORKTREE"] and not any(t["eligible"] for t in d["tiers"].values())
    assert d["anchors"]["observed"] is True and d["anchors"]["trust_root_in_worktree"] is True and d["anchors"]["tree_root"] == str(cli.root) and d["anchors"]["code_root"] == str(REPO)
    assert d["anchors"]["trust_root_pin_supplied"] is False and d["anchors"]["manifest_digest"] == cli.manifest.manifest_digest and "CALLER_SUPPLIED_ANCHORS" in d["anchors"]["note"]


def test_the_manifest_binds_the_catalogue_digest_and_refuses_a_catalogue_that_differs(cli, tmp_path):
    assert len(cli.manifest.gates_sha256) == 64
    other = tmp_path / "repo2"; shutil.copytree(cli.root, other, symlinks=True)
    g = json.loads((other / "release/gates.json").read_text()); g["gates"] = [x for x in g["gates"] if x["gate_id"] != "CORE.PHASE.P21"]
    (other / "release/gates.json").write_text(json.dumps(g))
    r = run(TOOL, other, "manifest", "--evidence", other / "docs/phase-reports/P21-evidence", "--out", other / "release/manifest2.json")
    assert r.returncode != 0 and "GATE_MISSING:CORE.PHASE.P21" in (r.stdout + r.stderr)


def test_evaluate_observes_the_live_tree_and_flags_drift(cli):
    f = cli.root / "backend/app/x.py"; original = f.read_text()
    f.write_text("X = 2\n")
    try:
        assert "CANDIDATE_DRIFT" in out(evaluate(cli))["integrity"]
        skipped = out(evaluate(cli, "--no-observe"))
        assert "CANDIDATE_DRIFT" not in skipped["integrity"] and "TREE_NOT_OBSERVED" in skipped["integrity"] and skipped["anchors"]["observed"] is False, "skipping the check makes everything ineligible"
        assert not any(t["eligible"] for t in skipped["tiers"].values())
    finally:
        f.write_text(original)
    assert out(evaluate(cli))["integrity"] == ["TRUST_ROOT_IN_WORKTREE"]


def test_full_signed_approvals_with_owner_anchors_make_every_tier_eligible_and_preflight_clear(cli, tmp_path):
    adir = tmp_path / "approvals"; write_all_approvals(cli, adir)
    floors = cli.keydir / "floors.json"; floors.write_text(json.dumps({g.gate_id: 1 for g in cli.gates if g.kind == "EXTERNAL_APPROVAL"}))
    env = {"TR_RELEASE_TRUST_ROOT_PIN": cli.pin, "TR_RELEASE_SEQUENCE_FLOORS": str(floors)}
    owner = ["--keyring", cli.keydir / "keyring.json", "--trust-root", cli.keydir / "trust_root.json"]
    d = out(evaluate(cli, *owner, approvals=adir, env=env))
    assert all(t["eligible"] for t in d["tiers"].values()), d
    assert d["integrity"] == [] and d["warnings"] == [] and d["anchors"]["sequence_floor_entries"] == 17 and d["anchors"]["pin_source"] == "env" and d["anchors"]["trust_root_in_worktree"] is False
    # without the owner's floors the same evaluation is eligible but says so per gate, and preflight refuses
    no_floors = out(evaluate(cli, *owner, approvals=adir, env={"TR_RELEASE_TRUST_ROOT_PIN": cli.pin}))
    assert sum(w.startswith("ROLLBACK_PROTECTION_ABSENT:") for w in no_floors["warnings"]) == 17
    clean = cli.keydir / "flags.json"; clean.write_text(json.dumps({"AUTO_SCAN_ON_STARTUP": "false", "DISABLE_SCHEDULER": "1", "AI_ENABLED": "false"}))
    def preflight(flags_file, e=env, extra=()):
        return run(TOOL, cli.root, "preflight", "--manifest", cli.root / "release/manifest.json", "--tier", "CORE", *owner, "--approvals", adir, "--flags-json", flags_file, *extra, env=e)
    ok = preflight(clean)
    assert ok.returncode == 0 and "PREFLIGHT_CLEAR_HUMAN_STEPS_STILL_REQUIRED" in ok.stdout, ok.stdout + ok.stderr[-300:]
    refused = preflight(clean, e={"TR_RELEASE_TRUST_ROOT_PIN": cli.pin})
    assert refused.returncode == 1 and "ROLLBACK_PROTECTION_ABSENT" in refused.stdout, "preflight does not clear without the owner's floors"
    for flags, violation in (({"AI_ENABLED": "true"}, "TIER_ESCALATION_BY_FLAGS"), ({"TR_OPS_FIXTURE_MODE": "1"}, "FIXTURE_MODE_IN_PUBLIC_RELEASE"), ({"TR_MONITOR_DELIVERY_ENABLED": "1"}, "EXTERNAL_DELIVERY_FLAG"),
                             ({"TR_NEW_THING": "1"}, "UNKNOWN_RELEASE_FLAG")):
        f = cli.keydir / "bad.json"; f.write_text(json.dumps(flags))
        r = preflight(f)
        assert r.returncode == 1 and violation in r.stdout, (flags, r.stdout)
    f = cli.keydir / "fx.json"; f.write_text(json.dumps({"TR_OPS_FIXTURE_MODE": "1"}))
    assert preflight(f, extra=["--internal"]).returncode == 0, "fixture mode is only refused for a public release"
    # without the owner's pin nothing is approved; with the in-tree trust root nothing is eligible
    assert not any(t["eligible"] for t in out(evaluate(cli, *owner, approvals=adir))["tiers"].values())
    in_tree = out(evaluate(cli, "--keyring", cli.keydir / "keyring.json", approvals=adir, env=env))
    assert "TRUST_ROOT_IN_WORKTREE" in in_tree["integrity"] and not any(t["eligible"] for t in in_tree["tiers"].values())
    # the environment of THIS process is the default target
    env_flags = run(TOOL, cli.root, "preflight", "--manifest", cli.root / "release/manifest.json", "--tier", "CORE", *owner, "--approvals", adir, env={**env, "AUTO_SCAN_ON_STARTUP": "true", "AI_ENABLED": "false"})
    assert env_flags.returncode == 1 and "UNAPPROVED_SCAN_OR_SCHEDULER" not in env_flags.stdout, "with the deployment approval present a scan flag alone is not an unapproved scan"
    assert "UNKNOWN_RELEASE_FLAG" not in env_flags.stdout, "the release tool's own TR_RELEASE_* variables (pin, floors) are operator inputs, not application flags (R3)"
    # preflight has no way to skip observing the tree
    assert preflight(clean, extra=["--no-observe"]).returncode == 2


def test_an_unreadable_approval_file_fails_closed_through_the_cli_N3(cli, tmp_path):
    adir = tmp_path / "approvals"; write_all_approvals(cli, adir)
    gate = next(g for g in cli.gates if g.gate_id == "CORE.LEGAL.REGULATORY_CLASSIFICATION")
    revoke = signed(cli, gate, "COUNSEL").model_copy(update={"decision": "REVOKE", "sequence": 2})
    body = json.loads(sign(revoke, KEYS[revoke.key_id]).model_dump_json()); body["surprise_field"] = 1          # one extra field: the file no longer validates
    (adir / "zz_revoke.json").write_text(json.dumps(body))
    owner = ["--keyring", cli.keydir / "keyring.json", "--trust-root", cli.keydir / "trust_root.json"]
    d = out(evaluate(cli, *owner, approvals=adir, env={"TR_RELEASE_TRUST_ROOT_PIN": cli.pin}))
    assert d["quarantined"] == ["zz_revoke.json:ValidationError"] and "APPROVAL_STORE_UNREADABLE" in d["integrity"]
    assert not any(t["eligible"] for t in d["tiers"].values())


def test_the_keyring_and_sequence_floors_must_live_outside_the_worktree(cli, tmp_path):
    inside = cli.root / "keyring.json"; inside.write_text(json.dumps({k: v.hex() for k, v in KEYS.items()}))
    try:
        r = evaluate(cli, "--keyring", inside)
        assert r.returncode != 0 and "outside the worktree" in (r.stdout + r.stderr)
        floors = cli.root / "floors.json"; floors.write_text("{}")
        r = evaluate(cli, env={"TR_RELEASE_SEQUENCE_FLOORS": str(floors)})
        assert r.returncode != 0 and "outside the worktree" in (r.stdout + r.stderr)
        # the code's own repository counts as inside too
        r = evaluate(cli, "--keyring", REPO / "release/gates.json")
        assert r.returncode != 0 and "outside the worktree" in (r.stdout + r.stderr)
    finally:
        inside.unlink(missing_ok=True); (cli.root / "floors.json").unlink(missing_ok=True)


def test_now_in_the_past_or_without_a_timezone_is_refused_and_a_future_now_is_labelled(cli):
    assert "past is refused" in (evaluate(cli, "--now", "2020-01-01T00:00:00+00:00").stderr + evaluate(cli, "--now", "2020-01-01T00:00:00+00:00").stdout)
    assert evaluate(cli, "--now", "2099-01-01T00:00:00").returncode != 0
    d = out(evaluate(cli, "--now", "2099-01-01T00:00:00+00:00"))
    assert "NOW_OVERRIDDEN_BY_CALLER" in d["warnings"] and d["anchors"]["now_supplied_by_caller"] is True


def test_bad_approval_files_are_quarantined_and_reported_not_fatal(cli, tmp_path):
    adir = tmp_path / "approvals"; adir.mkdir()
    (adir / "garbage.json").write_text("{{ nope")
    gate = next(g for g in cli.gates if g.kind == "EXTERNAL_APPROVAL")
    body = json.loads(signed(cli, gate, gate.required_roles[0]).model_dump_json())
    body["expires_at"] = "9999-12-31T23:59:59-05:00"                         # converting this to UTC overflows datetime
    (adir / "overflow.json").write_text(json.dumps(body))
    d = out(evaluate(cli, approvals=adir))
    assert sorted(q.split(":")[0] for q in d["quarantined"]) == ["garbage.json", "overflow.json"]


def test_assemble_verify_and_candidate_exit_codes(cli, tmp_path):
    c = run(TOOL, cli.root, "candidate", "--out", tmp_path / "cand.json")
    assert c.returncode == 0 and json.loads(c.stdout)["blockers"] == 0
    dest = tmp_path / "iso"
    a = run(TOOL, cli.root, "assemble", "--dest", dest, "--expect-digest", cli.digest)
    assert a.returncode == 0 and json.loads(a.stdout)["ok"] is True
    (dest / "backend/app/x.py").write_text("X = 99\n")
    v = run(TOOL, cli.root, "verify-tree", "--tree", dest, "--candidate", tmp_path / "cand.json", "--expect-digest", cli.digest)
    assert v.returncode == 1 and json.loads(v.stdout)["modified"] == ["backend/app/x.py"]
    busy = run(TOOL, cli.root, "assemble", "--dest", dest, "--expect-digest", cli.digest)
    assert busy.returncode == 1 and json.loads(busy.stdout)["ok"] is False, "a non-empty destination is refused with a non-zero exit"
    (cli.root / "backend/app/leak.py").write_text("K='" + "AK" + "IAQ7XJ3MZ5N2VB8TRW" + "'\n")
    try:
        blocked = run(TOOL, cli.root, "candidate")
        assert blocked.returncode == 1 and json.loads(blocked.stdout)["blockers"] >= 1
        leaked = tmp_path / "leaked.json"; run(TOOL, cli.root, "candidate", "--out", leaked)
        refused = run(TOOL, cli.root, "assemble", "--dest", tmp_path / "iso2", "--candidate", leaked, "--expect-digest", json.loads(leaked.read_text())["source_tree_digest"])
        assert refused.returncode == 1 and "blockers" in refused.stdout
        mf = run(TOOL, cli.root, "manifest", "--evidence", cli.ev, "--out", tmp_path / "m.json")
        assert mf.returncode != 0 and "blockers" in (mf.stdout + mf.stderr)
    finally:
        (cli.root / "backend/app/leak.py").unlink()


def test_the_recorder_refuses_unknown_gates_external_gates_drift_and_bad_counts(cli, tmp_path):
    ev = tmp_path / "ev"
    good = ["record", "--gate", "CORE.TECH.BACKEND_SUITE", "--candidate-digest", cli.digest, "--result", "PASS", "--evidence-dir", ev]
    assert run(REC, cli.root, *good).returncode == 0
    assert json.loads((ev / "validation/CORE.TECH.BACKEND_SUITE.json").read_text())["candidate_digest"] == cli.digest
    for gate in ("CORE.TECH.HOSTED_CI", "CORE.PHASE.P21", "NOT.A.GATE"):
        r = run(REC, cli.root, "record", "--gate", gate, "--candidate-digest", cli.digest, "--result", "PASS", "--evidence-dir", ev)
        assert r.returncode != 0 and "REFUSED" in r.stderr, gate
    r = run(REC, cli.root, *good, "--count", "tests=abc"); assert r.returncode != 0 and "REFUSED" in r.stderr
    r = run(REC, cli.root, "record", "--gate", "CORE.TECH.BACKEND_SUITE", "--candidate-digest", "0" * 64, "--result", "PASS", "--evidence-dir", ev)
    assert r.returncode != 0 and "CANDIDATE_DRIFT" in r.stderr
    r = run(REC, cli.root, *good, "--require", "hosted=true"); assert r.returncode != 0, "there is no way to assert a hosted run through the recorder"


def test_the_handover_report_lists_every_outstanding_approval(cli, tmp_path):
    h = tmp_path / "handover.json"
    out(evaluate(cli, "--handover-out", h))
    d = json.loads(h.read_text())
    assert d["tier_status"] == {"CORE": "NOT_ELIGIBLE", "FULL_RESEARCH": "NOT_ELIGIBLE", "AI_ENABLED": "NOT_ELIGIBLE"}
    assert any("CORE.PHASE.P21" in x for x in d["outstanding_approvals"]) and any("CORE.TECH.HOSTED_CI" in x for x in d["outstanding_approvals"])
    assert "deployment" in d["unapproved_actions"] and d["candidate_id"].startswith("WORKTREE-")


def test_reproduce_records_true_only_after_a_real_reproduction_and_fails_when_a_command_fails(cli, tmp_path):
    ev = tmp_path / "ev"
    ok = run(REC, cli.root, "reproduce", "--candidate-digest", cli.digest, "--evidence-dir", ev, "--run", f"{PY} -c \"print('ran in the assembled tree')\"")
    d = json.loads((ev / "validation/CORE.TECH.CANDIDATE_IDENTITY.json").read_text())
    assert ok.returncode == 0 and d["isolated_reproduction"] is True and d["result"] == "PASS" and d["counts"]["files"] == 24 and d["verify"]["ok"] is True
    bad = run(REC, cli.root, "reproduce", "--candidate-digest", cli.digest, "--evidence-dir", ev, "--run", f"{PY} -c \"import sys; sys.exit(3)\"")
    d = json.loads((ev / "validation/CORE.TECH.CANDIDATE_IDENTITY.json").read_text())
    assert bad.returncode == 1 and d["isolated_reproduction"] is False and d["result"] == "FAIL" and d["counts"]["commands_failed"] == 1
    drift = run(REC, cli.root, "reproduce", "--candidate-digest", "0" * 64, "--evidence-dir", ev, "--run", f"{PY} -c pass")
    assert drift.returncode != 0 and "CANDIDATE_DRIFT" in drift.stderr
    refused = run(REC, cli.root, "record", "--gate", "CORE.TECH.CANDIDATE_IDENTITY", "--candidate-digest", cli.digest, "--result", "PASS", "--evidence-dir", ev)
    assert refused.returncode != 0 and "only `reproduce` can establish" in refused.stderr


def reproduce(cli, ev, *args, env=None):
    return run(REC, cli.root, "reproduce", "--candidate-digest", cli.digest, "--evidence-dir", ev, *args, env=env)


def test_reproduce_refuses_to_record_a_reproduction_that_ran_nothing_N4(cli, tmp_path):
    r = reproduce(cli, tmp_path / "ev")
    assert r.returncode != 0 and "at least one --run" in r.stderr and not (tmp_path / "ev/validation").exists()


def test_reproduce_fails_when_a_command_alters_the_assembled_sources_F3_X46(cli, tmp_path):
    ev = tmp_path / "ev"
    r = reproduce(cli, ev, "--run", f"{PY} -c \"open('backend/app/x.py', 'w').write('X = 666')\"")
    d = json.loads((ev / "validation/CORE.TECH.CANDIDATE_IDENTITY.json").read_text())
    assert r.returncode == 1 and d["isolated_reproduction"] is False and d["result"] == "FAIL" and d["verify_after_run"]["modified"] == 1


def test_reproduce_does_not_inherit_tokens_or_flags_and_stores_no_command_output_N4(cli, tmp_path):
    ev = tmp_path / "ev"
    leak = f"{PY} -c \"import os, sys; sys.exit(3 if any(k in os.environ for k in ('GITHUB_TOKEN', 'AWS_SESSION_TOKEN', 'AI_ENABLED', 'TR_OPS_FIXTURE_MODE')) else 0)\""
    r = reproduce(cli, ev, "--run", leak, env={"GITHUB_TOKEN": "ghs_leaktest", "AWS_SESSION_TOKEN": "tok123", "AI_ENABLED": "true", "TR_OPS_FIXTURE_MODE": "1"})
    text = (ev / "validation/CORE.TECH.CANDIDATE_IDENTITY.json").read_text()
    assert r.returncode == 0 and "ghs_leaktest" not in text and "tail" not in text and json.loads(text)["runs"][0]["exit"] == 0
    chatty = reproduce(cli, tmp_path / "ev2", "--run", f"{PY} -c \"print('ghs_' + 'abcdefghijklmnopqrstuvwxyz0123456789')\"")
    assert "ghs_abc" not in (tmp_path / "ev2/validation/CORE.TECH.CANDIDATE_IDENTITY.json").read_text() and chatty.returncode == 0


def test_reproduce_links_are_limited_to_dependency_directories_and_cannot_nest_N4(cli, tmp_path):
    dep = tmp_path / "deps"; dep.mkdir()
    ok = reproduce(cli, tmp_path / "ev", "--link", f"frontend/node_modules={dep}", "--run", f"{PY} -c pass")
    assert ok.returncode == 0 and json.loads((tmp_path / "ev/validation/CORE.TECH.CANDIDATE_IDENTITY.json").read_text())["machine_specific_assumptions"]["linked_dependency_dirs"] == ["frontend/node_modules"]
    for bad in (f"docs/notes={dep}", "frontend/node_modules=/etc/hosts", "frontend/node_modules=relative/path", f"frontend/node_modules/pwned={dep}"):
        r = reproduce(cli, tmp_path / "ev3", "--link", f"frontend/node_modules={dep}", "--link", bad, "--run", f"{PY} -c pass") if bad.endswith("pwned=" + str(dep)) else reproduce(cli, tmp_path / "ev3", "--link", bad, "--run", f"{PY} -c pass")
        assert r.returncode != 0 and "REFUSED" in r.stderr, bad


def test_a_symlink_planted_in_the_evidence_directory_is_never_followed_N11(cli, tmp_path):
    ev = tmp_path / "ev"; (ev / "validation").mkdir(parents=True)
    victim = tmp_path / "victim.txt"; victim.write_text("precious")
    os.symlink(victim, ev / "validation/CORE.TECH.BACKEND_SUITE.json")
    r = run(REC, cli.root, "record", "--gate", "CORE.TECH.BACKEND_SUITE", "--candidate-digest", cli.digest, "--result", "PASS", "--evidence-dir", ev)
    assert r.returncode != 0 and victim.read_text() == "precious"
    linked_dir = tmp_path / "evlink"; os.symlink(tmp_path, linked_dir)
    r = run(REC, cli.root, "record", "--gate", "CORE.TECH.BACKEND_SUITE", "--candidate-digest", cli.digest, "--result", "PASS", "--evidence-dir", linked_dir / "sub")
    assert r.returncode != 0


def test_digest_refuses_a_candidate_with_blockers_F3_X47(cli):
    (cli.root / "backend/app/leak.py").write_text("K='" + "AK" + "IAQ7XJ3MZ5N2VB8TRW" + "'\n")
    try:
        r = run(REC, cli.root, "digest")
        assert r.returncode != 0 and "CANDIDATE_BLOCKED" in r.stderr
    finally:
        (cli.root / "backend/app/leak.py").unlink()



# ================================================================ round-three security review (M3, M6, R2, R6)
def test_a_stored_candidate_json_must_be_bound_to_the_approved_digest_M3(cli, tmp_path):
    cand = tmp_path / "cand.json"
    assert run(TOOL, cli.root, "candidate", "--out", cand).returncode == 0
    dest = tmp_path / "iso"
    assert run(TOOL, cli.root, "assemble", "--dest", dest, "--expect-digest", cli.digest).returncode == 0
    no_binding = run(TOOL, cli.root, "verify-tree", "--tree", dest, "--candidate", cand)
    assert no_binding.returncode != 0 and "give --expect-digest" in (no_binding.stdout + no_binding.stderr)
    both = run(TOOL, cli.root, "verify-tree", "--tree", dest, "--candidate", cand, "--manifest", cli.root / "release/manifest.json", "--expect-digest", cli.digest)
    assert both.returncode != 0 and "not both" in (both.stdout + both.stderr)
    wrong = run(TOOL, cli.root, "verify-tree", "--tree", dest, "--candidate", cand, "--expect-digest", "0" * 64)
    assert wrong.returncode == 1 and "CANDIDATE_DIGEST_DIFFERS_FROM_APPROVED" in wrong.stdout
    via_manifest = run(TOOL, cli.root, "verify-tree", "--tree", dest, "--candidate", cand, "--manifest", cli.root / "release/manifest.json")
    assert via_manifest.returncode == 0 and json.loads(via_manifest.stdout)["ok"] is True


def test_a_forged_candidate_json_for_a_tampered_tree_is_refused_even_with_the_approved_digest_M3(cli, tmp_path):
    cand = tmp_path / "cand.json"; run(TOOL, cli.root, "candidate", "--out", cand)
    dest = tmp_path / "iso"; assert run(TOOL, cli.root, "assemble", "--dest", dest, "--expect-digest", cli.digest).returncode == 0
    (dest / "backend/app/x.py").write_text("X = 'tampered'\n")
    forged = json.loads(cand.read_text())
    import hashlib
    for e in forged["files"]:
        if e["path"] == "backend/app/x.py":
            e["sha256"] = hashlib.sha256(b"X = 'tampered'\n").hexdigest()          # the forger re-hashes the entry and keeps the ORIGINAL source_tree_digest
    (tmp_path / "forged.json").write_text(json.dumps(forged))
    r = run(TOOL, cli.root, "verify-tree", "--tree", dest, "--candidate", tmp_path / "forged.json", "--expect-digest", cli.digest)
    assert r.returncode == 1 and "not internally consistent" in r.stdout


def test_a_tampered_manifest_cannot_be_used_to_bind_a_candidate_M3(cli, tmp_path):
    cand = tmp_path / "cand.json"; run(TOOL, cli.root, "candidate", "--out", cand)
    original = json.loads((cli.root / "release/manifest.json").read_text())
    swapped = {**original, "source_tree_digest": "0" * 64}                    # the model's own invariant (candidate_id carries the digest prefix) refuses this
    (tmp_path / "m1.json").write_text(json.dumps(swapped))
    r1 = run(TOOL, cli.root, "verify-tree", "--tree", cli.root, "--candidate", cand, "--manifest", tmp_path / "m1.json")
    assert r1.returncode != 0 and "candidate_id must be WORKTREE-" in (r1.stdout + r1.stderr)
    edited = {**original, "generated_by": "someone.else"}                      # passes validation but no longer matches its own manifest_digest
    (tmp_path / "m2.json").write_text(json.dumps(edited))
    r2 = run(TOOL, cli.root, "verify-tree", "--tree", cli.root, "--candidate", cand, "--manifest", tmp_path / "m2.json")
    assert r2.returncode != 0 and "MANIFEST_TAMPERED" in (r2.stdout + r2.stderr), r2.stdout + r2.stderr[-300:]


def test_the_floor_file_must_hold_real_integers_of_at_least_one_M6(cli, tmp_path):
    adir = tmp_path / "approvals"; write_all_approvals(cli, adir)
    owner = ["--keyring", cli.keydir / "keyring.json", "--trust-root", cli.keydir / "trust_root.json"]
    for bad in ({"CORE.OPS.DEPLOYMENT_APPROVAL": 0}, {"CORE.OPS.DEPLOYMENT_APPROVAL": True}, {"CORE.OPS.DEPLOYMENT_APPROVAL": "2"}, {"CORE.OPS.DEPLOYMENT_APPROVAL": 1.5}):
        f = cli.keydir / "bad-floors.json"; f.write_text(json.dumps(bad))
        r = evaluate(cli, *owner, approvals=adir, env={"TR_RELEASE_TRUST_ROOT_PIN": cli.pin, "TR_RELEASE_SEQUENCE_FLOORS": str(f)})
        assert r.returncode != 0 and "REFUSED" in (r.stdout + r.stderr) and "at least 1" in (r.stdout + r.stderr), bad
    f = cli.keydir / "partial.json"; f.write_text(json.dumps({"CORE.OPS.DEPLOYMENT_APPROVAL:OWNER": 1}))
    d = out(evaluate(cli, *owner, approvals=adir, env={"TR_RELEASE_TRUST_ROOT_PIN": cli.pin, "TR_RELEASE_SEQUENCE_FLOORS": str(f)}))
    assert "ROLLBACK_PROTECTION_ABSENT:CORE.OPS.DEPLOYMENT_APPROVAL" in d["warnings"], "a floor for one role of a two-role gate leaves the other role unprotected"


def test_require_tier_makes_evaluation_a_usable_gate_R2(cli, tmp_path):
    bare = evaluate(cli, "--require-tier", "CORE")
    assert bare.returncode == 1 and json.loads(bare.stdout)["tiers"]["CORE"]["eligible"] is False
    assert evaluate(cli).returncode == 0, "without --require-tier the command still just reports"
    adir = tmp_path / "approvals"; write_all_approvals(cli, adir)
    floors = cli.keydir / "floors2.json"; floors.write_text(json.dumps({g.gate_id: 1 for g in cli.gates if g.kind == "EXTERNAL_APPROVAL"}))
    owner = ["--keyring", cli.keydir / "keyring.json", "--trust-root", cli.keydir / "trust_root.json"]
    good = evaluate(cli, "--require-tier", "CORE", *owner, approvals=adir, env={"TR_RELEASE_TRUST_ROOT_PIN": cli.pin, "TR_RELEASE_SEQUENCE_FLOORS": str(floors)})
    assert good.returncode == 0, good.stdout
    drifted = evaluate(cli, "--require-tier", "CORE", *owner, "--no-observe", approvals=adir, env={"TR_RELEASE_TRUST_ROOT_PIN": cli.pin, "TR_RELEASE_SEQUENCE_FLOORS": str(floors)})
    assert drifted.returncode == 1, "an integrity failure (tree not observed) fails the gate even if the tier looks eligible"


def test_reproduce_links_may_only_stand_in_for_dependency_directories_and_say_the_content_is_not_hashed_R6(cli, tmp_path):
    dep = tmp_path / "deps"; dep.mkdir()
    ev = tmp_path / "ev"
    ok = reproduce(cli, ev, "--link", f"frontend/node_modules={dep}", "--run", f"{PY} -c pass")
    assert ok.returncode == 0
    body = json.loads((ev / "validation/CORE.TECH.CANDIDATE_IDENTITY.json").read_text())
    assert body["machine_specific_assumptions"]["linked_content_hashed"] is False
    for bad in (f"backend/app/env={dep}", f"docs/out={dep}", f"frontend/dist={dep}", f"a/b/node_modules={dep}"):
        r = reproduce(cli, tmp_path / "ev-bad", "--link", bad, "--run", f"{PY} -c pass")
        assert r.returncode != 0 and "REFUSED" in r.stderr, bad


# ================================================================ round-four review (findings 6-8)
def test_assemble_without_any_binding_is_refused_even_for_the_live_tree_F7(cli, tmp_path):
    r = run(TOOL, cli.root, "assemble", "--dest", tmp_path / "iso")
    assert r.returncode != 0 and "give --expect-digest" in (r.stdout + r.stderr) and not (tmp_path / "iso").exists()


def test_a_candidate_json_that_is_not_an_object_is_a_clean_refusal_not_a_traceback_F7(cli, tmp_path):
    bad = tmp_path / "list.json"; bad.write_text("[]")
    r = run(TOOL, cli.root, "verify-tree", "--tree", cli.root, "--candidate", bad, "--expect-digest", cli.digest)
    assert r.returncode == 1 and json.loads(r.stdout)["ok"] is False and "Traceback" not in r.stderr


def test_a_floors_file_that_is_a_list_is_a_clean_refusal_F6(cli, tmp_path):
    f = cli.keydir / "list-floors.json"; f.write_text("[1, 2]")
    owner = ["--keyring", cli.keydir / "keyring.json", "--trust-root", cli.keydir / "trust_root.json"]
    r = evaluate(cli, *owner, env={"TR_RELEASE_TRUST_ROOT_PIN": cli.pin, "TR_RELEASE_SEQUENCE_FLOORS": str(f)})
    assert r.returncode != 0 and "REFUSED" in (r.stdout + r.stderr) and "Traceback" not in r.stderr


def test_require_tier_also_fails_when_rollback_protection_is_absent_F6(cli, tmp_path):
    adir = tmp_path / "approvals"; write_all_approvals(cli, adir)
    owner = ["--keyring", cli.keydir / "keyring.json", "--trust-root", cli.keydir / "trust_root.json"]
    r = evaluate(cli, "--require-tier", "CORE", *owner, approvals=adir, env={"TR_RELEASE_TRUST_ROOT_PIN": cli.pin})
    d = json.loads(r.stdout)
    assert d["tiers"]["CORE"]["eligible"] is True and any(w.startswith("ROLLBACK_PROTECTION_ABSENT") for w in d["warnings"])
    assert r.returncode == 1, "eligible on paper, but without the owner's floors a rolled-back store would go unnoticed: the gate must fail"


# ================================================================ final test-quality review (M4 at the CLI)
def test_verify_tree_exits_non_zero_for_a_missing_only_tree_and_for_a_listed_symlink_FQ4(cli, tmp_path):
    dest = tmp_path / "iso"; assert run(TOOL, cli.root, "assemble", "--dest", dest, "--expect-digest", cli.digest).returncode == 0
    cand = tmp_path / "cand.json"; run(TOOL, cli.root, "candidate", "--out", cand)
    ok = run(TOOL, cli.root, "verify-tree", "--tree", dest, "--candidate", cand, "--expect-digest", cli.digest)
    assert ok.returncode == 0 and json.loads(ok.stdout)["ok"] is True
    (dest / "backend/app/x.py").unlink()
    missing = run(TOOL, cli.root, "verify-tree", "--tree", dest, "--candidate", cand, "--expect-digest", cli.digest)
    assert missing.returncode == 1 and json.loads(missing.stdout)["missing"] == ["backend/app/x.py"]
    target = tmp_path / "same.py"; target.write_text("X = 1\n")
    os.symlink(target, dest / "backend/app/x.py")
    linked = run(TOOL, cli.root, "verify-tree", "--tree", dest, "--candidate", cand, "--expect-digest", cli.digest)
    assert linked.returncode == 1 and json.loads(linked.stdout)["missing"] == ["backend/app/x.py"]


def test_a_naive_now_is_refused_by_the_clocks_own_message_not_by_an_accident_FQ14(cli):
    r = evaluate(cli, "--now", "2026-11-10T00:00:00")
    assert r.returncode != 0 and "timezone" in (r.stdout + r.stderr).lower() and "Traceback" not in r.stderr


# ================================================================ final test-quality review (manifest tier, trust root, drift during a run)
def test_a_cli_built_manifest_records_the_trust_root_digest_and_the_requested_tier_FQ14(cli, tmp_path):
    shipped = json.loads((cli.root / "release/manifest.json").read_text())
    assert shipped["trust_root_sha256"] == cli.pin and shipped["declared_tier"] == "CORE"
    full = tmp_path / "full.json"
    r = run(TOOL, cli.root, "manifest", "--evidence", cli.ev, "--tier", "FULL_RESEARCH", "--out", full)
    assert r.returncode == 0, r.stdout + r.stderr[-400:]
    built = json.loads(full.read_text())
    assert built["declared_tier"] == "FULL_RESEARCH" and built["trust_root_sha256"] == cli.pin


def test_reproduce_fails_and_records_nothing_when_the_real_tree_changes_during_the_run_FQ14(cli, tmp_path):
    ev = tmp_path / "ev"
    target = cli.root / "backend/app/x.py"
    original = target.read_text()
    try:
        r = reproduce(cli, ev, "--run", f"{PY} -c \"open({str(target)!r}, 'a').write('# changed while the reproduction ran\\\\n')\"")
    finally:
        target.write_text(original)
    assert r.returncode != 0 and "CANDIDATE_DRIFT during the reproduction" in r.stderr
    assert not (ev / "validation/CORE.TECH.CANDIDATE_IDENTITY.json").exists(), "nothing is recorded for a candidate that changed under the run"
