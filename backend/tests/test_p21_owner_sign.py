"""The owner-signing aid prepares an UNSIGNED P21 acceptance payload and lets the owner sign it with a key kept outside the repository. These tests use a
disposable key and a miniature snapshot; they never create a real acceptance and the assistant holds no key."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "tools" / "p21_owner_sign.py"
DIG, MAN = "a" * 64, "b" * 64


@pytest.fixture()
def snapshot(tmp_path):
    snap = tmp_path / "snap"
    (snap / "_p21_records" / "release").mkdir(parents=True)
    (snap / "release").mkdir()
    shutil.copy(REPO / "release" / "gates.json", snap / "release" / "gates.json")
    (snap / "_p21_records" / "candidate.json").write_text(json.dumps({"source_tree_digest": DIG, "file_count": 3, "base_commit_sha": "c" * 40}))
    (snap / "_p21_records" / "release" / "manifest.json").write_text(json.dumps({"source_tree_digest": DIG, "manifest_digest": MAN}))
    return snap


@pytest.fixture()
def key(tmp_path):
    k = tmp_path / "owner.key"
    k.write_bytes(os.urandom(48))
    k.chmod(0o600)
    return k


def run(*args):
    return subprocess.run([sys.executable, str(TOOL), *map(str, args)], capture_output=True, text=True, env={"PATH": os.environ["PATH"], "PYTHONPATH": str(REPO / "backend")})


def payload(snapshot, tmp_path):
    out = tmp_path / "p.json"
    r = run("payload", "--snapshot", snapshot, "--approver-id", "owner-test", "--key-id", "key-test-1", "--sequence", 1, "--out", out)
    assert r.returncode == 0, r.stderr[-800:]
    return out


def test_payload_is_unsigned_bound_to_the_snapshot_digests_and_states_it_approves_nothing(snapshot, tmp_path):
    body = json.loads(payload(snapshot, tmp_path).read_text())
    assert body["signature"] == "" and body["gate_id"] == "CORE.PHASE.P21" and body["decision"] == "APPROVE" and body["role"] == "OWNER"
    assert body["candidate_digest"] == DIG and body["manifest_digest"] == MAN and len(body["criterion_digest"]) == 64
    assert body["scope"] == "SYNTHETIC_FIXTURE", "never a REAL-data scope"
    r = run("payload", "--snapshot", snapshot, "--approver-id", "owner-test", "--key-id", "key-test-1", "--sequence", 1)
    assert "UNSIGNED. Nothing has been approved." in r.stderr and "does not make CORE, FULL_RESEARCH or AI_ENABLED eligible" in r.stderr


def sign_args(payload_file, snapshot, key, out, confirm=DIG[:8]):
    return ("sign", "--payload", payload_file, "--snapshot", snapshot, "--key-file", key, "--out", out, "--confirm", confirm)


def test_sign_then_check_accepts_the_matching_snapshot_and_rejects_any_binding_change(snapshot, tmp_path, key):
    signed = tmp_path / "s.json"
    r = run(*sign_args(payload(snapshot, tmp_path), snapshot, key, signed))
    assert r.returncode == 0, r.stderr[-600:]
    assert "You are about to sign" in r.stderr and DIG in r.stderr and MAN in r.stderr, "the owner is shown exactly what is signed"
    assert run("check", "--signed", signed, "--snapshot", snapshot, "--key-file", key).returncode == 0
    body = json.loads(signed.read_text())
    for field, value in (("candidate_digest", "d" * 64), ("manifest_digest", "e" * 64), ("decision", "REJECT"), ("sequence", 2), ("scope", "REAL"), ("role", "COUNSEL")):
        forged = tmp_path / f"f-{field}.json"
        forged.write_text(json.dumps({**body, field: value}))
        assert run("check", "--signed", forged, "--snapshot", snapshot, "--key-file", key).returncode != 0, field
    other = tmp_path / "other.key"
    other.write_bytes(os.urandom(48))
    other.chmod(0o600)
    assert run("check", "--signed", signed, "--snapshot", snapshot, "--key-file", other).returncode != 0, "a different key does not verify"


def test_sign_refuses_a_payload_that_does_not_match_the_snapshot_and_needs_the_confirmation(snapshot, tmp_path, key):
    good = payload(snapshot, tmp_path)
    body = json.loads(good.read_text())
    for field, value in (("candidate_digest", "d" * 64), ("manifest_digest", "e" * 64), ("criterion_digest", "f" * 64), ("scope", "REAL")):
        bad = tmp_path / f"bad-{field}.json"
        bad.write_text(json.dumps({**body, field: value}))
        out = tmp_path / f"out-{field}.json"
        r = run(*sign_args(bad, snapshot, key, out))
        assert r.returncode != 0 and "REFUSING TO SIGN" in r.stderr and not out.exists(), field
    no_confirm = tmp_path / "nc.json"
    r = run(*sign_args(good, snapshot, key, no_confirm, confirm=""))
    assert r.returncode != 0 and "--confirm" in r.stderr and not no_confirm.exists()
    assert run(*sign_args(good, snapshot, key, no_confirm, confirm="deadbeef")).returncode != 0 and not no_confirm.exists()


def test_the_signer_refuses_unsafe_keys_however_they_are_spelled(snapshot, tmp_path, key):
    p = payload(snapshot, tmp_path)
    inside = REPO / "README.md"
    assert "inside the repository" in run(*sign_args(p, snapshot, inside, tmp_path / "x.json")).stderr
    lowered = Path(str(inside).lower())
    if lowered.exists() and lowered.samefile(inside):
        assert "inside the repository" in run(*sign_args(p, snapshot, lowered, tmp_path / "x2.json")).stderr, "a case-varied spelling on a case-insensitive volume is the same file"
    link = tmp_path / "hardlink.key"
    try:
        os.link(inside, link)
    except OSError:
        pytest.skip("hard links across these volumes are unavailable")
    assert "hard links" in run(*sign_args(p, snapshot, link, tmp_path / "x3.json")).stderr
    key.chmod(0o644)
    assert "readable by other users" in run(*sign_args(p, snapshot, key, tmp_path / "y.json")).stderr
    key.chmod(0o600)
    other = json.loads(p.read_text())
    other["gate_id"] = "CORE.PHASE.P20"
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(other))
    assert run(*sign_args(bad, snapshot, key, tmp_path / "z.json")).returncode != 0
    assert not any((tmp_path / n).exists() for n in ("x.json", "x2.json", "x3.json", "y.json", "z.json"))
