from dataclasses import replace
from datetime import timedelta
from tests.test_research_p12 import api, request, fixture_store, no_network
from tests.p10_fixture import raw
from tests.p09_fixture import publish, AT
from tests.test_stock_evidence_p09 import flip_rights
from app.research.metrics import derive

def test_actual_promoter_pledge_is_mislabeled_bull(api):
    api.clock.advance(days=2, hours=2)
    item = replace(raw('pledge99', body=b'The promoters have pledged 99% of their holding.', mime='text/plain', published='2026-11-02T09:00:00+05:30'), event_date_raw='2026-11-02')
    api.ingest_and_normalize('synthetic_filings', [item])
    r = request(api, as_known_at=(api.clock.now+timedelta(hours=1)).isoformat())
    assert r.status_code == 200, r.text
    d=r.json()
    claim=next(c for e in d['events'] for c in e['claims'] if c['relation']=='PROMOTER_PLEDGE_PERCENT')
    assert claim['object']=='99'
    assert not any(claim['claim_id'] in i['source_refs'] for i in d['supporting'])
    assert not d['contradicting']
    print('PASS: confirmed 99% pledge remains neutral')

def test_actual_ambiguous_event_promoted_to_why_now(api):
    api.clock.advance(days=2, hours=2)
    item = replace(raw('ambiguous', body=b'The Board recommended a dividend of Rs. 5.50 per equity share.', mime='text/plain', published=None), event_date_raw='2026-11-02')
    api.ingest_and_normalize('synthetic_filings', [item])
    r=request(api, as_known_at=(api.clock.now+timedelta(hours=1)).isoformat())
    assert r.status_code==200, r.text
    d=r.json()
    assert any(e['pit_eligible'] is False and e['time_state']=='AMBIGUOUS' for e in d['events'])
    assert not d['why_now'] and not d['supporting']
    print('PASS: ambiguous non-PIT event excluded from Why Now')

def test_automatic_baseline_identity_bypasses_explicit_guard(api, fixture_store):
    def identity(v):
        v['identity']={'NSE:AAA':{'issuer_id':'iss_b','instrument_id':'ins_iss_b'}}
    later=publish(fixture_store, 'next-different-company', at=AT+1, p09_transform=identity)
    args={'listing_id':'NSE:AAA','scan_run_id':later.scan_run_id,'manifest_sha256':later.manifest_digest}
    auto=api.client.get('/api/v2/issuers/iss_b/research',params=args)
    assert auto.status_code==422, auto.text
    assert auto.json()['detail']['code']=='BASELINE_IDENTITY_MISMATCH'

def test_baseline_late_revocation_ignored_by_research(api, fixture_store, monkeypatch):
    import app.research.service as service
    earlier=api.pin
    def identity(v):
        v['identity']={'NSE:AAA':{'issuer_id':'iss_a','instrument_id':'ins_iss_a'}}
        v['legacy']['NSE:AAA']['momentum_12_1']['score'] += 1
    later=publish(fixture_store,'next-late-rights',at=AT+1,p09_transform=identity)
    original=service.derive
    def revoke_after_derive(facts, docs):
        result=original(facts,docs)
        flip_rights(fixture_store, earlier.scan_run_id)
        return result
    monkeypatch.setattr(service,'derive',revoke_after_derive)
    r=request(api, scan_run_id=later.scan_run_id,manifest_sha256=later.manifest_digest,compare_run_id=earlier.scan_run_id,compare_manifest_sha256=earlier.manifest_digest)
    assert r.status_code==503,r.text
    assert r.json()['detail']['code']=='RESEARCH_CHANGED_RETRY'
    print('PASS: late baseline rights revocation returns 503')

def test_standalone_balance_identity_consistency(api):
    from tests.p11_fixture import stmt
    from app.finance import service as finance
    from datetime import date
    api.ingest_and_normalize('synthetic_financial_reports', [stmt('standalone-income',[('Net profit attributable to owners','12'),('EBIT','24')], basis='STANDALONE', periods='c1=2025-04-01..2026-03-31 ANNUAL',period_end='2026-03-31',period_type='ANNUAL')])
    api.ingest_and_normalize('synthetic_financial_reports', [stmt('invalid-standalone-balance',[('Total assets','200'),('Total liabilities','180'),('Total equity attributable to owners','80'),('Current liabilities','40'),('Borrowings','20')], basis='STANDALONE', periods='c1=2026-03-31..2026-03-31 POINT',period_end='2026-03-31',period_type='ANNUAL')])
    d=request(api,consolidation='STANDALONE').json()
    ratios={m['metric_id']:m for m in d['derived_metrics'] if m['period_type']=='ANNUAL'}
    old=finance.ratios(issuer_id='iss_a',period_end=date(2026,3,31),consolidation='STANDALONE',as_known_at=None)
    assert old['balance_identity']=='VIOLATED'
    assert all(r['value'] is None for r in old['ratios'])
    assert all(ratios[name]['value'] is None and ratios[name]['reason']=='BALANCE_IDENTITY_VIOLATED'
               for name in ('roe','roce','debt_to_equity'))

def test_unverified_source_does_not_become_confirmed(api):
    api.clock.advance(days=2, hours=2)
    item=replace(raw('news-dividend',body=b'The Board recommended a dividend of Rs. 5.50 per equity share.',mime='text/plain',source_type='LICENSED_NEWS',context={'publisher':'Synthetic News','license_ref':'synthetic-only'},published='2026-11-02T09:00:00+05:30'),event_date_raw='2026-11-02')
    api.ingest_and_normalize('synthetic_news',[item])
    r=request(api,as_known_at=(api.clock.now+timedelta(hours=1)).isoformat())
    assert r.status_code==200,r.text
    d=r.json()
    items=[i for i in d['why_now'] if i['verification_state']=='UNVERIFIED_REPORT']
    assert items and all(i['kind']=='UNVERIFIED_CLAIM' for i in items)
    assert not d['supporting']

def test_leap_year_fiscal_growth_uses_canonical_prior_period(api):
    facts = request(api).json()['facts']
    selected = [f for f in facts if f['concept'] in ('revenue', 'net_profit_attributable') and f['period_type'] == 'ANNUAL']
    assert len(selected) == 4
    docs = {f['evidence']['document_id'] for f in selected}
    for current_start, current_end, prior_start, prior_end in (
        ('2024-03-01', '2025-02-28', '2023-03-01', '2024-02-29'),
        ('2023-03-01', '2024-02-29', '2022-03-01', '2023-02-28'),
    ):
        shifted = [{**f, 'period_start': current_start if f['period_end'] == '2026-03-31' else prior_start,
                    'period_end': current_end if f['period_end'] == '2026-03-31' else prior_end} for f in selected]
        result = [m for m in derive(shifted, docs) if m['period_end'] == current_end and m['period_type'] == 'ANNUAL']
        by = {m['metric_id']: m for m in result}
        assert by['revenue_growth']['value'] == '0.2'
        assert by['profit_growth']['value'] == '0.2'
