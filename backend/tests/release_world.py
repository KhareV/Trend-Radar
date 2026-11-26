"""Disposable release world: progress register, receipts, technical evidence, trust root, keys and signed approvals under a temp root."""
import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from app.release.approvals import sign
from app.release.canonical import digest, sha256_file
from app.release.contracts import (Approval, Approver, EvidenceRef, PhaseRecord, ReleaseManifest, TrustRoot, ValidationResult, WorktreeState)
from app.release.evaluator import gates_digest, load_gate_definitions

REAL = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)
CAND = hashlib.sha256(b"candidate").hexdigest()
KEYS = {"key-owner": b"o" * 32, "key-counsel": b"c" * 32, "key-licensor": b"l" * 32, "key-sec": b"s" * 32, "key-op": b"p" * 32, "key-dpo": b"d" * 32,
        "key-val": b"v" * 32, "key-a11y": b"a" * 32, "key-attacker": b"x" * 32}
PEOPLE = {  # approver_id -> (roles, key_id)
    "owner.jane": (["OWNER"], "key-owner"), "counsel.rao": (["COUNSEL"], "key-counsel"), "licensor.nse": (["LICENSOR"], "key-licensor"),
    "secofficer.li": (["SECURITY_OFFICER"], "key-sec"), "operator.sam": (["OPERATOR"], "key-op"), "dpo.mei": (["DPO"], "key-dpo"),
    "validator.kim": (["RESEARCH_VALIDATOR"], "key-val"), "a11y.ola": (["ACCESSIBILITY_AUDITOR"], "key-a11y")}
ROLE_PERSON = {"OWNER": "owner.jane", "COUNSEL": "counsel.rao", "LICENSOR": "licensor.nse", "SECURITY_OFFICER": "secofficer.li", "OPERATOR": "operator.sam",
               "DPO": "dpo.mei", "RESEARCH_VALIDATOR": "validator.kim", "ACCESSIBILITY_AUDITOR": "a11y.ola"}
PHASE_NAMES = [f"P{i:02d}" for i in range(0, 21)]


def trust_root():
    return TrustRoot(approvers=[Approver(approver_id=a, roles=r, key_id=k, key_sha256=hashlib.sha256(KEYS[k]).hexdigest(), gates=["CORE.", "FULL.", "AI."],
                                         valid_from=NOW - timedelta(days=100)) for a, (r, k) in PEOPLE.items()])


def make(tmp: Path, *, with_phase_receipts=True):
    tmp = Path(tmp)
    (tmp / "docs/phase-reports").mkdir(parents=True)
    rows, recs = [], {}
    for p in PHASE_NAMES:
        status = "OWNER_ACCEPTED (technical/synthetic-fixture scope)" + ("; BLOCKED_FOR_REAL_DATA" if p in ("P10", "P11", "P15") else "")
        rows.append(f"| {p} | name | x | — | {status} | YES; NO for public release | e | n |")
    rows.append("| P21 | Tiered release | P20 | — | NOT_STARTED | NO | — | n |")
    progress = tmp / "docs/IMPLEMENTATION_PROGRESS.md"
    progress.write_text("\n".join(rows) + "\n")
    row_hash = {p: hashlib.sha256(r.encode()).hexdigest() for p, r in zip(PHASE_NAMES, rows)}
    for p in PHASE_NAMES:
        rep = tmp / f"docs/phase-reports/{p}.md"; rep.write_text(f"# {p}\n")
        receipt = None
        if with_phase_receipts and p >= "P16":
            d = tmp / f"docs/phase-reports/{p}-evidence"; d.mkdir(exist_ok=True)
            f = d / "owner-acceptance-20261105.json"; f.write_text(json.dumps({"phase": p, "status": "OWNER_ACCEPTED"}))
            receipt = EvidenceRef(path=str(f.relative_to(tmp)), sha256=sha256_file(f))
        recs[p] = PhaseRecord(phase=p, receipt=receipt, report=EvidenceRef(path=str(rep.relative_to(tmp)), sha256=sha256_file(rep)), progress_row_sha256=row_hash[p])
    gates = load_gate_definitions(REAL / "release/gates.json")
    results = {}
    ev = tmp / "validation"; ev.mkdir()
    for g in gates:
        if g.kind != "TECHNICAL_EVIDENCE":
            continue
        f = ev / f"{g.gate_id}.json"
        body = {"gate_id": g.gate_id, "candidate_digest": CAND, "result": "PASS", **g.evidence_requires}
        f.write_text(json.dumps(body))
        results[g.gate_id] = ValidationResult(gate_id=g.gate_id, result="PASS", evidence=EvidenceRef(path=str(f.relative_to(tmp)), sha256=sha256_file(f)))
    manifest = ReleaseManifest(generated_by="assistant:claude-code", generated_at=NOW - timedelta(days=1), base_commit_sha="a" * 40,
                               worktree=WorktreeState(dirty=True, tracked_modified=3, untracked=9, deleted=0), source_tree_digest=CAND, source_file_count=12,
                               candidate_id="WORKTREE-" + CAND[:16], declared_tier="CORE", phase_acceptance=recs,
                               feature_flags={"AI_ENABLED": "false", "DISABLE_SCHEDULER": "1", "AUTO_SCAN_ON_STARTUP": "false"}, method_version={"legacy_v1_scoring": "x"},
                               api_schema_hash="b" * 64, validation_results=results, trust_root_sha256=trust_root().digest(), gates_sha256=gates_digest(gates)).sealed()
    ledger = tmp / "approval-evidence.pdf"; ledger.write_bytes(b"signed legal opinion placeholder bytes")
    return SimpleNamespace(root=tmp, manifest=manifest, gates=gates, trust=trust_root(), pin=trust_root().digest(), keyring=dict(KEYS),
                           evidence=EvidenceRef(path="approval-evidence.pdf", sha256=sha256_file(ledger)), progress=progress)


def approve(w, gate_id, *, role=None, person=None, key_id=None, decision="APPROVE", scope="REAL", sequence=1, expires=True, candidate=None,
            evidence=None, issued=None, forge=False, key=None, tier=None, criterion=None, approval_id=None, manifest="auto"):
    g = next(x for x in w.gates if x.gate_id == gate_id)
    role = role or g.required_roles[0]
    person = person or ROLE_PERSON[role]
    key_id = key_id or PEOPLE.get(person, (None, "key-attacker"))[1]
    a = Approval(approval_id=approval_id or "ap-" + hashlib.sha256(f"{gate_id}|{role}|{person}|{sequence}|{decision}|{scope}|{key_id}|{expires}|{candidate}".encode()).hexdigest()[:20], gate_id=gate_id, tier=tier or g.tier, decision=decision, approver_id=person, role=role,
                 candidate_digest=candidate or w.manifest.source_tree_digest, criterion_digest=criterion or g.criterion_digest(),
                 manifest_digest=(w.manifest.manifest_digest if g.bind_manifest else None) if manifest == "auto" else manifest, scope=scope,
                 evidence=[w.evidence] if evidence is None else evidence, issued_at=issued or NOW - timedelta(days=2),
                 expires_at=(NOW + timedelta(days=90)) if expires is True else expires or None, sequence=sequence, key_id=key_id)
    signed = sign(a, key or w.keyring.get(key_id, b"k" * 32))
    if forge:
        signed = signed.model_copy(update={"signature": ("0" if signed.signature[0] != "0" else "1") + signed.signature[1:]})
    return signed


def approve_all(w, tiers=("CORE", "FULL_RESEARCH", "AI_ENABLED")):
    out = []
    for g in w.gates:
        if g.kind == "EXTERNAL_APPROVAL" and g.tier in tiers:
            out += [approve(w, g.gate_id, role=r) for r in g.required_roles]
    return out
