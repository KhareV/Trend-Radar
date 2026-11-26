from copy import deepcopy
import pytest
from app.research.event_study.abnormal import ols,total_return,evaluate_event
from app.research.event_study.data import load_data
from app.research.event_study.alignment import cohort
from app.research.event_study.contracts import StudySpec
from tests import p17_world as P, p15_world as W

def test_ols_independent_golden():
    fit=ols([.03,.05,.07,.09],[.01,.02,.03,.04])
    assert fit['alpha']==pytest.approx(.01,abs=1e-14)
    assert fit['beta']==pytest.approx(2,abs=1e-14)
    assert fit['residual_variance']==pytest.approx(0,abs=1e-20)
    assert fit['r_squared']==pytest.approx(1)

def test_ols_zero_variance_refuses():
    assert ols([.1,.2,.3],[.01,.01,.01]) is None

@pytest.mark.parametrize('prior,current,actions,expected',[(100,110,[],.1),(100,50,[{'action_type':'SPLIT','terms':'2'}],0),(100,48,[{'action_type':'SPLIT','terms':'2'},{'action_type':'DIVIDEND','terms':'4'}],0),(100,99,[{'action_type':'DIVIDEND','terms':'1'}],0)])
def test_total_return_golden(prior,current,actions,expected):
    assert total_return(prior,current,actions)==pytest.approx(expected,abs=1e-14)

def test_intraday_no_dividend_entitlement():
    assert total_return(50,51,[{'action_type':'DIVIDEND','terms':'5'}],intraday=True)==pytest.approx(.02)

def test_unsupported_action_is_undefined():
    assert total_return(100,110,[{'action_type':'MERGER','terms':'1'}]) is None

def test_market_adjusted_hand_calculation(tmp_path):
    w=P.study_world(tmp_path,records=[P.event_record()]);spec=StudySpec(**P.base_spec())
    data=load_data(w.store,spec);event=cohort(data,spec)['events'][0]
    got=evaluate_event(data,event,{'method':'MARKET_ADJUSTED','event_start':-1,'event_end':1},spec)
    assert got['state']=='AVAILABLE'
    # Three geometric daily close-to-close returns, each .001-.0008; the announcement gap is retained.
    assert got['car']==pytest.approx(.0006,abs=1e-10)
    assert got['post_window_return']==pytest.approx(1.001**2-1,abs=1e-10)

def test_nextclose_alignment_does_not_reuse_open_return(tmp_path):
    w=P.study_world(tmp_path,records=[P.event_record()]);spec=StudySpec(**P.base_spec(convention='NEXT_CLOSE'))
    data=load_data(w.store,spec);event=cohort(data,spec)['events'][0]
    got=evaluate_event(data,event,{'method':'MARKET_ADJUSTED','event_start':0,'event_end':1},spec)
    assert got['rows'][0]['session_date']==W.DAYS[302].isoformat()
    assert got['car']==pytest.approx(.0004,abs=1e-10)

def test_missing_sector_mapping_unavailable(tmp_path):
    w=P.study_world(tmp_path,records=[P.event_record()]);spec=StudySpec(**P.base_spec());data=load_data(w.store,spec)
    got=evaluate_event(data,cohort(data,spec)['events'][0],{'method':'SECTOR_ADJUSTED'},spec)
    assert got['car'] is None and got['exclusions']==['SECTOR_UNAVAILABLE']
    # Once a genuinely prior, rights-scoped sector map and distinct index are
    # archived, the eligible branch uses that index rather than the market.
    from datetime import datetime,timezone
    from app.research.archive_contracts import iso_instant
    w.clock.now=datetime(2026,2,21,tzinfo=timezone.utc)
    sector_id='BENCH:SECTOR_FIXTURE'
    bars=[]
    for original in data.view.get('BENCHMARK_BARS'):
        if original['listing_id']!=spec.benchmark_id:continue
        row=dict(original);k=W.DAYS.index(__import__('datetime').date.fromisoformat(row['session_date']))
        row.update(record_key='sector-'+row['record_key'],listing_id=sector_id)
        for key in ('open','high','low','close'):row[key]=1000*(1.0005**k)
        bars.append(row)
    w.commit('BENCHMARK_BARS',bars,'sector-prices')
    w.commit('PIT_SECTOR_MEMBERSHIP',[{'record_key':'aaa-sector','issuer_id':'iss_aaa','sector_id':'SYNTHETIC_SECTOR','benchmark_id':sector_id,'valid_from':'2024-01-01','valid_to':None,'known_at':'2023-12-01T00:00:00Z','source_id':'synthetic_fixture'}],'sector-membership')
    w.clock.now=P.L.NOW
    spec=StudySpec(**P.base_spec(sector_benchmark_id=sector_id));data=load_data(w.store,spec)
    event=cohort(data,spec)['events'][0]
    got=evaluate_event(data,event,{'method':'SECTOR_ADJUSTED','event_start':0,'event_end':1},spec)
    assert got['state']=='AVAILABLE' and got['car']==pytest.approx(.001,abs=1e-10)
    assert got['estimation_method']['benchmark_id']==sector_id

def test_market_model_constant_benchmark_variance_refuses(tmp_path):
    w=P.study_world(tmp_path,records=[P.event_record()]);spec=StudySpec(**P.base_spec());data=load_data(w.store,spec)
    got=evaluate_event(data,cohort(data,spec)['events'][0],{'method':'MARKET_MODEL'},spec)
    assert got['car'] is None
    assert got['exclusions']==['ZERO_BENCHMARK_VARIANCE_OR_INSUFFICIENT_ESTIMATION']

def test_missing_benchmark_day_makes_strict_car_undefined(tmp_path):
    w=P.study_world(tmp_path,records=[P.event_record()]);spec=StudySpec(**P.base_spec());data=load_data(w.store,spec)
    data.view.records['BENCHMARK_BARS']=[r for r in data.view.get('BENCHMARK_BARS') if r['session_date']!=W.DAYS[302].isoformat()]
    data.view._index={}
    got=evaluate_event(data,cohort(data,spec)['events'][0],{'method':'MARKET_ADJUSTED'},spec)
    assert got['car'] is None and got['state']=='PARTIAL'

def test_delisting_is_explicit_zero_recovery_not_dropped_survivor(tmp_path):
    w=P.study_world(tmp_path,records=[P.event_record(388,'DEL')]);spec=StudySpec(**P.base_spec());data=load_data(w.store,spec)
    event=cohort(data,spec)['events'][0]
    result=evaluate_event(data,event,{'method':'MARKET_ADJUSTED','event_start':0,'event_end':1},spec)
    assert result['state']=='AVAILABLE'
    assert result['rows'][-1]['stock_return']==-1
    assert result['rows'][-1]['reason']=='EXPLICIT_DELISTING_ZERO_RECOVERY'
    assert result['post_window_return']==-1

def test_future_benchmark_revision_never_enters_estimation(tmp_path):
    from app.research.archive_contracts import iso_instant
    w=P.study_world(tmp_path,records=[P.event_record()]);spec=StudySpec(**P.base_spec());data=load_data(w.store,spec)
    event=cohort(data,spec)['events'][0]
    # A non-constant rewritten benchmark, all revisions first known AFTER the event.
    original=list(data.view.get('BENCHMARK_BARS'))
    for i,row in enumerate(original):
        if W.DAYS[260].isoformat()<=row['session_date']<=W.DAYS[299].isoformat():
            revision=dict(row);revision.update(record_key='late-'+row['record_key'],revision_id='future-revision',available_at=iso_instant(W.after_close(350)))
            for p in ('open','high','low','close'):revision[p]=row[p]*(1.01 if i%2 else 1.02)
            data.view.records['BENCHMARK_BARS'].append(revision)
    data.view._index={}
    result=evaluate_event(data,event,{'method':'MARKET_MODEL'},spec)
    assert result['state']=='UNAVAILABLE'
    assert 'future-revision' not in result['estimation']['benchmark_revisions']

def test_estimation_end_precedes_information_and_event_window_with_gap(tmp_path):
    w=P.study_world(tmp_path,records=[P.event_record()]);spec=StudySpec(**P.base_spec());data=load_data(w.store,spec)
    event=cohort(data,spec)['events'][0]
    result=evaluate_event(data,event,{'method':'MARKET_MODEL','event_start':-10,'event_end':1},spec)
    assert result['estimation']['end']<W.DAYS[event['event_index']-10-spec.estimation_gap].isoformat()
    assert result['estimation']['end']<event['information_at'][:10]

def test_market_model_integration_recovers_independent_linear_golden(tmp_path):
    from app.research.archive_contracts import iso_instant
    w=P.study_world(tmp_path,records=[P.event_record()]);spec=StudySpec(**P.base_spec());data=load_data(w.store,spec)
    event=cohort(data,spec)['events'][0]
    # Independently construct y=.01+2*x over each daily historical interval.
    bench_price=100.;stock_price=100.
    for k in range(250,304):
        br=(.002,.005,-.003,.001)[k%4]
        bench_price*=1+br;stock_price*=1+.01+2*br
        for kind,lid,price in [('BENCHMARK_BARS',spec.benchmark_id,bench_price),('PRICE_BARS',event['listing_id'],stock_price)]:
            matches=[r for r in data.view.get(kind) if r['listing_id']==lid and r['session_date']==W.DAYS[k].isoformat()]
            for row in matches:
                for p in ('open','high','low','close'):row[p]=price
    data.view._index={}
    result=evaluate_event(data,event,{'method':'MARKET_MODEL','event_start':-1,'event_end':1},spec)
    assert result['state']=='AVAILABLE'
    assert result['estimation']['fit']['alpha']==pytest.approx(.01,abs=1e-13)
    assert result['estimation']['fit']['beta']==pytest.approx(2,abs=1e-11)
    assert result['car']==pytest.approx(0,abs=1e-12)

def test_nextclose_negative_offsets_are_contiguous_independent_golden(tmp_path):
    w=P.study_world(tmp_path,records=[P.event_record()]);spec=StudySpec(**P.base_spec(convention='NEXT_CLOSE'));data=load_data(w.store,spec);event=cohort(data,spec)['events'][0]
    # Prices100->110->99->118.8 give +.1,-.1,+.2; flat benchmark.
    for kind,lid,values in [('PRICE_BARS',event['listing_id'],[100.,110.,99.,118.8]),('BENCHMARK_BARS',spec.benchmark_id,[100.]*4)]:
        for k,price in zip(range(300,304),values):
            for r in data.view.get(kind):
                if r['listing_id']==lid and r['session_date']==W.DAYS[k].isoformat():
                    for key in ('open','high','low','close'):r[key]=price
    data.view._index={}
    got=evaluate_event(data,event,{'method':'MARKET_ADJUSTED','event_start':-1,'event_end':1},spec)
    assert [r['session_date'] for r in got['rows']]==[W.DAYS[k].isoformat() for k in (301,302,303)]
    assert [r['stock_return'] for r in got['rows']]==pytest.approx([.1,-.1,.2])
    assert got['car']==pytest.approx(.2)

def test_estimation_calendar_backfill_cannot_certify_market_model(tmp_path):
    from app.research.archive_contracts import iso_instant
    w=P.study_world(tmp_path,records=[P.event_record()]);spec=StudySpec(**P.base_spec());data=load_data(w.store,spec);event=cohort(data,spec)['events'][0]
    for r in data.view.get('SESSIONS'):
        if r['session_date']==W.DAYS[280].isoformat():r['available_at']=iso_instant(W.after_close(350))
    got=evaluate_event(data,event,{'method':'MARKET_MODEL'},spec)
    assert got['state']=='UNAVAILABLE' and got['exclusions']==['ESTIMATION_CALENDAR_NOT_KNOWN_AT_INFORMATION_TIME']
