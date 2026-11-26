#!/usr/bin/env python3
"""Owner-held signing aid for the P21 acceptance gate CORE.PHASE.P21. THE ASSISTANT NEVER RUNS `sign`, HOLDS A KEY OR CREATES A SIGNED RECEIPT.

    p21_owner_sign.py payload --snapshot DIR --approver-id ID --key-id KID --sequence N [--out FILE]
    p21_owner_sign.py sign    --payload FILE --snapshot DIR --key-file KEYFILE --out FILE --confirm HEX8   (the OWNER runs this, on their own machine)
    p21_owner_sign.py check   --signed FILE --snapshot DIR --key-file KEYFILE       (verifies a signature and its bindings; read-only)

`payload` writes an UNSIGNED approval for exactly one decision: the owner accepts P21 for the verified candidate digest and manifest digest recorded in the
preserved snapshot (the live working tree has moved on since: personal-use work changed it, so it is deliberately NOT the source of the digests). It is
inert until the owner signs it, and the evaluator (tools/release_gate.py) only counts it if the owner's own trust root, keyring pin and sequence floor exist
outside the repository. Signing accepting P21 does NOT make any release tier eligible: 17 external-approval gates stay UNKNOWN. Offline; no network."""
import argparse
import json
import os
import stat
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "backend"))
GATE = "CORE.PHASE.P21"


def load_bindings(snapshot: Path) -> dict:
    from app.release.contracts import GateDefinition
    from app.release.evaluator import load_gate_definitions
    snapshot = snapshot.resolve()
    cand = json.loads((snapshot / "_p21_records" / "candidate.json").read_text())
    manifest = json.loads((snapshot / "_p21_records" / "release" / "manifest.json").read_text())
    if cand["source_tree_digest"] != manifest["source_tree_digest"]:
        raise SystemExit("snapshot is inconsistent: candidate.json and manifest.json name different digests")
    gate = next((g for g in load_gate_definitions(snapshot / "release" / "gates.json") if g.gate_id == GATE), None)
    if gate is None or not isinstance(gate, GateDefinition):
        raise SystemExit(f"{GATE} is not defined in the snapshot's release/gates.json")
    return {"candidate_digest": cand["source_tree_digest"], "manifest_digest": manifest["manifest_digest"], "criterion_digest": gate.criterion_digest(), "tier": gate.tier,
            "criterion": gate.criterion, "file_count": cand["file_count"], "base_commit_sha": cand["base_commit_sha"]}


def _inside_repo(path: Path) -> bool:
    """Case-insensitive volumes (APFS default) make `REPO in path.parents` unreliable: compare real files, not spellings."""
    for parent in [path, *path.parents]:
        try:
            if os.path.samefile(parent, REPO):
                return True
        except OSError:
            continue
    return False


def read_key(path: Path) -> bytes:
    path = path.expanduser().resolve()
    if _inside_repo(path):
        raise SystemExit("refusing a key file inside the repository: the key must live outside the worktree, under your sole control")
    if path.stat().st_nlink > 1:
        raise SystemExit("refusing a key file with several hard links: it may be a repository file under another name")
    mode = path.stat().st_mode
    if mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise SystemExit(f"{path} is readable by other users; run: chmod 600 {path}")
    key = path.read_bytes().strip()
    if len(key) < 32:
        raise SystemExit("key must be at least 32 bytes")
    return key


def cmd_payload(a) -> int:
    from app.release.contracts import Approval
    b = load_bindings(a.snapshot)
    approval = Approval(approval_id=f"owner-p21-{b['candidate_digest'][:8]}", gate_id=GATE, tier=b["tier"], decision="APPROVE", approver_id=a.approver_id, role="OWNER",
                        candidate_digest=b["candidate_digest"], criterion_digest=b["criterion_digest"], manifest_digest=b["manifest_digest"], scope="SYNTHETIC_FIXTURE",
                        evidence=[], issued_at=datetime.now(timezone.utc), expires_at=None, sequence=a.sequence, key_id=a.key_id, signature="")
    out = json.dumps(approval.model_dump(mode="json"), indent=1, sort_keys=True)
    if a.out:
        Path(a.out).write_text(out + "\n")
    print(out)
    print(f"""
UNSIGNED. Nothing has been approved. This asks you to accept P21 (technical, synthetic-fixture scope) for:
  candidate digest : {b['candidate_digest']}   ({b['file_count']} files; a working-tree digest, NOT a Git commit; base {b['base_commit_sha'][:12]})
  manifest digest  : {b['manifest_digest']}
  criterion        : {b['criterion']}
Read docs/phase-reports/P21.md and docs/RISK_REGISTER.md (R-P21-01..26) first. Accepting P21 does not make CORE, FULL_RESEARCH or AI_ENABLED eligible.
To sign, on your machine, with a key stored outside this repository (chmod 600):
  backend/.venv312/bin/python tools/p21_owner_sign.py sign --payload <payload.json> --snapshot <snapshot dir> --key-file <path-to-your-key> --out <signed.json> --confirm {b['candidate_digest'][:8]}
The signature is only worth something if the verifier uses YOUR trust root, keyring pin and sequence floor (kept outside the repo; see docs/RELEASE_MANIFEST.md).""", file=sys.stderr)
    return 0


def _bindings_problems(approval, b) -> list[str]:
    return [name for name, ok in (
        ("gate", approval.gate_id == GATE), ("decision", approval.decision == "APPROVE"), ("role", approval.role == "OWNER"), ("tier", approval.tier == b["tier"]),
        ("scope", approval.scope == "SYNTHETIC_FIXTURE"), ("candidate_digest", approval.candidate_digest == b["candidate_digest"]),
        ("manifest_digest", approval.manifest_digest == b["manifest_digest"]), ("criterion_digest", approval.criterion_digest == b["criterion_digest"])) if not ok]


def cmd_sign(a) -> int:
    from app.release.approvals import sign
    from app.release.contracts import Approval
    approval = Approval.model_validate_json(Path(a.payload).read_text())
    if approval.signature:
        raise SystemExit("this payload is already signed")
    b = load_bindings(a.snapshot)
    problems = _bindings_problems(approval, b)
    if problems:
        raise SystemExit("REFUSING TO SIGN: the payload does not match the snapshot's verified bindings: " + ", ".join(problems))
    print(f"""You are about to sign, with YOUR key, this single decision:
  gate        : {approval.gate_id}   ({b['criterion']})
  decision    : {approval.decision} by {approval.approver_id} as {approval.role}, key {approval.key_id}, sequence {approval.sequence}, scope {approval.scope}
  issued/exp. : {approval.issued_at.isoformat()} / {approval.expires_at.isoformat() if approval.expires_at else 'no expiry'}
  candidate   : {approval.candidate_digest}
  manifest    : {approval.manifest_digest}
  criterion   : {approval.criterion_digest}
Before signing, confirm independently that these digests are the ones you reviewed (e.g. `release_gate.py verify-tree` on the snapshot).""", file=sys.stderr)
    if a.confirm != approval.candidate_digest[:8]:
        raise SystemExit(f"to proceed, repeat the command with --confirm {approval.candidate_digest[:8]}  (the first 8 hex characters of the candidate digest above)")
    signed = sign(approval, read_key(a.key_file))
    Path(a.out).write_text(json.dumps(signed.model_dump(mode="json"), indent=1, sort_keys=True) + "\n")
    os.chmod(a.out, 0o600)
    print(f"signed approval written to {a.out}; give it to the verifier together with your trust root. Signature {signed.signature[:16]}...")
    return 0


def cmd_check(a) -> int:
    from app.release.approvals import signature_ok
    from app.release.contracts import Approval
    b = load_bindings(a.snapshot)
    approval = Approval.model_validate_json(Path(a.signed).read_text())
    problems = _bindings_problems(approval, b) + ([] if signature_ok(approval, read_key(a.key_file)) else ["signature"])
    print(json.dumps({"ok": not problems, "problems": problems, "approver_id": approval.approver_id, "key_id": approval.key_id, "sequence": approval.sequence,
                      "issued_at": approval.issued_at.isoformat(), "expires_at": approval.expires_at.isoformat() if approval.expires_at else None}))
    return 1 if problems else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("payload"); p.add_argument("--snapshot", type=Path, required=True); p.add_argument("--approver-id", required=True)
    p.add_argument("--key-id", required=True); p.add_argument("--sequence", type=int, required=True); p.add_argument("--out")
    s = sub.add_parser("sign"); s.add_argument("--payload", required=True); s.add_argument("--snapshot", type=Path, required=True); s.add_argument("--key-file", type=Path, required=True)
    s.add_argument("--out", required=True); s.add_argument("--confirm", default="")
    c = sub.add_parser("check"); c.add_argument("--signed", required=True); c.add_argument("--snapshot", type=Path, required=True); c.add_argument("--key-file", type=Path, required=True)
    a = ap.parse_args()
    return {"payload": cmd_payload, "sign": cmd_sign, "check": cmd_check}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
