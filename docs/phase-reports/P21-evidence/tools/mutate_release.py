#!/usr/bin/env python3
"""Negative controls for the release gates: apply one mutant at a time to a COPY of backend/app/release, run the suite against it, expect failure.
The original tree is never modified (the mutant copy is placed first on PYTHONPATH)."""
import json
import os, shutil, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[4]
SRC = ROOT / "backend/app/release"
M = [  # (id, file, old, new, meaning)
 ("M01","approvals.py","\"BAD_SIGNATURE\" if not signature_ok(a, key) else","None if False else","signature not verified"),
 ("M02","approvals.py","\"STALE_CANDIDATE\" if a.candidate_digest != candidate_digest else","None if False else","approval not bound to candidate digest"),
 ("M03","approvals.py","\"CRITERION_CHANGED\" if a.criterion_digest != crit else","None if False else","approval not bound to criterion"),
 ("M04","approvals.py","\"SELF_APPROVAL\" if a.approver_id.lower() == generated_by.lower() else None","None","self approval allowed"),
 ("M05","approvals.py","if trust_root_pin != trust_root.digest():","if False:","trust-root pin mismatch ignored"),
 ("M06","approvals.py","if trust_root_pin is None:\n        return \"UNKNOWN\", [\"TRUST_ROOT_UNPINNED\"], None, None, []","if False:\n        pass","unpinned trust root accepted"),
 ("M07","approvals.py","if a.expires_at is not None and a.expires_at <= now:","if False:","expiry ignored"),
 ("M08","approvals.py","if a.scope == \"SYNTHETIC_FIXTURE\" or all(e.synthetic for e in a.evidence):","if False:","fixture approvals count as real"),
 ("M09","approvals.py","\"UNTRUSTED_SIGNER\" if approver is None or approver.key_id != a.key_id else","None if False else","signer not required in trust root"),
 ("M10","approvals.py","\"KEY_FINGERPRINT_MISMATCH\" if hashlib.sha256(key).hexdigest() != approver.key_sha256 else","None if False else","key fingerprint ignored"),
 ("M11","approvals.py","\"ROLE_NOT_GRANTED\" if a.role not in approver.roles else","None if False else","role grant ignored"),
 ("M12","approvals.py","\"GATE_NOT_GRANTED\" if not any(gate.gate_id.startswith(p) for p in approver.gates) else","None if False else","gate grant ignored"),
 ("M13","approvals.py","if a.decision == \"REVOKE\":\n        return \"REVOKED\"","if False:\n        return \"REVOKED\"","revocation ignored"),
 ("M14","approvals.py","top = max(a.sequence for a in valid)","top = min(a.sequence for a in valid)","oldest decision wins"),
 ("M15","approvals.py","faults = check_evidence(root, a.evidence) if a.evidence else [\"NO_EVIDENCE\"]","faults = []","evidence not verified"),
 ("M16","approvals.py","worst = min(results, key=lambda r: SEVERITY.index(r[0]))","worst = max(results, key=lambda r: SEVERITY.index(r[0]))","best role wins instead of worst"),
 ("M17","approvals.py","if gate.expiry_required and a.expires_at is None:","if False:","required expiry ignored"),
 ("M18","approvals.py","if a.issued_at > now:","if False:","future dating ignored"),
 ("M19","evaluator.py","if integrity and g.passes:","if False:","integrity failure does not fail closed"),
 ("M20","evaluator.py","if manifest.manifest_digest != manifest.compute_digest():","if False:","manifest tamper undetected"),
 ("M21","evaluator.py","if data.get(\"candidate_digest\") != manifest.source_tree_digest:","if False:","technical evidence not bound to candidate"),
 ("M22","evaluator.py","if data.get(k) != v:","if False:","evidence requirements (hosted CI) ignored"),
 ("M23","evaluator.py","if row[\"sha256\"] != rec.progress_row_sha256 and not status.startswith(\"NOT_STARTED\"):","if False:","progress row alteration undetected"),
 ("M24","evaluator.py","if data.get(\"status\") != \"OWNER_ACCEPTED\" or data.get(\"phase\", d.phase) != d.phase:","if False:","receipt content unchecked"),
 ("M25","evaluator.py","eligible\": bool(t.gates_total) and not t.blockers and not bad and not integrity","eligible\": bool(t.gates_total) and not t.blockers and not integrity","tier prerequisites ignored"),
 ("M26","evaluator.py","if not ACCEPTED.match(status):","if False:","unaccepted phase passes"),
 ("M27","evaluator.py","if TIER_RANK[implied_tier(flags)] > TIER_RANK[requested_tier]:","if False:","flag-implied escalation ignored"),
 ("M28","evaluator.py","if requested_tier != manifest.declared_tier:","if False:","tier differing from manifest allowed"),
 ("M29","evaluator.py","if not evaluation.tiers[requested_tier].eligible:","if False:","ineligible tier activation allowed"),
 ("M30","evaluator.py","if public and any(on(k) for k in FIXTURE_FLAGS):","if False:","fixture mode allowed in public release"),
 ("M31","evaluator.py","and not deploy_ok:","and False:","scheduler allowed without deployment approval"),
 ("M32","contracts.py","PASSING = {\"PHASE_ACCEPTANCE\": {\"VERIFIED_TECHNICAL\"}, \"TECHNICAL_EVIDENCE\": {\"VERIFIED_TECHNICAL\"}, \"EXTERNAL_APPROVAL\": {\"APPROVED\"}}","PASSING = {\"PHASE_ACCEPTANCE\": {\"VERIFIED_TECHNICAL\"}, \"TECHNICAL_EVIDENCE\": {\"VERIFIED_TECHNICAL\"}, \"EXTERNAL_APPROVAL\": {\"APPROVED\", \"VERIFIED_TECHNICAL\", \"FIXTURE_ONLY\", \"UNKNOWN\"}}","non-approved statuses pass external gates"),
 ("M33","contracts.py","HUMAN_ID = re.compile(r\"^(?!assistant:|tool:|system:|bot:|ai:)","HUMAN_ID = re.compile(r\"^(?:)","assistant principals accepted"),
 ("M35","approvals.py","if floor and (not valid or max(a.sequence for a in valid) < floor):","if False:","approval-store rollback undetected","gates"),
 ("M36","candidate.py","    return not (in_zone and low_entropy)","    return False","random-looking secrets in test zones tolerated / all secrets ignored","cand"),
 ("M37","candidate.py","    if rel.startswith(POST_FREEZE_RECORDS):\n        return \"POST_FREEZE_RECORD\"","    if False:\n        return \"POST_FREEZE_RECORD\"","post-freeze records change identity","cand"),
 ("M38","candidate.py","    if dest.is_relative_to(root) or root.is_relative_to(dest):","    if False:","assembly into the source tree allowed","cand"),
 ("M39","candidate.py","            if rel not in want and excluded_reason(rel) is None:","            if False:","injected extra file undetected","cand"),
 ("M40","candidate.py","            if not target.is_relative_to(root.resolve()):","            if False:","symlink escape included","cand"),
 ("M41","candidate.py","        if PEM_BODY.match(text, start):\n            return True","        if False:\n            return True","private-key bodies ignored","cand"),
 ("M42","candidate.py","DENY_GLOBS = [\".env\", \".env.[!e]*\",","DENY_GLOBS = [","env files included","cand"),
 ("M43","candidate.py","        elif sha256_file(p) != h or (","        elif False or (","modified file undetected by verify_tree","cand"),
 ("M34","contracts.py","if self.candidate_id != \"WORKTREE-\" + self.source_tree_digest[:16]:","if False:","candidate id can be a git sha"),
("N03","approvals.py","a.issued_at < approver.valid_from or","False or","approver valid_from ignored","gates"),
 ("N04","approvals.py","(approver.valid_until and a.issued_at >= approver.valid_until)","False","approver valid_until ignored","gates"),
 ("N05","approvals.py","if a.approver_id.lower() == generated_by.lower() else None","if a.approver_id == generated_by else None","self-approval check case-sensitive","gates"),
 ("N06","approvals.py","a.scope == \"SYNTHETIC_FIXTURE\" or all(e.synthetic for e in a.evidence)","a.scope == \"SYNTHETIC_FIXTURE\" or any(e.synthetic for e in a.evidence)","mixed synthetic evidence treated as fixture-only (stricter)","gates"),
 ("N09","approvals.py","if len({canonical_bytes(a.signing_body()) for a in latest}) > 1:","if len({a.decision for a in latest}) > 1:","same-sequence conflict keyed on decision only","gates"),
 ("N12","approvals.py","return status, reasons, approvers, (min(expiries) if expiries else None)","return status, reasons, approvers, (max(expiries) if expiries else None)","latest expiry reported","gates"),
 ("N14","approvals.py","if not path.is_relative_to(base):\n        return None, \"EVIDENCE_OUTSIDE_ROOT\"","if False:\n        return None, \"EVIDENCE_OUTSIDE_ROOT\"","evidence outside the root accepted","gates"),
 ("N16","approvals.py","\"KEY_UNAVAILABLE\" if key is None else","None if False else","missing key not a named reason","gates"),
 ("N17","contracts.py","SEVERITY = [\"REVOKED\", \"INVALID\", \"BLOCKED\", \"EXPIRED\", \"FIXTURE_ONLY\",","SEVERITY = [\"REVOKED\", \"INVALID\", \"BLOCKED\", \"FIXTURE_ONLY\", \"EXPIRED\",","severity order EXPIRED/FIXTURE_ONLY swapped","gates"),
 ("N18","contracts.py","SEVERITY = [\"REVOKED\", \"INVALID\",","SEVERITY = [\"INVALID\", \"REVOKED\",","severity order REVOKED/INVALID swapped","gates"),
 ("N19","evaluator.py","if cells[1] in rows:\n                rows[cells[1]][\"duplicate\"] = \"1\"","if False:\n                pass","duplicate progress row not flagged","gates"),
 ("N20","evaluator.py","ACCEPTED = re.compile(r\"^(OWNER_)?ACCEPTED\\b\")","ACCEPTED = re.compile(r\"^(OWNER_)?ACCEPTED\")","ACCEPTED matches a prefix","gates"),
 ("N21","evaluator.py","    if vr.result == \"FAIL\":\n        return _gate(d, \"BLOCKED\", [\"RESULT_FAIL\"])","    if False:\n        return _gate(d, \"BLOCKED\", [\"RESULT_FAIL\"])","manifest FAIL ignored","gates"),
 ("N24","evaluator.py","    return str(flags.get(key, \"\")).strip().lower() not in (\"\", \"0\", \"false\", \"no\", \"off\")","    return str(flags.get(key, \"\")) == \"1\"","flag truthiness only '1'","gates"),
 ("N25","evaluator.py","    return str(flags.get(\"DISABLE_SCHEDULER\", \"1\")).lower() in TRUE_APP","    return str(flags.get(\"DISABLE_SCHEDULER\", \"1\")).strip().lower() in TRUE_APP","scheduler parser strips (disagrees with the app)","gates"),
 ("N28","evaluator.py","\"TR_ASSISTANT_OPTIONAL\", \"TR_ASSISTANT_FIXTURE_WORKSPACE\", \"TR_CONTEXT_LLM_EXTRACTION\"}","\"TR_ASSISTANT_OPTIONAL\", \"TR_ASSISTANT_FIXTURE_WORKSPACE\"}","LLM extraction flag unknown to preflight","gates"),
 ("N34","evaluator.py","g = g.model_copy(update={\"status\": \"INVALID\", \"passes\": False,","g = g.model_copy(update={\"passes\": False,","integrity override keeps the old status","gates"),
 ("N35","canonical.py","sort_keys=True","sort_keys=False","canonical JSON unsorted","gates"),
 ("N36","canonical.py","ensure_ascii=True","ensure_ascii=False","canonical JSON not ascii","gates"),
 ("N37","canonical.py","separators=(\",\", \":\")","separators=(\", \", \": \")","canonical JSON with spaces","gates"),
 ("N38","approvals.py","links = [f\"{e.path}@{e.sha256[:12]}\" for e in a.evidence]","links = []","evidence links dropped","gates"),
 ("S01","approvals.py","if len({p.lower() for p in people}) != len(people) or len(set(keys)) != len(keys):","if False:","one person may satisfy two roles","gates"),
 ("S02","approvals.py","if a.expires_at is not None and a.expires_at - a.issued_at > MAX_VALIDITY:","if False:","unbounded approval lifetime","gates"),
 ("S03","approvals.py","            \"STALE_MANIFEST\" if gate.bind_manifest and a.manifest_digest != manifest_digest else","            None if False else","manifest binding ignored","gates"),
 ("S04","evaluator.py","    integrity += catalogue_problems(gates)\n","    pass\n","gate catalogue not checked against the compiled one","gates"),
 ("S05","evaluator.py","    if manifest.gates_sha256 != gates_digest(gates):\n        integrity.append(\"GATE_CATALOGUE_CHANGED\")","    if False:\n        integrity.append(\"GATE_CATALOGUE_CHANGED\")","catalogue digest not compared to the manifest","gates"),
 ("S06","evaluator.py","    if not isinstance(data, dict) or data.get(\"gate_id\") != d.gate_id:","    if False:","evidence for another gate accepted","gates"),
 ("S07","evaluator.py","if type(data.get(k)) is not type(v) or data.get(k) != v:","if data.get(k) != v:","evidence requirement type-loose","gates"),
 ("S08","evaluator.py","if f\"/{d.phase}-evidence/\" not in \"/\" + rec.receipt.path or","if","receipt not bound to its phase by location","gates"),
 ("S09","contracts.py","        return any(gate_id == p.rstrip(\".\") or gate_id.startswith(p.rstrip(\".\") + \".\") for p in self.gates)","        return any(gate_id.startswith(p.rstrip(\".\")) for p in self.gates)","gate grant matches a string prefix","gates"),
 ("S10","contracts.py","HUMAN_ID = re.compile(r\"^(?!(?:assistant|tool|system|bot|ai)[:\\-])[A-Za-z0-9][A-Za-z0-9._@:-]{2,63}\\Z\", re.IGNORECASE)","HUMAN_ID = re.compile(r\"^(?!(?:assistant|tool|system|bot|ai)[:\\-])[A-Za-z0-9][A-Za-z0-9._@:-]{2,63}\\Z\")","principal screening case-sensitive","gates"),
 ("S11","approvals.py","return hmac.compare_digest(expect, (approval.signature or \"\").encode(\"utf-8\", \"replace\"))","return approval.signature == expect.decode()","signature compare not constant-time/bytes (crashes on non-ASCII is fine, equality otherwise)","gates"),
 ("S12","evaluator.py","    if scanning and not deploy_ok:\n        v.append(\"UNAPPROVED_SCAN_OR_SCHEDULER\")","    if False:\n        v.append(\"UNAPPROVED_SCAN_OR_SCHEDULER\")","scan/scheduler flags never refused","gates"),
 ("S13","evaluator.py","            v.append(\"UNKNOWN_RELEASE_FLAG\")","            pass","unknown TR_ flags tolerated","gates"),
 ("S14","evaluator.py","            v.append(\"FLAGS_DIFFER_FROM_MANIFEST\")","            pass","flags differing from the manifest tolerated","gates"),
 ("S15","evaluator.py","        v.append(\"EXTERNAL_DELIVERY_FLAG\")","        pass","external delivery flag tolerated","gates"),
 ("C01","candidate.py","POST_FREEZE_FILES = frozenset({\"docs/phase-reports/P21.md\", \"release/manifest.json\", \"release/evaluation.json\", \"docs/IMPLEMENTATION_PROGRESS.md\", \"CLAUDE.md\", \"AGENTS.md\",","POST_FREEZE_FILES = frozenset({\"docs/phase-reports/P21.md\", \"release/manifest.json\", \"release/evaluation.json\", \"docs/IMPLEMENTATION_PROGRESS.md\", \"CLAUDE.md\", \"AGENTS.mdx\",","post-freeze AGENTS.md typo","cand"),
 ("C02","candidate.py","\"release/evaluation.json\", \"docs/IMPLEMENTATION_PROGRESS.md\"","\"release/evaluation.jsn\", \"docs/IMPLEMENTATION_PROGRESS.md\"","post-freeze evaluation.json typo","cand"),
 ("C03","candidate.py","\"docs/CODEX_PHASE_CONTROLLER.md\"})","\"docs/CODEX_PHASE_CONTROLLER.mdx\"})","post-freeze controller typo","cand"),
 ("C06","candidate.py","\"playwright-report\", \".turbo\", \"out\", \"dist\"}","\"playwright-report\", \".turbo\", \"out\"}","dist directory not denied","cand"),
 ("C07","candidate.py","\"*.pem\", \"*.key\",","\"*.pem\",","*.key not denied","cand"),
 ("C09","candidate.py","r\"\\bgh[pousr]_[A-Za-z0-9]{30,}\\b\", ","","ghp_ pattern dropped","cand"),
 ("C10","candidate.py","r\"\\bsk-[A-Za-z0-9_-]{32,}\\b\", ","","sk- pattern dropped","cand"),
 ("C11","candidate.py","r\"\\bxox[abpr]-[A-Za-z0-9-]{20,}\\b\", ","","xox pattern dropped","cand"),
 ("C13","candidate.py","CANARY_ZONES = (\"backend/tests/\", \"docs/phase-reports/\", \"frontend/tests/\")","CANARY_ZONES = ()","no canary zones","cand"),
 ("C14","candidate.py","low_entropy = len(set(body)) <= 6 or steps","low_entropy = len(set(body)) <= 0 or steps","repeated-char filler not recognised","cand"),
 ("C17","candidate.py","        out.write_bytes(data)\n        os.chmod(out, 0o755 if e[\"mode\"] == \"x\" else 0o644)","        os.symlink(src, out)","assembly recreates symlinks","cand"),
 ("C22","candidate.py","    listing = dec(_git(root, \"-c\", \"core.excludesFile=\", \"ls-files\", \"-z\", \"--cached\", \"--others\", \"--exclude-per-directory=.gitignore\")).split(\"\\0\")","    listing = dec(_git(root, \"ls-files\", \"-z\", \"--cached\", \"--others\", \"--exclude-standard\")).split(\"\\0\")","per-user/info excludes honoured","cand"),
 ("C23","candidate.py","            blockers.append(f\"NESTED_REPOSITORY:{rel}\")","            pass","nested repository not a blocker","cand"),
 ("C24","candidate.py","    if candidate.get(\"blockers\"):\n        raise CandidateError(","    if False:\n        raise CandidateError(","assembly ignores blockers","cand"),
 ("C25","candidate.py","        rel = safe_rel(e[\"path\"])\n        src = _inside(root, root / rel)","        rel = e[\"path\"]\n        src = root / rel","assembly accepts hostile paths","cand"),
 ("C26","candidate.py","reason = \"SYMLINK_TO_DENIED_TARGET\" if excluded_reason(t_rel) and classify_name(t_rel) != \"POST_FREEZE\" else None","reason = None","symlink to denied target included","cand"),
 ("C27","candidate.py","    if (name == \".env\" or name.startswith(\".env\")) and name not in ENV_TEMPLATES:","    if name == \".env\":","only exact .env denied","cand"),
 ("C28","candidate.py","    name = parts[-1].lower()","    name = parts[-1]","denial case-sensitive","cand"),
 ("C29","candidate.py","            if rel not in want:\n                extra.append(rel)","            if rel not in want and not rel.endswith(('.db','.log','.pem')):\n                extra.append(rel)","verify-tree ignores some extras","cand"),
 ("C30","candidate.py","CHUNK, OVERLAP = 1 << 20, 4096","CHUNK, OVERLAP = 1 << 20, 0","no overlap between scan chunks","cand"),
 ("T01","tools/release_gate.py","    if p.is_relative_to(ROOT) or p.is_relative_to(HERE):","    if False:","keyring/floors may live inside the worktree","cli"),
 ("T03","tools/release_gate.py","print(json.dumps({\"tier\": args.tier, \"violations\": viol, \"activation\": \"NOT_PERMITTED\" if viol else \"PREFLIGHT_CLEAR_HUMAN_STEPS_STILL_REQUIRED\"})); sys.exit(1 if viol else 0)","print(json.dumps({\"tier\": args.tier, \"violations\": viol, \"activation\": \"NOT_PERMITTED\" if viol else \"PREFLIGHT_CLEAR_HUMAN_STEPS_STILL_REQUIRED\"})); sys.exit(0)","preflight always exits 0","cli"),
 ("T04","tools/release_gate.py","r = C.verify_tree(bound_candidate(args), args.tree); print(json.dumps(r, indent=1)); sys.exit(0 if r[\"ok\"] else 1)","r = C.verify_tree(bound_candidate(args), args.tree); print(json.dumps(r, indent=1)); sys.exit(0)","verify-tree always exits 0","cli"),
 ("T05","tools/release_gate.py","    if cand[\"blockers\"]:\n        raise SystemExit(\"Candidate has blockers: \"","    if False:\n        raise SystemExit(\"Candidate has blockers: \"","manifest builds despite blockers","cli"),
 ("T06","tools/release_gate.py","sequence_floors=load_floors(os.environ.get(\"TR_RELEASE_SEQUENCE_FLOORS\"))","sequence_floors={}","CLI ignores sequence floors","cli"),
 ("T07","tools/release_gate.py","flags = json.loads(args.flags_json.read_text()) if args.flags_json else dict(os.environ)","flags = json.loads(args.flags_json.read_text()) if args.flags_json else {}","preflight ignores the environment","cli"),
 ("T08","tools/release_gate.py","viol = preflight_activation(ev, man, args.tier, flags, public=not args.internal)","viol = preflight_activation(ev, man, args.tier, flags, public=False)","preflight ignores public mode","cli"),
 ("T09","tools/release_gate.py","    if not getattr(args, \"no_observe\", False):","    if True:\n        obs = None\n    if False:","CLI never observes the live tree","cli"),
 ("T10","tools/release_gate.py","    if n < real:\n        raise SystemExit(","    if False:\n        raise SystemExit(","past --now accepted","cli"),
 ("T11","tools/release_gate.py","pin = getattr(args, \"trust_root_pin\", None) or os.environ.get(\"TR_RELEASE_TRUST_ROOT_PIN\")","pin = trust.digest()","trust-root pin hard-coded to the loaded root","cli"),
 ("T12","tools/release_gate.py","        sys.exit(1 if cand[\"blockers\"] else 0)","        sys.exit(0)","candidate exits 0 with blockers","cli"),
 ("T13","tools/release_gate.py","            print(json.dumps({\"ok\": False, \"error\": str(exc)})); sys.exit(1)","            print(json.dumps({\"ok\": False, \"error\": str(exc)})); sys.exit(0)","assemble failure exits 0","cli"),
 ("R01","tools/p21_record.py","    if gate is None or gate.kind != \"TECHNICAL_EVIDENCE\":","    if gate is None:","recorder accepts external gates","cli"),
 ("R02","tools/p21_record.py","    if now != a.candidate_digest:\n        sys.exit(f\"CANDIDATE_DRIFT: tree is {now[:16]} but the run started on {a.candidate_digest[:16]}; the result is NOT recorded\")","    if False:\n        pass","recorder ignores drift","cli"),
 ("R03","tools/p21_record.py","    if gate.evidence_requires:","    if False:","recorder may self-assert reproduction","cli"),
 ("R04","tools/p21_record.py","        ok = verified[\"ok\"] and again[\"ok\"] and all(x[\"exit\"] == 0 for x in runs)","        ok = True","reproduction passes whatever happened","cli"),
]
def mirror(td):
    """Mirror just enough of the repo layout so the tests import the COPY: td/backend/{app,tests}, td/release/gates.json."""
    shutil.copytree(ROOT / "backend/app", td / "backend/app", ignore=shutil.ignore_patterns("__pycache__"))
    (td / "backend/tests").mkdir(parents=True)
    for f in ("__init__.py", "test_release_gates_p21.py", "test_release_candidate_p21.py", "test_release_cli_p21.py", "test_run_drills_p21.py", "test_user_study_p21.py", "release_world.py"):
        shutil.copy2(ROOT / "backend/tests" / f, td / "backend/tests" / f)
    (td / "release").mkdir(); shutil.copy2(ROOT / "release/gates.json", td / "release/gates.json")
    if (ROOT / "shared").is_dir():
        shutil.copytree(ROOT / "shared", td / "shared")           # app.main reads shared/*.json at import
    (td / "tools").mkdir()
    for f in ("release_gate.py", "p21_record.py", "run_p21_drills.py", "p21_study_analyze.py"):
        shutil.copy2(ROOT / "tools" / f, td / "tools" / f)
    shutil.copytree(ROOT / "docs/user-study", td / "docs/user-study")           # the study tests read the whole kit (sheet, register, scenarios, scorer key, plan)
    if (ROOT / "backend/pytest.ini").exists():
        shutil.copy2(ROOT / "backend/pytest.ini", td / "backend/pytest.ini")


def pytest_in(td, args):
    env = {"PYTHONDONTWRITEBYTECODE": "1", "PATH": "/usr/bin:/bin", "AUTO_SCAN_ON_STARTUP": "false", "DISABLE_SCHEDULER": "1"}
    py = str(ROOT / "backend/.venv312/bin/python")
    return subprocess.run([py, "-m", "pytest", *args, "-q", "-x", "-p", "no:cacheprovider"], cwd=td / "backend", env=env, capture_output=True, text=True)



# Retargeted after the structural rewrite (old patterns no longer exist) and corrected mutants. Raw strings: no escaping.
_FIX = {
 "M12": (r'''"GATE_NOT_GRANTED" if not approver.grants(gate.gate_id) else''', "None if False else"),
 "M22": ("if type(data.get(k)) is not type(v) or data.get(k) != v:", "if False:"),
 "M24": (r'''if f"/{d.phase}-evidence/" not in "/" + rec.receipt.path or data.get("status") != "OWNER_ACCEPTED" or data.get("phase", d.phase) != d.phase:''', "if False:"),
 "M30": ("if public and any(_on(flags, k) for k in flags if FIXTURE_RE.search(k)", "if False and any(_on(flags, k) for k in flags if FIXTURE_RE.search(k)"),
 "M33": ("(?!(?:assistant|tool|system|bot|ai)[:\\-])", ""),
 "M37": ("if rel in POST_FREEZE_FILES or (rel.startswith(POST_FREEZE_DIRS) and rel.lower().endswith(POST_FREEZE_DATA_SUFFIXES)):", "if False:"),
 "C24": ('    if candidate["blockers"]:\n        raise CandidateError("candidate has blockers: "', '    if False:\n        raise CandidateError("candidate has blockers: "'),
 "T11": ('pin = cli_pin or os.environ.get("TR_RELEASE_TRUST_ROOT_PIN")', "pin = trust.digest()"),
 "M39": ("            if rel not in want:\n                extra.append(rel)", "            if False:\n                extra.append(rel)"),
 "M40": ("if not target.is_relative_to(root):", "if False:"),
 "M41": ("        if PEM_BODY.match(text, start):\n            return True", "        if False:\n            return True"),
 "M42": ('if (name == ".env" or name.startswith(".env")) and name not in ENV_TEMPLATES:', "if False:"),
 "C11": (r'''r"\bxox[abpr]-[A-Za-z0-9-]{20,}\b",''', ""),
 "C30": ("CHUNK, OVERLAP = 1 << 20, 4096", "CHUNK, OVERLAP = 1 << 20, 1"),
}
M[:] = [(m[0], m[1], *_FIX.get(m[0], (m[2], m[3])), *m[4:]) if m[0] not in ("M33",) else (m[0], "contracts.py", *_FIX["M33"], m[4], *m[5:]) for m in M]
# M33 targets contracts.py; M37/M39/M40/M41/M42 target candidate.py; M12/M22/M24/M30 their original files.
_FILE = {"M12": "approvals.py", "M22": "evaluator.py", "M24": "evaluator.py", "M30": "evaluator.py", "M33": "contracts.py", "M37": "candidate.py", "M39": "candidate.py", "M40": "candidate.py", "M41": "candidate.py", "M42": "candidate.py", "C11": "candidate.py", "C30": "candidate.py"}
M[:] = [(m[0], _FILE.get(m[0], m[1]), *m[2:]) for m in M]
# Mutants whose effect cannot be observed by any test, with the reason. They are reported, not hidden, and do not fail the run.
EQUIVALENT = {}      # S11 (signature compare) and U03 (config keys) are now KILLED by tests that pin the compare_digest call and the refusing layer; none is declared equivalent

# Round three (security re-review of the frozen candidate): one mutant per repair, each of which must be KILLED by the regression written for it.
M += [
 ("Q01", "candidate.py", 'included, excluded, blockers, real_data = [], [], list(ignored_blockers), []', 'included, excluded, blockers, real_data = [], [], [], []', "ignored directories are not judged (a self-ignoring .gitignore hides code)", "cand"),
 ("Q02", "candidate.py", 'blockers.append(f"{\'TRACKED\' if rel in tracked else \'UNTRACKED\'}_SECRET_CLASS_FILE:{rel}")', 'pass', "credential-class files are silently omitted", "cand"),
 ("Q03", "candidate.py", 'elif cls == "GENERATED" and any(fnmatch.fnmatchcase(name, g) for g in CODE_CAPABLE_GENERATED):', 'elif False:', "pickles and pyc files are silently omitted", "cand"),
 ("Q04", "candidate.py", 'blockers.append(f"SYMLINK_NOT_FOLLOWED:{rel}")      # a link the digest cannot see through', 'pass      # a link the digest cannot see through', "symlinks the digest cannot see through are not blockers", "cand"),
 ("Q05", "candidate.py", 'if rel.startswith(REAL_DATA_DIRS) and rel.lower().endswith(REAL_DATA_SUFFIXES):', 'if rel.startswith(REAL_DATA_DIRS):', "code under the real-data directory is excluded as data", "cand"),
 ("Q06", "candidate.py", 'if (Path(dirpath) / n).is_symlink() or not _acceptable_ignored_file(f):', 'if False:', "ignored directories are not judged by their contents", "cand"),
 ("Q07", "candidate.py", 'if mixed(PEM_GAP.sub("", after)[:40]):', 'if False:', "wrapped or escaped private keys outside test zones are not found", "cand"),
 ("Q08", "candidate.py", '-----\\s*[A-Za-z0-9+/=]{40,}")', '-----\\s*[A-Za-z0-9+/=\\s]{40,}")', "prose after a PEM header counts as a key body", "cand"),
 ("Q09", "candidate.py", 'if digest_of(files) != candidate.get("source_tree_digest"):', 'if False:', "a re-hashed file list is accepted with the original digest", "cand"),
 ("Q10", "candidate.py", 'elif sha256_file(p) != h or ("x" if p.stat().st_mode & 0o111 else "-") != modes[rel]:', 'elif sha256_file(p) != h:', "verify-tree ignores the exec bit", "cand"),
 ("Q11", "candidate.py", 'if ("x" if src.stat().st_mode & 0o111 else "-") != e["mode"]:', 'if False:', "assembly ignores a changed exec bit", "cand"),
 ("Q12", "candidate.py", '    _refuse_hostile_config(root)\n    dec = lambda b', '    dec = lambda b', "a repository config that can run a program is inspected anyway", "cand"),
 ("Q13", "candidate.py", 'env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}', 'env = dict(os.environ)', "GIT_* variables from the caller steer git", "cand"),
 ("Q14", "candidate.py", '"GIT_CONFIG_GLOBAL": os.devnull, ', '', "the global git config is read", "cand"),
 ("Q15", "candidate.py", 'if f["origin"] == "tracked" and info["blob"] != index[f["path"]]:', 'if False:', "modified files are not detected by hashing", "cand"),
 ("Q16", "candidate.py", 'd.lower() in DEPENDENCY_DIRS and depth <= 1', 'd.lower() in DEPENDENCY_DIRS', "a nested node_modules hides extra files from verify-tree", "cand"),
 ("Q17", "candidate.py", 'for dirpath, dirs, names in os.walk(tree, onerror=_unreadable):', 'for dirpath, dirs, names in os.walk(tree):', "an unreadable directory is skipped silently", "cand"),
 ("Q18", "evaluator.py", 'covered = all(max(', 'covered = any(max(', "one role's floor silences the warning for the whole gate", "gates"),
 ("Q19", "approvals.py", 'return v if type(v) is int and v >= 1 else 0', 'return v if isinstance(v, int) and v >= 1 else 0', "a boolean floor counts as protection", "gates"),
 ("Q20", "approvals.py", 'keys = [hashlib.sha256(keyring[r[5]]).hexdigest() if r[5] in keyring else str(r[5]) for r in results]', 'keys = [r[5] for r in results]', "role separation compares key labels, not key material", "gates"),
 ("Q21", "evaluator.py", ' and not k.startswith(RELEASE_TOOL_PREFIX):', ':', "the release tool's own variables trip the unknown-flag check", "cli"),
 ("Q22", "tools/release_gate.py", 'if not want:\n        raise SystemExit("REFUSED: give --expect-digest', 'if False:\n        raise SystemExit("REFUSED: give --expect-digest', "nothing needs to be bound to an approved digest", "cli"),
 ("Q23", "tools/release_gate.py", 'if want and cand["source_tree_digest"] != want:', 'if False:', "a candidate that differs from the approved digest is accepted", "cli"),
 ("Q24", "tools/release_gate.py", 'if args.require_tier and (ev.integrity or not ev.tiers[args.require_tier].eligible or any(', 'if False and (ev.integrity or not ev.tiers[args.require_tier].eligible or any(', "--require-tier never fails", "cli"),
 ("Q25", "tools/release_gate.py", '    if bad:\n        raise SystemExit("REFUSED: a sequence floor', '    if False:\n        raise SystemExit("REFUSED: a sequence floor', "invalid floors are accepted", "cli"),
 ("Q26", "tools/p21_record.py", 'if parts[-1].lower() not in LINKABLE or len(parts) > 2 or not source.is_absolute() or not source.is_dir():', 'if not source.is_absolute() or not source.is_dir():', "reproduce links may stand in for source directories", "cli"),
 ("Q27", "tools/run_p21_drills.py", 'return bool(checks_passed and isinstance(before, str) and len(before) == 64 and before == after)', 'return bool(checks_passed)', "drills pass without naming a stable candidate", "drills"),
 ("U15", "tools/run_p21_drills.py", 'obj, _ = decoder.raw_decode(stdout[m.start():])', 'obj, _ = decoder.raw_decode(stdout[m.start():].splitlines()[0])', "the rehearsal parser only understands one-line JSON", "drills"),
 ("Q28", "tools/run_p21_drills.py", 'env = {k: os.environ[k] for k in ENV_ALLOWED if k in os.environ}', 'env = dict(os.environ)', "drills inherit the whole environment", "drills"),
 ("V01", "tools/p21_study_analyze.py", 'covered = sum(1 for c in rows_per.values() if c >= 3)', 'covered = sum(1 for c in rows_per.values() if c >= 2)', "a completed study needs only two tasks per person", "study"),
 ("V02", "tools/p21_study_analyze.py", 'v.get("quotes_ok", "").upper() == "YES"', 'v.get("quotes_ok", "").upper() != "NO"', "quote consent is not deny-by-default", "study"),
 ("V03", "tools/p21_study_analyze.py", 'for k in ("missingness", "provenance", "uncertainty", "synthetic_vs_real")):\n            rejected["BAD_GRADE"]', 'for k in ("missingness",)):\n            rejected["BAD_GRADE"]', "only one comprehension grade is validated", "study"),
 ("V04", "tools/p21_study_analyze.py", '"median_seconds_completed": statistics.median(done) if done else None', '"median_seconds_completed": statistics.mean(done) if done else None', "completed time is a mean", "study"),
 ("V05", "tools/p21_study_analyze.py", '"median_seconds_unaided": statistics.median(unaided) if unaided else None', '"median_seconds_unaided": statistics.mean(unaided) if unaided else None', "unaided time is a mean", "study"),
 ("V06", "tools/p21_study_analyze.py", 'len(p) if len(p) >= 2 else "SUPPRESSED_N_LT_2"', 'len(p) if len(p) >= 3 else "SUPPRESSED_N_LT_2"', "segments of two people are suppressed", "study"),
 ("V07", "tools/p21_study_analyze.py", '|playwright|automated|bot)\\b"', '|playwright|automated)\\b"', "the 'bot' marker is gone", "study"),
 ("V08", "tools/p21_study_analyze.py", 'ID = re.compile(r"^P\\d{2,3}$", re.ASCII)', 'ID = re.compile(r"^P\\d{2,3}$")', "non-ASCII digits make one person several", "study"),
 ("V09", "tools/p21_study_analyze.py", 'TASK = re.compile(r"^T(?:[1-9]|1[0-2])$")', 'TASK = re.compile(r"^T\\d+$")', "any task id is accepted", "study"),
 ("V10", "tools/p21_study_analyze.py", '"median_confidence": statistics.median(conf) if conf else None', '"median_confidence": statistics.mean(conf) if conf else None', "confidence is a mean", "study"),
 ("V11", "tools/p21_study_analyze.py", '"task_id": r["task_id"].upper(), ', '', "task ids are not case-normalised", "study"),
 ("V12", "tools/p21_study_analyze.py", 'duplicates.add(key) if key in keyed else keyed.setdefault(key, r)', 'keyed[key] = r', "the last duplicate register entry wins", "study"),
 ("V13", "tools/p21_study_analyze.py", 'for k in IDENTITY_FIELDS):\n            rejected["IDENTITY_FIELD_INDICATES_SIMULATION"]', 'for k in ()):\n            rejected["IDENTITY_FIELD_INDICATES_SIMULATION"]', "simulation markers are never checked", "study"),
 ("V14", "tools/p21_study_analyze.py", '_num(r["seconds"], 0, 4 * 3600)', '_num(r["seconds"], 0, 40 * 3600)', "the seconds upper bound is ten times too large", "study"),
 ("V15", "tools/p21_study_analyze.py", 'return IDENTIFIERS.sub("[REDACTED-IDENTIFIER]", text)', 'return text', "quotes keep emails and phone numbers", "study"),
 ("U01", "candidate.py", 'blockers += _unaccounted(root, accounted)', 'pass', "no reconciliation walk of the real directory", "cand"),
 ("U02", "candidate.py", '(low in DEPENDENCY_DIRS and (i <= 1 or evidence))', '(low in DEPENDENCY_DIRS)', "a nested node_modules hides source from the ignored-directory judgement", "cand"),
 ("U03", "candidate.py", '"protocol.ext", "core.worktree", "extensions.worktreeconfig")', '"protocol.ext")', "core.worktree is not refused", "cand"),
 ("U04", "candidate.py", 'if Path(top).resolve() != Path(root).resolve() or _git(root, "rev-parse", "--is-bare-repository").strip() != b"false" or not (Path(root) / gitdir).resolve().is_relative_to(Path(root).resolve()):', 'if False:', "the repository-identity check is removed entirely (a subdirectory is accepted as its own root)", "cand"),
 ("W01", "evaluator.py", 'return _gate(d, "UNKNOWN", ["PROGRESS_ROW_MISSING"])', 'return _gate(d, "VERIFIED_TECHNICAL", ["PROGRESS_ROW_MISSING"])', "a missing progress row verifies a phase", "gates"),
 ("W02", "evaluator.py", 'return _gate(d, "INVALID", ["RECEIPT_NOT_JSON"], limitations=lim)', 'return _gate(d, "VERIFIED_TECHNICAL", ["RECEIPT_NOT_JSON"], limitations=lim)', "a receipt that is not JSON verifies a phase", "gates"),
 ("W03", "evaluator.py", 'return _gate(d, "INVALID", ["EVIDENCE_NOT_JSON"])', 'return _gate(d, "VERIFIED_TECHNICAL", ["EVIDENCE_NOT_JSON"])', "technical evidence that is not JSON verifies a gate", "gates"),
 ("W04", "evaluator.py", 'TIER_RANK = {"CORE": 1, "FULL_RESEARCH": 2, "AI_ENABLED": 3}', 'TIER_RANK = {"CORE": 1, "FULL_RESEARCH": 3, "AI_ENABLED": 2}', "AI flags under a FULL_RESEARCH request are not escalation", "gates"),
 ("W05", "candidate.py", r"""f"{e['path']}\0{e['sha256']}\0{e['mode']}" for e in entries""", r"""f"{e['sha256']}\0{e['mode']}" for e in entries""", "the digest does not bind paths", "cand"),
 ("W06", "candidate.py", 'ok = not (missing or modified or extra or bad)', 'ok = not (modified or extra or bad)', "verify-tree ignores missing files", "cand"),
 ("W07", "candidate.py", 'ok = not (missing or modified or extra or bad)', 'ok = not (missing or modified or extra)', "verify-tree ignores unsafe manifest paths", "cand"),
 ("W08", "candidate.py", 'if p.is_symlink() or not p.is_file():\n            missing.append(rel)', 'if not p.is_file():\n            missing.append(rel)', "verify-tree accepts a symlink at a listed path", "cand"),
 ("W09", "tools/run_p21_drills.py", 'verdict="PASS" if ok else "FAIL"', 'verdict="PASS"', "a failing group is reported PASS", "drills"),
 ("W10", "tools/run_p21_drills.py", 'sys.exit(0 if ok_all else 1)', 'sys.exit(0)', "the runner always exits 0", "drills"),
 ("W11", "tools/run_p21_drills.py", 'overall(results, hashes, reh_ok, rehearsal.returncode)', 'overall(results, hashes, reh_ok, 0)', "the rehearsal exit code is ignored", "drills"),
 ("W12", "tools/run_p21_drills.py", 'compared = bool(hashes.get("plan_present")) and hashes.get("checked", 0) >= MIN_P20_SUITES', 'compared = True', "an empty P20 hash comparison reads as no change", "drills"),
 ("W13", "canonical.py", 'if value.tzinfo is None or value.utcoffset() is None:', 'if False:', "naive timestamps are read as host-local time", "gates"),
 ("W14", "contracts.py", 'scope: Literal["REAL", "SYNTHETIC_FIXTURE"]', 'scope: str', "an unknown approval scope is accepted", "gates"),
 ("W15", "tools/run_p21_drills.py", '"verified_manifest_sha256" in body', 'True', "the rehearsal result need not carry the verified manifest digest", "drills"),
 ("X01", "tools/p21_study_analyze.py", 'TASK = re.compile(r"^(?:T(?:[1-9]|1[0-2])|K)$")', 'TASK = re.compile(r"^T(?:[1-9]|1[0-2])$")', "the keyboard-only task K cannot be recorded", "study"),
 ("X02", "tools/p21_study_analyze.py", 'for r in ok if r["outcome"] != "INCOMPLETE")', 'for r in ok)', "abandoned attempts count as coverage", "study"),
 ("X03", "tools/p21_study_analyze.py", '"audit_status": "UNAUDITED", ', '', "the output no longer says it is unaudited", "study"),
 ("X04", "tools/release_gate.py", 'declared_tier=args.tier,', 'declared_tier="CORE",', "the manifest ignores the requested tier", "cli"),
 ("X05", "tools/release_gate.py", 'trust_root_sha256=TrustRoot.model_validate_json(trust.read_text()).digest() if trust.is_file() else None', 'trust_root_sha256=None', "a CLI-built manifest records no trust-root digest", "cli"),
 ("X06", "tools/p21_record.py", 'if digest() != a.candidate_digest:\n            sys.exit("CANDIDATE_DRIFT during', 'if False:\n            sys.exit("CANDIDATE_DRIFT during', "a tree that changes during the reproduction is still recorded", "cli"),
 ("U05", "candidate.py", 'if e["reason"] in ("POST_FREEZE_RECORD", "UNLICENSED_REAL_DATA_EXCLUDED") and (root / e["path"]).is_file()', 'if e["reason"] == "POST_FREEZE_RECORD" and (root / e["path"]).is_file()', "real-data files are not secret-scanned", "cand"),
 ("U06", "candidate.py", 'os.chmod(out, 0o755 if e["mode"] == "x" else 0o644)', 'shutil.copymode(src, out)', "assembly copies setuid and world-writable bits", "cand"),
 ("U07", "candidate.py", 'REAL_DATA_SUFFIXES = (".json", ".csv", ".txt", ".md")', 'REAL_DATA_SUFFIXES = (".json", ".csv", ".txt", ".md", ".html")', "html under the real-data directory is excluded as data", "cand"),
 ("U08", "candidate.py", '(d.lower() in CACHE_DIRS and d.lower() != "__pycache__")', '(d.lower() in CACHE_DIRS)', "bytecode in __pycache__ is ignored by verify-tree", "cand"),
 ("U09", "candidate.py", '                if here:\n                    found.append(f"NESTED_GIT_DIRECTORY:{rel}")\n                continue', '                continue', "a nested .git directory is skipped silently", "cand"),
 ("U10", "candidate.py", 'if reason in ("POST_FREEZE_RECORD", "UNLICENSED_REAL_DATA_EXCLUDED") and p.is_symlink():', 'if False:', "a symlink at a record path is not a blocker", "cand"),
 ("U11", "candidate.py", 'excluded.append({"path": rel, "reason": "UNSAFE_PATH"}); blockers.append(f"UNSAFE_PATH:{rel!r}")', 'excluded.append({"path": rel, "reason": "UNSAFE_PATH"})', "an unassemblable file name is not a blocker", "cand"),
 ("U12", "candidate.py", 'return any(mixed(m.group(0)[:64]) for m in re.finditer(r"[A-Za-z0-9+/=]{40,}", after))', 'return False', "keys behind unusual separators are not found", "cand"),
 ("U13", "tools/release_gate.py", 'or any(w.startswith(("ROLLBACK_PROTECTION_ABSENT", "NOW_OVERRIDDEN_BY_CALLER")) for w in ev.warnings)', '', "--require-tier ignores missing rollback protection", "cli"),
 ("U14", "tools/run_p21_drills.py", 'return bool(checks_passed and isinstance(before, str) and len(before) == 64 and before == after)', 'return bool(checks_passed and isinstance(before, str) and len(before) == 64)', "drills pass although the candidate changed while they ran", "drills"),
]


GROUP_ARGS = {"gates": ["tests/test_release_gates_p21.py"], "cand": ["tests/test_release_candidate_p21.py", "-k", "not real_worktree"], "cli": ["tests/test_release_cli_p21.py"], "drills": ["tests/test_run_drills_p21.py", "-k", "not p20_suite_files and not minimum_equals_its_collected"], "study": ["tests/test_user_study_p21.py", "-k", "not checked_in"]}


def classify(r):
    """KILLED only when a test ASSERTION failed. A collection/fixture error is a broken harness, never a kill."""
    last = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ""
    if r.returncode == 0:
        return "SURVIVED", last
    if " failed" in last and " error" not in last.replace("errors", "error") .split(" failed")[0]:
        return "KILLED", last
    return ("KILLED" if " failed" in last else "HARNESS_ERROR"), last


def run(extra_env=None):
    out = []
    # CONTROL 1: the harness must import the mirrored copy, not the real tree.
    with tempfile.TemporaryDirectory() as td:
        td = Path(td); mirror(td)
        r = subprocess.run([str(ROOT / "backend/.venv312/bin/python"), "-c", "import app.release as r;print(r.__file__)"], cwd=td / "backend", capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"})
        assert str(td.resolve()) in str(Path(r.stdout.strip()).resolve()), "HARNESS INERT: " + r.stdout + r.stderr
        # CONTROL 2: an obviously fatal mutant must fail the suite.
        (td / "backend/app/release/evaluator.py").write_text((td / "backend/app/release/evaluator.py").read_text().replace("eligible\": bool(t.gates_total)", "eligible\": True or bool(t.gates_total)"))
        r = pytest_in(td, ["tests/test_release_gates_p21.py"])
        assert r.returncode != 0, "HARNESS INERT: always-eligible mutant survived"
        print("controls ok:", r.stdout.strip().splitlines()[-1], flush=True)
    # CONTROL 3: every test class must PASS unmutated inside the mirror, otherwise its "kills" are meaningless
    with tempfile.TemporaryDirectory() as td:
        td = Path(td); mirror(td)
        for name, args in GROUP_ARGS.items():
            r = pytest_in(td, args)
            assert r.returncode == 0, f"HARNESS INERT: unmutated group {name} does not pass in the mirror: " + r.stdout[-600:]
        print("unmutated groups pass in the mirror:", ", ".join(GROUP_ARGS), flush=True)
    only = {x for x in os.environ.get("MUT_ONLY", "").split(",") if x}             # a subset for a quick re-check after a repair; the FINAL result must be a full run
    for item in M:
        mid, f, old, new, meaning = item[:5]
        if only and mid not in only:
            continue
        which = item[5] if len(item) > 5 else "gates"
        with tempfile.TemporaryDirectory() as td:
            td = Path(td); mirror(td)
            p = (td / f) if f.startswith("tools/") else (td / "backend/app/release" / f); t = p.read_text()
            if t.count(old) != 1:
                out.append((mid, "NOT_APPLICABLE", meaning, f"pattern occurs {t.count(old)}x")); print(mid, out[-1], flush=True); continue
            p.write_text(t.replace(old, new))
            r = pytest_in(td, GROUP_ARGS[which])
            verdict, tail = classify(r)
            out.append((mid, verdict, meaning, tail))
            print(mid, out[-1][1], meaning, "|", tail, flush=True)
    return out
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT / "backend"))
    from app.release import candidate as _candidate           # the digest of the tree these results were produced against
    DIGEST = _candidate.build_candidate(ROOT)["source_tree_digest"]
    res = run()
    Path(sys.argv[1]).write_text(json.dumps([dict(candidate_digest=DIGEST, id=a, result=("EQUIVALENT" if b == "SURVIVED" and a in EQUIVALENT else b), meaning=c, detail=d, note=EQUIVALENT.get(a, "")) for a, b, c, d in res], indent=1)) if len(sys.argv) > 1 else None
    sys.exit(1 if any(r[1] in ("SURVIVED", "NOT_APPLICABLE", "HARNESS_ERROR") and r[0] not in EQUIVALENT for r in res) else 0)
