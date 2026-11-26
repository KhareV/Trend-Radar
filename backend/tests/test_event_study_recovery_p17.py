"""P17 archive and shared-registry compatibility, rollback and split integrity."""
import copy
from concurrent.futures import ThreadPoolExecutor
import pytest
from app.research.event_study import service as S
from app.research.event_study.contracts import EventStudyError
from app.research.lab.pit import LabData
from app.research.lab.contracts import LabError
from tests import p17_world as P

@pytest.fixture
def world(tmp_path,monkeypatch):
    w=P.study_world(tmp_path,records=[P.event_record()])
    monkeypatch.setattr(S,'current_evidence_provider',lambda a:w.current_evidence())
    return w

def register(w,title,test_sessions):
    spec=copy.deepcopy(w.spec);spec['title']=title;spec['split_plan']['test_sessions']=test_sessions
    return S.register(w.lab,w.archive,spec)['study_id']

@pytest.mark.parametrize('first,second',[(40,10),(10,40)])
def test_alternate_split_cannot_reveal_another_locked_oos(world,first,second):
    w=world;a=register(w,'First immutable split',first);b=register(w,'Second immutable split',second)
    S.lock(w.lab,w.archive,a)
    with pytest.raises(EventStudyError,match='RESEARCH_SPLIT_CONFLICT'):S.lock(w.lab,w.archive,b)
    assert not w.lab.records(b,'LOCK')


def test_concurrent_incompatible_split_admission_is_atomic(world):
    w=world;ids=[register(w,'Concurrent first split',40),register(w,'Concurrent second split',10)]
    def attempt(eid):
        try:S.lock(w.lab,w.archive,eid);return 'LOCKED'
        except EventStudyError as exc:return exc.code
    with ThreadPoolExecutor(2) as pool:out=list(pool.map(attempt,ids))
    assert sorted(out)==['LOCKED','RESEARCH_SPLIT_CONFLICT']
    assert sum(bool(w.lab.records(eid,'LOCK')) for eid in ids)==1


def test_existing_incompatible_locks_block_search_and_trial_reproduction(world,monkeypatch):
    # Model an older trusted registry before the admission guard existed.
    w=world;a=register(w,'Previously locked split',40);b=register(w,'Older conflicting split',10)
    S.lock(w.lab,w.archive,a)
    with monkeypatch.context() as mp:
        mp.setattr(S,'_research_conflicts',lambda *args:[])
        mp.setattr(S,'_prior_exposure',lambda *args:[])
        S.lock(w.lab,w.archive,b)
    with pytest.raises(EventStudyError,match='RESEARCH_SPLIT_CONFLICT'):S.search(w.lab,w.archive,b)
    with pytest.raises(EventStudyError,match='RESEARCH_SPLIT_CONFLICT'):S.reproduce(w.lab,w.archive,b,'t_'+'a'*16)
    assert S.get(w.lab,w.archive,a)['test_status']=='PREVIOUSLY_EXPOSED_WINDOW'


def test_registry_rollback_preserves_study_and_event_withdrawal_is_isolated(world):
    w=world;sid=register(w,'Rollback study integrity',40);before=S.lock(w.lab,w.archive,sid)['manifest']
    kwargs=dict(archive_as_of=P.L.AS_OF,universe_id='U_FIXTURE',benchmark_id='BENCH:NIFTY_FIXTURE',signal_source='PIT_FACTORS',saved_method_id=None)
    technical=LabData(w.archive,**kwargs).fingerprint()
    w.lab.downgrade()
    with pytest.raises(LabError):S.get(w.lab,w.archive,sid)
    w.lab.upgrade()
    assert S.get(w.lab,w.archive,sid)['manifest']==before
    row=w.archive.datasets(kind='EVENT_EVIDENCE',archive_as_of=P.L.AS_OF)[0]
    w.archive.rollback(row['dataset_id'],'disposable P17 rollback rehearsal')
    v=S.get(w.lab,w.archive,sid)
    assert not v['validity']['results_visible'] and v['cohort'] is None
    assert LabData(w.archive,**kwargs).fingerprint()==technical

def test_semantically_foreign_lock_cannot_be_read_as_another_study(world):
    w=world;a=register(w,'Original lock owner',40);b=register(w,'Foreign lock reader',40)
    S.lock(w.lab,w.archive,a);foreign=w.lab.records(a,'LOCK')[0]['payload']
    w.lab.append(b,'LOCK','lock',foreign)
    with pytest.raises(EventStudyError,match='REGISTRY_STUDY_BINDING_INVALID'):S.get(w.lab,w.archive,b)
    assert not w.lab.records(b,'TEST_STARTED')


def test_copied_selection_is_rejected_before_consuming_or_reproducing_test(world):
    w=world;sid=register(w,'Selection binding integrity',40);S.lock(w.lab,w.archive,sid)
    w.lab.append(sid,'SELECTION','selection',{'selected':None,'lock_manifest_hash':'0'*64})
    with pytest.raises(EventStudyError,match='REGISTRY_STUDY_BINDING_INVALID'):S.run_test(w.lab,w.archive,sid)
    with pytest.raises(EventStudyError,match='REGISTRY_STUDY_BINDING_INVALID'):S.reproduce(w.lab,w.archive,sid)
    assert not w.lab.records(sid,'TEST_STARTED')


def test_foreign_trial_identity_is_refused_before_search(world):
    w=world;sid=register(w,'Trial binding integrity',40);m=S.lock(w.lab,w.archive,sid)['manifest']
    w.lab.append(sid,'TRIAL','t_'+'a'*16,{'trial_id':'t_'+'a'*16,'candidate':m['candidates'][0]['candidate'],'status':'COMPLETED','lock_manifest_hash':m['manifest_hash'],'validation_score':0})
    with pytest.raises(EventStudyError,match='REGISTRY_STUDY_BINDING_INVALID'):S.search(w.lab,w.archive,sid)
    assert not w.lab.records(sid,'SELECTION')

@pytest.mark.parametrize('event_first',[True,False])
def test_mixed_p16_p17_reserved_windows_cannot_contaminate_either_oos(world,event_first):
    from app.research.lab import service as T
    from app.research.lab.contracts import ExperimentSpec
    w=world;event_id=register(w,'Mixed event reservation',40)
    tech_spec=P.L.lab_spec(rebalance={'start_date':P.W.DAYS[255].isoformat(),'end_date':P.W.DAYS[365].isoformat(),'every_n_sessions':5,'holding_horizon_sessions':5})
    technical_id=T.register(w.lab,w.archive,ExperimentSpec(**tech_spec))['experiment_id']
    if event_first:
        S.lock(w.lab,w.archive,event_id)
        with pytest.raises(LabError,match='EVENT_STUDY_SPLIT_CONFLICT'):T.lock(w.lab,w.archive,technical_id)
        assert not w.lab.records(technical_id,'LOCK')
    else:
        T.lock(w.lab,w.archive,technical_id)
        with pytest.raises(EventStudyError,match='RESEARCH_SPLIT_CONFLICT'):S.lock(w.lab,w.archive,event_id)
        assert not w.lab.records(event_id,'LOCK')


def test_older_mixed_locks_cannot_reopen_technical_search_or_reproduction(world,monkeypatch):
    from app.research.lab import service as T
    from app.research.lab.contracts import ExperimentSpec
    w=world;event_id=register(w,'Historical mixed event lock',40);S.lock(w.lab,w.archive,event_id)
    spec=P.L.lab_spec(rebalance={'start_date':P.W.DAYS[255].isoformat(),'end_date':P.W.DAYS[365].isoformat(),'every_n_sessions':5,'holding_horizon_sessions':5})
    tid=T.register(w.lab,w.archive,ExperimentSpec(**spec))['experiment_id']
    with monkeypatch.context() as mp:
        mp.setattr(T,'_event_study_guard',lambda *args,**kwargs:None)
        T.lock(w.lab,w.archive,tid)
    assert T.get(w.lab,w.archive,tid)['test_status']=='PREVIOUSLY_EXPOSED_WINDOW'
    with pytest.raises(LabError,match='EVENT_STUDY_SPLIT_CONFLICT'):T.search(w.lab,w.archive,tid)
    with pytest.raises(LabError,match='EVENT_STUDY_SPLIT_CONFLICT'):T.reproduce(w.lab,w.archive,tid,'t_'+'a'*16)


def test_family_label_prefix_does_not_change_canonical_phase_identity(world):
    from app.research.lab import service as T
    from app.research.lab.contracts import ExperimentSpec
    w=world;spec=P.L.lab_spec(research_family='p17:legacy_label')
    tid=T.register(w.lab,w.archive,ExperimentSpec(**spec))['experiment_id']
    assert tid in {r['experiment_id'] for r in T.list_experiments(w.lab)['experiments']}
    assert S.list_studies(w.lab)['studies']==[]
    with pytest.raises(EventStudyError,match='STUDY_NOT_FOUND'):S.get(w.lab,w.archive,tid)
