#!/usr/bin/env python3
"""Emit the complete per-source / per-use rights matrix from the REAL rights evaluator (not hand-typed). Offline, read-only."""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.context import sources as S    # noqa: E402


def matrix(at: datetime):
    registry = S.fixture_registry()
    out = []
    for src in S.CATALOG:
        rows = S.rights_matrix(registry, src, at)
        out.append({"source_id": src.source_id, "name": src.display_name, "synthetic": src.synthetic, "operator": src.operator,
                    "mode": S.mode_of(registry, src, at, fixture_mode=True, credential_present=False)[0].value,
                    "cells": [{"operation": r["operation"], "field": r["asset_field"], "allowed": r["allowed"], "reason": r["reason"], "agreement": r["agreement_ref"]} for r in rows]})
    return out


def markdown(m):
    ops = [(c["operation"], c["field"]) for c in m[0]["cells"]]
    head = "| Source | Mode | " + " | ".join(f"{o}:{f.replace('document_', '')}" for o, f in ops) + " |\n|---|---|" + "---|" * len(ops) + "\n"
    rows = ""
    for s in m:
        rows += f"| {s['source_id']}{' (synthetic)' if s['synthetic'] else ' (REAL candidate)'} | {s['mode']} | " + " | ".join("ALLOW (fixture)" if c["allowed"] else c["reason"] for c in s["cells"]) + " |\n"
    return head + rows


if __name__ == "__main__":
    at = datetime.now(timezone.utc)
    m = matrix(at)
    if len(sys.argv) > 1:
        Path(sys.argv[1]).write_text(json.dumps({"schema": "P21_RIGHTS_MATRIX_V1", "evaluated_at": at.isoformat(), "context_sources": m,
            "market_data": "see docs/DATA_SOURCES_AND_RIGHTS.md rows: yfinance UNKNOWN, NSE prices/constituents REQUIRES_APPROVAL, NSE Indices REQUIRES_APPROVAL, historical licensed UNKNOWN; synthetic fixtures local only"}, indent=1))
    print(markdown(m))
