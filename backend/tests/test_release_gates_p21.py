"""P21 release-gate adversarial suite: forged/untrusted/stale approvals, tampered manifests, tier escalation, technical green never becoming approval."""
import hashlib
import hmac
import json
import os
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
import pytest
from pydantic import ValidationError
from app.release.approvals import sign
from app.release.canonical import sha256_file
from app.release.contracts import Approval, EvidenceRef, ReleaseManifest, TrustRoot, ValidationResult
from app.release.evaluator import Observed, evaluate, implied_tier, load_gate_definitions, preflight_activation
from tests.release_world import CAND, KEYS, NOW, PEOPLE, approve, approve_all, make, trust_root

from app.release.evaluator import preflight_activation  # noqa: E402


@pytest.fixture
def w(tmp_path):
    return make(tmp_path)


def ev(w, approvals=(), **kw):
    args = dict(root=w.root, manifest=w.manifest, gates=w.gates, approvals=list(approvals), trust_root=w.trust, keyring=w.keyring, trust_root_pin=w.pin, now=NOW)
    args.update(kw)
    return evaluate(**args)


def gate(e, gid):
    return next(g for g in e.gates if g.gate_id == gid)


EXT = "CORE.LEGAL.REGULATORY_CLASSIFICATION"


# ---------------------------------------------------------------- baseline: nothing external exists
def test_technical_green_alone_never_makes_any_tier_eligible(w):
    e = ev(w)
    assert all(t.eligible is False for t in e.tiers.values())
    assert all(g.passes for g in e.gates if g.kind != "EXTERNAL_APPROVAL" and g.tier == "CORE"), "all technical + phase gates pass in this world"
    assert all(g.status == "UNKNOWN" for g in e.gates if g.kind == "EXTERNAL_APPROVAL")
    assert any(b.startswith("CORE.PHASE.P21=") for b in e.tiers["CORE"].blockers), "P21 acceptance must come from the owner, not the report"


def test_all_signed_approvals_make_core_eligible_and_tiers_stack(w):
    e = ev(w, approve_all(w))
    assert e.integrity == [] and all(t.eligible for t in e.tiers.values()), {k: v.blockers for k, v in e.tiers.items()}
    assert gate(e, "CORE.OPS.DEPLOYMENT_APPROVAL").approver == "operator.sam,owner.jane"


def test_full_research_and_ai_require_core_even_when_their_own_gates_pass(w):
    approvals = [a for a in approve_all(w) if not a.gate_id.startswith("CORE.LEGAL")]
    e = ev(w, approvals)
    assert not e.tiers["CORE"].eligible and e.tiers["FULL_RESEARCH"].gates_passing == e.tiers["FULL_RESEARCH"].gates_total
    assert not e.tiers["FULL_RESEARCH"].eligible and e.tiers["FULL_RESEARCH"].required_tiers_ineligible == ["CORE"]
    assert not e.tiers["AI_ENABLED"].eligible


# ---------------------------------------------------------------- forgery and untrusted signers
def test_forged_signature_is_invalid_not_approved(w):
    assert gate(ev(w, [approve(w, EXT, forge=True)]), EXT).status == "INVALID"


def test_attacker_signature_with_attacker_key_and_trusted_identity(w):
    a = approve(w, EXT, key_id="key-attacker", key=KEYS["key-attacker"])          # claims counsel.rao but signed by another key
    assert gate(ev(w, [a]), EXT).status == "INVALID"


def test_signed_by_unknown_principal_is_untrusted(w):
    a = approve(w, EXT, person="stranger.bob", key_id="key-attacker", key=KEYS["key-attacker"])
    g = gate(ev(w, [a], keyring={**w.keyring}), EXT)
    assert g.status == "INVALID" and any("UNTRUSTED_SIGNER" in r for r in g.reasons)


def test_valid_key_wrong_role_or_gate_is_not_enough(w):
    wrong_role = approve(w, EXT, role="COUNSEL", person="owner.jane", key_id="key-owner")      # owner lacks COUNSEL role
    assert gate(ev(w, [wrong_role]), EXT).status == "INVALID"
    tr = w.trust.model_copy(update={"approvers": [p.model_copy(update={"gates": ["AI."]}) for p in w.trust.approvers]})
    g = gate(ev(w, [approve(w, EXT)], trust_root=tr, trust_root_pin=tr.digest()), EXT)
    assert g.status == "INVALID" and any("GATE_NOT_GRANTED" in r for r in g.reasons)


def with_trust(w, tr):
    """A substituted trust root with the manifest re-sealed to it, so ONLY the approver-level rule under test can fire."""
    m = w.manifest.model_copy(update={"trust_root_sha256": tr.digest()}).sealed()
    return dict(trust_root=tr, trust_root_pin=tr.digest(), manifest=m)


def test_approver_validity_window_is_enforced_at_both_edges(w):
    base = w.trust.approvers
    def trust(**kw):
        return w.trust.model_copy(update={"approvers": [p.model_copy(update=kw) for p in base]})
    issued = NOW - timedelta(days=2)
    ok = gate(ev(w, [approve(w, EXT)], **with_trust(w, trust())), EXT)
    assert ok.status == "APPROVED", ok.reasons
    for name, kw in (("expired window", {"valid_until": issued - timedelta(seconds=1)}), ("window not started", {"valid_from": issued + timedelta(seconds=1)}),
                     ("valid_until == issued_at", {"valid_until": issued})):
        g = gate(ev(w, [approve(w, EXT, issued=issued)], **with_trust(w, trust(**kw))), EXT)
        assert g.status == "INVALID" and any("APPROVER_NOT_VALID" in r for r in g.reasons), (name, g.reasons)
    inclusive = gate(ev(w, [approve(w, EXT, issued=issued)], **with_trust(w, trust(valid_from=issued))), EXT)
    assert inclusive.status == "APPROVED", "valid_from is inclusive"


def test_a_withdrawal_from_a_trusted_signer_is_honoured_even_after_that_signers_window_closed(w):
    expired = w.trust.model_copy(update={"approvers": [p.model_copy(update={"valid_until": NOW - timedelta(days=1)}) for p in w.trust.approvers]})
    revoke = approve(w, EXT, sequence=2, decision="REVOKE", issued=NOW - timedelta(hours=1))
    stale_ok = approve(w, EXT, sequence=1, issued=NOW - timedelta(days=50))
    wide = w.trust.model_copy(update={"approvers": [p.model_copy(update={"valid_until": NOW - timedelta(days=10)}) for p in w.trust.approvers]})
    assert gate(ev(w, [stale_ok, revoke], **with_trust(w, wide)), EXT).status == "REVOKED"


def test_key_substitution_is_detected_by_fingerprint(w):
    ring = {**w.keyring, "key-counsel": b"z" * 32}
    a = sign(approve(w, EXT), b"z" * 32)                                                      # attacker re-signs with a swapped key
    g = gate(ev(w, [a], keyring=ring), EXT)
    assert g.status == "INVALID" and any("KEY_FINGERPRINT_MISMATCH" in r for r in g.reasons)


def test_assistant_and_tool_principals_cannot_exist_as_approvers_or_signers():
    for bad in ("assistant:claude-code", "tool:release_gate", "system:ci", "ai:model"):
        with pytest.raises(ValidationError):
            Approval(approval_id="ap-1", gate_id="CORE.X.Y", tier="CORE", decision="APPROVE", approver_id=bad, role="OWNER", candidate_digest=CAND, criterion_digest=CAND,
                     scope="REAL", issued_at=NOW, sequence=1, key_id="key-owner")


def test_generator_cannot_approve_its_own_manifest(w):
    m = w.manifest.model_copy(update={"generated_by": "owner.jane"}).sealed()
    g = gate(ev(w, [approve(w, "CORE.PHASE.P21", manifest=m.manifest_digest)], manifest=m), "CORE.PHASE.P21")
    assert g.status == "INVALID" and any("SELF_APPROVAL" in r for r in g.reasons)


def test_the_self_generated_p21_report_cannot_create_owner_acceptance(w):
    (w.root / "docs/phase-reports/P21.md").write_text("P21 — OWNER_ACCEPTED\n")
    rows = w.progress.read_text().replace("| P21 | Tiered release | P20 | — | NOT_STARTED | NO |", "| P21 | Tiered release | P20 | — | OWNER_ACCEPTED | YES |")
    w.progress.write_text(rows)
    assert gate(ev(w), "CORE.PHASE.P21").status == "UNKNOWN"


# ---------------------------------------------------------------- trust-root pin
def test_no_pin_means_nothing_external_is_approved(w):
    e = ev(w, approve_all(w), trust_root_pin=None)
    assert gate(e, EXT).status == "UNKNOWN" and not e.tiers["CORE"].eligible


def test_repo_writer_adding_a_fake_approver_fails_the_external_pin(w):
    from app.release.contracts import Approver
    fake = Approver(approver_id="evil.eve", roles=["COUNSEL"], key_id="key-attacker", key_sha256=__import__("hashlib").sha256(KEYS["key-attacker"]).hexdigest(), gates=["CORE."], valid_from=NOW - timedelta(days=1))
    tr = TrustRoot(approvers=[*w.trust.approvers, fake])
    a = approve(w, EXT, person="evil.eve", key_id="key-attacker", key=KEYS["key-attacker"])
    e = ev(w, [a], trust_root=tr)                                                           # pin still the owner's original digest
    assert gate(e, EXT).status == "INVALID" and "TRUST_ROOT_PIN_MISMATCH" in gate(e, EXT).reasons
    assert "TRUST_ROOT_SUBSTITUTED" in e.integrity


# ---------------------------------------------------------------- staleness, supersession, expiry, fixtures
def test_approval_for_another_candidate_digest_does_not_apply(w):
    g = gate(ev(w, [approve(w, EXT, candidate="c" * 64)]), EXT)
    assert g.status == "UNKNOWN" and any("STALE_CANDIDATE" in r for r in g.reasons)


def test_changing_the_criterion_invalidates_earlier_approvals(w):
    a = approve(w, EXT, criterion="d" * 64)
    assert gate(ev(w, [a]), EXT).status == "UNKNOWN"
    gates = [x.model_copy(update={"criterion": x.criterion + " Extended scope."}) if x.gate_id == EXT else x for x in w.gates]
    assert gate(ev(w, [approve(w, EXT)], gates=gates), EXT).status == "UNKNOWN"


def test_expiry_and_required_expiry(w):
    assert gate(ev(w, [approve(w, EXT, expires=NOW - timedelta(seconds=1))]), EXT).status == "EXPIRED"
    assert gate(ev(w, [approve(w, EXT, expires=NOW)]), EXT).status == "EXPIRED"
    assert gate(ev(w, [approve(w, EXT, expires=False)]), EXT).status == "INVALID"
    assert gate(ev(w, [approve(w, EXT, expires=NOW + timedelta(seconds=1))]), EXT).status == "APPROVED"
    assert gate(ev(w, [approve(w, EXT)], now=NOW + timedelta(days=91)), EXT).status == "EXPIRED"


def test_future_dated_approval_is_invalid(w):
    assert gate(ev(w, [approve(w, EXT, issued=NOW + timedelta(days=1))]), EXT).status == "INVALID"


def test_fixture_scope_or_synthetic_evidence_is_never_approved(w):
    assert gate(ev(w, [approve(w, EXT, scope="SYNTHETIC_FIXTURE")]), EXT).status == "FIXTURE_ONLY"
    syn = w.evidence.model_copy(update={"synthetic": True})
    assert gate(ev(w, [approve(w, EXT, evidence=[syn])]), EXT).status == "FIXTURE_ONLY"


def test_approval_without_evidence_or_with_tampered_evidence(w):
    assert gate(ev(w, [approve(w, EXT, evidence=[])]), EXT).status == "INVALID"
    (w.root / "approval-evidence.pdf").write_bytes(b"altered after signing")
    assert gate(ev(w, [approve(w, EXT)]), EXT).status == "INVALID"
    (w.root / "approval-evidence.pdf").unlink()
    assert "COUNSEL:EVIDENCE_MISSING" in gate(ev(w, [approve(w, EXT)]), EXT).reasons
    with pytest.raises(ValidationError):
        EvidenceRef(path="../outside", sha256="0" * 64)


def test_revoke_reject_and_supersession_by_sequence(w):
    ok, revoke = approve(w, EXT, sequence=1), approve(w, EXT, sequence=2, decision="REVOKE")
    assert gate(ev(w, [ok, revoke]), EXT).status == "REVOKED"
    assert gate(ev(w, [revoke, ok]), EXT).status == "REVOKED", "order of the list must not matter"
    assert gate(ev(w, [approve(w, EXT, sequence=1, decision="REJECT")]), EXT).status == "BLOCKED"
    reapproved = approve(w, EXT, sequence=3)
    assert gate(ev(w, [ok, revoke, reapproved]), EXT).status == "APPROVED"


def test_forged_revocation_cannot_deny_service_and_forged_approval_cannot_override(w):
    ok = approve(w, EXT, sequence=1)
    assert gate(ev(w, [ok, approve(w, EXT, sequence=9, decision="REVOKE", forge=True)]), EXT).status == "APPROVED"
    revoke = approve(w, EXT, sequence=2, decision="REVOKE")
    assert gate(ev(w, [ok, revoke, approve(w, EXT, sequence=7, forge=True)]), EXT).status == "REVOKED"


def test_conflicting_decisions_at_the_same_sequence_fail_closed(w):
    a, b = approve(w, EXT, sequence=4), approve(w, EXT, sequence=4, decision="REJECT")
    assert gate(ev(w, [a, b]), EXT).status == "INVALID"


def test_every_named_role_must_approve(w):
    only_owner = [approve(w, "CORE.OPS.DEPLOYMENT_APPROVAL", role="OWNER")]
    g = gate(ev(w, only_owner), "CORE.OPS.DEPLOYMENT_APPROVAL")
    assert g.status == "UNKNOWN" and not g.passes
    both = only_owner + [approve(w, "CORE.OPS.DEPLOYMENT_APPROVAL", role="OPERATOR")]
    assert gate(ev(w, both), "CORE.OPS.DEPLOYMENT_APPROVAL").status == "APPROVED"
    revoked_op = both + [approve(w, "CORE.OPS.DEPLOYMENT_APPROVAL", role="OPERATOR", sequence=2, decision="REVOKE")]
    assert gate(ev(w, revoked_op), "CORE.OPS.DEPLOYMENT_APPROVAL").status == "REVOKED"


def test_an_approval_cannot_be_replayed_onto_another_gate_or_tier(w):
    a = approve(w, EXT)
    moved = a.model_copy(update={"gate_id": "CORE.PRIVACY.DPDP_ASSESSMENT"})
    assert gate(ev(w, [moved]), "CORE.PRIVACY.DPDP_ASSESSMENT").status != "APPROVED"
    tier_swap = approve(w, "FULL.LEGAL.RESEARCH_CLAIMS", tier="CORE")
    assert gate(ev(w, [tier_swap]), "FULL.LEGAL.RESEARCH_CLAIMS").status != "APPROVED"


# ---------------------------------------------------------------- manifest / candidate integrity
def test_altered_manifest_fails_closed_everywhere(w):
    tampered = w.manifest.model_copy(update={"declared_tier": "AI_ENABLED"})
    e = ev(w, approve_all(w), manifest=tampered)
    assert "MANIFEST_TAMPERED" in e.integrity and not any(t.eligible for t in e.tiers.values())
    assert not any(g.passes for g in e.gates), "nothing passes on a tree whose identity is in doubt"


def test_altered_validation_results_or_flags_are_detected(w):
    flags = w.manifest.model_copy(update={"feature_flags": {**w.manifest.feature_flags, "AI_ENABLED": "true"}})
    assert "MANIFEST_TAMPERED" in ev(w, manifest=flags).integrity
    vr = dict(w.manifest.validation_results); k = next(iter(vr)); vr[k] = vr[k].model_copy(update={"result": "NOT_RUN"})
    assert "MANIFEST_TAMPERED" in ev(w, manifest=w.manifest.model_copy(update={"validation_results": vr})).integrity


def test_dirty_tree_vs_git_sha_and_drift_mismatches(w):
    base = dict(source_tree_digest=CAND, base_commit_sha="a" * 40, dirty=True)
    assert ev(w, observed=Observed(**base)).integrity == []
    assert "CANDIDATE_DRIFT" in ev(w, observed=Observed(**{**base, "source_tree_digest": "e" * 64})).integrity
    assert "BASE_SHA_MISMATCH" in ev(w, observed=Observed(**{**base, "base_commit_sha": "b" * 40})).integrity
    assert "DIRTY_STATE_MISMATCH" in ev(w, observed=Observed(**{**base, "dirty": False})).integrity


def test_candidate_id_can_never_be_a_git_sha_and_dirty_state_must_be_consistent(w):
    d = w.manifest.model_dump(mode="json")
    d["candidate_id"] = "a" * 40
    with pytest.raises(ValidationError):
        ReleaseManifest.model_validate(d)
    d = w.manifest.model_dump(mode="json"); d["worktree"] = {"dirty": False, "tracked_modified": 2, "untracked": 0, "deleted": 0}
    with pytest.raises(ValidationError):
        ReleaseManifest.model_validate(d)


def test_manifest_rejects_unknown_fields_and_non_hex_digests(w):
    d = w.manifest.model_dump(mode="json"); d["surprise"] = 1
    with pytest.raises(ValidationError):
        ReleaseManifest.model_validate(d)
    d = w.manifest.model_dump(mode="json"); d["source_tree_digest"] = "XYZ"
    with pytest.raises(ValidationError):
        ReleaseManifest.model_validate(d)


# ---------------------------------------------------------------- phase acceptance evidence
def test_phase_row_edited_after_freeze_is_invalid(w):
    w.progress.write_text(w.progress.read_text().replace("| P04 | name | x | — | OWNER_ACCEPTED (technical/synthetic-fixture scope) |", "| P04 | name | x | — | OWNER_ACCEPTED (full production) |"))
    g = gate(ev(w), "CORE.PHASE.P04")
    assert g.status == "INVALID" and "PROGRESS_ROW_ALTERED_AFTER_FREEZE" in g.reasons


def test_phase_not_accepted_or_not_started_blocks(w):
    rows = w.progress.read_text().replace("| P09 | name | x | — | OWNER_ACCEPTED (technical/synthetic-fixture scope) |", "| P09 | name | x | — | IMPLEMENTED, AWAITING_OWNER_ACCEPTANCE |")
    # the row is also re-hashed by an attacker who rewrites the manifest record; the seal still protects that, so test the status path directly
    w.progress.write_text(rows)
    import hashlib
    line = next(l for l in rows.splitlines() if l.startswith("| P09 |"))
    rec = w.manifest.phase_acceptance["P09"].model_copy(update={"progress_row_sha256": hashlib.sha256(line.encode()).hexdigest()})
    m = w.manifest.model_copy(update={"phase_acceptance": {**w.manifest.phase_acceptance, "P09": rec}}).sealed()
    g = gate(ev(w, manifest=m), "CORE.PHASE.P09")
    assert g.status == "BLOCKED" and not g.passes


def test_receipt_forgery_hash_mismatch_wrong_status_and_missing(w):
    f = w.root / "docs/phase-reports/P18-evidence/owner-acceptance-20261105.json"
    f.write_text(json.dumps({"phase": "P18", "status": "OWNER_ACCEPTED", "extra": 1}))
    assert gate(ev(w), "FULL.PHASE.P18").status == "INVALID"
    rec = w.manifest.phase_acceptance["P18"].model_copy(update={"receipt": EvidenceRef(path=str(f.relative_to(w.root)), sha256=sha256_file(f))})
    f.write_text(json.dumps({"phase": "P18", "status": "AWAITING_OWNER_ACCEPTANCE"}))
    rec = rec.model_copy(update={"receipt": EvidenceRef(path=rec.receipt.path, sha256=sha256_file(f))})
    m = w.manifest.model_copy(update={"phase_acceptance": {**w.manifest.phase_acceptance, "P18": rec}}).sealed()
    assert gate(ev(w, manifest=m), "FULL.PHASE.P18").reasons == ["RECEIPT_CONTENT_MISMATCH"]
    f.write_text(json.dumps({"phase": "P17", "status": "OWNER_ACCEPTED"}))
    rec = rec.model_copy(update={"receipt": EvidenceRef(path=rec.receipt.path, sha256=sha256_file(f))})
    m = w.manifest.model_copy(update={"phase_acceptance": {**w.manifest.phase_acceptance, "P18": rec}}).sealed()
    assert gate(ev(w, manifest=m), "FULL.PHASE.P18").status == "INVALID", "a receipt for another phase is not this phase's receipt"
    f.unlink()
    assert "EVIDENCE_MISSING" in gate(ev(w), "FULL.PHASE.P18").reasons


def test_phase_limitations_are_carried_not_dropped(w):
    g = gate(ev(w), "CORE.PHASE.P10")
    assert {"SYNTHETIC_SCOPE_ONLY", "BLOCKED_FOR_REAL_DATA", "NOT_PUBLIC_RELEASE"} <= set(g.limitations)
    assert "NO_MACHINE_CHECKABLE_RECEIPT" in g.reasons, "early phases without receipts say so"


# ---------------------------------------------------------------- technical evidence
def test_technical_results_must_bind_to_this_candidate_and_be_real(w):
    gid = "CORE.TECH.BACKEND_SUITE"
    f = w.root / "validation" / f"{gid}.json"
    f.write_text(json.dumps({"gate_id": gid, "candidate_digest": "f" * 64, "result": "PASS"}))
    vr = w.manifest.validation_results[gid].model_copy(update={"evidence": EvidenceRef(path=str(f.relative_to(w.root)), sha256=sha256_file(f))})
    m = w.manifest.model_copy(update={"validation_results": {**w.manifest.validation_results, gid: vr}}).sealed()
    g = gate(ev(w, manifest=m), gid)
    assert g.status == "INVALID" and "EVIDENCE_BOUND_TO_DIFFERENT_CANDIDATE" in g.reasons, "an older run cannot be presented as fresh"
    f.write_text(json.dumps({"gate_id": gid, "candidate_digest": CAND, "result": "FAIL"}))
    vr = vr.model_copy(update={"evidence": EvidenceRef(path=vr.evidence.path, sha256=sha256_file(f))})
    m = w.manifest.model_copy(update={"validation_results": {**w.manifest.validation_results, gid: vr}}).sealed()
    assert gate(ev(w, manifest=m), gid).status == "BLOCKED"
    (w.root / "validation" / f"{gid}.json").write_text("tampered")
    assert gate(ev(w), gid).status == "INVALID"


def test_pass_without_evidence_missing_result_and_not_run(w):
    gid = "CORE.TECH.USER_JOURNEYS"
    bare = w.manifest.validation_results[gid].model_copy(update={"evidence": None})
    m = w.manifest.model_copy(update={"validation_results": {**w.manifest.validation_results, gid: bare}}).sealed()
    assert gate(ev(w, manifest=m), gid).status == "INVALID"
    gone = {k: v for k, v in w.manifest.validation_results.items() if k != gid}
    assert gate(ev(w, manifest=w.manifest.model_copy(update={"validation_results": gone}).sealed()), gid).status == "UNKNOWN"
    nr = w.manifest.validation_results[gid].model_copy(update={"result": "NOT_RUN", "evidence": None})
    assert gate(ev(w, manifest=w.manifest.model_copy(update={"validation_results": {**w.manifest.validation_results, gid: nr}}).sealed()), gid).status == "NOT_RUN"


def test_hosted_ci_is_an_external_attestation_that_no_local_record_or_flag_can_satisfy(w):
    g = next(x for x in w.gates if x.gate_id == "CORE.TECH.HOSTED_CI")
    assert g.kind == "EXTERNAL_APPROVAL" and g.required_roles == ["OPERATOR"] and not g.evidence_requires
    assert gate(ev(w), "CORE.TECH.HOSTED_CI").status == "UNKNOWN"
    # a validation result (self-recorded, even with a hosted flag) is not consulted for an external gate
    f = w.root / "validation" / "CORE.TECH.HOSTED_CI.json"; f.write_text(json.dumps({"gate_id": g.gate_id, "candidate_digest": CAND, "result": "PASS", "hosted": True}))
    vr = ValidationResult(gate_id=g.gate_id, result="PASS", evidence=EvidenceRef(path=str(f.relative_to(w.root)), sha256=sha256_file(f)))
    m = w.manifest.model_copy(update={"validation_results": {**w.manifest.validation_results, g.gate_id: vr}}).sealed()
    assert gate(ev(w, manifest=m), g.gate_id).status == "UNKNOWN" and not gate(ev(w, manifest=m), g.gate_id).passes
    assert gate(ev(w, [approve(w, g.gate_id)]), g.gate_id).status == "APPROVED"


# ---------------------------------------------------------------- tier escalation and activation preflight
def flags(**kw):
    return {"AUTO_SCAN_ON_STARTUP": "false", "DISABLE_SCHEDULER": "1", "AI_ENABLED": "false", **kw}


def test_flags_imply_tiers():
    assert implied_tier(flags()) == "CORE"
    assert implied_tier(flags(NEXT_PUBLIC_TR_V2_LAB="1")) == "FULL_RESEARCH"
    assert implied_tier(flags(NEXT_PUBLIC_TR_V2_REPLAY="true")) == "FULL_RESEARCH"
    assert implied_tier(flags(AI_ENABLED="true", NEXT_PUBLIC_TR_V2_LAB="1")) == "AI_ENABLED"
    assert implied_tier(flags(NEXT_PUBLIC_TR_V2_ASSISTANT="1")) == "AI_ENABLED"


def test_release_tier_changed_without_approval_is_refused(w):
    seen = dict(observed=Observed(source_tree_digest=CAND, base_commit_sha="a" * 40, dirty=True), sequence_floors={g.gate_id: 1 for g in w.gates if g.kind == "EXTERNAL_APPROVAL"})
    e = ev(w, approve_all(w, tiers=("CORE",)), **seen)
    assert e.tiers["CORE"].eligible and not e.tiers["FULL_RESEARCH"].eligible
    assert preflight_activation(e, w.manifest, "CORE", flags(), public=True) == []
    v = preflight_activation(e, w.manifest, "FULL_RESEARCH", flags(), public=True)
    assert {"TIER_DIFFERS_FROM_MANIFEST", "TIER_NOT_ELIGIBLE"} <= set(v)
    v = preflight_activation(e, w.manifest, "CORE", flags(NEXT_PUBLIC_TR_V2_LAB="1"), public=True)
    assert "TIER_ESCALATION_BY_FLAGS" in v, "turning on research flags under a CORE manifest is escalation"
    v = preflight_activation(e, w.manifest, "CORE", flags(NEXT_PUBLIC_TR_V2_ASSISTANT="1"), public=True)
    assert "TIER_ESCALATION_BY_FLAGS" in v


def test_external_ai_enabled_with_no_processing_rights_is_not_eligible(w):
    approvals = [a for a in approve_all(w) if a.gate_id != "AI.RIGHTS.THIRD_PARTY_PROCESSING"]
    e = ev(w, approvals)
    assert e.tiers["CORE"].eligible and not e.tiers["AI_ENABLED"].eligible
    assert "AI.RIGHTS.THIRD_PARTY_PROCESSING=UNKNOWN" in e.tiers["AI_ENABLED"].blockers
    m = w.manifest.model_copy(update={"declared_tier": "AI_ENABLED", "feature_flags": {**w.manifest.feature_flags, "AI_ENABLED": "true"}}).sealed()
    e2 = ev(w, approvals, manifest=m)
    assert "TIER_NOT_ELIGIBLE" in preflight_activation(e2, m, "AI_ENABLED", flags(AI_ENABLED="true"), public=True)


def test_public_release_without_licensed_data_is_refused_even_if_everything_else_is_green(w):
    approvals = [a for a in approve_all(w) if a.gate_id != "CORE.RIGHTS.REAL_SOURCE_LICENSES"]
    e = ev(w, approvals)
    assert not e.tiers["CORE"].eligible and e.tiers["CORE"].blockers == ["CORE.RIGHTS.REAL_SOURCE_LICENSES=UNKNOWN"]
    assert "TIER_NOT_ELIGIBLE" in preflight_activation(e, w.manifest, "CORE", flags(), public=True)


def test_authentication_or_tenancy_disabled_blocks_core(w):
    approvals = [a for a in approve_all(w) if a.gate_id != "CORE.SECURITY.AUTH_TENANCY"]
    e = ev(w, approvals)
    assert not e.tiers["CORE"].eligible and "CORE.SECURITY.AUTH_TENANCY=UNKNOWN" in e.tiers["CORE"].blockers


def test_unapproved_production_scan_scheduler_and_fixture_mode_in_public(w):
    e = ev(w, approve_all(w, tiers=("CORE",)))
    assert "UNAPPROVED_SCAN_OR_SCHEDULER" not in preflight_activation(e, w.manifest, "CORE", flags(), public=True)
    # deployment approval is part of CORE, so with everything approved a scan flag is permitted by this check; without it it is refused
    e_no_deploy = ev(w, [a for a in approve_all(w, tiers=("CORE",)) if a.gate_id != "CORE.OPS.DEPLOYMENT_APPROVAL"])
    assert "UNAPPROVED_SCAN_OR_SCHEDULER" in preflight_activation(e_no_deploy, w.manifest, "CORE", flags(AUTO_SCAN_ON_STARTUP="true"), public=True)
    assert "UNAPPROVED_SCAN_OR_SCHEDULER" in preflight_activation(e_no_deploy, w.manifest, "CORE", flags(DISABLE_SCHEDULER="0"), public=True)
    assert "FIXTURE_MODE_IN_PUBLIC_RELEASE" in preflight_activation(e, w.manifest, "CORE", flags(NEXT_PUBLIC_TR_V2_FIXTURE_MODE="1"), public=True)
    assert "FIXTURE_MODE_IN_PUBLIC_RELEASE" not in preflight_activation(e, w.manifest, "CORE", flags(NEXT_PUBLIC_TR_V2_FIXTURE_MODE="1"), public=False)


def test_integrity_failure_blocks_activation_even_with_all_approvals(w):
    e = ev(w, approve_all(w), observed=Observed(source_tree_digest="e" * 64, base_commit_sha="a" * 40, dirty=True))
    assert "CANDIDATE_INTEGRITY" in preflight_activation(e, w.manifest, "CORE", flags(), public=False)


# ---------------------------------------------------------------- determinism and catalogue invariants
def test_evaluation_is_deterministic_and_order_independent(w):
    a = approve_all(w)
    one = ev(w, a).model_dump_json()
    assert ev(w, a).model_dump_json() == one
    assert ev(w, list(reversed(a))).model_dump_json() == one


def test_gate_catalogue_invariants():
    gates = load_gate_definitions(Path(__file__).resolve().parents[2] / "release/gates.json")
    phases = sorted(g.phase for g in gates if g.kind == "PHASE_ACCEPTANCE")
    assert phases == [f"P{i:02d}" for i in range(0, 21)], "every phase P00-P20 is gated exactly once"
    tier = {g.phase: g.tier for g in gates if g.kind == "PHASE_ACCEPTANCE"}
    assert {tier[p] for p in ("P15", "P16", "P17", "P18")} == {"FULL_RESEARCH"} and tier["P19"] == "AI_ENABLED" and tier["P20"] == "CORE"
    assert all(tier[f"P{i:02d}"] == "CORE" for i in range(0, 15))
    ext = [g for g in gates if g.kind == "EXTERNAL_APPROVAL"]
    assert all(g.required_roles for g in ext)
    assert all(g.expiry_required for g in ext if any(k in g.gate_id for k in ("RIGHTS", "LEGAL", "PRIVACY", "AUTH", "HUMAN", "PROVIDER", "BUDGET", "RESEARCH", "DEPLOYMENT")))
    assert {"CORE.PHASE.P21", "CORE.RATIFY.EARLY_PHASES"} <= {g.gate_id for g in ext}
    assert next(g for g in gates if g.gate_id == "CORE.TECH.HOSTED_CI").kind == "EXTERNAL_APPROVAL"
    from app.release.evaluator import REQUIRED_GATES, catalogue_problems
    assert catalogue_problems(gates) == [] and len(REQUIRED_GATES) == len(gates) == 49, "gates.json and the catalogue compiled into the evaluator must agree exactly"
    assert {g.gate_id for g in gates if g.bind_manifest} == {"CORE.PHASE.P21", "CORE.RATIFY.EARLY_PHASES", "CORE.OPS.DEPLOYMENT_APPROVAL"}


def test_real_repo_registry_without_approvals_blocks_every_tier():
    """The checked-in trust root must carry no approver, so a bare checkout can approve nothing."""
    root = Path(__file__).resolve().parents[2]
    tr = root / "release/trust_root.json"
    assert not tr.exists() or json.loads(tr.read_text())["approvers"] == []
    assert not list((root / "release/approvals").glob("*.json")) if (root / "release/approvals").is_dir() else True


# ---------------------------------------------------------------- recovery must not resurrect a withdrawn permission
def test_restoring_an_older_approval_store_cannot_bring_back_a_revoked_permission(w):
    ok, revoke = approve(w, EXT, sequence=1), approve(w, EXT, sequence=2, decision="REVOKE")
    floors = {EXT: 2}                                                                           # the owner's record of the highest sequence ever issued
    assert gate(ev(w, [ok, revoke], sequence_floors=floors), EXT).status == "REVOKED"
    rolled_back = gate(ev(w, [ok], sequence_floors=floors), EXT)                                 # backup restored from before the revocation
    assert rolled_back.status == "INVALID" and "COUNSEL:ROLLBACK_DETECTED" in rolled_back.reasons and not rolled_back.passes
    assert gate(ev(w, [ok]), EXT).status == "APPROVED", "without the owner-held floor the rollback is NOT detectable (documented residual)"
    assert gate(ev(w, [], sequence_floors=floors), EXT).status == "INVALID", "an emptied approval store is also a rollback"
    forged_new = approve(w, EXT, sequence=2, forge=True)
    assert gate(ev(w, [ok, forged_new], sequence_floors=floors), EXT).status == "INVALID", "a forged record cannot satisfy the floor"
    assert gate(ev(w, [ok, approve(w, EXT, sequence=3)], sequence_floors=floors), EXT).status == "APPROVED", "a genuine later decision satisfies it"


# ================================================================ second review round: structural tamper-evidence
from app.release.canonical import canonical_bytes, digest as canon_digest
from app.release.contracts import Approver, GateDefinition
from app.release.evaluator import REQUIRED_GATES, catalogue_problems, gates_digest, parse_progress


def resealed(w, **update):
    return w.manifest.model_copy(update=update).sealed()


def test_removing_the_external_gates_cannot_make_a_tier_eligible_M1(w):
    kept = [g for g in w.gates if g.kind != "EXTERNAL_APPROVAL"]
    m = resealed(w, gates_sha256=gates_digest(kept))                                                     # attacker even re-seals the manifest to the doctored catalogue
    e = ev(w, [], gates=kept, manifest=m)
    assert not any(t.eligible for t in e.tiers.values())
    assert any(i.startswith("GATE_MISSING:CORE.PHASE.P21") for i in e.integrity)
    assert all(not g.passes for g in e.gates), "nothing passes on a catalogue that is not the compiled one"


def test_retyping_external_gates_as_technical_evidence_is_caught_M1(w):
    doctored = [g.model_copy(update={"kind": "TECHNICAL_EVIDENCE", "required_roles": []}) if g.kind == "EXTERNAL_APPROVAL" else g for g in w.gates]
    e = ev(w, [], gates=doctored, manifest=resealed(w, gates_sha256=gates_digest(doctored)))
    assert any(i.startswith("GATE_ALTERED:") for i in e.integrity) and not any(t.eligible for t in e.tiers.values())


@pytest.mark.parametrize("edit", ["tier", "roles", "bind", "extra_gate"])
def test_any_catalogue_edit_is_an_integrity_failure_M1(w, edit):
    gates = list(w.gates)
    i = next(k for k, g in enumerate(gates) if g.gate_id == "CORE.OPS.DEPLOYMENT_APPROVAL")
    if edit == "tier": gates[i] = gates[i].model_copy(update={"tier": "FULL_RESEARCH"})
    elif edit == "roles": gates[i] = gates[i].model_copy(update={"required_roles": ["OWNER"]})
    elif edit == "bind": gates[i] = gates[i].model_copy(update={"bind_manifest": False})
    else: gates.append(GateDefinition(gate_id="CORE.EXTRA.GATE", tier="CORE", kind="TECHNICAL_EVIDENCE", criterion="an extra gate nobody asked for"))
    assert catalogue_problems(gates) and "MANIFEST_TAMPERED" not in ev(w, gates=gates, manifest=resealed(w, gates_sha256=gates_digest(gates))).integrity


def test_a_catalogue_that_differs_from_the_one_in_the_manifest_is_flagged_M1(w):
    gates = [g.model_copy(update={"blocker": "different wording"}) if g.gate_id == "CORE.TECH.BACKEND_SUITE" else g for g in w.gates]
    assert "GATE_CATALOGUE_CHANGED" in ev(w, approve_all(w), gates=gates).integrity


def test_rewriting_technical_evidence_and_resealing_cannot_ride_on_an_old_owner_signature_M2(w):
    approvals = approve_all(w)
    assert ev(w, approvals).tiers["CORE"].eligible
    gid = "CORE.TECH.BACKEND_SUITE"
    f = w.root / "validation" / f"{gid}.json"
    f.write_text(json.dumps({"gate_id": gid, "candidate_digest": CAND, "result": "PASS", "counts": {"forged": 1}}))
    vr = w.manifest.validation_results[gid].model_copy(update={"evidence": EvidenceRef(path=str(f.relative_to(w.root)), sha256=sha256_file(f))})
    m = resealed(w, validation_results={**w.manifest.validation_results, gid: vr})
    e = ev(w, approvals, manifest=m)
    assert e.integrity == [] and gate(e, gid).passes, "the doctored evidence itself looks valid …"
    assert not e.tiers["CORE"].eligible and gate(e, "CORE.PHASE.P21").status == "UNKNOWN" and "OWNER:IGNORED_STALE_MANIFEST" in gate(e, "CORE.PHASE.P21").reasons
    assert gate(e, "CORE.OPS.DEPLOYMENT_APPROVAL").status == "UNKNOWN", "… but the owner signed a different manifest, so the acceptance does not carry over"


def test_editing_a_progress_row_and_resealing_also_voids_the_owner_acceptance_M2(w):
    approvals = approve_all(w)
    row = next(l for l in w.progress.read_text().splitlines() if l.startswith("| P05 |"))
    w.progress.write_text(w.progress.read_text().replace(row, row.replace("OWNER_ACCEPTED (technical/synthetic-fixture scope)", "OWNER_ACCEPTED (full production)")))
    new = next(l for l in w.progress.read_text().splitlines() if l.startswith("| P05 |"))
    rec = w.manifest.phase_acceptance["P05"].model_copy(update={"progress_row_sha256": hashlib.sha256(new.encode()).hexdigest()})
    m = resealed(w, phase_acceptance={**w.manifest.phase_acceptance, "P05": rec})
    e = ev(w, approvals, manifest=m)
    assert gate(e, "CORE.PHASE.P05").passes and not e.tiers["CORE"].eligible and gate(e, "CORE.PHASE.P21").status == "UNKNOWN"


def test_manifest_binding_is_required_exactly_where_the_gate_demands_it(w):
    # a deployment approval with no manifest digest, or another one, is ignored; an ordinary gate does not need one
    assert gate(ev(w, [approve(w, "CORE.OPS.DEPLOYMENT_APPROVAL", role="OWNER", manifest=None), approve(w, "CORE.OPS.DEPLOYMENT_APPROVAL", role="OPERATOR", manifest="e" * 64)]),
                "CORE.OPS.DEPLOYMENT_APPROVAL").status == "UNKNOWN"
    assert gate(ev(w, [approve(w, EXT, manifest=None)]), EXT).status == "APPROVED"


def test_the_evaluation_records_which_anchors_it_used_M3(w):
    e = ev(w, approve_all(w), sequence_floors={EXT: 1}, now_overridden=True)
    a = e.anchors
    assert a.trust_root_sha256 == w.pin and a.trust_root_pin_supplied and a.manifest_digest == w.manifest.manifest_digest and a.gates_sha256 == w.manifest.gates_sha256
    assert a.keyring_key_ids == sorted(w.keyring) and a.sequence_floor_entries == 1 and a.now_supplied_by_caller and "CALLER_SUPPLIED_ANCHORS" in a.note
    assert "NOW_OVERRIDDEN_BY_CALLER" in e.warnings
    bare = ev(w, approve_all(w))
    assert any(x.startswith("ROLLBACK_PROTECTION_ABSENT") for x in bare.warnings), "approved gates with no owner floors must say so"
    assert ev(w, approve_all(w), sequence_floors={g.gate_id: 1 for g in w.gates if g.kind == "EXTERNAL_APPROVAL"}).warnings == []


def test_an_attacker_with_own_keys_trust_root_pin_and_resealed_manifest_gets_an_evaluation_that_cannot_be_mistaken_for_the_owners_M3(w):
    from app.release.approvals import sign
    evil_keys = {k: bytes([i + 1]) * 32 for i, k in enumerate(w.keyring)}
    tr = TrustRoot(approvers=[Approver(approver_id=p.approver_id, roles=p.roles, key_id=p.key_id, key_sha256=hashlib.sha256(evil_keys[p.key_id]).hexdigest(), gates=p.gates, valid_from=p.valid_from)
                              for p in w.trust.approvers])
    m = resealed(w, trust_root_sha256=tr.digest())
    approvals = []
    for g in w.gates:
        if g.kind == "EXTERNAL_APPROVAL":
            for r in g.required_roles:
                a = approve(w, g.gate_id, role=r, manifest=m.manifest_digest)
                approvals.append(sign(a, evil_keys[a.key_id]))
    e = ev(w, approvals, trust_root=tr, trust_root_pin=tr.digest(), keyring=evil_keys, manifest=m)
    assert e.tiers["CORE"].eligible, "internally consistent, so it evaluates as eligible …"
    assert e.anchors.trust_root_sha256 != w.pin and e.anchors.trust_root_sha256 == tr.digest(), "… but the recorded anchors show it is NOT the owner's trust root"
    assert e.anchors.manifest_digest != w.manifest.manifest_digest


# ---------------------------------------------------------------- approvals: time, conflicts, separation, identity, robustness
def test_same_sequence_with_different_content_is_a_conflict_not_first_file_wins(w):
    a = approve(w, EXT, sequence=3, expires=NOW + timedelta(days=30), approval_id="ap-same-id")
    b = approve(w, EXT, sequence=3, expires=NOW + timedelta(days=300), approval_id="ap-same-id")
    assert gate(ev(w, [a, b]), EXT).status == "INVALID" and gate(ev(w, [b, a]), EXT).status == "INVALID"


def test_an_approval_cannot_be_valid_for_more_than_a_business_year(w):
    assert gate(ev(w, [approve(w, EXT, expires=NOW - timedelta(days=2) + timedelta(days=400))]), EXT).status == "APPROVED"
    g = gate(ev(w, [approve(w, EXT, expires=NOW - timedelta(days=2) + timedelta(days=401))]), EXT)
    assert g.status == "INVALID" and "COUNSEL:EXPIRY_TOO_LONG" in g.reasons
    assert gate(ev(w, [approve(w, EXT, expires=datetime(9999, 12, 31, tzinfo=timezone.utc))]), EXT).status == "INVALID"


def test_one_person_cannot_satisfy_two_roles_of_the_same_gate(w):
    both = Approver(approver_id="dual.pat", roles=["COUNSEL", "DPO"], key_id="key-counsel", key_sha256=hashlib.sha256(KEYS["key-counsel"]).hexdigest(), gates=["CORE."], valid_from=NOW - timedelta(days=100))
    tr = TrustRoot(approvers=[*[p for p in w.trust.approvers if p.approver_id not in ("counsel.rao", "dpo.mei")], both])
    gid = "CORE.PRIVACY.DPDP_ASSESSMENT"
    approvals = [approve(w, gid, role="COUNSEL", person="dual.pat", key_id="key-counsel"), approve(w, gid, role="DPO", person="dual.pat", key_id="key-counsel")]
    g = gate(ev(w, approvals, **with_trust(w, tr)), gid)
    assert g.status == "INVALID" and "ROLE_SEPARATION_VIOLATION" in g.reasons and not g.passes
    two = [approve(w, gid, role="COUNSEL"), approve(w, gid, role="DPO")]
    assert gate(ev(w, two), gid).status == "APPROVED"


def test_approver_gate_grants_match_on_segment_boundaries_only():
    p = Approver(approver_id="owner.jane", roles=["OWNER"], key_id="key-owner", key_sha256="a" * 64, gates=["CORE.OPS.DEPLOYMENT_APPROVAL", "AI."], valid_from=NOW)
    assert p.grants("CORE.OPS.DEPLOYMENT_APPROVAL") and p.grants("AI.PROVIDER.APPROVAL") and not p.grants("CORE.OPS.DEPLOYMENT_APPROVAL_X") and not p.grants("AIX.Y")
    q = p.model_copy(update={"gates": ["CORE.OPS.DEPLOY"]})
    assert not q.grants("CORE.OPS.DEPLOYMENT_APPROVAL"), "a truncated name must not grant the longer gate"
    for bad in ("", "core.", "CORE..X", "C ORE", "CORE.*"):
        with pytest.raises(ValidationError):
            Approver(approver_id="owner.jane", roles=["OWNER"], key_id="key-owner", key_sha256="a" * 64, gates=[bad], valid_from=NOW)


@pytest.mark.parametrize("name", ["Assistant:claude", "AI:bot", "TOOL:x", "System:y", "assistant-x", "BOT-3", "owner.jane\n", "ab", " owner.jane"])
def test_machine_looking_or_malformed_principals_are_rejected_in_any_case(name):
    with pytest.raises(ValidationError):
        Approval(approval_id="ap-1", gate_id="CORE.X.Y", tier="CORE", decision="APPROVE", approver_id=name, role="OWNER", candidate_digest=CAND, criterion_digest=CAND, scope="REAL", issued_at=NOW, sequence=1, key_id="key-owner")


def test_hostile_signatures_and_dates_fail_closed_without_crashing_the_evaluation(w):
    a = approve(w, EXT)
    assert gate(ev(w, [a.model_copy(update={"signature": "é" * 64})]), EXT).status == "INVALID"
    assert gate(ev(w, [a.model_copy(update={"signature": ""})]), EXT).status == "INVALID"
    assert gate(ev(w, [a.model_copy(update={"signature": "g" * 10_000})]), EXT).status == "INVALID"


def test_a_missing_key_is_a_named_reason_and_fails_closed(w):
    ring = {k: v for k, v in w.keyring.items() if k != "key-counsel"}
    g = gate(ev(w, [approve(w, EXT)], keyring=ring), EXT)
    assert g.status == "INVALID" and "COUNSEL:IGNORED_KEY_UNAVAILABLE" in g.reasons


def test_self_approval_is_matched_case_insensitively(w):
    m = resealed(w, generated_by="OWNER.JANE")
    g = gate(ev(w, [approve(w, "CORE.PHASE.P21", manifest=m.manifest_digest)], manifest=m), "CORE.PHASE.P21")
    assert g.status == "INVALID" and any("SELF_APPROVAL" in r for r in g.reasons)


def test_multi_role_severity_the_worst_role_decides(w):
    gid = "CORE.PRIVACY.DPDP_ASSESSMENT"
    def combo(a_kw, b_kw):
        return gate(ev(w, [approve(w, gid, role="COUNSEL", **a_kw), approve(w, gid, role="DPO", **b_kw)]), gid).status
    expired = dict(expires=NOW - timedelta(days=1), issued=NOW - timedelta(days=100))
    assert combo(expired, dict(sequence=2, decision="REVOKE")) == "REVOKED"
    assert combo(dict(forge=True), dict(sequence=2, decision="REJECT")) == "INVALID"
    assert combo(dict(decision="REJECT"), expired) == "BLOCKED"
    assert combo(expired, dict(scope="SYNTHETIC_FIXTURE")) == "EXPIRED"
    assert combo(dict(scope="SYNTHETIC_FIXTURE"), {}) == "FIXTURE_ONLY"
    assert combo({}, {}) == "APPROVED"


def test_sequence_floors_can_be_set_per_role_without_wedging_a_healthy_gate(w):
    gid = "CORE.PRIVACY.DPDP_ASSESSMENT"
    approvals = [approve(w, gid, role="COUNSEL", sequence=3), approve(w, gid, role="DPO", sequence=1)]
    assert gate(ev(w, approvals, sequence_floors={f"{gid}:COUNSEL": 3, f"{gid}:DPO": 1}), gid).status == "APPROVED"
    assert gate(ev(w, approvals, sequence_floors={gid: 3}), gid).status == "INVALID", "a gate-wide floor of 3 wedges the role that legitimately sits at 1 (documented; use per-role floors)"
    assert gate(ev(w, [approvals[0]], sequence_floors={f"{gid}:COUNSEL": 3, f"{gid}:DPO": 1}), gid).status == "INVALID"


def test_evidence_links_are_reported_and_symlink_evidence_cannot_escape(w, tmp_path_factory):
    g = gate(ev(w, [approve(w, EXT)]), EXT)
    assert g.evidence_link and g.evidence_link[0].startswith("approval-evidence.pdf@") and g.approver == "counsel.rao"
    outside = tmp_path_factory.mktemp("outside-root") / "outside.txt"; outside.write_text("secret")      # genuinely outside w.root (which IS tmp_path)
    os.symlink(outside, w.root / "link.txt")
    link = EvidenceRef(path="link.txt", sha256=sha256_file(outside))
    r = gate(ev(w, [approve(w, EXT, evidence=[link])]), EXT)
    assert r.status == "INVALID" and "COUNSEL:EVIDENCE_OUTSIDE_ROOT" in r.reasons


# ---------------------------------------------------------------- technical evidence and phase records: strict binding
def swap_technical(w, gid, body, **vr_update):
    f = w.root / "validation" / f"{gid}.json"
    f.write_text(json.dumps(body))
    vr = w.manifest.validation_results[gid].model_copy(update={"evidence": EvidenceRef(path=str(f.relative_to(w.root)), sha256=sha256_file(f)), **vr_update})
    return resealed(w, validation_results={**w.manifest.validation_results, gid: vr})


def test_evidence_written_for_another_gate_does_not_satisfy_this_one_R6(w):
    other = json.loads((w.root / "validation/CORE.TECH.BACKEND_SUITE.json").read_text())
    m = swap_technical(w, "CORE.TECH.USER_JOURNEYS", other)
    g = gate(ev(w, manifest=m), "CORE.TECH.USER_JOURNEYS")
    assert g.status == "INVALID" and "EVIDENCE_FOR_ANOTHER_GATE" in g.reasons


def test_the_manifest_result_and_the_evidence_file_must_agree(w):
    gid = "CORE.TECH.BACKEND_SUITE"
    m = resealed(w, validation_results={**w.manifest.validation_results, gid: w.manifest.validation_results[gid].model_copy(update={"result": "FAIL"})})
    assert gate(ev(w, manifest=m), gid).status == "BLOCKED", "a recorded FAIL is not overridden by a PASS evidence file"


def test_evidence_requirements_are_type_strict_R6(w, monkeypatch):
    strict = [g.model_copy(update={"evidence_requires": {"flag": True}}) if g.gate_id == "CORE.TECH.BACKEND_SUITE" else g for g in w.gates]
    from app.release import evaluator as E
    new = next(g for g in strict if g.gate_id == "CORE.TECH.BACKEND_SUITE")
    monkeypatch.setitem(E.REQUIRED_GATES, new.gate_id, (*E.REQUIRED_GATES[new.gate_id][:5], new.criterion_digest()))      # the catalogue pin is re-pointed only inside this test
    for body_flag, expected in ((True, "VERIFIED_TECHNICAL"), (1, "NOT_RUN"), ("true", "NOT_RUN"), (None, "NOT_RUN")):
        m = swap_technical(w, "CORE.TECH.BACKEND_SUITE", {"gate_id": "CORE.TECH.BACKEND_SUITE", "candidate_digest": CAND, "result": "PASS", "flag": body_flag})
        e = ev(w, gates=strict, manifest=resealed(w, validation_results=m.validation_results, gates_sha256=gates_digest(strict)))
        assert gate(e, "CORE.TECH.BACKEND_SUITE").status == expected, body_flag


def test_a_receipt_belongs_to_its_phase_by_location_and_by_content_R6(w):
    # the P16 receipt reused for P19 (it sits in P16-evidence/) is refused; a receipt with no phase key but the right location is accepted
    src = w.manifest.phase_acceptance["P16"].receipt
    rec = w.manifest.phase_acceptance["P19"].model_copy(update={"receipt": src})
    assert gate(ev(w, manifest=resealed(w, phase_acceptance={**w.manifest.phase_acceptance, "P19": rec})), "AI.PHASE.P19").reasons == ["RECEIPT_CONTENT_MISMATCH"]
    f = w.root / "docs/phase-reports/P19-evidence/owner-acceptance-20261105.json"
    f.write_text(json.dumps({"status": "OWNER_ACCEPTED"}))
    ok = w.manifest.phase_acceptance["P19"].model_copy(update={"receipt": EvidenceRef(path=str(f.relative_to(w.root)), sha256=sha256_file(f))})
    assert gate(ev(w, manifest=resealed(w, phase_acceptance={**w.manifest.phase_acceptance, "P19": ok})), "AI.PHASE.P19").passes


def test_a_duplicate_progress_row_is_flagged_not_silently_resolved(w):
    w.progress.write_text(w.progress.read_text() + "| P04 | injected | x | — | OWNER_ACCEPTED (anything) | YES | e | n |\n")
    assert parse_progress(w.progress.read_text())["P04"].get("duplicate")
    assert gate(ev(w), "CORE.PHASE.P04").reasons == ["DUPLICATE_PROGRESS_ROW"] and gate(ev(w), "CORE.PHASE.P04").status == "INVALID"


def test_accepted_must_be_a_whole_word_and_not_a_prefix(w):
    original_text = w.progress.read_text()
    original = next(l for l in original_text.splitlines() if l.startswith("| P08 |"))
    for status in ("ACCEPTEDISH (pending)", "OWNER_ACCEPTEDLY", "NOT_ACCEPTED"):
        changed = original.replace("OWNER_ACCEPTED (technical/synthetic-fixture scope)", status)
        assert changed != original
        w.progress.write_text(original_text.replace(original, changed))
        rec = w.manifest.phase_acceptance["P08"].model_copy(update={"progress_row_sha256": hashlib.sha256(changed.encode()).hexdigest()})
        g = gate(ev(w, manifest=resealed(w, phase_acceptance={**w.manifest.phase_acceptance, "P08": rec})), "CORE.PHASE.P08")
        assert g.status == "BLOCKED", (status, g.reasons)
    w.progress.write_text(original_text)
    assert gate(ev(w), "CORE.PHASE.P08").passes


def test_integrity_failure_overrides_to_invalid_and_keeps_the_reasons(w):
    e = ev(w, approve_all(w), manifest=w.manifest.model_copy(update={"declared_tier": "AI_ENABLED"}))
    assert {g.status for g in e.gates} <= {"INVALID", "UNKNOWN", "NOT_RUN", "BLOCKED", "EXPIRED", "FIXTURE_ONLY", "REVOKED"}
    assert all(g.status == "INVALID" and "MANIFEST_TAMPERED" in g.reasons for g in e.gates if g.passes is False and g.reasons and "MANIFEST_TAMPERED" in g.reasons)
    assert not any(g.passes for g in e.gates)


# ---------------------------------------------------------------- canonical form: golden vectors (digests must not drift silently)
def test_canonical_json_golden_vectors():
    obj = {"b": [1, 2.5, "é"], "a": {"z": None, "y": True}, "c": "x"}
    assert canonical_bytes(obj) == b'{"a":{"y":true,"z":null},"b":[1,2.5,"\\u00e9"],"c":"x"}'
    assert canon_digest(obj) == "c505e89b3f25a2aae21d560af38e2cbc5b414a3b84aff90cd506082f5c37a6b0"
    assert canon_digest({"a": 1}) == "015abd7f5cc57a2dd94b7590f04ad8084273905ee33ec5cebeae62276a97f862"
    assert canonical_bytes({"a": 1}) == b'{"a":1}'


def test_a_signature_computed_outside_this_code_verifies_golden_vector():
    body = {"approval_id": "ap-golden", "gate_id": "G", "n": 1}
    key = b"k" * 32
    expected = hmac.new(key, b'{"approval_id":"ap-golden","gate_id":"G","n":1}', hashlib.sha256).hexdigest()
    assert hmac.new(key, canonical_bytes(body), hashlib.sha256).hexdigest() == expected, "canonical form (sorted keys, no spaces, ascii) is part of the signature contract"


# ---------------------------------------------------------------- preflight: one flag model, parity with the application's own parsers
import subprocess, sys
from app.release.evaluator import parse_ai_enabled, parse_auto_scan, parse_scheduler_disabled

REPO_BACKEND = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("raw", ["1", "true", "TRUE", "yes", "YES", "0", "false", "", " 1", "1 ", "on", "True ", "no", "enabled"])
def test_flag_parsers_agree_with_the_application_for_every_spelling(raw):
    """The release preflight must parse DISABLE_SCHEDULER / AUTO_SCAN_ON_STARTUP / AI_ENABLED exactly as the running application does."""
    code = ("import os\nfrom app import config\nfrom app.ops.config import ai_enabled_from_env as ops\nfrom app.ai import policy\n"
            "print(config.DISABLE_SCHEDULER, config.AUTO_SCAN_ON_STARTUP, policy.ai_enabled())")
    env = {**{k: v for k, v in os.environ.items() if not k.startswith(("TR_", "NEXT_PUBLIC_TR_"))}, "DISABLE_SCHEDULER": raw, "AUTO_SCAN_ON_STARTUP": raw, "AI_ENABLED": raw, "PYTHONPATH": str(REPO_BACKEND)}
    r = subprocess.run([sys.executable, "-c", code.replace("from app.ops.config import ai_enabled_from_env as ops\n", "")], cwd=REPO_BACKEND, env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-400:]
    app_sched, app_scan, app_ai = r.stdout.split()[-3:]
    flags = {"DISABLE_SCHEDULER": raw, "AUTO_SCAN_ON_STARTUP": raw, "AI_ENABLED": raw}
    assert (str(parse_scheduler_disabled(flags)), str(parse_auto_scan(flags)), str(parse_ai_enabled(flags))) == (app_sched, app_scan, app_ai), raw


def pf(w, flags, *, approvals=None, tier="CORE", public=True, **kw):
    kw.setdefault("observed", Observed(source_tree_digest=CAND, base_commit_sha="a" * 40, dirty=True))
    kw.setdefault("sequence_floors", {g.gate_id: 1 for g in w.gates if g.kind == "EXTERNAL_APPROVAL"})
    e = ev(w, approve_all(w) if approvals is None else approvals, **kw)
    m = kw.get("manifest", w.manifest)
    return preflight_activation(e, m, tier, flags, public=public)


def test_preflight_clear_only_for_the_declared_clean_configuration(w):
    assert pf(w, flags()) == []
    assert pf(w, {}) == [], "an empty environment is the defaults: scheduler off, no scan, no AI"


@pytest.mark.parametrize("flag,value,expected", [
    ("DISABLE_SCHEDULER", " 1", "UNAPPROVED_SCAN_OR_SCHEDULER"), ("DISABLE_SCHEDULER", "1 ", "UNAPPROVED_SCAN_OR_SCHEDULER"), ("DISABLE_SCHEDULER", "0", "UNAPPROVED_SCAN_OR_SCHEDULER"),
    ("DISABLE_SCHEDULER", "false", "UNAPPROVED_SCAN_OR_SCHEDULER"), ("DISABLE_SCHEDULER", "", "UNAPPROVED_SCAN_OR_SCHEDULER"),
    ("AUTO_SCAN_ON_STARTUP", "TRUE", "UNAPPROVED_SCAN_OR_SCHEDULER"), ("AUTO_SCAN_ON_STARTUP", "yes", "UNAPPROVED_SCAN_OR_SCHEDULER"), ("TR_LEGACY_SCAN_ENABLED", "1", "UNAPPROVED_SCAN_OR_SCHEDULER"),
    ("TR_MONITOR_DELIVERY_ENABLED", "1", "EXTERNAL_DELIVERY_FLAG"),
    ("AI_ENABLED", " True ", "TIER_ESCALATION_BY_FLAGS"), ("NEXT_PUBLIC_TR_V2_ASSISTANT", "1", "TIER_ESCALATION_BY_FLAGS"), ("TR_ASSISTANT_PROVIDER", "openai", "TIER_ESCALATION_BY_FLAGS"),
    ("TR_CONTEXT_LLM_EXTRACTION", "1", "TIER_ESCALATION_BY_FLAGS"), ("TR_ASSISTANT_FIXTURE_MODE", "1", "TIER_ESCALATION_BY_FLAGS"),
    ("NEXT_PUBLIC_TR_V2_LAB", "yes", "TIER_ESCALATION_BY_FLAGS"), ("TR_CANDIDATE_MODELS_FIXTURE_MODE", "1", "TIER_ESCALATION_BY_FLAGS"), ("TR_P18_OPTIONAL_FIXTURE_MODE", "1", "TIER_ESCALATION_BY_FLAGS"),
    ("TR_OPS_FIXTURE_MODE", "1", "FIXTURE_MODE_IN_PUBLIC_RELEASE"), ("TR_CONTEXT_FIXTURE_MODE", "1", "FIXTURE_MODE_IN_PUBLIC_RELEASE"), ("TR_MONITOR_FIXTURE_MODE", "1", "FIXTURE_MODE_IN_PUBLIC_RELEASE"),
    ("TR_SCAN_FIXTURE_MODE", "1", "FIXTURE_MODE_IN_PUBLIC_RELEASE"), ("TR_MARKET_FIXTURE_MODE", "1", "FIXTURE_MODE_IN_PUBLIC_RELEASE"), ("NEXT_PUBLIC_TR_V2_FIXTURE_MODE", "1", "FIXTURE_MODE_IN_PUBLIC_RELEASE"),
    ("TR_SOMETHING_NEW_ENABLED", "1", "UNKNOWN_RELEASE_FLAG"), ("NEXT_PUBLIC_TR_V2_SURPRISE", "1", "UNKNOWN_RELEASE_FLAG"),
])
def test_every_flag_the_application_honours_is_classified_by_preflight(w, flag, value, expected):
    assert expected in pf(w, flags(**{flag: value}), approvals=[a for a in approve_all(w) if a.gate_id != "CORE.OPS.DEPLOYMENT_APPROVAL"] if expected == "UNAPPROVED_SCAN_OR_SCHEDULER" else None)


def test_path_like_settings_and_core_capability_flags_and_the_kill_switch_are_allowed(w):
    ok = flags(TR_SERVING_DB_PATH="/var/x.db", TR_CONTEXT_BLOB_ROOT="/var/b", TR_OPS_REQUESTS_PER_MINUTE="120", NEXT_PUBLIC_TR_V2_ENABLED="1", NEXT_PUBLIC_TR_V2_EVIDENCE="1", TR_CANDIDATE_MODELS_KILL="1")
    assert pf(w, ok) == []


def test_fixture_flags_are_only_checked_for_public_release_and_scan_flags_pass_with_the_deployment_approval(w):
    assert "FIXTURE_MODE_IN_PUBLIC_RELEASE" not in pf(w, flags(TR_OPS_FIXTURE_MODE="1"), public=False)
    assert "UNAPPROVED_SCAN_OR_SCHEDULER" not in pf(w, flags(DISABLE_SCHEDULER="0"))        # with the full approval set the deployment gate passes


def test_flags_that_differ_from_the_manifest_are_a_violation(w):
    assert "FLAGS_DIFFER_FROM_MANIFEST" in pf(w, flags(AI_ENABLED="false ", AUTO_SCAN_ON_STARTUP="False"))
    assert "FLAGS_DIFFER_FROM_MANIFEST" not in pf(w, flags())


def test_the_two_fixture_and_ai_flag_sets_do_not_overlap_in_surprising_ways():
    from app.release.evaluator import AI_FLAGS, CORE_FLAGS, RESEARCH_FLAGS
    assert not (AI_FLAGS & RESEARCH_FLAGS) and not (CORE_FLAGS & (AI_FLAGS | RESEARCH_FLAGS))


# ---------------------------------------------------------------- survivors of the first full mutation run
def test_mixed_real_and_synthetic_evidence_is_approved_only_when_at_least_one_item_is_real(w):
    real, syn = w.evidence, w.evidence.model_copy(update={"synthetic": True})
    assert gate(ev(w, [approve(w, EXT, evidence=[syn, real])]), EXT).status == "APPROVED"
    assert gate(ev(w, [approve(w, EXT, evidence=[syn, syn])]), EXT).status == "FIXTURE_ONLY"


def test_the_reported_expiry_of_a_multi_role_gate_is_the_earliest_one(w):
    gid = "CORE.PRIVACY.DPDP_ASSESSMENT"
    soon, late = NOW + timedelta(days=10), NOW + timedelta(days=200)
    g = gate(ev(w, [approve(w, gid, role="COUNSEL", expires=late), approve(w, gid, role="DPO", expires=soon)]), gid)
    assert g.status == "APPROVED" and g.expiry == soon, "the gate lapses when its first approval does"


def test_revoked_outranks_invalid_which_outranks_blocked_in_a_multi_role_gate(w):
    gid = "CORE.PRIVACY.DPDP_ASSESSMENT"
    def two(counsel, dpo):
        return gate(ev(w, [approve(w, gid, role="COUNSEL", **counsel), approve(w, gid, role="DPO", **dpo)]), gid).status
    assert two(dict(sequence=2, decision="REVOKE"), dict(forge=True)) == "REVOKED"
    assert two(dict(forge=True), dict(sequence=2, decision="REVOKE")) == "REVOKED"
    assert two(dict(forge=True), dict(decision="REJECT")) == "INVALID"
    assert two(dict(decision="REJECT"), dict(forge=True)) == "INVALID"


def test_a_receipt_in_the_wrong_evidence_directory_is_refused_even_when_its_content_is_perfect(w):
    good = w.root / "docs/phase-reports/P19-evidence/owner-acceptance-20261105.json"
    good.write_text(json.dumps({"phase": "P19", "status": "OWNER_ACCEPTED"}))
    elsewhere = w.root / "docs/phase-reports/P16-evidence/looks-right.json"
    elsewhere.write_text(good.read_text())
    rec = w.manifest.phase_acceptance["P19"].model_copy(update={"receipt": EvidenceRef(path=str(elsewhere.relative_to(w.root)), sha256=sha256_file(elsewhere))})
    g = gate(ev(w, manifest=resealed(w, phase_acceptance={**w.manifest.phase_acceptance, "P19": rec})), "AI.PHASE.P19")
    assert g.status == "INVALID" and g.reasons == ["RECEIPT_CONTENT_MISMATCH"], "content says P19 and is perfect, but it is stored under P16: location binds a receipt to its phase"


# ================================================================ round 2 repairs
def test_the_catalogue_pin_covers_the_criterion_text_requirements_and_expiry_flags_N8(w):
    for edit in ({"criterion": "A much weaker requirement than the one reviewed."}, {"expiry_required": False}, {"evidence_requires": {"x": 1}}):
        gates = [g.model_copy(update=edit) if g.gate_id == "CORE.LEGAL.REGULATORY_CLASSIFICATION" else g for g in w.gates]
        if "evidence_requires" in edit:
            gates = [g.model_copy(update=edit) if g.gate_id == "CORE.TECH.CANDIDATE_IDENTITY" else g for g in w.gates]
        problems = catalogue_problems(gates)
        assert problems and problems[0].startswith("GATE_ALTERED:"), edit


def test_an_unreadable_approval_file_makes_every_tier_ineligible_because_it_may_have_been_a_revoke_N3(w):
    approvals = approve_all(w)
    assert ev(w, approvals).tiers["CORE"].eligible
    e = ev(w, approvals, quarantined=["zz_revoke.json:ValidationError"])
    assert "APPROVAL_STORE_UNREADABLE" in e.integrity and not any(t.eligible for t in e.tiers.values()) and e.quarantined == ["zz_revoke.json:ValidationError"]


def test_an_evaluation_that_never_observed_the_tree_or_used_an_in_tree_trust_root_is_ineligible_N1_F1(w):
    approvals = approve_all(w)
    none = ev(w, approvals, observed_required=True)
    assert "TREE_NOT_OBSERVED" in none.integrity and not none.tiers["CORE"].eligible and none.anchors.observed is False
    seen = ev(w, approvals, observed_required=True, observed=Observed(source_tree_digest=CAND, base_commit_sha="a" * 40, dirty=True))
    assert seen.tiers["CORE"].eligible and seen.anchors.observed is True
    in_tree = ev(w, approvals, observed_required=True, observed=Observed(source_tree_digest=CAND, base_commit_sha="a" * 40, dirty=True), provenance={"trust_root_in_worktree": True, "tree_root": "/t", "code_root": "/c", "pin_source": "env"})
    assert "TRUST_ROOT_IN_WORKTREE" in in_tree.integrity and not in_tree.tiers["CORE"].eligible
    assert (in_tree.anchors.tree_root, in_tree.anchors.code_root, in_tree.anchors.pin_source, in_tree.anchors.trust_root_in_worktree) == ("/t", "/c", "env", True)


def test_preflight_requires_observation_and_owner_floors_N1_F4(w):
    obs = Observed(source_tree_digest=CAND, base_commit_sha="a" * 40, dirty=True)
    e = ev(w, approve_all(w), observed=obs)
    assert "ROLLBACK_PROTECTION_ABSENT" in preflight_activation(e, w.manifest, "CORE", flags(), public=True)
    unobserved = ev(w, approve_all(w), sequence_floors={g.gate_id: 1 for g in w.gates if g.kind == "EXTERNAL_APPROVAL"})
    assert "CANDIDATE_NOT_OBSERVED" in preflight_activation(unobserved, w.manifest, "CORE", flags(), public=True)
    assert pf(w, flags()) == []


def test_a_partial_floor_set_still_warns_for_every_approved_gate_without_a_floor_N9(w):
    e = ev(w, approve_all(w), sequence_floors={EXT: 1})
    missing = [x for x in e.warnings if x.startswith("ROLLBACK_PROTECTION_ABSENT:")]
    approved = [g.gate_id for g in e.gates if g.kind == "EXTERNAL_APPROVAL" and g.status == "APPROVED"]
    assert sorted(x.split(":", 1)[1] for x in missing) == sorted(set(approved) - {EXT})


def test_a_receipt_that_is_valid_json_but_not_an_object_is_invalid_not_a_crash_N10(w):
    f = w.root / "docs/phase-reports/P19-evidence/owner-acceptance-20261105.json"
    f.write_text("[]")
    rec = w.manifest.phase_acceptance["P19"].model_copy(update={"receipt": EvidenceRef(path=str(f.relative_to(w.root)), sha256=sha256_file(f))})
    assert gate(ev(w, manifest=resealed(w, phase_acceptance={**w.manifest.phase_acceptance, "P19": rec})), "AI.PHASE.P19").reasons == ["RECEIPT_NOT_AN_OBJECT"]


@pytest.mark.parametrize("flag", ["TR_ASSISTANT_PROVIDER_URL", "TR_SOMETHING_HOST", "TR_X_PORT", "TR_OPS_AUTH_MODE"])
def test_url_host_and_port_style_settings_are_not_silently_allowed_N9(w, flag):
    assert "UNKNOWN_RELEASE_FLAG" in pf(w, flags(**{flag: "x"}))


def test_role_separation_is_case_insensitive_and_covers_shared_keys_F1_X07_X08(w):
    gid = "CORE.PRIVACY.DPDP_ASSESSMENT"
    def trust(people):
        return TrustRoot(approvers=[*[p for p in w.trust.approvers if p.approver_id not in ("counsel.rao", "dpo.mei")], *people])
    key = hashlib.sha256(KEYS["key-counsel"]).hexdigest()
    mk = lambda i, roles, kid="key-counsel": Approver(approver_id=i, roles=roles, key_id=kid, key_sha256=hashlib.sha256(KEYS[kid]).hexdigest(), gates=["CORE."], valid_from=NOW - timedelta(days=100))
    # same human, ids differing only in case
    tr = trust([mk("Pat.Doe", ["COUNSEL"]), mk("pat.doe", ["DPO"])])
    a = [approve(w, gid, role="COUNSEL", person="Pat.Doe", key_id="key-counsel"), approve(w, gid, role="DPO", person="pat.doe", key_id="key-counsel")]
    assert "ROLE_SEPARATION_VIOLATION" in gate(ev(w, a, **with_trust(w, tr)), gid).reasons
    # two different people sharing one key
    tr = trust([mk("pat.doe", ["COUNSEL"]), mk("sam.roe", ["DPO"])])
    a = [approve(w, gid, role="COUNSEL", person="pat.doe", key_id="key-counsel"), approve(w, gid, role="DPO", person="sam.roe", key_id="key-counsel")]
    g = gate(ev(w, a, **with_trust(w, tr)), gid)
    assert g.status == "INVALID" and "ROLE_SEPARATION_VIOLATION" in g.reasons


def test_the_dead_assertion_and_always_true_filter_from_round_one_are_gone():
    text = Path(__file__).read_text()
    dead, always = " if " + "False else None", "or " + "True}"                # assembled so this test does not match itself
    assert dead not in text and always not in text


# ---------------------------------------------------------------- round-three security review (M6, R4)
DEPLOY = "CORE.OPS.DEPLOYMENT_APPROVAL"


def deploy_approvals(w, **over):
    roles = next(g for g in w.gates if g.gate_id == DEPLOY).required_roles
    return [approve(w, DEPLOY, role=r, **over) for r in roles]


@pytest.mark.parametrize("floors", [{DEPLOY: 0}, {DEPLOY: True}, {DEPLOY: "1"}, {DEPLOY: 1.0}, {f"{DEPLOY}:OWNER": 1}, {f"{DEPLOY}:OPERATOR": 1}, {f"{DEPLOY}:OWNER": 0, f"{DEPLOY}:OPERATOR": 1}])
def test_a_floor_that_does_not_cover_every_required_role_with_a_real_integer_still_warns_M6(w, floors):
    e = ev(w, deploy_approvals(w), sequence_floors=floors)
    assert gate(e, DEPLOY).status == "APPROVED"
    assert f"ROLLBACK_PROTECTION_ABSENT:{DEPLOY}" in e.warnings, floors


@pytest.mark.parametrize("floors", [{DEPLOY: 1}, {f"{DEPLOY}:OWNER": 1, f"{DEPLOY}:OPERATOR": 1}, {f"{DEPLOY}:OWNER": 1, DEPLOY: 1}])
def test_a_floor_for_every_role_or_gate_wide_removes_the_warning_M6(w, floors):
    assert f"ROLLBACK_PROTECTION_ABSENT:{DEPLOY}" not in ev(w, deploy_approvals(w), sequence_floors=floors).warnings


def test_deleting_one_roles_revoke_from_the_store_is_caught_by_a_floor_for_that_role_M6(w):
    roles = next(g for g in w.gates if g.gate_id == DEPLOY).required_roles
    owner, operator = roles[0], roles[1]
    approvals = [approve(w, DEPLOY, role=owner), approve(w, DEPLOY, role=operator, sequence=1)]
    # the operator revoked at sequence 2 and that record was deleted from the store: only a floor for THAT role notices
    assert gate(ev(w, approvals, sequence_floors={f"{DEPLOY}:{operator}": 2}), DEPLOY).status == "INVALID"
    partial = ev(w, approvals, sequence_floors={f"{DEPLOY}:{owner}": 1})
    assert gate(partial, DEPLOY).status == "APPROVED" and f"ROLLBACK_PROTECTION_ABSENT:{DEPLOY}" in partial.warnings, "the gap is at least reported, never silent"


def test_two_key_ids_sharing_one_secret_are_one_key_for_role_separation_R4(w):
    gid = "CORE.PRIVACY.DPDP_ASSESSMENT"
    clone = hashlib.sha256(KEYS["key-counsel"]).hexdigest()
    keyring = {**w.keyring, "key-clone": KEYS["key-counsel"]}
    people = [p for p in w.trust.approvers if p.approver_id not in ("counsel.rao", "dpo.mei")]
    tr = TrustRoot(approvers=[*people,
        Approver(approver_id="pat.doe", roles=["COUNSEL"], key_id="key-counsel", key_sha256=clone, gates=["CORE."], valid_from=NOW - timedelta(days=100)),
        Approver(approver_id="sam.roe", roles=["DPO"], key_id="key-clone", key_sha256=clone, gates=["CORE."], valid_from=NOW - timedelta(days=100))])
    a = [approve(w, gid, role="COUNSEL", person="pat.doe", key_id="key-counsel"), approve(w, gid, role="DPO", person="sam.roe", key_id="key-clone", key=KEYS["key-counsel"])]
    g = gate(ev(w, a, keyring=keyring, **with_trust(w, tr)), gid)
    assert g.status == "INVALID" and "ROLE_SEPARATION_VIOLATION" in g.reasons and not g.passes


# ---------------------------------------------------------------- final test-quality review (M1-M9 of that review)
def phase_gate(w, phase):
    return next(g.gate_id for g in w.gates if g.kind == "PHASE_ACCEPTANCE" and g.phase == phase)


def test_a_missing_progress_row_is_unknown_not_verified_FQ1(w):
    w.progress.write_text("\n".join(l for l in w.progress.read_text().splitlines() if not l.startswith("| P09 |")) + "\n")
    g = gate(ev(w), phase_gate(w, "P09"))
    assert g.status == "UNKNOWN" and g.reasons == ["PROGRESS_ROW_MISSING"] and not g.passes


def test_a_receipt_that_is_not_json_is_invalid_not_verified_FQ1(w):
    f = w.root / "docs/phase-reports/P19-evidence/owner-acceptance-20261105.json"
    f.write_text("this is { not json")
    rec = w.manifest.phase_acceptance["P19"].model_copy(update={"receipt": EvidenceRef(path=str(f.relative_to(w.root)), sha256=sha256_file(f))})
    g = gate(ev(w, manifest=resealed(w, phase_acceptance={**w.manifest.phase_acceptance, "P19": rec})), phase_gate(w, "P19"))
    assert g.status == "INVALID" and g.reasons == ["RECEIPT_NOT_JSON"] and not g.passes


def test_technical_evidence_that_is_not_json_is_invalid_not_verified_FQ1(w):
    gid = "CORE.TECH.BACKEND_SUITE"
    f = w.root / "validation" / f"{gid}.json"
    f.write_text("PASS (this is prose, not a record)")
    vr = w.manifest.validation_results[gid].model_copy(update={"evidence": EvidenceRef(path=str(f.relative_to(w.root)), sha256=sha256_file(f))})
    g = gate(ev(w, manifest=resealed(w, validation_results={**w.manifest.validation_results, gid: vr})), gid)
    assert g.status == "INVALID" and g.reasons == ["EVIDENCE_NOT_JSON"] and not g.passes


def test_ai_flags_under_a_full_research_request_are_tier_escalation_FQ2(w):
    full = resealed(w, declared_tier="FULL_RESEARCH")
    assert "TIER_ESCALATION_BY_FLAGS" in pf(w, flags(AI_ENABLED="true"), tier="FULL_RESEARCH", manifest=full)
    assert "TIER_ESCALATION_BY_FLAGS" not in pf(w, flags(NEXT_PUBLIC_TR_V2_LAB="1"), tier="FULL_RESEARCH", manifest=full), "research flags are what FULL_RESEARCH is for"
    assert "TIER_ESCALATION_BY_FLAGS" in pf(w, flags(NEXT_PUBLIC_TR_V2_LAB="1"), tier="CORE")


from app.release.evaluator import AI_FLAGS, RESEARCH_FLAGS  # noqa: E402


@pytest.mark.parametrize("flag", sorted(AI_FLAGS - {"AI_ENABLED"}))
def test_every_ai_flag_implies_the_ai_tier_FQ13(flag):
    assert implied_tier(flags(**{flag: "1"})) == "AI_ENABLED", flag


@pytest.mark.parametrize("flag", sorted(RESEARCH_FLAGS))
def test_every_research_flag_implies_the_research_tier_FQ13(flag):
    assert implied_tier(flags(**{flag: "1"})) == "FULL_RESEARCH", flag


@pytest.mark.parametrize("falsy", ["0", "false", "no", "off", "FALSE", " Off ", ""])
def test_explicitly_falsy_research_flags_do_not_escalate_FQ13(falsy):
    assert implied_tier(flags(NEXT_PUBLIC_TR_V2_LAB=falsy)) == "CORE"


def test_a_naive_timestamp_is_refused_so_it_is_never_read_as_host_local_time_FQ9(w):
    body = approve(w, EXT).model_dump(mode="json")
    for field in ("issued_at", "expires_at"):
        naive = {**body, field: "2026-11-01T00:00:00"}
        with pytest.raises(ValidationError):
            Approval.model_validate(naive)
    manifest = w.manifest.model_dump(mode="json")
    with pytest.raises(ValidationError):
        ReleaseManifest.model_validate({**manifest, "generated_at": "2026-11-01T00:00:00"})
    from app.release.canonical import utc
    with pytest.raises(ValueError):
        utc(datetime(2026, 11, 1))
    assert utc(datetime(2026, 11, 1, 5, 30, tzinfo=timezone(timedelta(hours=5, minutes=30)))).hour == 0, "an aware instant is converted exactly"


@pytest.mark.parametrize("scope", ["synthetic_fixture", "real", "FIXTURE", "SYNTHETIC", "", "PRODUCTION"])
def test_an_unknown_approval_scope_is_refused_not_treated_as_real_FQ9(w, scope):
    with pytest.raises(ValidationError):
        Approval.model_validate({**approve(w, EXT).model_dump(mode="json"), "scope": scope})


def test_signatures_are_compared_with_hmac_compare_digest_not_a_plain_equality_FQ16(w, monkeypatch):
    """Equal for any string, so only a spy can tell: a plain == would leak timing, and the harness could not otherwise tell the two apart."""
    import hmac as hmac_module
    real, calls = hmac_module.compare_digest, []
    monkeypatch.setattr(hmac_module, "compare_digest", lambda a, b: (calls.append(1), real(a, b))[1])
    assert gate(ev(w, [approve(w, EXT)]), EXT).status == "APPROVED"
    assert calls, "signature_ok must go through hmac.compare_digest"
    assert gate(ev(w, [approve(w, EXT, forge=True)]), EXT).status == "INVALID"
