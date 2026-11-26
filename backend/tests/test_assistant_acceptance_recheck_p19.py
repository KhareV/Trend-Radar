"""Owner-acceptance regression: citation authority can change after JSON serialization."""
from app.ai.contracts import CitationResponse
from tests.p19_fixtures import world, no_network, URL  # noqa: F401
from tests.test_assistant_evidence_p19 import revoke_all


def test_citation_final_serialization_rights_revocation_returns_no_passage_or_success_audit(world, monkeypatch):
    plan, answer = world.ask("Investigate NSE:AAA")
    ref = next(r for c in answer["answer"]["claims"] for r in c["source_refs"] if r["quote"])
    original = CitationResponse.model_dump_json
    calls = []

    def revoke_after_json(self, *args, **kwargs):
        encoded = original(self, *args, **kwargs)
        calls.append(True)
        revoke_all(world)
        return encoded

    monkeypatch.setattr(CitationResponse, "model_dump_json", revoke_after_json)
    result = world.client.get(f'{URL}/sessions/{plan["session_id"]}/citations/{ref["evidence_id"]}')
    assert calls == [True]
    assert result.status_code == 503
    assert result.json() == {"detail": {"schema_version": "P19_V1", "code": "INVALID_RESPONSE_CONTRACT"}}
    assert ref["quote"] not in result.text and "source_ref" not in result.text
    audit = next(r for r in world.client.get(URL + "/usage").json()["recent"] if r["kind"] == "CITATION")
    assert audit["status"] == "FAILED" and audit["claims"] == 0
