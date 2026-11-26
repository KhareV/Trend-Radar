from copy import deepcopy
import pytest
from pydantic import ValidationError
from app.research.archive_contracts import normalise_record,ArchiveError,iso_instant
from app.research.event_study.data import load_data
from app.research.event_study.alignment import cohort
from app.research.event_study.contracts import StudySpec
from tests import p17_world as P,p15_world as W

@pytest.mark.parametrize('field,value',[('disseminated_at',None),('published_at',None),('time_state','AMBIGUOUS'),('pit_eligible',False),('identity_resolved',False)])
def test_uncertain_clocks_and_identity_are_excluded(tmp_path,field,value):
    w=P.study_world(tmp_path,records=[P.event_record(**{field:value})]);spec=StudySpec(**P.base_spec());got=cohort(load_data(w.store,spec),spec)
    assert got['events']==[] and got['exclusions']

def test_after_close_aligns_next_session_and_preserves_evidence_ids(tmp_path):
    w=P.study_world(tmp_path,records=[P.event_record(300)]);spec=StudySpec(**P.base_spec());got=cohort(load_data(w.store,spec),spec)['events'][0]
    assert got['first_eligible_session']==W.DAYS[301].isoformat()
    assert got['primary_evidence']['claims'][0]['claim_id']=='claim-evt-AAA-300'

def test_future_correction_does_not_erase_original_as_known(tmp_path):
    original=P.event_record(300,status='SUPERSEDED',status_at=iso_instant(W.after_close(400)))
    corrected=P.event_record(400,event_id='correction',supersedes_event_id=original['event_id'])
    w=P.study_world(tmp_path,records=[original,corrected]);spec=StudySpec(**P.base_spec(cohort_as_of=W.after_close(350)))
    got=cohort(load_data(w.store,spec),spec)
    assert [r['event_id'] for r in got['events']]==[original['event_id']]

def test_duplicate_outlets_dedup_but_distinct_definition_remains(tmp_path):
    a=P.event_record(300);b=P.event_record(300,event_id='outlet-2',cluster_id=a['cluster_id']);c=P.event_record(300,event_id='earnings',cluster_id=a['cluster_id'],event_type='QUARTERLY_RESULTS')
    w=P.study_world(tmp_path,records=[a,b,c]);spec=StudySpec(**P.base_spec(event_types=['ORDER_WIN','QUARTERLY_RESULTS']));got=cohort(load_data(w.store,spec),spec)
    assert len(got['events'])==2
    assert len(got['clusters'])==1
    assert any(e['reason']=='SYNDICATED_DUPLICATE' for e in got['exclusions'])

def test_all_types_confound_selected_event(tmp_path):
    w=P.study_world(tmp_path,records=[P.event_record(),P.event_record(event_id='earnings',event_type='QUARTERLY_RESULTS')]);spec=StudySpec(**P.base_spec(confounder_policy='EXCLUDE'));got=cohort(load_data(w.store,spec),spec)
    assert got['events']==[]
    assert any(e['reason']=='CONFOUNDER_POLICY' for e in got['exclusions'])

def test_event_payload_strict_and_aware():
    row=P.event_record();row['extra']='invented'
    with pytest.raises(ArchiveError):normalise_record('EVENT_EVIDENCE',row)
    row=P.event_record();row['published_at']='2025-01-01T09:00:00'
    with pytest.raises(ArchiveError):normalise_record('EVENT_EVIDENCE',row)

def test_exact_p15_issuer_required(tmp_path):
    w=P.study_world(tmp_path,records=[P.event_record(issuer_id='totally_other_issuer')]);spec=StudySpec(**P.base_spec());got=cohort(load_data(w.store,spec),spec)
    assert got['events']==[] and got['exclusions'][0]['reason']=='NO_EXACT_VERIFIED_P15_IDENTITY'

def test_missing_events_truthful_blocked(tmp_path):
    from tests.p16_world import lab_world
    w=lab_world(tmp_path);spec=StudySpec(**P.base_spec());got=cohort(load_data(w.store,spec),spec)
    assert got['state']=='BLOCKED' and got['events']==[]

def test_real_p11_projection_preserves_ids_spans_and_uncertain_public_receipt(tmp_path):
    from app.context import knowledge as K
    w=P.study_world(tmp_path)
    current=w.current_evidence()
    actual_ids={r['event_id'] for r in w.sourceenv.knowledge.all(K.event)}
    assert len(current)==82 and {r['event_id'] for r in current}==actual_ids
    assert all(r['disseminated_at'] is None and r['public_time_uncertain'] for r in current)
    assert all(r['dissemination_basis']=='VERIFIED_ORIGINAL_PUBLIC_RETRIEVAL' and r['claims'][0]['evidence_valid'] for r in current)
    assert all(r['claims'][0]['span_digest'] for r in current)
    assert {r['issuer_id'] for r in current}=={'iss_aaa','iss_bbb','iss_ccc'}

def test_actual_p11_current_rights_denial_removes_projection(tmp_path):
    from dataclasses import replace
    from app.data.rights import RightsRegistry,Operation
    from app.context.sources import META
    w=P.study_world(tmp_path)
    denied=[replace(r,revoked_at=W.after_close(419)) if r.operation is Operation.HISTORICAL_RESEARCH else r for r in w.sourceenv.registry.records]
    w.sourceenv.set_rights(RightsRegistry(tuple(denied)))
    assert w.current_evidence()==[]

def test_known_late_contradiction_does_not_change_earlier_event_feature(tmp_path):
    row=P.event_record()
    row['claims'][0]['contradicted_by']=['future-claim']
    row['claims'][0]['contradictions']=[{'claim_id':'future-claim','first_known_at':iso_instant(W.after_close(350)),'status':'ACTIVE','status_at':None}]
    w=P.study_world(tmp_path,records=[row]);spec=StudySpec(**P.base_spec());got=cohort(load_data(w.store,spec),spec)
    assert got['events'][0]['verification_state']=='VERIFIED'

def test_calendar_backfill_cannot_align_an_input(tmp_path):
    w=P.study_world(tmp_path,records=[P.event_record()]);spec=StudySpec(**P.base_spec());data=load_data(w.store,spec)
    for r in data.view.get('SESSIONS'):
        if r['session_date']==W.DAYS[301].isoformat():r['available_at']=iso_instant(W.after_close(350))
    got=cohort(data,spec)
    assert got['events']==[] and got['exclusions'][0]['reason']=='CALENDAR_NOT_KNOWN_AT_INFORMATION_TIME'

def test_source_history_is_stable_across_projection_time_without_source_mutation(tmp_path):
    from datetime import timedelta
    w=P.study_world(tmp_path);first=w.current_evidence();w.clock.now+=timedelta(hours=1);second=w.current_evidence()
    assert {r['source_history_hash'] for r in first}=={r['source_history_hash'] for r in second}

@pytest.mark.parametrize('field,value',[('benchmark_id',42),('valid_to','2023-01-01'),('known_at','2024-01-01T00:00:00'),('extra',True)])
def test_sector_membership_is_strict(field,value):
    record={'record_key':'sector1','issuer_id':'iss_aaa','sector_id':'sector_fixture','benchmark_id':'BENCH:sector','valid_from':'2024-01-01','valid_to':None,'known_at':'2023-12-01T00:00:00Z','source_id':'synthetic_fixture'}
    record[field]=value
    with pytest.raises(ArchiveError):normalise_record('PIT_SECTOR_MEMBERSHIP',record)

def test_event_record_limit_blocks_instead_of_truncates(tmp_path):
    w=P.study_world(tmp_path,records=[P.event_record()]);spec=StudySpec(**P.base_spec());data=load_data(w.store,spec)
    data.view.records['EVENT_EVIDENCE']*=2001
    got=cohort(data,spec)
    assert got['state']=='BLOCKED' and got['events']==[]
    assert any(b['reason']=='EVENT_RECORD_LIMIT_EXCEEDED' for b in got['blocked'])

def test_future_retraction_keeps_earlier_claim_but_known_retraction_excludes(tmp_path):
    record=P.event_record()
    record['claims'][0].update(status='WITHDRAWN',status_at=iso_instant(W.after_close(299)))
    w=P.study_world(tmp_path,records=[record]);spec=StudySpec(**P.base_spec());got=cohort(load_data(w.store,spec),spec)
    assert got['events']==[] and got['exclusions'][0]['reason']=='CLAIM_WITHDRAWN_OR_SUPERSEDED'

def test_syndicated_story_is_not_itself_concurrent_corporate_confounder(tmp_path):
    first=P.event_record();second=P.event_record(event_id='outlet-2',cluster_id=first['cluster_id'])
    w=P.study_world(tmp_path,records=[first,second]);spec=StudySpec(**P.base_spec(confounder_policy='EXCLUDE'));got=cohort(load_data(w.store,spec),spec)
    assert len(got['events'])==1

def test_actual_p11_issuer_empty_policy_is_global_diagnostic_not_equity_event(tmp_path):
    from tests.p10_fixture import raw
    w=P.study_world(tmp_path)
    env=w.sourceenv;env.clock.now=W.after_close(300)
    item=raw('global-policy',body=b'The Ministry issued a notification on export policy for steel.',mime='text/plain',refs=(),published=iso_instant(env.clock()),event_date_raw=W.DAYS[300].isoformat())
    env.ingest('synthetic_filings',[item])
    doc=env.docs(source_item_id='global-policy')[0]
    env.normalizer.normalize_document(doc['document_id'])
    current=w.current_evidence()
    global_rows=[r for r in current if r['document_id']==doc['document_id']]
    assert len(global_rows)==1
    row=global_rows[0]
    assert row['event_type']=='POLICY' and row['scope']=='GLOBAL'
    assert row['issuer_id'] is None and row['identity_resolved'] is False
    w.commit('EVENT_EVIDENCE',global_rows,'global-policy-v1')
    spec=StudySpec(**P.base_spec(event_types=['ORDER_WIN','POLICY']))
    # Dataset was committed after registered archive cutoff; inspect fresh archive time explicitly.
    spec=StudySpec(**P.base_spec(archive_as_of=w.clock(),event_types=['ORDER_WIN','POLICY']))
    got=cohort(load_data(w.store,spec),spec)
    assert all(e['event_type']!='POLICY' for e in got['events'])

def test_global_scope_cannot_smuggle_an_equity_identity():
    row=P.event_record(scope='GLOBAL')
    with pytest.raises(ArchiveError):normalise_record('EVENT_EVIDENCE',row)

def test_revised_archive_open_cannot_precede_genuine_information(tmp_path):
    from dataclasses import replace
    from datetime import timedelta
    w=P.study_world(tmp_path,records=[P.event_record(300)]);spec=StudySpec(**P.base_spec());data=load_data(w.store,spec)
    data.sessions[301]=replace(data.sessions[301],open_utc=W.after_close(300)-timedelta(minutes=1))
    got=cohort(data,spec)
    assert got['events']==[] and got['exclusions'][0]['reason']=='TRADABLE_CALENDAR_NOT_KNOWN_AT_INFORMATION_TIME'


@pytest.mark.parametrize('policy,global_shock,expected', [('LABEL',False,2),('EXCLUDE',False,2),('EXCLUDE',True,1)])
def test_one_canonical_event_with_multiple_participants_is_one_dependence_group(tmp_path,policy,global_shock,expected):
    a=P.event_record(300,'AAA',event_id='joint',record_key='joint-AAA',cluster_id='joint-cluster')
    b=P.event_record(300,'BBB',event_id='joint',record_key='joint-BBB',cluster_id='joint-cluster')
    records=[a,b]
    if global_shock:records.append(P.event_record(300,event_id='macro',scope='GLOBAL',issuer_id=None,identity_resolved=False,event_type='POLICY'))
    w=P.study_world(tmp_path,records=records);spec=StudySpec(**P.base_spec(confounder_policy=policy,event_start=0,event_end=0,parameter_candidates=[{'method':'MARKET_ADJUSTED','event_start':0,'event_end':0}]))
    data=load_data(w.store,spec)
    for r in data.view.get('PRICE_BARS'):
        if r['listing_id']==W.lid('BBB') and W.DAYS[301].isoformat()<=r['session_date']<=W.DAYS[310].isoformat():r['volume']=0
    data.view._index={}
    got=cohort(data,spec)
    assert len(got['events'])==2 and len({r['event_index'] for r in got['events']})==2
    assert got['counts']['independent_clusters']==1
    assert got['clusters'][0]['n']==2 and len(got['clusters'][0]['observations'])==2
    from app.research.event_study.confounders import annotate
    got=annotate(data,got,spec)
    assert len(got['events'])==expected
    assert got['clusters'][0]['n']==expected and len(got['clusters'][0]['observations'])==expected
    assert {(r['event_id'],r['issuer_id'],r['listing_id']) for r in got['clusters'][0]['observations']}=={(r['event_id'],r['issuer_id'],r['listing_id']) for r in got['events']}
