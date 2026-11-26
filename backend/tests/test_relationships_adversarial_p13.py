"""Independent P13 negative oracles: provenance, direction and final-read races."""
from datetime import timedelta
import socket

import pytest
from sqlalchemy import select, update

from app.context import knowledge as K, store as S
from app.context import relationship_service as service
from app.context.macro_series import ObservationInput
from app.context.relationships import EdgeInput, edge, observation
from app.context.sources import EXCERPT
from app.data.rights import Operation
from app.finance import service as finance
from app.finance.evidence import make_span
from tests.p10_fixture import ISIN_A, ISIN_B, raw
from tests.p11_fixture import make_env11, rights11
from tests.p13_fixture import rights13, seed_relationships


@pytest.fixture(autouse=True)
def forbid_network(monkeypatch):
    def deny(*args, **kwargs):
        raise AssertionError('P13 adversarial probes cannot use a provider')
    monkeypatch.setattr(socket, 'create_connection', deny)
    monkeypatch.setattr(socket.socket, 'connect', deny)


@pytest.fixture
def graph(tmp_path, monkeypatch):
    env = make_env11(tmp_path)
    monkeypatch.setattr(finance, 'registry_provider', lambda: env.base.registry)
    monkeypatch.setattr(finance, 'now', lambda: env.clock.now)
    store = seed_relationships(env)
    monkeypatch.setattr(service, 'configured', lambda: (env.store, env.knowledge, env.blobs, store))
    env.relationships = store
    return env


def stored_input(graph, table, cls, key):
    import json
    with graph.engine.connect() as conn:
        payload = conn.execute(select(table.c.payload).where(getattr(table.c, key[0]) == key[1])).scalar_one()
    return cls.model_validate(json.loads(payload))


def access(graph):
    return finance.EvidenceAccess(graph.store, graph.blobs, graph.base.registry, graph.clock.now)


def test_crude_hypothesis_cannot_create_an_issuer_exposure(graph):
    result = service.explore(entity_id='macro:crude')
    assert result['coverage']['verified_issuer_edges'] == 0
    assert {node['entity_id'] for node in result['nodes']} == {'macro:crude', 'sector:AIRLINES'}
    assert all(path['grade'] == 'SCENARIO_HYPOTHESIS' for path in result['paths'])
    assert all(path['effect_status'] == path['materiality_status'] == 'UNESTIMATED' for path in result['paths'])


@pytest.mark.parametrize('changes', [
    {'benchmark_session': '2099-01-01', 'benchmark_state': 'HOLIDAY_MISMATCH'},
    {'benchmark_state': 'NOT_APPLICABLE'},
    {'unit': 'USD_PER_INR'},
    {'index_base': '2010=100'},
])
def test_market_macro_rejects_future_or_incompatible_basis(graph, changes):
    value = stored_input(graph, observation, ObservationInput, ('observation_id', 'obs_usd_inr_v1'))
    with pytest.raises(ValueError):
        ObservationInput.model_validate({**value.model_dump(), **changes})


def test_macro_numeric_substring_is_not_original_source_support(graph):
    value = stored_input(graph, observation, ObservationInput, ('observation_id', 'obs_crude_v1'))
    forged = ObservationInput.model_validate({**value.model_dump(), 'observation_id': 'forged_eight', 'value': '8',
        'available_at': value.available_at + timedelta(microseconds=1)})
    assert service.macro_evidence(access(graph), forged, graph.clock.now + timedelta(seconds=1), False) is None
    with pytest.raises(ValueError):
        graph.relationships.append_observation(forged, evidence_access=access(graph))


def test_customer_claim_cannot_authorize_reverse_direction(graph):
    text = 'iss_a CUSTOMER issuer:iss_b. This source asserts only the written direction.'
    graph.ingest('synthetic_filings', [raw('direction', body=text.encode(), mime='text/plain', refs=(('ISIN', ISIN_A), ('ISIN', ISIN_B)))])
    doc = graph.docs(source_item_id='direction')[0]
    span = make_span(text, 0, len(text))
    with graph.engine.begin() as conn:
        conn.execute(K.claim.insert().values(claim_id='claim_customer_direction', document_id=doc['document_id'], document_hash=doc['content_hash'],
            span_start=span.start, span_end=span.end, span_digest=span.span_digest, view_digest=span.view_digest,
            subject='iss_a', relation='CUSTOMER', object='issuer:iss_b', verification_state='CONFIRMED_FILING_FACT', status='ACTIVE',
            extraction_method='MANUAL_FIXTURE_REVIEW', rule_version='P13_RULES_V1', first_known_at=doc['available_at'], created_at=doc['available_at'], claim_key='customer_direction'))
    original = stored_input(graph, edge, EdgeInput, ('edge_id', 'issuer_fx'))
    value = EdgeInput.model_validate({**original.model_dump(), 'edge_id': 'customer_direction', 'revision_id': 'customer_direction_r1',
        'from_entity': 'issuer:iss_a', 'to_entity': 'issuer:iss_b', 'type': 'CUSTOMER', 'source_claim_ids': ['claim_customer_direction']})
    assert service.claim_evidence(graph.knowledge, access(graph), value, graph.clock.now, False) is not None
    reversed_value = EdgeInput.model_validate({**value.model_dump(), 'from_entity': 'issuer:iss_b', 'to_entity': 'issuer:iss_a'})
    assert service.claim_evidence(graph.knowledge, access(graph), reversed_value, graph.clock.now, False) is None


@pytest.mark.parametrize('change', ['rights', 'document'])
def test_final_snapshot_cannot_release_late_revoked_passage(graph, monkeypatch, change):
    assert service.explore(entity_id='macro:usd_inr')['coverage']['verified_issuer_edges'] == 1
    snapshots, changed = [], []
    real_snapshot = service._snapshot
    real_evidence = finance.EvidenceAccess.evidence
    def snapshot(*args, **kwargs):
        snapshots.append(1)
        return real_snapshot(*args, **kwargs)
    def evidence(reader, *args, **kwargs):
        result = real_evidence(reader, *args, **kwargs)
        if len(snapshots) == 2 and result and not changed:
            changed.append(1)
            if change == 'rights':
                graph.set_rights(rights13(rights11(drop=((Operation.DISPLAY, EXCERPT),))))
            else:
                replacement = graph.blobs.put(b'Replacement source contains no asserted relationship.')
                with graph.engine.begin() as conn:
                    conn.execute(update(S.document).where(S.document.c.document_id == result['document_id']).values(content_hash=replacement))
        return result
    monkeypatch.setattr(service, '_snapshot', snapshot)
    monkeypatch.setattr(finance.EvidenceAccess, 'evidence', evidence)
    with pytest.raises(service.RelationshipError) as failure:
        service.explore(entity_id='macro:usd_inr')
    assert changed
    assert failure.value.status == 503
    assert failure.value.code == 'RELATIONSHIPS_CHANGED_RETRY'


def test_explicit_historical_read_requires_current_historical_right(graph):
    graph.set_rights(rights11())
    result = service.explore(entity_id='macro:usd_inr', as_known_at=graph.clock.now)
    assert result['coverage']['verified_issuer_edges'] == 0
    assert not result['macro_observations']


def test_graph_node_and_path_caps_keep_connected_endpoints(graph):
    result = service.explore(entity_id='macro:usd_inr', max_nodes=2)
    nodes = {node['entity_id'] for node in result['nodes']}
    assert len(nodes) == 2
    assert result['coverage']['truncated']
    assert all({e['from_entity'], e['to_entity']} <= nodes for e in result['edges'])
    assert all(len(p['edge_ids']) <= 2 for p in result['paths'])


import pytest as _pytest


@_pytest.mark.parametrize("tail", ["isn’t", "will commence in 2028", "is planned for 2029", "formerly", "lapsed", "until 2019", "is a myth", "is erroneous", "if approved by the board", "is proposed"])
def test_hedged_negated_or_future_wording_never_becomes_a_verified_edge(tail):
    from app.context.relationship_service import HEDGE, NEGATION
    sentence = f" {tail} ".replace("’", "'")
    assert NEGATION.search(sentence) or HEDGE.search(sentence)


def test_a_preceding_sentence_that_disowns_the_statement_is_detected():
    from app.context.relationship_service import WARNED
    assert WARNED.search("The following statement is false")
    assert not WARNED.search("Annual report for the year")
