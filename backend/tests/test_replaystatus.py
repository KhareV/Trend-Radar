"""replay status of a journal origin: retained and complete, retained but damaged, retention failed at issuance, or written before retention existed. It reads the journal only and never alters a record."""
from __future__ import annotations

import json
from pathlib import Path

from app.forecast import inputstore as IS
from app.forecast import replaystatus as RS


def write(journal: Path, bodies: list[dict]) -> None:
    journal.mkdir(parents=True, exist_ok=True)
    (journal / "predictions.ndjson").write_text("\n".join(json.dumps({"body": b, "sha256": "x"}) for b in bodies) + "\n")


def rec(origin: str, **extra) -> dict:
    return {"kind": "PREDICTION", "origin_session": origin, "model": "V1", "horizon": 20, **extra}


def retained(journal: Path) -> str:
    st = IS.Store(journal / "inputs")
    a, b = st.put(b"prices"), st.put(b"filings")
    return IS.put_manifest(st, {"origin_session": "2026-11-20", "blobs": {"panel": {"x": [a, b]}}, "hashes": {"data": "f" * 64}})


def test_the_four_states(tmp_path):
    sha = retained(tmp_path)
    write(tmp_path, [rec("2026-11-06"), rec("2026-11-13", input_manifest_sha256=None, input_snapshot="FAILED OSError: disk full"), rec("2026-11-20", input_manifest_sha256=sha)])
    s = RS.summary(tmp_path)
    assert s["by_origin"] == {"2026-11-06": "PREDATES_RETENTION", "2026-11-13": "SNAPSHOT_FAILED", "2026-11-20": "RETAINED_VERIFIED"}
    assert s["counts"]["RETAINED_VERIFIED"] == 1 and s["origins"] == 3
    assert "disk full" in RS.for_origin(tmp_path, "2026-11-13")["detail"]


def test_a_missing_listed_blob_or_manifest_is_incomplete_not_verified(tmp_path):
    sha = retained(tmp_path)
    write(tmp_path, [rec("2026-11-20", input_manifest_sha256=sha)])
    next((tmp_path / "inputs" / "blobs").rglob(IS.hashlib.sha256(b"filings").hexdigest() + ".gz")).unlink()
    r = RS.for_origin(tmp_path, "2026-11-20")
    assert r["status"] == "RETAINED_INCOMPLETE" and "1 of 2" in r["detail"]
    IS.Store(tmp_path / "inputs").path(sha).unlink()
    assert RS.for_origin(tmp_path, "2026-11-20")["status"] == "RETAINED_INCOMPLETE"


def test_an_unknown_origin_and_an_empty_journal_do_not_claim_retention(tmp_path):
    write(tmp_path, [rec("2026-11-20")])
    assert RS.for_origin(tmp_path, "2026-12-04")["status"] == "NO_RECORD"
    assert RS.summary(tmp_path / "none")["origins"] == 0


def test_the_status_never_changes_the_journal(tmp_path):
    write(tmp_path, [rec("2026-11-20")])
    before = (tmp_path / "predictions.ndjson").read_bytes()
    RS.summary(tmp_path)
    assert (tmp_path / "predictions.ndjson").read_bytes() == before
