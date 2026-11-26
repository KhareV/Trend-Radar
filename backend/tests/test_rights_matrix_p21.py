"""P21 per-source / per-use rights matrix: default-deny for every real candidate, and no public, redistribution, external-AI or external-alert use for ANY source."""
import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path
import pytest
from app.context import sources as S
from app.data.rights import Decision, Operation, RightsRegistry

TOOL = Path(__file__).resolve().parents[2] / "tools/p21_rights_matrix.py"
NOW = datetime.now(timezone.utc)
FORBIDDEN_EVERYWHERE = {Operation.PUBLIC_SNAPSHOT, Operation.REDISTRIBUTE, Operation.THIRD_PARTY_AI, Operation.EXTERNAL_ALERT}


def tool():
    spec = importlib.util.spec_from_file_location("p21_rights_matrix", TOOL); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m


def test_matrix_covers_every_source_and_every_use():
    m = tool().matrix(NOW)
    assert len(S.REAL_CANDIDATES) == 7 and len(m) == len(S.CATALOG)
    assert all(len(s["cells"]) == len(S.MATRIX) == 13 for s in m)
    assert {(c["operation"], c["field"]) for c in m[0]["cells"]} == {(o.value, f) for o, f in S.MATRIX}


@pytest.mark.parametrize("offset_days", [0, 30, 400, 3650])
def test_no_real_source_has_any_allowed_use_now_or_later(offset_days):
    """UNKNOWN is a denial and time never turns a missing agreement into a grant (7 sources x 13 uses = 91 cells)."""
    cells = [c for s in tool().matrix(NOW + timedelta(days=offset_days)) if not s["synthetic"] for c in s["cells"]]
    assert len(cells) == 91 and not any(c["allowed"] for c in cells)
    assert {c["reason"] for c in cells} == {"UNKNOWN_RIGHTS"}


def test_real_candidates_are_rights_blocked_and_never_ready():
    for s in tool().matrix(NOW):
        if not s["synthetic"]:
            assert s["mode"] == "RIGHTS_BLOCKED", s["source_id"]


def test_public_redistribution_third_party_ai_and_external_alert_are_denied_for_every_source_including_synthetic():
    forbidden = {(o.value, f) for o, f in S.MATRIX if o in FORBIDDEN_EVERYWHERE}
    for s in tool().matrix(NOW):
        for c in s["cells"]:
            if (c["operation"], c["field"]) in forbidden:
                assert not c["allowed"], f"{s['source_id']} {c['operation']}"


def test_synthetic_sources_grant_local_use_only_and_derived_and_historical_stay_unknown():
    for s in tool().matrix(NOW):
        if s["synthetic"]:
            by = {(c["operation"], c["field"]): c for c in s["cells"]}
            assert by[("derived_data", "document_text")]["reason"] == "UNKNOWN_RIGHTS" and by[("historical_research", "document_metadata")]["reason"] == "UNKNOWN_RIGHTS"
            assert all(c["agreement"] in ("SYNTHETIC_FIXTURE_ONLY", None) for c in s["cells"])


def test_unknown_provider_and_empty_registry_deny_everything():
    reg = RightsRegistry(())
    for op in Operation:
        d = reg.decide(provider="anyone", dataset="documents", jurisdiction="IN", operation=op, asset_field="document_text", at=NOW)
        assert d.decision is Decision.DENY and d.reason == "UNKNOWN_RIGHTS"


def test_a_revoked_or_expired_grant_denies_even_with_a_matching_record():
    from app.data.rights import RightsRecord
    base = dict(provider="p", dataset="documents", jurisdiction="IN", operation=Operation.DISPLAY, asset_field="document_text", agreement_ref="A", agreement_version="1", permitted=True,
                reviewed_at=NOW - timedelta(days=10))
    for extra, reason in (({"revoked_at": NOW - timedelta(days=1)}, "REVOKED"), ({"expires_at": NOW - timedelta(days=1)}, "EXPIRED")):
        reg = RightsRegistry((RightsRecord(rights_id="r1", **base, **extra),))
        d = reg.decide(provider="p", dataset="documents", jurisdiction="IN", operation=Operation.DISPLAY, asset_field="document_text", at=NOW)
        assert d.decision is Decision.DENY and d.reason == reason
