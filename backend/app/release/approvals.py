"""Verification of signed external approvals. This module can verify and (for external signers/tests) sign; the evaluator never signs.

Trust boundary (recorded, not hidden): HMAC keys are symmetric, so whoever can verify can also forge. The keyring, the trust-root pin and the sequence
floors must therefore live OUTSIDE the worktree under the owner's control, and the evaluation must be run from a copy of this code the owner trusts;
absent the pin, nothing is approved."""
import hashlib
import hmac
from datetime import datetime, timedelta
from pathlib import Path
from app.release.canonical import canonical_bytes
from app.release.contracts import Approval, GateDefinition, SEVERITY, TrustRoot

SIGNATURE_FAULTS = {"BAD_SIGNATURE", "UNTRUSTED_SIGNER", "KEY_FINGERPRINT_MISMATCH", "ROLE_NOT_GRANTED", "GATE_NOT_GRANTED", "SELF_APPROVAL", "APPROVER_NOT_VALID", "KEY_UNAVAILABLE"}
MAX_VALIDITY = timedelta(days=400)     # an approval older than a business year is a new decision, not a renewal by silence


def sign(approval: Approval, key: bytes) -> Approval:
    return approval.model_copy(update={"signature": hmac.new(key, canonical_bytes(approval.signing_body()), hashlib.sha256).hexdigest()})


def signature_ok(approval: Approval, key: bytes) -> bool:
    expect = hmac.new(key, canonical_bytes(approval.signing_body()), hashlib.sha256).hexdigest().encode()
    return hmac.compare_digest(expect, (approval.signature or "").encode("utf-8", "replace"))      # bytes: a non-ASCII signature is a mismatch, not a crash


def read_verified(root: Path, ref) -> tuple[bytes | None, str | None]:
    """Read an evidence file ONCE inside the root and check its hash on the very bytes returned (no hash-then-read race)."""
    base = Path(root).resolve()
    path = (base / ref.path).resolve()
    if not path.is_relative_to(base):
        return None, "EVIDENCE_OUTSIDE_ROOT"
    if not path.is_file():
        return None, "EVIDENCE_MISSING"
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != ref.sha256:
        return None, "EVIDENCE_TAMPERED"
    return data, None


def check_evidence(root: Path, refs) -> list[str]:
    return [fault for ref in refs for _, fault in [read_verified(root, ref)] if fault]


def floor_value(v) -> int:
    """An owner-held floor counts only as a real integer of at least 1: a bool, string, float or 0 protects nothing."""
    return v if type(v) is int and v >= 1 else 0


def _role(gate, role, approvals, trust_root, keyring, candidate_digest, manifest_digest, generated_by, root, now, floor=0):
    reasons, valid = [], []
    crit = gate.criterion_digest()
    for a in approvals:
        if a.gate_id != gate.gate_id or a.role != role:
            continue
        key = keyring.get(a.key_id)
        approver = next((p for p in trust_root.approvers if p.approver_id == a.approver_id), None)
        fault = (
            "WRONG_TIER" if a.tier != gate.tier else
            "CRITERION_CHANGED" if a.criterion_digest != crit else
            "STALE_CANDIDATE" if a.candidate_digest != candidate_digest else
            "STALE_MANIFEST" if gate.bind_manifest and a.manifest_digest != manifest_digest else
            "KEY_UNAVAILABLE" if key is None else
            "BAD_SIGNATURE" if not signature_ok(a, key) else
            "UNTRUSTED_SIGNER" if approver is None or approver.key_id != a.key_id else
            "KEY_FINGERPRINT_MISMATCH" if hashlib.sha256(key).hexdigest() != approver.key_sha256 else
            "ROLE_NOT_GRANTED" if a.role not in approver.roles else
            "GATE_NOT_GRANTED" if not approver.grants(gate.gate_id) else
            # a withdrawal (REVOKE/REJECT) from a trusted signer is honoured even after that signer's own window closed
            "APPROVER_NOT_VALID" if a.decision == "APPROVE" and (a.issued_at < approver.valid_from or (approver.valid_until and a.issued_at >= approver.valid_until)) else
            "SELF_APPROVAL" if a.approver_id.lower() == generated_by.lower() else None)
        if fault:
            reasons.append(f"{role}:IGNORED_{fault}")
        else:
            valid.append(a)
    if floor and (not valid or max(a.sequence for a in valid) < floor):
        # The owner holds the highest decision sequence ever issued for this gate and role. A shorter history means the approval store was rolled back
        # (for example to before a REVOKE); a revoked permission must never come back through a restore.
        return "INVALID", reasons + [f"{role}:ROLLBACK_DETECTED"], None, None, [], None
    if not valid:
        faulty = any(r.split("IGNORED_")[1] in SIGNATURE_FAULTS for r in reasons)
        return ("INVALID" if faulty else "UNKNOWN"), reasons or [f"{role}:NO_APPROVAL"], None, None, [], None
    top = max(a.sequence for a in valid)
    latest = [a for a in valid if a.sequence == top]
    if len({canonical_bytes(a.signing_body()) for a in latest}) > 1:
        return "INVALID", reasons + [f"{role}:SEQUENCE_CONFLICT"], None, None, [], None
    a = latest[0]
    if a.decision == "REVOKE":
        return "REVOKED", reasons + [f"{role}:REVOKED_BY_{a.approver_id}"], a.approver_id, None, [], a.key_id
    if a.decision == "REJECT":
        return "BLOCKED", reasons + [f"{role}:REJECTED_BY_{a.approver_id}"], a.approver_id, None, [], a.key_id
    if a.issued_at > now:
        return "INVALID", reasons + [f"{role}:FUTURE_DATED"], a.approver_id, None, [], a.key_id
    faults = check_evidence(root, a.evidence) if a.evidence else ["NO_EVIDENCE"]
    if faults:
        return "INVALID", reasons + [f"{role}:{f}" for f in faults], a.approver_id, None, [], a.key_id
    links = [f"{e.path}@{e.sha256[:12]}" for e in a.evidence]
    if a.scope == "SYNTHETIC_FIXTURE" or all(e.synthetic for e in a.evidence):
        return "FIXTURE_ONLY", reasons + [f"{role}:FIXTURE_EVIDENCE_ONLY"], a.approver_id, a.expires_at, links, a.key_id
    if gate.expiry_required and a.expires_at is None:
        return "INVALID", reasons + [f"{role}:EXPIRY_REQUIRED"], a.approver_id, None, links, a.key_id
    if a.expires_at is not None and a.expires_at - a.issued_at > MAX_VALIDITY:
        return "INVALID", reasons + [f"{role}:EXPIRY_TOO_LONG"], a.approver_id, a.expires_at, links, a.key_id
    if a.expires_at is not None and a.expires_at <= now:
        return "EXPIRED", reasons + [f"{role}:EXPIRED"], a.approver_id, a.expires_at, links, a.key_id
    return "APPROVED", reasons, a.approver_id, a.expires_at, links, a.key_id


def evaluate_external(gate: GateDefinition, approvals: list[Approval], trust_root: TrustRoot, keyring: dict[str, bytes],
                      trust_root_pin: str | None, candidate_digest: str, manifest_digest: str, generated_by: str, root: Path, now: datetime,
                      sequence_floors: dict[str, int] | None = None):
    """-> (status, reasons, approver, expiry, evidence_links). Every role named by the gate must independently approve, by DIFFERENT people with different keys."""
    if trust_root_pin is None:
        return "UNKNOWN", ["TRUST_ROOT_UNPINNED"], None, None, []
    if trust_root_pin != trust_root.digest():
        return "INVALID", ["TRUST_ROOT_PIN_MISMATCH"], None, None, []
    floors = sequence_floors or {}
    results = [_role(gate, r, approvals, trust_root, keyring, candidate_digest, manifest_digest, generated_by, root, now,
                     max(floor_value(floors.get(f"{gate.gate_id}:{r}")), floor_value(floors.get(gate.gate_id)))) for r in gate.required_roles]
    worst = min(results, key=lambda r: SEVERITY.index(r[0]))
    status, reasons = worst[0], [x for r in results for x in r[1]]
    if status == "APPROVED":
        people = [r[2] for r in results]
        keys = [hashlib.sha256(keyring[r[5]]).hexdigest() if r[5] in keyring else str(r[5]) for r in results]       # KEY MATERIAL, not the label: two ids sharing one secret are one key
        if len({p.lower() for p in people}) != len(people) or len(set(keys)) != len(keys):
            status, reasons = "INVALID", reasons + ["ROLE_SEPARATION_VIOLATION"]      # one person (or one key) cannot satisfy two roles of the same gate
    approvers = ",".join(sorted({r[2] for r in results if r[2]})) or None
    expiries = [r[3] for r in results if r[3]]
    return status, reasons, approvers, (min(expiries) if expiries else None), [x for r in results for x in r[4]]
