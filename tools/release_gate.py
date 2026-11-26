#!/usr/bin/env python3
"""P21 operator CLI: candidate identity, manifest, gate evaluation, activation preflight and handover. Offline; performs no deployment, scan or network call.

TR_RELEASE_ROOT (tests only) points the tool at another working tree; the code is always imported from the repository this file lives in."""
import argparse
import importlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
ROOT = Path(os.environ.get("TR_RELEASE_ROOT") or HERE).resolve()
sys.path.insert(0, str(HERE / "backend"))
for k, v in (("AUTO_SCAN_ON_STARTUP", "false"), ("DISABLE_SCHEDULER", "1")):
    os.environ.setdefault(k, v)
from app.release import candidate as C                      # noqa: E402
from app.release.canonical import sha256_file, write_text_safely   # noqa: E402
from app.release.contracts import (Approval, EvidenceRef, HandoverReport, PhaseRecord, ReleaseManifest, TrustRoot, ValidationResult, WorktreeState)  # noqa: E402
from app.release.evaluator import (catalogue_problems, evaluate, gates_digest, load_gate_definitions, Observed, parse_progress, preflight_activation)  # noqa: E402

METHODS = {"legacy_v1_scoring": ("app.scans.generations", "POLICY_VERSION"), "serving_api": ("app.serving.service", "API_VERSION"),
           "snapshot": ("app.serving.snapshot", "SNAPSHOT_VERSION"), "archive": ("app.research.archive_contracts", "SCHEMA_VERSION"),
           "replay": ("app.research.archive_contracts", "REPLAY_VERSION"), "lab_engine": ("app.research.lab.contracts", "ENGINE_VERSION"),
           "event_study_engine": ("app.research.event_study.contracts", "ENGINE_VERSION"), "candidate_engine": ("app.research.candidates.contracts", "ENGINE_VERSION"),
           "assistant_policy": ("app.ai.contracts", "POLICY_VERSION")}
# The release configuration this candidate declares: everything optional OFF, scans/scheduler OFF, no fixture mode.
RELEASE_FLAGS = {"AUTO_SCAN_ON_STARTUP": "false", "DISABLE_SCHEDULER": "1", "AI_ENABLED": "false"}


def rel(p: Path) -> str:
    return str(Path(p).resolve().relative_to(ROOT))


def ref(p: Path, synthetic=False) -> EvidenceRef:
    return EvidenceRef(path=rel(p), sha256=sha256_file(p), synthetic=synthetic)


def method_versions() -> dict[str, str]:
    out = {}
    for name, (mod, attr) in METHODS.items():
        try:
            out[name] = str(getattr(importlib.import_module(mod), attr))
        except Exception:                                         # a missing constant is reported, not guessed
            out[name] = "UNAVAILABLE"
    return out


def openapi_hash() -> tuple[str, int]:
    from app.main import app
    from app.release.canonical import digest
    spec = app.openapi()
    return digest(spec), len(spec["paths"])


def phase_records() -> dict[str, PhaseRecord]:
    progress = parse_progress((ROOT / "docs/IMPLEMENTATION_PROGRESS.md").read_text())
    recs = {}
    for p in progress:
        ev = ROOT / f"docs/phase-reports/{p}-evidence"
        receipts = sorted(ev.glob("owner-acceptance-*.json")) if ev.is_dir() else []
        report = ROOT / f"docs/phase-reports/{p}.md"
        recs[p] = PhaseRecord(phase=p, receipt=ref(receipts[-1]) if receipts else None, report=ref(report) if report.is_file() else None, progress_row_sha256=progress[p]["sha256"])
    return recs


def outside_tree(path, what) -> Path:
    p = Path(path).resolve()
    if p.is_relative_to(ROOT) or p.is_relative_to(HERE):
        raise SystemExit(f"{what} must live outside the worktree")
    return p


def load_keyring(path):
    if not path:
        return {}
    return {k: bytes.fromhex(v) for k, v in json.loads(outside_tree(path, "keyring").read_text()).items()}


def load_floors(path):
    """Owner-held {gate_id or 'gate_id:ROLE': highest decision sequence ever issued}; outside the worktree like the keyring."""
    if not path:
        return {}
    raw = json.loads(outside_tree(path, "sequence floors").read_text())
    if not isinstance(raw, dict):
        raise SystemExit("REFUSED: the sequence floors file must be a JSON object of {gate_id or 'gate_id:ROLE': integer >= 1}")
    bad = [k for k, v in raw.items() if type(v) is not int or v < 1]
    if bad:
        raise SystemExit("REFUSED: a sequence floor must be an integer of at least 1 (a bool, string, float or 0 protects nothing): " + ", ".join(map(str, bad[:5])))
    return dict(raw)


def expected_digest(args) -> str | None:
    """The digest the OWNER approved: from a sealed manifest or stated explicitly. A candidate JSON read from disk is untrusted until it matches this."""
    if args.manifest and args.expect_digest:
        raise SystemExit("REFUSED: give --manifest or --expect-digest, not both")
    if args.manifest:
        man = ReleaseManifest.model_validate_json(args.manifest.read_text())
        if man.manifest_digest != man.compute_digest():
            raise SystemExit("REFUSED: the manifest is not internally consistent (MANIFEST_TAMPERED)")
        return man.source_tree_digest
    return args.expect_digest


def bound_candidate(args):
    """-> candidate dict, refusing a stored candidate JSON that is not bound to an approved digest."""
    want = expected_digest(args)
    if not want:
        raise SystemExit("REFUSED: give --expect-digest (the digest the OWNER approved; the real anchor) or --manifest (only checked for internal consistency, so anyone who can write it can set the digest)")
    if args.candidate is None:
        cand = C.build_candidate(ROOT)
    else:
        cand = json.loads(args.candidate.read_text())
        if not isinstance(cand, dict):
            print(json.dumps({"ok": False, "error": "the candidate JSON must be an object"})); sys.exit(1)
    try:
        C.require_sealed(cand)
    except C.CandidateError as exc:
        print(json.dumps({"ok": False, "error": str(exc)})); sys.exit(1)
    if want and cand["source_tree_digest"] != want:
        print(json.dumps({"ok": False, "error": "CANDIDATE_DIGEST_DIFFERS_FROM_APPROVED", "candidate": cand["source_tree_digest"], "approved": want})); sys.exit(1)
    return cand


def build_manifest(args) -> ReleaseManifest:
    cand = C.build_candidate(ROOT)
    if cand["blockers"]:
        raise SystemExit("Candidate has blockers: " + "; ".join(cand["blockers"][:6]))
    gates = load_gate_definitions(ROOT / "release/gates.json")
    problems = catalogue_problems(gates)
    if problems:
        raise SystemExit("Gate catalogue differs from the one compiled into the evaluator: " + ", ".join(problems[:6]))
    evid = Path(args.evidence).resolve()
    results = {}
    for f in sorted((evid / "validation").glob("*.json")) if (evid / "validation").is_dir() else []:
        d = json.loads(f.read_text())
        results[d["gate_id"]] = ValidationResult(gate_id=d["gate_id"], result=d["result"], evidence=ref(f), counts=d.get("counts", {}))
    rollback = [ref(f) for f in sorted((evid / "drills").glob("*.json"))] if (evid / "drills").is_dir() else []
    schema_hash, paths = openapi_hash()
    trust = ROOT / "release/trust_root.json"
    return ReleaseManifest(
        generated_by=args.generated_by, generated_at=datetime.now(timezone.utc), base_commit_sha=cand["base_commit_sha"],
        worktree=WorktreeState(dirty=cand["dirty"], tracked_modified=cand["tracked_modified"], untracked=cand["untracked"], deleted=cand["deleted"]),
        source_tree_digest=cand["source_tree_digest"], source_file_count=cand["file_count"], candidate_id="WORKTREE-" + cand["source_tree_digest"][:16],
        declared_tier=args.tier, phase_acceptance=phase_records(), feature_flags=RELEASE_FLAGS, data_rights_approvals=[],
        method_version=method_versions(), api_schema_hash=schema_hash,
        db_migration_state={"mechanism": "idempotent per-store schema creation", "production_migrations": "NOT_EXECUTED", "openapi_paths": str(paths)},
        observability_config={"telemetry": "content-free bounded counters", "alerting": "UNCONFIGURED", "hosted_monitoring": "NOT_CONFIGURED"},
        rollback_artifacts=rollback, validation_results=results, gates_sha256=gates_digest(gates),
        trust_root_sha256=TrustRoot.model_validate_json(trust.read_text()).digest() if trust.is_file() else None).sealed()


def load_approvals(adir):
    approvals, quarantined = [], []
    if adir and Path(adir).is_dir():
        for f in sorted(Path(adir).glob("*.json")):
            try:
                approvals.append(Approval.model_validate_json(f.read_text()))
            except Exception as exc:                      # one bad file must not abort, or silently shape, the evaluation
                quarantined.append(f"{f.name}:{type(exc).__name__}")
    return approvals, quarantined


def parse_now(raw):
    if not raw:
        return datetime.now(timezone.utc), False
    n = datetime.fromisoformat(raw)
    if n.tzinfo is None or n.utcoffset() is None:
        raise SystemExit("--now must carry a timezone offset")
    real = datetime.now(timezone.utc)
    if n < real:
        raise SystemExit("--now in the past is refused: it would revive expired approvals")
    return n, True


def run_evaluate(manifest, args):
    gates = load_gate_definitions(ROOT / "release/gates.json")
    approvals, quarantined = load_approvals(getattr(args, "approvals", None) or ROOT / "release/approvals")
    explicit = getattr(args, "trust_root", None)
    tr = Path(explicit).resolve() if explicit else ROOT / "release/trust_root.json"
    trust = TrustRoot.model_validate_json(tr.read_text()) if tr.is_file() else TrustRoot()
    in_tree = tr.is_file() and (tr.is_relative_to(ROOT) or tr.is_relative_to(HERE))          # a trust root inside the tree under evaluation is not an anchor
    obs = None
    if not getattr(args, "no_observe", False):
        c = C.build_candidate(ROOT)
        obs = Observed(source_tree_digest=c["source_tree_digest"], base_commit_sha=c["base_commit_sha"], dirty=c["dirty"])
    now, overridden = parse_now(getattr(args, "now", None))
    cli_pin = getattr(args, "trust_root_pin", None)
    pin = cli_pin or os.environ.get("TR_RELEASE_TRUST_ROOT_PIN")
    prov = {"tree_root": str(ROOT), "code_root": str(HERE), "trust_root_in_worktree": in_tree, "pin_source": "cli" if cli_pin else "env" if pin else None}
    return evaluate(root=ROOT, manifest=manifest, gates=gates, approvals=approvals, trust_root=trust, keyring=load_keyring(getattr(args, "keyring", None)), trust_root_pin=pin,
                    now=now, observed=obs, sequence_floors=load_floors(os.environ.get("TR_RELEASE_SEQUENCE_FLOORS")), now_overridden=overridden, quarantined=quarantined,
                    observed_required=True, provenance=prov)


def handover(manifest, ev) -> HandoverReport:
    outstanding = [f"{g.gate_id} [{g.status}] — {g.blocker}" for g in ev.gates if not g.passes]
    return HandoverReport(
        candidate_id=manifest.candidate_id, generated_at=datetime.now(timezone.utc),
        runbooks=[ref(ROOT / p) for p in ("docs/OPERATIONS_RUNBOOK.md", "docs/RELEASE_CHECKLIST.md", "docs/REGULATORY_AND_PRIVACY_READINESS.md", "docs/PRODUCT_VALIDATION.md") if (ROOT / p).is_file()],
        limitations=["Every dataset is synthetic; no real source has an allowed use.", "Fixture capability is not production authentication or tenant isolation.",
                     "Experimental research output is synthetic-only and UNVERIFIED for inference.", "Hosted CI has not run.", "Human and assistive-technology validation not performed."],
        unapproved_actions=["deployment", "production migration", "scheduler/scan activation", "real provider or AI activation", "public data distribution", "notifications"],
        owner_next_steps=outstanding, outstanding_approvals=outstanding, tier_status={k: ("ELIGIBLE" if v.eligible else "NOT_ELIGIBLE") for k, v in ev.tiers.items()})


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("candidate"); c.add_argument("--out", type=Path)
    a = sub.add_parser("assemble"); a.add_argument("--dest", type=Path, required=True); a.add_argument("--candidate", type=Path)
    v = sub.add_parser("verify-tree"); v.add_argument("--tree", type=Path, required=True); v.add_argument("--candidate", type=Path, required=True)
    for q in (a, v):
        q.add_argument("--manifest", type=Path, help="the sealed manifest whose source_tree_digest the candidate must match")
        q.add_argument("--expect-digest", help="the approved source_tree_digest, instead of --manifest")
    m = sub.add_parser("manifest"); m.add_argument("--evidence", required=True); m.add_argument("--out", type=Path, default=ROOT / "release/manifest.json")
    m.add_argument("--tier", default="CORE", choices=["CORE", "FULL_RESEARCH", "AI_ENABLED"]); m.add_argument("--generated-by", default="assistant:claude-code")
    for name in ("evaluate", "preflight"):
        e = sub.add_parser(name); e.add_argument("--manifest", type=Path, default=ROOT / "release/manifest.json")
        e.add_argument("--approvals"); e.add_argument("--keyring"); e.add_argument("--trust-root-pin"); e.add_argument("--now")
        e.add_argument("--trust-root", help="the owner's trust-root file, OUTSIDE the worktree; the in-tree release/trust_root.json makes the result ineligible (TRUST_ROOT_IN_WORKTREE)")
        if name == "evaluate":
            e.add_argument("--no-observe", action="store_true", help="diagnostic only: skips the live-tree check and therefore makes every tier ineligible (TREE_NOT_OBSERVED)")
            e.add_argument("--out", type=Path); e.add_argument("--handover-out", type=Path)
            e.add_argument("--require-tier", choices=["CORE", "FULL_RESEARCH", "AI_ENABLED"], help="exit non-zero unless this tier is eligible AND the evaluation has no integrity failure")
        else:
            e.add_argument("--tier", required=True, choices=["CORE", "FULL_RESEARCH", "AI_ENABLED"]); e.add_argument("--internal", action="store_true", help="skip the public-release checks")
            e.add_argument("--flags-json", type=Path, help="the TARGET environment as JSON; default is this process's environment")
    args = ap.parse_args()
    if args.cmd == "candidate":
        cand = C.build_candidate(ROOT)
        if args.out:
            write_text_safely(args.out, json.dumps(cand, indent=1))
        print(json.dumps({k: (v if not isinstance(v, (list, dict)) else len(v)) for k, v in cand.items()}, indent=1))
        sys.exit(1 if cand["blockers"] else 0)
    elif args.cmd == "assemble":
        cand = bound_candidate(args)
        try:
            C.assemble(ROOT, cand, args.dest)
        except (C.CandidateError, ValueError, FileExistsError, KeyError, TypeError) as exc:
            print(json.dumps({"ok": False, "error": str(exc)})); sys.exit(1)
        r = C.verify_tree(cand, args.dest); print(json.dumps(r)); sys.exit(0 if r["ok"] else 1)
    elif args.cmd == "verify-tree":
        r = C.verify_tree(bound_candidate(args), args.tree); print(json.dumps(r, indent=1)); sys.exit(0 if r["ok"] else 1)
    elif args.cmd == "manifest":
        man = build_manifest(args); write_text_safely(args.out, man.model_dump_json(indent=1)); print(man.candidate_id, man.manifest_digest)
    elif args.cmd == "evaluate":
        man = ReleaseManifest.model_validate_json(args.manifest.read_text()); ev = run_evaluate(man, args)
        if args.out:
            write_text_safely(args.out, ev.model_dump_json(indent=1))
        if args.handover_out:
            write_text_safely(args.handover_out, handover(man, ev).model_dump_json(indent=1))
        print(json.dumps({"integrity": ev.integrity, "warnings": ev.warnings, "quarantined": ev.quarantined, "anchors": ev.anchors.model_dump(mode="json"),
                          "tiers": {k: {"eligible": t.eligible, "passing": f"{t.gates_passing}/{t.gates_total}"} for k, t in ev.tiers.items()}}, indent=1))
        if args.require_tier and (ev.integrity or not ev.tiers[args.require_tier].eligible or any(w.startswith(("ROLLBACK_PROTECTION_ABSENT", "NOW_OVERRIDDEN_BY_CALLER")) for w in ev.warnings)):
            sys.exit(1)           # eligibility without owner-held rollback floors, or on a caller-chosen clock, is not eligibility to act on
    elif args.cmd == "preflight":
        man = ReleaseManifest.model_validate_json(args.manifest.read_text()); ev = run_evaluate(man, args)
        flags = json.loads(args.flags_json.read_text()) if args.flags_json else dict(os.environ)
        viol = preflight_activation(ev, man, args.tier, flags, public=not args.internal)
        print(json.dumps({"tier": args.tier, "violations": viol, "activation": "NOT_PERMITTED" if viol else "PREFLIGHT_CLEAR_HUMAN_STEPS_STILL_REQUIRED"})); sys.exit(1 if viol else 0)


if __name__ == "__main__":
    main()
