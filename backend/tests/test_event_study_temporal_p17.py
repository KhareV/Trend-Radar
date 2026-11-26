"""Explicit independent event-clock/session acceptance goldens, synthetic only."""
from datetime import datetime,time,timedelta
from zoneinfo import ZoneInfo
import pytest
from app.research.archive_contracts import iso_instant,normalise_record,ArchiveError
from app.research.event_study.contracts import StudySpec
from app.research.event_study.data import load_data
from app.research.event_study.alignment import cohort
from app.research.event_study.abnormal import evaluate_event
from tests import p17_world as P,p15_world as W
IST=ZoneInfo('Asia/Kolkata')


def clock_record(k,instant,**extra):
    row=P.event_record(k,**extra);stamp=iso_instant(instant)
    for key in ('published_at','disseminated_at','retrieved_at','first_seen_at','available_at','known_at','history_known_at'):row[key]=stamp
    row['claims'][0]['first_known_at']=stamp
    return row


def aligned(tmp_path,row,**kwargs):
    w=P.study_world(tmp_path,records=[row],**kwargs);s=StudySpec(**P.base_spec());d=load_data(w.store,s)
    return w,s,d,cohort(d,s)


def test_public_announcement_precedes_business_occurrence_without_waiting_for_it(tmp_path):
    row=P.event_record(300,occurred_date=W.DAYS[350].isoformat(),effective_date=W.DAYS[351].isoformat())
    _,_,_,got=aligned(tmp_path,row)
    event=got['events'][0]
    assert event['first_eligible_session']==W.DAYS[301].isoformat()
    assert event['primary_evidence']['occurred_date']==W.DAYS[350].isoformat()
    assert event['primary_evidence']['effective_date']==W.DAYS[351].isoformat()


def test_premarket_information_uses_same_exchange_session(tmp_path):
    at=datetime.combine(W.DAYS[300],time(8),IST)
    _,_,_,got=aligned(tmp_path,clock_record(300,at))
    assert got['events'][0]['first_tradable_session']==W.DAYS[300].isoformat()


def test_after_friday_close_uses_monday_not_next_calendar_day(tmp_path):
    k=next(i for i,d in enumerate(W.DAYS) if i>=290 and d.weekday()==4)
    _,_,_,got=aligned(tmp_path,P.event_record(k))
    assert (W.DAYS[k+1]-W.DAYS[k]).days==3
    assert got['events'][0]['first_eligible_session']==W.DAYS[k+1].isoformat()


def test_saturday_information_waits_for_documented_next_session(tmp_path):
    k=next(i for i,d in enumerate(W.DAYS) if i>=290 and d.weekday()==4)
    _,_,_,got=aligned(tmp_path,clock_record(k,W.after_close(k)+timedelta(days=1)))
    assert got['events'][0]['first_eligible_session']==W.DAYS[k+1].isoformat()


def test_explicit_synthetic_exchange_holiday_is_skipped_without_fabricating_a_fill(tmp_path):
    _,_,_,got=aligned(tmp_path,P.event_record(300),holidays=(301,))
    assert got['events'][0]['first_eligible_session']==W.DAYS[302].isoformat()
    assert got['events'][0]['first_tradable_session']==W.DAYS[302].isoformat()


def test_india_local_date_can_follow_utc_date_without_adding_a_session(tmp_path):
    k=next(i for i,d in enumerate(W.DAYS) if i>=290 and d.weekday()==0)
    at=datetime.combine(W.DAYS[k],time(0,15),IST)
    _,_,_,got=aligned(tmp_path,clock_record(k,at))
    event=got['events'][0]
    assert event['information_at'][:10]==(W.DAYS[k]-timedelta(days=1)).isoformat()
    assert event['first_eligible_session']==W.DAYS[k].isoformat()


def test_delayed_publication_uses_genuine_first_availability(tmp_path):
    row=P.event_record(300,occurred_date=W.DAYS[290].isoformat())
    row['published_at']=iso_instant(W.after_close(290))
    _,_,_,got=aligned(tmp_path,row)
    assert got['events'][0]['first_eligible_session']==W.DAYS[301].isoformat()


@pytest.mark.parametrize('field',['published_at','disseminated_at','retrieved_at'])
def test_unknown_timezone_is_refused_instead_of_assuming_open(field):
    row=P.event_record();row[field]='2025-03-01T09:00:00'
    with pytest.raises(ArchiveError):normalise_record('EVENT_EVIDENCE',row)


def test_suspended_listing_does_not_use_positive_volume_as_permission_to_trade(tmp_path):
    _,s,d,_=aligned(tmp_path,P.event_record())
    for r in d.view.get('SECURITY_MASTER'):
        if r['record_type']=='LISTING' and r['listing_id']==W.lid('AAA'):r['market_status']='SUSPENDED'
    d.view._index={}
    assert cohort(d,s)['events']==[]


def test_vendor_adjusted_future_actions_never_substitute_for_raw_event_prices(tmp_path):
    _,s,d,got=aligned(tmp_path,P.event_record())
    event=got['events'][0]
    for r in d.view.get('PRICE_BARS'):
        if r['listing_id']==event['listing_id'] and r['session_date']==W.DAYS[301].isoformat():r['basis']='VENDOR_ADJUSTED'
    d.view._index={}
    result=evaluate_event(d,event,{'method':'MARKET_ADJUSTED','event_start':0,'event_end':1},s)
    assert result['car'] is None and result['state']!='AVAILABLE'


def test_no_pre_event_estimation_history_is_not_a_zero_alpha_model(tmp_path):
    _,s,d,got=aligned(tmp_path,P.event_record(5))
    result=evaluate_event(d,got['events'][0],{'method':'MARKET_MODEL','event_start':0,'event_end':1},s)
    assert result['car'] is None and result['exclusions']==['INSUFFICIENT_ESTIMATION_HISTORY']

def test_same_issuer_two_exchanges_produces_one_chosen_nse_observation(tmp_path):
    import copy
    _,s,d,_=aligned(tmp_path,P.event_record())
    listing=next(r for r in d.view.get('SECURITY_MASTER') if r['record_type']=='LISTING' and r['listing_id']==W.lid('AAA'))
    other=copy.deepcopy(listing);other.update(record_key='bse-aaa-listing',listing_id='lst_aaa_bse',exchange='BSE')
    d.view.records['SECURITY_MASTER'].append(other)
    member=copy.deepcopy(next(r for r in d.view.get('UNIVERSE_MEMBERSHIP') if r['listing_id']==W.lid('AAA')))
    member.update(record_key='bse-aaa-membership',listing_id='lst_aaa_bse')
    d.view.records['UNIVERSE_MEMBERSHIP'].append(member);d.view._index={}
    events=cohort(d,s)['events']
    assert len(events)==1 and events[0]['listing_id']==W.lid('AAA')


def test_known_contradiction_cannot_remain_in_verified_default_cohort(tmp_path):
    row=P.event_record();row['claims'][0]['contradicted_by']=['contradictory-primary']
    row['claims'][0]['contradictions']=[{'claim_id':'contradictory-primary','first_known_at':row['known_at'],'status':'ACTIVE','status_at':None}]
    _,_,_,got=aligned(tmp_path,row)
    assert got['events']==[] and any(e['reason']=='COHORT_FILTER' for e in got['exclusions'])


def test_all_issuers_on_one_day_cannot_become_three_independent_samples(tmp_path):
    from app.research.event_study import service as S
    rows=[P.event_record(300,name) for name in ('AAA','BBB','CCC')]
    w=P.study_world(tmp_path,records=rows);s=StudySpec(**P.base_spec(uncertainty={'domain':'SYNTHETIC_APPROX_GAUSSIAN_INDEPENDENT_BATCH_MEANS'}));d=load_data(w.store,s);c=cohort(d,s)
    assert c['counts']['eligible']==3 and c['counts']['independent_clusters']==1
    report=S._report(d,c,{'method':'MARKET_ADJUSTED','event_start':0,'event_end':1},S.canonical_spec(s),[0,290],[295,310])
    assert report['aggregate']['n_events']==3 and report['aggregate']['n_clusters']==1
    assert report['inference']['p_value'] is None and report['inference']['low'] is None and report['inference']['high'] is None
