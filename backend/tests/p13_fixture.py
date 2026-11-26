"""P13 synthetic original passages, exact typed P11 claims and local reviewed rights only."""
from datetime import timedelta
from dataclasses import replace
from app.context import knowledge as K
from app.context.relationships import RelationshipStore, EdgeInput
from app.context.macro_series import ObservationInput
from app.context.sources import SYNTHETIC_SOURCES, META, DATASET
from app.context.store import parse_iso
from app.data.rights import RightsRecord, RightsRegistry, Operation
from app.finance.evidence import evidence_view, make_span
from app.finance.service import EvidenceAccess
from tests.p10_fixture import raw, NOW, ISIN_A


def rights13(registry):
    extra = tuple(RightsRecord(rights_id=f'p13_fixture_history_{source.source_id}', provider=source.source_id, dataset=DATASET,
        jurisdiction='TEST', operation=Operation.HISTORICAL_RESEARCH, asset_field=META, agreement_ref='SYNTHETIC_FIXTURE_ONLY',
        agreement_version='P13_TEST_ONLY', permitted=True, reviewed_at=NOW - timedelta(days=3650)) for source in SYNTHETIC_SOURCES)
    return RightsRegistry(registry.records + extra)


def seed_relationships(env):
    """Return upgraded store. No env mutation/network; callers wire existing P11 configuration."""
    env.set_rights(rights13(env.base.registry))
    store = RelationshipStore(env.engine)
    store.upgrade()
    known = env.clock.now
    effective = known.date() - timedelta(days=1)
    def hypothesis(key, source, target, kind, mechanism, counter, **kw):
        store.append_edge(EdgeInput(edge_id=key, revision_id=key+'_r1', revision_no=1, from_entity=source, to_entity=target,
            type=kind, relationship_class='SECTOR_HYPOTHESIS', verification_state='INFERENCE', effective_from=effective,
            available_at=known, mechanism=mechanism, countervailing_channels=[counter], status='APPROVED', review_reason='Synthetic model-free scenario review.', **kw))
    hypothesis('crude_airlines', 'macro:crude', 'sector:AIRLINES', 'COMMODITY_INPUT',
        'Higher crude may raise airline fuel input costs.', 'Hedging, fares, currency moves and demand may offset costs.')
    hypothesis('fx_exporters', 'macro:usd_inr', 'sector:TECH', 'FX_SENSITIVITY',
        'A higher INR per USD rate may increase INR export receipts.', 'Imported inputs, foreign debt, hedges and foreign costs can offset receipts.')
    hypothesis('fx_importers', 'macro:usd_inr', 'sector:IMPORTERS', 'FX_SENSITIVITY',
        'A higher INR per USD rate may raise INR import costs.', 'Exports, pricing changes and hedging can offset costs.')
    text = 'iss_a FX_SENSITIVITY sector:TECH. Export receipts and imported inputs create mixed channels; no sensitivity magnitude is estimated.'
    env.ingest('synthetic_filings', [raw('p13_fx_filing', body=text.encode(), mime='text/plain', refs=(('ISIN', ISIN_A),))])
    doc = env.docs(source_item_id='p13_fx_filing')[0]
    span = make_span(text, 0, len(text))
    claim_id = 'p13_claim_fx'
    with env.engine.begin() as conn:
        conn.execute(K.claim.insert().values(claim_id=claim_id, document_id=doc['document_id'], document_hash=doc['content_hash'],
            span_start=span.start, span_end=span.end, span_digest=span.span_digest, view_digest=span.view_digest,
            subject='iss_a', relation='FX_SENSITIVITY', object='sector:TECH', verification_state='CONFIRMED_FILING_FACT', status='ACTIVE',
            extraction_method='MANUAL_FIXTURE_REVIEW', rule_version='P13_RULES_V1', first_known_at=doc['available_at'], created_at=doc['available_at'], claim_key='p13_fx'))
    access = EvidenceAccess(env.store, env.blobs, env.base.registry, env.clock.now)
    store.append_edge(EdgeInput(edge_id='issuer_fx', revision_id='issuer_fx_r1', revision_no=1, from_entity='sector:TECH', to_entity='issuer:iss_a',
        type='FX_SENSITIVITY', relationship_class='VERIFIED_ISSUER', verification_state='CONFIRMED_FILING_FACT', source_claim_ids=[claim_id],
        effective_from=effective, available_at=known, mechanism='Source states export and import channels; net issuer impact is unestimated.',
        countervailing_channels=['Imported costs and hedging can offset export receipts.'], status='APPROVED', review_reason='Exact synthetic issuer identifier and claim reviewed.'), evidence_access=access)
    for series, value, unit, benchmark_state in [('crude', '80', 'USD_PER_BARREL', 'HOLIDAY_MISMATCH'), ('usd_inr', '84', 'INR_PER_USD', 'ALIGNED'), ('rbi_policy_rate', '6.50', 'PERCENT', 'NOT_APPLICABLE')]:
        period = effective
        if series == 'usd_inr':
            while period.weekday() > 4:                      # an aligned market observation must sit on a trading weekday
                period -= timedelta(days=1)
        text = f'{series} {value} {unit} {period.isoformat()} release-v1'
        env.ingest('synthetic_macro', [raw('p13_macro_'+series, body=text.encode(), mime='text/plain', source_type='OFFICIAL_MACRO', refs=(),
            context={'series_id':series, 'reference_period':period.isoformat(), 'unit':unit, 'release_vintage':'release-v1', 'agency':'Synthetic fixture'})])
        doc = env.docs(source_item_id='p13_macro_'+series)[0]
        span = make_span(text, 0, len(text))
        market = series != 'rbi_policy_rate'
        value = ObservationInput(observation_id='obs_'+series+'_v1', series_id=series, period=period,
            available_at=known, published_at=parse_iso(doc['published_at']), observed_at=parse_iso(doc['retrieved_at']), release_vintage='release-v1', value=value, unit=unit,
            geography='GLOBAL' if series=='crude' else 'IN', clock_basis='MARKET_CLOSE' if market else 'PUBLICATION',
            benchmark_session=(period - timedelta(days=1) if series=='crude' else period) if market else None,
            benchmark_state=benchmark_state, source_id=doc['source_id'], rights_id=doc['rights_id'], quality='REPORTED',
            document_id=doc['document_id'], document_hash=doc['content_hash'], span_start=span.start, span_end=span.end, span_digest=span.span_digest, view_digest=span.view_digest)
        store.append_observation(value, evidence_access=EvidenceAccess(env.store, env.blobs, env.base.registry, env.clock.now))
    return store
