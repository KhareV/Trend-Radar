"""Deterministic release-gate evaluation. Pure function of (root files, manifest, gate definitions, approvals, trust root, keyring, pin, floors, now).

Invariants: only external signed approvals can satisfy an external gate; a technical result can never become APPROVED; a gate's status never improves because
another gate passed; an altered manifest, drifted candidate, changed gate catalogue or tier escalation fails closed. The evaluation records which anchors it
was run with: a result produced with caller-supplied anchors proves nothing about the OWNER's anchors (see docs/RELEASE_MANIFEST.md section 3)."""
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Literal
from app.release.approvals import evaluate_external, floor_value, read_verified
from app.release.canonical import digest
from app.release.contracts import (Approval, GateDefinition, PASSING, ReleaseGate, ReleaseManifest, Strict, Tier, TrustRoot)

TIER_REQUIRES = {"CORE": [], "FULL_RESEARCH": ["CORE"], "AI_ENABLED": ["CORE"]}
TIER_RANK = {"CORE": 1, "FULL_RESEARCH": 2, "AI_ENABLED": 3}
ACCEPTED = re.compile(r"^(OWNER_)?ACCEPTED\b")

REQUIRED_GATES = {  # (tier, kind, roles, bind_manifest, phase, criterion_digest) for EVERY gate: removing, retyping, re-wording or weakening a gate in release/gates.json is an integrity failure
    'CORE.PHASE.P00': ('CORE', 'PHASE_ACCEPTANCE', (), False, 'P00', '41fa8005926d3e107244e95b345e706a3c075d1b6830e23e2a3577c9c29d7061'),
    'CORE.PHASE.P01': ('CORE', 'PHASE_ACCEPTANCE', (), False, 'P01', '616a976c3320a0d557970cbc75e014a9e484806b9d31c5098f6a457319c8eb78'),
    'CORE.PHASE.P02': ('CORE', 'PHASE_ACCEPTANCE', (), False, 'P02', 'a5958087b65fd049af6e2e9c18b10415a6dcbd79bae6e9cc5f49f0bce6b8caa4'),
    'CORE.PHASE.P03': ('CORE', 'PHASE_ACCEPTANCE', (), False, 'P03', 'd19f8064faf65465a80fdc8583b5118f0c0d54f6a223027a2b404142acee4604'),
    'CORE.PHASE.P04': ('CORE', 'PHASE_ACCEPTANCE', (), False, 'P04', '9ed19a24ef96b211b175551bfbf53950d641cbadbfa6308299bec77c052c87f7'),
    'CORE.PHASE.P05': ('CORE', 'PHASE_ACCEPTANCE', (), False, 'P05', '673a4dbea5f03b8ab7b0c4e2c17c9f7825aba564b9ffbbef6ee238dd75eb6eee'),
    'CORE.PHASE.P06': ('CORE', 'PHASE_ACCEPTANCE', (), False, 'P06', '13786ffed1c98f53ee9e3952a5461c96d7b70f39e4f1f562cd323f8793de8579'),
    'CORE.PHASE.P07': ('CORE', 'PHASE_ACCEPTANCE', (), False, 'P07', '1535b55a1e3a01d8b17d7154dd10f812118053d2330f5aebf88a68de1edea2e2'),
    'CORE.PHASE.P08': ('CORE', 'PHASE_ACCEPTANCE', (), False, 'P08', '8c001958ff1d4c781c9c4973d380f8c8500e0b5df338076d17fe9d1dd9a1aa09'),
    'CORE.PHASE.P09': ('CORE', 'PHASE_ACCEPTANCE', (), False, 'P09', 'e83db793070b4f1bc28a1cce5a2ea3d2ee1e68c54805005c4a6137d57461f4de'),
    'CORE.PHASE.P10': ('CORE', 'PHASE_ACCEPTANCE', (), False, 'P10', 'b1d7030fbe26f887ccd65aa3a4e36fa4c9d59ceccc9e2845e130569df88b222e'),
    'CORE.PHASE.P11': ('CORE', 'PHASE_ACCEPTANCE', (), False, 'P11', 'd195ac0e06a1944dfb1cb14a38dde362abfe3a3cb3ef502aaf0523dd13cd82ff'),
    'CORE.PHASE.P12': ('CORE', 'PHASE_ACCEPTANCE', (), False, 'P12', 'b7a0be37795626abe552f69c88058d55ef48d5e7bc27e77d8d650a4a4c165d06'),
    'CORE.PHASE.P13': ('CORE', 'PHASE_ACCEPTANCE', (), False, 'P13', '6493c8d1c344fe4496f9c975f80fc349b1639211a098cca31c1f8f9fa8dfdc6a'),
    'CORE.PHASE.P14': ('CORE', 'PHASE_ACCEPTANCE', (), False, 'P14', 'bc2c1f87a1a225e8d6c5d2e02d00e2cc521e99d1022d57f650a4208d816f5ba3'),
    'CORE.PHASE.P20': ('CORE', 'PHASE_ACCEPTANCE', (), False, 'P20', 'cd96bdcd07c051931974651c545f3bd00e518da05f9f60585b949bfb94e196c0'),
    'FULL.PHASE.P15': ('FULL_RESEARCH', 'PHASE_ACCEPTANCE', (), False, 'P15', '9c1308a59d6cef8d306c5c70569be214102383f069042fb45aeb3a00be8fa006'),
    'FULL.PHASE.P16': ('FULL_RESEARCH', 'PHASE_ACCEPTANCE', (), False, 'P16', '229a6366f36e11aa24a56cd3a565d5f91ed788854fce6bfc771fe35ca3a6593f'),
    'FULL.PHASE.P17': ('FULL_RESEARCH', 'PHASE_ACCEPTANCE', (), False, 'P17', '88b95c9ae2615f1a82e9f0b4ecaf21bc57d14944cee6a9c22f5cd9d7dce0358f'),
    'FULL.PHASE.P18': ('FULL_RESEARCH', 'PHASE_ACCEPTANCE', (), False, 'P18', 'fd188f843acdeb0ba252cb74fa7288e0b02f5f0f6d0fb668cf4fc44eb915fab9'),
    'AI.PHASE.P19': ('AI_ENABLED', 'PHASE_ACCEPTANCE', (), False, 'P19', '44ce7b55077991bdc09f8f85daee82bbcae6c188ca4814ef5a26ae0aa3aa3890'),
    'CORE.PHASE.P21': ('CORE', 'EXTERNAL_APPROVAL', ('OWNER',), True, None, '7aca465a5952f0805c0d108a4669e9f45e46a19e14a19f6d20550ea99fc734d4'),
    'CORE.RATIFY.EARLY_PHASES': ('CORE', 'EXTERNAL_APPROVAL', ('OWNER',), True, None, '5a14e70d7a2e5e59fb469903d3b68b867ed9c42328720e037f0508d8c5c724ce'),
    'CORE.TECH.CANDIDATE_IDENTITY': ('CORE', 'TECHNICAL_EVIDENCE', (), False, None, '5be4e8864b7bafbc99b226642454f02070c5faeb67da442c2b7de6a8975eb67d'),
    'CORE.TECH.BACKEND_SUITE': ('CORE', 'TECHNICAL_EVIDENCE', (), False, None, 'a839df614d5a0ee7291e2a63b6556133aeaa1ea1f3688607e9bcbbebf6df4dfe'),
    'CORE.TECH.FRONTEND_GATES': ('CORE', 'TECHNICAL_EVIDENCE', (), False, None, '45c68736e8f07bea4696dc9483532075deea584830eac5b08619afadc6c1d029'),
    'CORE.TECH.BROWSER_MATRIX': ('CORE', 'TECHNICAL_EVIDENCE', (), False, None, '1c21bb8f86885a3f5734bcfe3218404073a9476c9d7f6e6e71d0d99cf2e1782d'),
    'CORE.TECH.USER_JOURNEYS': ('CORE', 'TECHNICAL_EVIDENCE', (), False, None, 'f8cfc7ac9f6202d377e6f0365b40455c4820254351d308f9a071dcdb0d6fb007'),
    'CORE.TECH.SCIENTIFIC_INTEGRITY': ('CORE', 'TECHNICAL_EVIDENCE', (), False, None, '5347db9d39660214050320ebe96a7cdfd6939a51c135cfd8ee3eab92d683e135'),
    'CORE.TECH.RELEASE_DRILLS': ('CORE', 'TECHNICAL_EVIDENCE', (), False, None, 'f860c756d927528aacac4c7cab90a62a5df1c1e4c41e621d4498358b20ae00f0'),
    'CORE.TECH.DEPENDENCY_AUDIT': ('CORE', 'TECHNICAL_EVIDENCE', (), False, None, '7057777137cce98f778f4c62ba6170db60204703b2156a60152d9d91a6de0320'),
    'CORE.TECH.INDEPENDENT_REVIEW': ('CORE', 'TECHNICAL_EVIDENCE', (), False, None, '971074cbc4a535cd243cd9d4fb41e2c79fd9eb26cf6343e325ad280b698b317e'),
    'CORE.TECH.HOSTED_CI': ('CORE', 'EXTERNAL_APPROVAL', ('OPERATOR',), False, None, '8ff7488d09fc351aff1277c72e49e9397c18b1d4310d0f89a697d347b29ba0d2'),
    'CORE.RIGHTS.REAL_SOURCE_LICENSES': ('CORE', 'EXTERNAL_APPROVAL', ('LICENSOR',), False, None, '174211d9f460911b18a84af33b07c895d4fca6c4eec720fdf58e7ecdc4efebf3'),
    'CORE.SECURITY.AUTH_TENANCY': ('CORE', 'EXTERNAL_APPROVAL', ('SECURITY_OFFICER',), False, None, '706eb7f4765156527313719f556afe073dfe77a37a8d2190f7e4b228b616dba8'),
    'CORE.LEGAL.REGULATORY_CLASSIFICATION': ('CORE', 'EXTERNAL_APPROVAL', ('COUNSEL',), False, None, 'b21723e27a533251ed0a8b32ebdc4abb28f537be8a017d89bd4bf9cb7fcccd33'),
    'CORE.PRIVACY.DPDP_ASSESSMENT': ('CORE', 'EXTERNAL_APPROVAL', ('COUNSEL', 'DPO'), False, None, 'dbb06793e535f75f3b85dd14a21a8d2350555c2e5d558609e18dc4767b7a76e4'),
    'CORE.OPS.DEPLOYMENT_APPROVAL': ('CORE', 'EXTERNAL_APPROVAL', ('OWNER', 'OPERATOR'), True, None, 'ca9732da176bf50324cbb98d8ec5a15ba807eec1f8800ad2d5df1240d7d8dea1'),
    'CORE.HUMAN.USER_VALIDATION': ('CORE', 'EXTERNAL_APPROVAL', ('RESEARCH_VALIDATOR',), False, None, 'd8434ae5b6ead5bc893f1d6ee1e05de481cfb11e554b5c8453bde65604e7bb43'),
    'CORE.HUMAN.ASSISTIVE_TECH': ('CORE', 'EXTERNAL_APPROVAL', ('ACCESSIBILITY_AUDITOR',), False, None, 'e2ca9438c1ad9605e5a1823627fa14f366f2b4bc024426ad463123370f72fc6e'),
    'FULL.RIGHTS.HISTORICAL_LICENSE': ('FULL_RESEARCH', 'EXTERNAL_APPROVAL', ('LICENSOR',), False, None, '3de65ce0f8cc16849a9831c857a794ad90a3c0a3c0b90e49397d80c85c9cd5e2'),
    'FULL.RESEARCH.EMPIRICAL_VALIDATION': ('FULL_RESEARCH', 'EXTERNAL_APPROVAL', ('RESEARCH_VALIDATOR',), False, None, 'd79b44740a512f640f471d59d6c1d405596bcdc3ac91e4516dd635650e958940'),
    'FULL.LEGAL.RESEARCH_CLAIMS': ('FULL_RESEARCH', 'EXTERNAL_APPROVAL', ('COUNSEL',), False, None, 'f176b683ace3bcdd2fa89a59f73d66037fff43b59516a4961f122c26ce829a7c'),
    'FULL.TECH.RESEARCH_REGRESSIONS': ('FULL_RESEARCH', 'TECHNICAL_EVIDENCE', (), False, None, '8797ef8ba055532a66ac8d79d8ab1ced5bd4acbe8bab5e0a7eba3e99a1dbcf93'),
    'AI.RIGHTS.THIRD_PARTY_PROCESSING': ('AI_ENABLED', 'EXTERNAL_APPROVAL', ('LICENSOR',), False, None, '03ac1a8697ab9aa16a36efe307bc1c8f20f25772a63109754458efd68ddb9868'),
    'AI.PROVIDER.APPROVAL': ('AI_ENABLED', 'EXTERNAL_APPROVAL', ('OWNER', 'SECURITY_OFFICER'), False, None, '0aa077f6ab81c90a7e91733b175f91e709f6d31e059ab52d84519cd4a109a63d'),
    'AI.PRIVACY.REVIEW': ('AI_ENABLED', 'EXTERNAL_APPROVAL', ('DPO', 'COUNSEL'), False, None, 'a8c36b86ab3823d5de563b7242aec56834252c3d6b8308b4738ef7574d772bc6'),
    'AI.BUDGET.APPROVAL': ('AI_ENABLED', 'EXTERNAL_APPROVAL', ('OWNER',), False, None, '54280663caa0a1b6159276d8b2a4591821b7aa293c282d8adffd14b56949a449'),
    'AI.TECH.NO_AI_AND_BUDGET_OFF': ('AI_ENABLED', 'TECHNICAL_EVIDENCE', (), False, None, 'd91330ecc328ed0c2ddb974b5d457855e9a10b304cbca1093ce3d309d2f28bbb'),
}

# ---- flag model: ONE registry, parsed exactly as the application parses them (config.py / ops/config.py / ai/policy.py), conservative where the front end is looser ----
AI_FLAGS = {"AI_ENABLED", "NEXT_PUBLIC_TR_V2_ASSISTANT", "TR_ASSISTANT_FIXTURE_MODE", "TR_ASSISTANT_PROVIDER", "TR_ASSISTANT_OPTIONAL", "TR_ASSISTANT_FIXTURE_WORKSPACE", "TR_CONTEXT_LLM_EXTRACTION"}
RESEARCH_FLAGS = {"NEXT_PUBLIC_TR_V2_REPLAY", "NEXT_PUBLIC_TR_V2_LAB", "NEXT_PUBLIC_TR_V2_EVENT_STUDIES", "NEXT_PUBLIC_TR_V2_CANDIDATES", "TR_REPLAY_FIXTURE_MODE", "TR_LAB_FIXTURE_MODE",
                  "TR_EVENT_STUDIES_FIXTURE_MODE", "TR_P18_OPTIONAL_FIXTURE_MODE", "TR_CANDIDATE_MODELS_FIXTURE_MODE"}
CORE_FLAGS = {"NEXT_PUBLIC_TR_V2_ENABLED", "NEXT_PUBLIC_TR_V2_EVIDENCE", "NEXT_PUBLIC_TR_V2_CONTEXT", "NEXT_PUBLIC_TR_V2_KNOWLEDGE", "NEXT_PUBLIC_TR_V2_RESEARCH", "NEXT_PUBLIC_TR_V2_RELATIONSHIPS",
              "NEXT_PUBLIC_TR_V2_MONITOR", "NEXT_PUBLIC_TR_V2_OPS", "TR_CANDIDATE_MODELS_KILL"}
SCAN_FLAGS = {"AUTO_SCAN_ON_STARTUP", "DISABLE_SCHEDULER", "TR_LEGACY_SCAN_ENABLED"}
DELIVERY_FLAGS = {"TR_MONITOR_DELIVERY_ENABLED"}
FIXTURE_RE = re.compile(r"FIXTURE")
PATHLIKE_RE = re.compile(r"(_PATH|_ROOT|_DIR|_ORIGINS|_CAPABILITY|_REQUESTS_PER_MINUTE)$")          # storage locations and secrets-by-name only; URLs/hosts/ports are unknown flags
TRUE_APP = {"1", "true", "yes"}


def _is_set(flags, key):
    return str(flags.get(key, "")).strip() != ""


def parse_scheduler_disabled(flags) -> bool:
    """app/config.py: DISABLE_SCHEDULER defaults to '1' and is compared WITHOUT stripping; ' 1' therefore leaves the scheduler ENABLED."""
    return str(flags.get("DISABLE_SCHEDULER", "1")).lower() in TRUE_APP


def parse_auto_scan(flags) -> bool:
    return str(flags.get("AUTO_SCAN_ON_STARTUP", "false")).lower() in TRUE_APP


def parse_ai_enabled(flags) -> bool:
    return str(flags.get("AI_ENABLED", "false")).strip().lower() in TRUE_APP


def _on(flags, key) -> bool:
    """Conservative: any non-empty value other than an explicit 0/false/no/off counts as ON (a stricter tier is the safe error)."""
    if key == "AI_ENABLED":
        return parse_ai_enabled(flags)
    return str(flags.get(key, "")).strip().lower() not in ("", "0", "false", "no", "off")


class Observed(Strict):
    """What the caller measured about the live worktree; compared with what the manifest claims."""
    source_tree_digest: str
    base_commit_sha: str
    dirty: bool


class TierResult(Strict):
    tier: Tier
    eligible: bool
    gates_total: int
    gates_passing: int
    blockers: list[str]
    required_tiers_ineligible: list[str] = []


class Anchors(Strict):
    """The anchors this evaluation was run with. A caller can supply any of them; only the owner's are meaningful."""
    trust_root_sha256: str | None
    trust_root_pin_supplied: bool
    keyring_key_ids: list[str]
    sequence_floor_entries: int
    manifest_digest: str
    gates_sha256: str
    now_supplied_by_caller: bool
    observed: bool = False
    tree_root: str | None = None
    code_root: str | None = None
    trust_root_in_worktree: bool = False
    pin_source: str | None = None
    note: str = "CALLER_SUPPLIED_ANCHORS: this result is evidence only when produced by the owner on owner-held anchors from a trusted copy of this code"


class Evaluation(Strict):
    schema_version: Literal["P21_V1"] = "P21_V1"
    evaluated_at: datetime
    candidate_id: str
    manifest_digest: str
    integrity: list[str]
    warnings: list[str] = []
    quarantined: list[str] = []
    anchors: Anchors
    gates: list[ReleaseGate]
    tiers: dict[str, TierResult]


def load_gate_definitions(path: Path) -> list[GateDefinition]:
    raw = json.loads(Path(path).read_text())
    gates = [GateDefinition.model_validate(g) for g in raw["gates"]]
    ids = [g.gate_id for g in gates]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate gate ids")
    return gates


def gates_digest(gates: list[GateDefinition]) -> str:
    return digest(sorted((g.model_dump(mode="json") for g in gates), key=lambda d: d["gate_id"]))


def catalogue_problems(gates: list[GateDefinition]) -> list[str]:
    """The catalogue must be EXACTLY the one compiled into this code: nothing removed, retyped, re-tiered, de-roled or un-bound."""
    got = {g.gate_id: (g.tier, g.kind, tuple(g.required_roles), g.bind_manifest, g.phase, g.criterion_digest()) for g in gates}
    problems = [f"GATE_MISSING:{k}" for k in REQUIRED_GATES if k not in got]
    problems += [f"GATE_UNKNOWN:{k}" for k in got if k not in REQUIRED_GATES]
    problems += [f"GATE_ALTERED:{k}" for k in REQUIRED_GATES if k in got and got[k] != REQUIRED_GATES[k]]
    return problems


def parse_progress(text: str) -> dict[str, dict[str, str]]:
    rows = {}
    for line in text.splitlines():
        cells = [c.strip() for c in line.split("|")]
        if len(cells) > 7 and re.fullmatch(r"P\d\d", cells[1]):
            if cells[1] in rows:
                rows[cells[1]]["duplicate"] = "1"           # an injected second row never silently wins or loses
            else:
                rows[cells[1]] = {"status": cells[5], "owner": cells[6], "sha256": hashlib.sha256(line.encode()).hexdigest()}
    return rows


def _gate(d: GateDefinition, status, reasons, *, links=(), approver=None, expiry=None, limitations=()):
    return ReleaseGate(gate_id=d.gate_id, tier=d.tier, kind=d.kind, criterion=d.criterion, status=status, passes=status in PASSING[d.kind],
                       evidence_link=list(links), approver=approver, expiry=expiry, reasons=list(reasons)[:24], limitations=list(limitations)[:12],
                       blocker=d.blocker if status not in PASSING[d.kind] else "")


def _phase(d, manifest, root, progress):
    rec = manifest.phase_acceptance.get(d.phase)
    if rec is None:
        return _gate(d, "UNKNOWN", ["NO_PHASE_RECORD"])
    row = progress.get(d.phase)
    if row is None:
        return _gate(d, "UNKNOWN", ["PROGRESS_ROW_MISSING"])
    if row.get("duplicate"):
        return _gate(d, "INVALID", ["DUPLICATE_PROGRESS_ROW"])
    status = row["status"]
    if row["sha256"] != rec.progress_row_sha256 and not status.startswith("NOT_STARTED"):
        return _gate(d, "INVALID", ["PROGRESS_ROW_ALTERED_AFTER_FREEZE"])
    if status.startswith("NOT_STARTED"):
        return _gate(d, "NOT_RUN", ["PHASE_NOT_STARTED"])
    if not ACCEPTED.match(status):
        return _gate(d, "BLOCKED", ["PHASE_NOT_ACCEPTED:" + status.split(" ")[0].strip(",;(")[:40]])
    lim = [x for x, hit in (("SYNTHETIC_SCOPE_ONLY", re.search(r"SYNTHETIC|FIXTURE", status, re.I)), ("BLOCKED_FOR_REAL_DATA", "BLOCKED_FOR_REAL_DATA" in status),
                            ("NOT_PUBLIC_RELEASE", re.match(r"NO\b", row["owner"]) or re.search(r"\bNO for (public|production)", row["owner"], re.I))) if hit]
    receipt_bytes = None
    for ref in (r for r in (rec.receipt, rec.report) if r):
        data, fault = read_verified(root, ref)
        if fault:
            return _gate(d, "INVALID", [fault], limitations=lim)
        if ref is rec.receipt:
            receipt_bytes = data
    reasons, links = [], [f"{r.path}@{r.sha256[:12]}" for r in (rec.receipt, rec.report) if r]
    if rec.receipt:
        try:
            data = json.loads(receipt_bytes)
        except ValueError:
            return _gate(d, "INVALID", ["RECEIPT_NOT_JSON"], limitations=lim)
        if not isinstance(data, dict):
            return _gate(d, "INVALID", ["RECEIPT_NOT_AN_OBJECT"], limitations=lim)
        # a receipt belongs to a phase by LOCATION (it must sit in <phase>-evidence/), and by content when it names a phase
        if f"/{d.phase}-evidence/" not in "/" + rec.receipt.path or data.get("status") != "OWNER_ACCEPTED" or data.get("phase", d.phase) != d.phase:
            return _gate(d, "INVALID", ["RECEIPT_CONTENT_MISMATCH"], limitations=lim)
    else:
        reasons.append("NO_MACHINE_CHECKABLE_RECEIPT")
    return _gate(d, "VERIFIED_TECHNICAL", reasons, links=links, limitations=lim)


def _technical(d, manifest, root):
    vr = manifest.validation_results.get(d.gate_id)
    if vr is None:
        return _gate(d, "UNKNOWN", ["NO_VALIDATION_RESULT"])
    if vr.result == "NOT_RUN":
        return _gate(d, "NOT_RUN", ["NOT_RUN"])
    if vr.result == "FAIL":
        return _gate(d, "BLOCKED", ["RESULT_FAIL"])
    if vr.evidence is None:
        return _gate(d, "INVALID", ["PASS_WITHOUT_EVIDENCE"])
    raw, fault = read_verified(root, vr.evidence)         # one read, hashed on the same bytes
    if fault:
        return _gate(d, "INVALID", [fault])
    try:
        data = json.loads(raw)
    except ValueError:
        return _gate(d, "INVALID", ["EVIDENCE_NOT_JSON"])
    if not isinstance(data, dict) or data.get("gate_id") != d.gate_id:
        return _gate(d, "INVALID", ["EVIDENCE_FOR_ANOTHER_GATE"])
    if data.get("candidate_digest") != manifest.source_tree_digest:
        return _gate(d, "INVALID", ["EVIDENCE_BOUND_TO_DIFFERENT_CANDIDATE"], links=[vr.evidence.path])
    if data.get("result") != "PASS":
        return _gate(d, "BLOCKED", ["EVIDENCE_RESULT_NOT_PASS"], links=[vr.evidence.path])
    for k, v in d.evidence_requires.items():
        if type(data.get(k)) is not type(v) or data.get(k) != v:       # strict type: 1 is not True
            return _gate(d, "NOT_RUN", [f"EVIDENCE_REQUIREMENT_UNMET:{k}"], links=[vr.evidence.path])
    return _gate(d, "VERIFIED_TECHNICAL", [], links=[f"{vr.evidence.path}@{vr.evidence.sha256[:12]}"])


RELEASE_TOOL_PREFIX = "TR_RELEASE_"                 # the release tool's own anchors (pin, floors, root) are operator inputs, not application flags


def evaluate(*, root: Path, manifest: ReleaseManifest, gates: list[GateDefinition], approvals: list[Approval] | None = None,
             trust_root: TrustRoot | None = None, keyring: dict[str, bytes] | None = None, trust_root_pin: str | None = None,
             now: datetime, observed: Observed | None = None, sequence_floors: dict[str, int] | None = None,
             now_overridden: bool = False, quarantined: list[str] | None = None, observed_required: bool = False, provenance: dict | None = None) -> Evaluation:
    root = Path(root)
    integrity, warnings = [], []
    if manifest.manifest_digest != manifest.compute_digest():
        integrity.append("MANIFEST_TAMPERED")
    integrity += catalogue_problems(gates)
    if manifest.gates_sha256 != gates_digest(gates):
        integrity.append("GATE_CATALOGUE_CHANGED")
    if observed is not None:
        if observed.source_tree_digest != manifest.source_tree_digest:
            integrity.append("CANDIDATE_DRIFT")
        if observed.base_commit_sha != manifest.base_commit_sha:
            integrity.append("BASE_SHA_MISMATCH")
        if observed.dirty != manifest.worktree.dirty:
            integrity.append("DIRTY_STATE_MISMATCH")
    prov = provenance or {}
    if observed_required and observed is None:
        integrity.append("TREE_NOT_OBSERVED")             # an evaluation that never looked at the live tree cannot call anything eligible
    if prov.get("trust_root_in_worktree"):
        integrity.append("TRUST_ROOT_IN_WORKTREE")         # a trust root written inside the tree under evaluation is not an anchor
    if quarantined:
        integrity.append("APPROVAL_STORE_UNREADABLE")      # an unreadable file may have been a REVOKE: fail closed
    if manifest.trust_root_sha256 and trust_root is not None and manifest.trust_root_sha256 != trust_root.digest():
        integrity.append("TRUST_ROOT_SUBSTITUTED")
    progress = parse_progress((root / "docs/IMPLEMENTATION_PROGRESS.md").read_text()) if (root / "docs/IMPLEMENTATION_PROGRESS.md").is_file() else {}
    out = []
    for d in sorted(gates, key=lambda g: g.gate_id):
        if d.kind == "PHASE_ACCEPTANCE":
            g = _phase(d, manifest, root, progress)
        elif d.kind == "TECHNICAL_EVIDENCE":
            g = _technical(d, manifest, root)
        else:
            s, reasons, who, exp, links = evaluate_external(d, approvals or [], trust_root or TrustRoot(), keyring or {}, trust_root_pin, manifest.source_tree_digest,
                                                           manifest.manifest_digest, manifest.generated_by, root, now, sequence_floors)
            g = _gate(d, s, reasons, links=links, approver=who, expiry=exp)
        if integrity and g.passes:   # fail closed: nothing passes on a tree or catalogue whose identity is in doubt
            g = g.model_copy(update={"status": "INVALID", "passes": False, "reasons": [*g.reasons, *integrity][:24], "blocker": d.blocker or "Candidate identity in doubt"})
        out.append(g)
    floors = sequence_floors or {}
    roles_of = {d.gate_id: list(d.required_roles) for d in gates}
    for g in out:
        if g.kind != "EXTERNAL_APPROVAL" or g.status != "APPROVED":
            continue
        # EVERY required role needs an integer floor of at least 1, either for the role itself or gate-wide; a floor for one role, or a floor of 0, protects nothing for the others
        covered = all(max(floor_value(floors.get(f"{g.gate_id}:{r}")), floor_value(floors.get(g.gate_id))) >= 1 for r in roles_of.get(g.gate_id, [""]))
        if not covered:
            warnings.append(f"ROLLBACK_PROTECTION_ABSENT:{g.gate_id}")        # one entry per approved gate whose roles are not all covered by an owner-held floor
    if now_overridden:
        warnings.append("NOW_OVERRIDDEN_BY_CALLER")
    tiers: dict[str, TierResult] = {}
    for tier in TIER_REQUIRES:
        own = [g for g in out if g.tier == tier]
        tiers[tier] = TierResult(tier=tier, eligible=False, gates_total=len(own), gates_passing=sum(g.passes for g in own),
                                 blockers=[f"{g.gate_id}={g.status}" for g in own if not g.passes])
    for tier, reqs in TIER_REQUIRES.items():
        t = tiers[tier]
        bad = [r for r in reqs if not tiers[r].eligible]
        tiers[tier] = t.model_copy(update={"required_tiers_ineligible": bad, "eligible": bool(t.gates_total) and not t.blockers and not bad and not integrity})
    anchors = Anchors(trust_root_sha256=trust_root.digest() if trust_root is not None else None, trust_root_pin_supplied=trust_root_pin is not None,
                      keyring_key_ids=sorted((keyring or {}).keys()), sequence_floor_entries=len(sequence_floors or {}), manifest_digest=manifest.manifest_digest,
                      gates_sha256=gates_digest(gates), now_supplied_by_caller=now_overridden, observed=observed is not None,
                      tree_root=prov.get("tree_root"), code_root=prov.get("code_root"), trust_root_in_worktree=bool(prov.get("trust_root_in_worktree")), pin_source=prov.get("pin_source"))
    return Evaluation(evaluated_at=now, candidate_id=manifest.candidate_id, manifest_digest=manifest.manifest_digest, integrity=integrity, warnings=warnings,
                      quarantined=list(quarantined or []), anchors=anchors, gates=out, tiers=tiers)


def implied_tier(flags: dict[str, str]) -> Tier:
    if any(_on(flags, k) for k in AI_FLAGS):
        return "AI_ENABLED"
    if any(_on(flags, k) for k in RESEARCH_FLAGS):
        return "FULL_RESEARCH"
    return "CORE"


def preflight_activation(evaluation: Evaluation, manifest: ReleaseManifest, requested_tier: Tier, flags: dict[str, str], *, public: bool = True) -> list[str]:
    """Decide whether activation may even be considered. Never performs it. Empty list = no preflight violation (the human steps still apply).
    `flags` is the TARGET environment (not necessarily this process's); every TR_/NEXT_PUBLIC_TR_ key is classified, unknown ones are violations."""
    v = []
    if requested_tier != manifest.declared_tier:
        v.append("TIER_DIFFERS_FROM_MANIFEST")
    if TIER_RANK[implied_tier(flags)] > TIER_RANK[requested_tier]:
        v.append("TIER_ESCALATION_BY_FLAGS")
    if not evaluation.tiers[requested_tier].eligible:
        v.append("TIER_NOT_ELIGIBLE")
    if evaluation.integrity:
        v.append("CANDIDATE_INTEGRITY")
    if not evaluation.anchors.observed:
        v.append("CANDIDATE_NOT_OBSERVED")
    if any(w.startswith("ROLLBACK_PROTECTION_ABSENT") for w in evaluation.warnings):
        v.append("ROLLBACK_PROTECTION_ABSENT")
    if public and any(_on(flags, k) for k in flags if FIXTURE_RE.search(k) and k.startswith(("TR_", "NEXT_PUBLIC_TR_"))):
        v.append("FIXTURE_MODE_IN_PUBLIC_RELEASE")
    deploy_ok = any(g.gate_id == "CORE.OPS.DEPLOYMENT_APPROVAL" and g.passes for g in evaluation.gates)
    scanning = (not parse_scheduler_disabled(flags)) or parse_auto_scan(flags) or _on(flags, "TR_LEGACY_SCAN_ENABLED")
    if scanning and not deploy_ok:
        v.append("UNAPPROVED_SCAN_OR_SCHEDULER")
    if any(_on(flags, k) for k in DELIVERY_FLAGS):
        v.append("EXTERNAL_DELIVERY_FLAG")             # external notification is a separate, unbuilt approval
    known = AI_FLAGS | RESEARCH_FLAGS | CORE_FLAGS | SCAN_FLAGS | DELIVERY_FLAGS
    for k in flags:
        if k.startswith(("TR_", "NEXT_PUBLIC_TR_")) and _is_set(flags, k) and k not in known and not FIXTURE_RE.search(k) and not PATHLIKE_RE.search(k) and not k.startswith(RELEASE_TOOL_PREFIX):
            v.append("UNKNOWN_RELEASE_FLAG")
    for k, intended in manifest.feature_flags.items():
        if k in flags and str(flags[k]) != str(intended):
            v.append("FLAGS_DIFFER_FROM_MANIFEST")
    return sorted(set(v))
