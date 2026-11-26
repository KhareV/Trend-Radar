#!/usr/bin/env python3
"""Write-once state receipt (no journal body, outcome or secret is read or printed): git counts, disk, checkpoint integrity, journal chain heads and
counts, registration FILE sha256 and embedded/canonical sha256 kept separate, scheduler hash, baseline artifact hashes. Usage: state_receipt.py <label>"""
import datetime as dt, hashlib, json, shutil, subprocess, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend")); sys.path.insert(0, str(ROOT / "tools/personal"))
import trhome
from app.forecast.hindcast import verify_ledger
TR = trhome.root(); R = trhome.research()
fh = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest() if Path(p).exists() else None        # noqa: E731
canon = lambda o: hashlib.sha256(json.dumps(o, sort_keys=True, separators=(",", ":")).encode()).hexdigest()  # noqa: E731
EXCL = {"preregistration-range-iv-v1.json": ("sha256", "registered_utc")}


def main(label):
    out = ROOT / "docs/forecasting/breakthrough/receipts" / f"STATE_RECEIPT_{label}.json"
    if out.exists():
        raise SystemExit("receipt exists; never overwritten")
    g = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True).stdout.splitlines()
    rec = {"schema": "TR_STATE_RECEIPT_V1", "label": label, "written_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
           "git": {"head": subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip(),
                   "modified": sum(1 for l in g if l[:2].strip() == "M"), "untracked": sum(1 for l in g if l.startswith("??")),
                   "deleted": sum(1 for l in g if "D" in l[:2]), "entries": len(g)},
           "disk": dict(zip(("total_gib", "used_gib", "free_gib"), (round(x / 2**30, 1) for x in shutil.disk_usage(Path.home())))),
           "checkpoints": {}, "journals": {}, "registrations": {}, "scheduler_plist_sha256": fh(Path.home() / "Library/LaunchAgents/com.trendradar.weekly-refresh.plist"),
           "baseline_artifacts": {}}
    cb = TR / "backups/source-checkpoints"
    for c in sorted(cb.iterdir()):
        lines = (c / "CHECKPOINT.sha256").read_text().splitlines()
        ok = sum(1 for l in lines if fh(c / l.split()[1]) == l.split()[0])
        rec["checkpoints"][c.name] = {"listed": len(lines), "verified": ok, "files": sorted(l.split()[1] for l in lines),
                                      "worktree_files": sum(1 for _ in open(c / "worktree-files.txt")) if (c / "worktree-files.txt").exists() else None}
    for j in ("shadow/predictions.ndjson", "shadow/distribution-forecasts.ndjson", "shadow/risk-predictions.ndjson", "range-iv-shadow/predictions.ndjson",
              "range-iv-shadow/outcomes.ndjson", "stack-fwd/predictions.ndjson", "stack-fwd/outcomes.ndjson"):
        p = R / j
        if p.exists():
            ok, head, n = verify_ledger(p)
            rec["journals"][j] = {"chain_ok": ok, "head": head, "records": n, "file_sha256": fh(p)}
        else:
            rec["journals"][j] = None
    for p in sorted((ROOT / "docs/forecasting").glob("preregistration*.json")):
        d = json.loads(p.read_text())
        emb = d.get("sha256") if isinstance(d, dict) else None
        excl = EXCL.get(p.name, ("sha256",))
        rec["registrations"][p.name] = {"file_sha256": fh(p), "embedded_sha256": emb,
                                        "canonical_recomputed": canon({k: v for k, v in d.items() if k not in excl}) if emb else None}
        r_ = rec["registrations"][p.name]
        r_["embedded_matches_canonical"] = (r_["canonical_recomputed"] == emb) if emb else None
    for k in ("agg-all-signals-a1/features.npz", "agg-all-signals-a1/rows.csv.gz", "agg-all-signals-a1/predictions.csv.gz", "opt-a1/predictions.csv.gz",
              "liquid250-benchmark-20261125/issuance.npz", "liquid250-benchmark-20261125/issuance.json", "benchmark-verify-20261125/labels-v2.csv.gz",
              "stack-fwd/models/index.json", "stack-fwd/work/features.npz", "stack-fwd/work/rows.csv.gz"):
        rec["baseline_artifacts"][k] = fh(R / k)
    for m in (R / "stack-fwd/models").glob("*.pkl"):
        rec["baseline_artifacts"]["stack-fwd/models/" + m.name] = fh(m)
    rec["self_sha256"] = canon(rec)
    out.write_text(json.dumps(rec, indent=1))
    out.chmod(0o444)
    print(out)
    print(json.dumps({"git": rec["git"], "disk": rec["disk"], "checkpoints": {k: f"{v['verified']}/{v['listed']}" for k, v in rec["checkpoints"].items()},
                      "journals": {k: (v and f"ok={v['chain_ok']} n={v['records']} head={v['head'][:12]}") for k, v in rec["journals"].items()},
                      "forward_registrations": {k: v for k, v in rec["registrations"].items() if any(t in k for t in ("stack-fwd", "range-iv", "confirm-dist"))},
                      "mismatched_embedded": [k for k, v in rec["registrations"].items() if v["embedded_matches_canonical"] is False],
                      "plist": rec["scheduler_plist_sha256"][:16]}, indent=1))


if __name__ == "__main__":
    main(sys.argv[1])
