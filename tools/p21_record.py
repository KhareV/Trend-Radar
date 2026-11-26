#!/usr/bin/env python3
"""Bind a TECHNICAL verification result to the exact working-tree candidate. Refuses if the tree changed since the run started (drift), if the gate is not a
technical-evidence gate of the catalogue, or if the evidence would have to claim something only an external party can attest (hosted CI is an external gate)."""
import argparse
import json
import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
ROOT = Path(os.environ.get("TR_RELEASE_ROOT") or HERE).resolve()          # TR_RELEASE_ROOT: tests only
sys.path.insert(0, str(HERE / "backend"))
from app.release import candidate as C                      # noqa: E402
from app.release.canonical import write_text_safely         # noqa: E402
from app.release.evaluator import load_gate_definitions     # noqa: E402


def digest() -> str:
    c = C.build_candidate(ROOT)
    if c["blockers"]:
        sys.exit("CANDIDATE_BLOCKED: " + "; ".join(c["blockers"][:4]))
    return c["source_tree_digest"]


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("digest")
    r = sub.add_parser("record")
    r.add_argument("--gate", required=True); r.add_argument("--candidate-digest", required=True, help="digest captured BEFORE the run")
    r.add_argument("--result", required=True, choices=["PASS", "FAIL", "NOT_RUN"]); r.add_argument("--evidence-dir", type=Path, required=True)
    r.add_argument("--count", action="append", default=[], help="name=integer"); r.add_argument("--note", default="")
    r.add_argument("--source", action="append", default=[], help="relative path of the raw log/junit this summary was derived from")
    q = sub.add_parser("reproduce", help="assemble the candidate into a fresh directory, verify it byte for byte, run commands there, and record CORE.TECH.CANDIDATE_IDENTITY")
    q.add_argument("--candidate-digest", required=True); q.add_argument("--evidence-dir", type=Path, required=True)
    q.add_argument("--run", action="append", default=[], help="command to run inside the assembled tree (shell-free, shlex-split); all must exit 0")
    q.add_argument("--link", action="append", default=[], help="relative/path=ABSOLUTE_SOURCE: symlink a dependency directory (node_modules) into the assembled tree; recorded as a machine-specific assumption")
    q.add_argument("--keep", type=Path, help="assemble here (must be empty and outside the tree) instead of a temporary directory")
    a = ap.parse_args()
    if a.cmd == "digest":
        print(digest()); return
    if a.cmd == "reproduce":
        return reproduce(a)
    gates = {g.gate_id: g for g in load_gate_definitions(ROOT / "release/gates.json")}
    gate = gates.get(a.gate)
    if gate is None or gate.kind != "TECHNICAL_EVIDENCE":
        sys.exit(f"REFUSED: {a.gate!r} is not a TECHNICAL_EVIDENCE gate of the catalogue")
    if gate.evidence_requires:
        sys.exit(f"REFUSED: {a.gate} requires {sorted(gate.evidence_requires)}, which only `reproduce` can establish")
    now = digest()
    if now != a.candidate_digest:
        sys.exit(f"CANDIDATE_DRIFT: tree is {now[:16]} but the run started on {a.candidate_digest[:16]}; the result is NOT recorded")
    counts = {}
    for c in a.count:
        k, _, v = c.partition("=")
        if not k or not v.lstrip("-").isdigit():
            sys.exit(f"REFUSED: --count {c!r} must be name=integer")
        counts[k] = int(v)
    out = a.evidence_dir / "validation"; out.mkdir(parents=True, exist_ok=True)
    body = {"gate_id": a.gate, "candidate_digest": now, "result": a.result, "counts": counts, "note": a.note, "sources": a.source}
    write_text_safely(out / f"{a.gate}.json", json.dumps(body, indent=1, sort_keys=True)); print("recorded", a.gate, a.result, now[:16])


ENV_ALLOWED = ("PATH", "LANG", "LC_ALL", "TERM", "TZ")
LINKABLE = {"node_modules", ".venv", ".venv312", "venv", ".next"}         # a link may stand in for a dependency directory, never for a directory that could hold source


def reproduce(a):
    if not a.run:
        sys.exit("REFUSED: reproduce needs at least one --run command; an assembly that ran nothing proves nothing")
    now = digest()
    if now != a.candidate_digest:
        sys.exit(f"CANDIDATE_DRIFT: tree is {now[:16]} but the run started on {a.candidate_digest[:16]}; nothing recorded")
    cand = C.build_candidate(ROOT)
    if cand["source_tree_digest"] != now:
        sys.exit("CANDIDATE_DRIFT between the digest and the candidate build; nothing recorded")
    holder = None
    if a.keep:
        dest = Path(a.keep).resolve()
    else:
        holder = tempfile.TemporaryDirectory(prefix="tr-p21-iso-"); dest = Path(holder.name) / "candidate"
    try:
        C.assemble(ROOT, cand, dest)
        verified = C.verify_tree(cand, dest)
        links = []
        for spec in a.link:
            rel, _, src = spec.partition("=")
            rel = C.safe_rel(rel)
            source = Path(src)
            parts = rel.split("/")
            if parts[-1].lower() not in LINKABLE or len(parts) > 2 or not source.is_absolute() or not source.is_dir():
                sys.exit(f"REFUSED: --link {rel!r} must BE a dependency directory ({sorted(LINKABLE)}), at the top level or one level down, and point at an existing absolute directory")
            target = dest / rel
            if any(p.is_symlink() for p in [target.parent, *target.parent.parents] if p.is_relative_to(dest)):
                sys.exit("REFUSED: --link under an existing link")
            target.parent.mkdir(parents=True, exist_ok=True)
            os.symlink(source, target)
            links.append(rel)
        home = Path(holder.name if holder else tempfile.mkdtemp(prefix="tr-p21-home-"))
        env = {k: os.environ[k] for k in ENV_ALLOWED if k in os.environ}      # allow-list: no tokens, no AI_ENABLED, no TR_ flags are inherited
        env.update(HOME=str(home), TMPDIR=str(home), AUTO_SCAN_ON_STARTUP="false", DISABLE_SCHEDULER="1", PYTHONDONTWRITEBYTECODE="1")
        runs = []
        for cmd in a.run:
            r = subprocess.run(shlex.split(cmd), cwd=dest, env=env, capture_output=True, text=True)
            runs.append({"cmd": cmd, "exit": r.returncode, "output_bytes": len(r.stdout) + len(r.stderr)})      # output is not stored: it can contain anything
        again = C.verify_tree(cand, dest)                    # a run must not have altered the assembled sources (links point at ignored dependency dirs)
        ok = verified["ok"] and again["ok"] and all(x["exit"] == 0 for x in runs)
        if digest() != a.candidate_digest:
            sys.exit("CANDIDATE_DRIFT during the reproduction; nothing recorded")
    finally:
        if holder:
            holder.cleanup()
    out = a.evidence_dir / "validation"; out.mkdir(parents=True, exist_ok=True)
    body = {"gate_id": "CORE.TECH.CANDIDATE_IDENTITY", "candidate_digest": now, "result": "PASS" if ok else "FAIL", "isolated_reproduction": bool(ok),
            "isolation": "FILESYSTEM_COPY_AND_SCRUBBED_ENVIRONMENT_ONLY (no network or syscall sandbox)",
            "counts": {"files": cand["file_count"], "commands": len(runs), "commands_failed": sum(x["exit"] != 0 for x in runs)},
            "machine_specific_assumptions": {"linked_dependency_dirs": links, "linked_content_hashed": False, "machine_specific_path_files": len(cand["machine_specific_paths"])},
            "verify": {k: (len(v) if isinstance(v, list) else v) for k, v in verified.items()}, "verify_after_run": {k: (len(v) if isinstance(v, list) else v) for k, v in again.items()},
            "runs": runs, "redaction_canary_files": len(cand["redaction_canaries"]), "findings": cand["findings"]}
    write_text_safely(out / "CORE.TECH.CANDIDATE_IDENTITY.json", json.dumps(body, indent=1, sort_keys=True))
    print("recorded CORE.TECH.CANDIDATE_IDENTITY", body["result"], now[:16])
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
