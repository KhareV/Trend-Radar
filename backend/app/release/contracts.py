"""P21_V1 release contracts: ReleaseManifest, ReleaseGate, HandoverReport and the approval records they are judged against.

A status other than APPROVED / VERIFIED_TECHNICAL never means "released". UNKNOWN, expired, invalid, fixture-only and missing
external approvals can never be promoted by anything in this module."""
import re
from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from app.release.canonical import digest, utc

SCHEMA = "P21_V1"
Tier = Literal["CORE", "FULL_RESEARCH", "AI_ENABLED"]
GateKind = Literal["PHASE_ACCEPTANCE", "TECHNICAL_EVIDENCE", "EXTERNAL_APPROVAL"]
GateStatus = Literal["APPROVED", "VERIFIED_TECHNICAL", "FIXTURE_ONLY", "NOT_RUN", "UNKNOWN", "BLOCKED", "EXPIRED", "INVALID", "REVOKED"]
Role = Literal["OWNER", "COUNSEL", "DPO", "LICENSOR", "SECURITY_OFFICER", "OPERATOR", "ACCESSIBILITY_AUDITOR", "RESEARCH_VALIDATOR"]
HEX64 = re.compile(r"^[0-9a-f]{64}$")
SHA1 = re.compile(r"^[0-9a-f]{40}$")
CODE = re.compile(r"^[A-Z0-9_]{1,64}$")
# Severity when several roles/approvals disagree: the worst wins.
SEVERITY = ["REVOKED", "INVALID", "BLOCKED", "EXPIRED", "FIXTURE_ONLY", "NOT_RUN", "UNKNOWN", "VERIFIED_TECHNICAL", "APPROVED"]
PASSING = {"PHASE_ACCEPTANCE": {"VERIFIED_TECHNICAL"}, "TECHNICAL_EVIDENCE": {"VERIFIED_TECHNICAL"}, "EXTERNAL_APPROVAL": {"APPROVED"}}
HUMAN_ID = re.compile(r"^(?!(?:assistant|tool|system|bot|ai)[:\-])[A-Za-z0-9][A-Za-z0-9._@:-]{2,63}\Z", re.IGNORECASE)
GATE_PATTERN = re.compile(r"^[A-Z0-9_]+(?:\.[A-Z0-9_]+)*\.?$")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class EvidenceRef(Strict):
    path: str = Field(min_length=1, max_length=300)
    sha256: str
    synthetic: bool = False

    @field_validator("sha256")
    @classmethod
    def _hex(cls, v):
        if not HEX64.match(v):
            raise ValueError("sha256 must be 64 lowercase hex")
        return v

    @field_validator("path")
    @classmethod
    def _rel(cls, v):
        if v.startswith("/") or ".." in v.split("/") or "\\" in v or "\0" in v:
            raise ValueError("relative evidence path required")
        return v


class GateDefinition(Strict):
    gate_id: str = Field(pattern=r"^[A-Z0-9_.]{3,80}$")
    tier: Tier
    kind: GateKind
    criterion: str = Field(min_length=10, max_length=600)
    phase: str | None = Field(default=None, pattern=r"^P\d\d$")
    required_roles: list[Role] = Field(default_factory=list, max_length=4)
    expiry_required: bool = False
    bind_manifest: bool = False
    evidence_requires: dict[str, str | bool | int] = Field(default_factory=dict, max_length=6)
    blocker: str = Field(default="", max_length=400)

    @model_validator(mode="after")
    def _roles(self):
        if (self.kind == "EXTERNAL_APPROVAL") != bool(self.required_roles):
            raise ValueError("external approvals (and only they) name required roles")
        if self.kind == "PHASE_ACCEPTANCE" and not self.phase:
            raise ValueError("phase gate needs a phase")
        return self

    def criterion_digest(self) -> str:
        return digest({"gate_id": self.gate_id, "tier": self.tier, "kind": self.kind, "criterion": self.criterion, "roles": sorted(self.required_roles), "requires": self.evidence_requires, "expiry": self.expiry_required, "bind_manifest": self.bind_manifest})


class ReleaseGate(Strict):
    """Canonical ReleaseGate{tier,criterion,status,evidence_link,approver,expiry?} plus the reasons that justify the status."""
    gate_id: str
    tier: Tier
    kind: GateKind
    criterion: str
    status: GateStatus
    passes: bool
    evidence_link: list[str] = Field(default_factory=list)
    approver: str | None = None
    expiry: datetime | None = None
    reasons: list[str] = Field(default_factory=list, max_length=24)
    limitations: list[str] = Field(default_factory=list, max_length=12)
    blocker: str = ""


class ValidationResult(Strict):
    gate_id: str
    result: Literal["PASS", "FAIL", "NOT_RUN"]
    evidence: EvidenceRef | None = None
    counts: dict[str, int | str] = Field(default_factory=dict, max_length=24)


class PhaseRecord(Strict):
    phase: str = Field(pattern=r"^P\d\d$")
    receipt: EvidenceRef | None = None
    report: EvidenceRef | None = None
    progress_row_sha256: str


class WorktreeState(Strict):
    dirty: bool
    tracked_modified: int = Field(ge=0)
    untracked: int = Field(ge=0)
    deleted: int = Field(ge=0)


class ReleaseManifest(Strict):
    """Canonical ReleaseManifest. `base_commit_sha` is the historical Git base only; the candidate is the working-tree digest."""
    schema_version: Literal["P21_V1"] = SCHEMA
    generated_by: str = Field(min_length=3, max_length=64)
    generated_at: datetime
    base_commit_sha: str
    worktree: WorktreeState
    source_tree_digest: str
    source_file_count: int = Field(ge=1)
    candidate_id: str
    declared_tier: Tier
    phase_acceptance: dict[str, PhaseRecord]
    feature_flags: dict[str, str] = Field(default_factory=dict, max_length=64)
    data_rights_approvals: list[str] = Field(default_factory=list, max_length=64)
    method_version: dict[str, str] = Field(default_factory=dict, max_length=16)
    api_schema_hash: str
    db_migration_state: dict[str, str] = Field(default_factory=dict, max_length=16)
    observability_config: dict[str, str] = Field(default_factory=dict, max_length=16)
    rollback_artifacts: list[EvidenceRef] = Field(default_factory=list, max_length=32)
    validation_results: dict[str, ValidationResult] = Field(default_factory=dict, max_length=64)
    trust_root_sha256: str | None = None
    gates_sha256: str
    manifest_digest: str = ""

    @field_validator("base_commit_sha")
    @classmethod
    def _sha(cls, v):
        if not SHA1.match(v):
            raise ValueError("40-hex Git base SHA required")
        return v

    @field_validator("source_tree_digest", "api_schema_hash", "gates_sha256")
    @classmethod
    def _h(cls, v):
        if not HEX64.match(v):
            raise ValueError("64-hex digest required")
        return v

    @field_validator("generated_at")
    @classmethod
    def _utc(cls, v):
        return utc(v)

    @model_validator(mode="after")
    def _identity(self):
        if self.candidate_id != "WORKTREE-" + self.source_tree_digest[:16]:
            raise ValueError("candidate_id must be WORKTREE-<source digest prefix>, never a Git commit")
        if not self.worktree.dirty and (self.worktree.tracked_modified or self.worktree.untracked or self.worktree.deleted):
            raise ValueError("inconsistent worktree state")
        return self

    def body(self) -> dict:
        d = self.model_dump(mode="json")
        d["manifest_digest"] = ""
        return d

    def compute_digest(self) -> str:
        return digest(self.body())

    def sealed(self) -> "ReleaseManifest":
        return self.model_copy(update={"manifest_digest": self.compute_digest()})


class HandoverReport(Strict):
    schema_version: Literal["P21_V1"] = SCHEMA
    candidate_id: str
    generated_at: datetime
    runbooks: list[EvidenceRef]
    limitations: list[str]
    unapproved_actions: list[str]
    owner_next_steps: list[str]
    outstanding_approvals: list[str]
    tier_status: dict[str, str]


class Approval(Strict):
    """A signed external decision. Signature = HMAC-SHA256 over the canonical body; the verifier holds the keys, never the repo."""
    approval_id: str = Field(pattern=r"^[A-Za-z0-9._-]{3,64}$")
    gate_id: str
    tier: Tier
    decision: Literal["APPROVE", "REJECT", "REVOKE"]
    approver_id: str
    role: Role
    candidate_digest: str
    criterion_digest: str
    manifest_digest: str | None = None
    scope: Literal["REAL", "SYNTHETIC_FIXTURE"]
    evidence: list[EvidenceRef] = Field(default_factory=list, max_length=16)
    issued_at: datetime
    expires_at: datetime | None = None
    sequence: int = Field(ge=1, le=10_000)
    key_id: str = Field(pattern=r"^[A-Za-z0-9._-]{3,64}$")
    signature: str = ""

    @field_validator("approver_id")
    @classmethod
    def _human(cls, v):
        if not HUMAN_ID.match(v):
            raise ValueError("approver must be a named human/organisation principal, not an assistant or tool")
        return v

    @field_validator("candidate_digest", "criterion_digest", "manifest_digest")
    @classmethod
    def _h(cls, v):
        if v is not None and not HEX64.match(v):
            raise ValueError("64-hex digest required")
        return v

    @field_validator("issued_at", "expires_at")
    @classmethod
    def _utc(cls, v):
        return None if v is None else utc(v)

    def signing_body(self) -> dict:
        d = self.model_dump(mode="json")
        d.pop("signature")
        return d


class Approver(Strict):
    approver_id: str
    roles: list[Role] = Field(min_length=1, max_length=4)
    key_id: str
    key_sha256: str
    gates: list[str] = Field(min_length=1, max_length=80, description="gate_id prefixes this principal may decide")
    valid_from: datetime
    valid_until: datetime | None = None

    @field_validator("approver_id")
    @classmethod
    def _human(cls, v):
        if not HUMAN_ID.match(v):
            raise ValueError("assistant/tool principals cannot be approvers")
        return v

    @field_validator("key_sha256")
    @classmethod
    def _h(cls, v):
        if not HEX64.match(v):
            raise ValueError("64-hex key fingerprint required")
        return v

    @field_validator("gates")
    @classmethod
    def _gates(cls, v):
        for p in v:
            if not GATE_PATTERN.match(p):
                raise ValueError("gate grants are dot-segment prefixes such as CORE. or CORE.LEGAL.REGULATORY_CLASSIFICATION")
        return v

    def grants(self, gate_id: str) -> bool:
        """Segment-boundary match: 'CORE.' / 'CORE' grant CORE.X.Y, 'CORE.OPS.DEPLOY' does NOT grant CORE.OPS.DEPLOYMENT_APPROVAL."""
        return any(gate_id == p.rstrip(".") or gate_id.startswith(p.rstrip(".") + ".") for p in self.gates)

    @field_validator("valid_from", "valid_until")
    @classmethod
    def _utc(cls, v):
        return None if v is None else utc(v)


class TrustRoot(Strict):
    schema_version: Literal["P21_V1"] = SCHEMA
    approvers: list[Approver] = Field(default_factory=list, max_length=32)

    def digest(self) -> str:
        return digest(self.model_dump(mode="json"))
