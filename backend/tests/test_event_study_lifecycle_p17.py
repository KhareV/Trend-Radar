"""P17 lifecycle invariants over real P11 normalization and P15 fixture archives."""
import copy
import json
import pytest
from app.research.event_study import service as S
from app.research.event_study.contracts import EventStudyError,StudySpec
from app.research.lab.contracts import LabError
from app.research.lab import service as L
from tests import p17_world as P

@pytest.fixture
def world(tmp_path,monkeypatch):
    w=P.study_world(tmp_path)
    monkeypatch.setattr(S,'current_evidence_provider',lambda archive:w.current_evidence())
    from app.finance.service import EvidenceAccess
    monkeypatch.setattr(S,'source_export_provider',lambda archive,expected:S.evidence_export_allowed(EvidenceAccess(w.sourceenv.store,w.sourceenv.blobs,w.sourceenv.registry,w.clock()),w.current_evidence(),expected))
    return w

def registered(w):return S.register(w.lab,w.archive,w.spec)['study_id']
def locked(w):
    sid=registered(w);S.lock(w.lab,w.archive,sid);return sid

def test_canonical_registration_and_immutable_lock(world):
    w=world;sid=locked(w);v=S.get(w.lab,w.archive,sid)
    assert v['validity']['status']=='VALID'
    assert v['manifest']['test_window']['status']=='LOCKED_UNTOUCHED'
    assert v['cohort']['counts']['eligible']>0
    assert v['cohort']['counts']['eligible']+v['cohort']['counts']['excluded']==v['cohort']['counts']['available']
    assert S.register(w.lab,w.archive,w.spec)['study_id']==sid
    assert S.lock(w.lab,w.archive,sid)['manifest']==v['manifest']
    with pytest.raises(LabError):w.lab.append(sid,'LOCK','replacement',{})
    with pytest.raises(LabError):L.get(w.lab,w.archive,sid)

def test_archived_content_must_match_genuine_p11(world,monkeypatch):
    w=world;original=w.current_evidence();forged=copy.deepcopy(original);forged[0]['claims'][0]['passage']='invented evidence'
    monkeypatch.setattr(S,'current_evidence_provider',lambda archive:forged)
    with pytest.raises(EventStudyError,match='EVENT_SOURCE_BINDING_INVALID'):registered(w)

def test_source_revocation_scrubs_registered_and_locked(world):
    w=world;sid=locked(w)
    from app.data.rights import RightsRegistry
    w.sourceenv.set_rights(RightsRegistry(()))
    v=S.get(w.lab,w.archive,sid)
    assert v['validity']['status']=='INVALIDATED'
    assert all(v[k] is None for k in ('cohort','manifest','test','selection'))
    with pytest.raises(EventStudyError):S.search(w.lab,w.archive,sid)
    with pytest.raises(EventStudyError):S.export(w.lab,w.archive,sid)

def test_search_is_repeatable_never_reads_locked_oos(world,monkeypatch):
    w=world;sid=locked(w);original=S.evaluate_event;seen=[]
    def checked(d,e,c,s):
        assert d.ceiling is not None
        seen.append(e['event_index']+c['event_end'])
        return original(d,e,c,s)
    monkeypatch.setattr(S,'evaluate_event',checked)
    v=S.search(w.lab,w.archive,sid)
    assert seen and max(seen)<v['manifest']['plan']['test'][0]
    before=w.lab.records(sid)
    assert S.search(w.lab,w.archive,sid)['selection']==v['selection']
    assert w.lab.records(sid)==before
    assert v['test'] is None
    assert v['selection']['multiple_testing']['family_size']==len(w.spec['parameter_candidates'])
    assert all(t['p_value'] is None and t['holm_adjusted_p'] is None and t['by_adjusted_q'] is None for t in v['selection']['table'])
    assert all(f['report']['inference']['reason']=='INFERENCE_DOMAIN_UNVERIFIED' for r in w.lab.records(sid,'TRIAL') for f in r['payload']['folds'])

def test_trial_reproduction_and_single_use_test(world):
    w=world;sid=locked(w);v=S.search(w.lab,w.archive,sid)
    tid=v['trials'][0]['trial_id']
    assert S.reproduce(w.lab,w.archive,sid,tid)['match']
    if not v['selection']['selected']:
        with pytest.raises(EventStudyError,match='NO_VALID_CANDIDATE'):S.run_test(w.lab,w.archive,sid)
        return
    v=S.run_test(w.lab,w.archive,sid)
    assert v['test'] and S.reproduce(w.lab,w.archive,sid)['match']
    count=len(w.lab.records(sid));S.run_test(w.lab,w.archive,sid)
    assert len(w.lab.records(sid))==count
    assert len(w.lab.records(sid,'TEST_STARTED'))==1
    assert not any(v['claims'].values())

def test_method_change_invalidates(world,monkeypatch):
    w=world;sid=locked(w)
    monkeypatch.setattr(L,'code_hash',lambda:'b'*64)
    v=S.get(w.lab,w.archive,sid)
    assert 'METHOD_CHANGED' in v['validity']['reasons'] and v['cohort'] is None

def test_event_rights_denial_does_not_change_technical_archive(world):
    w=world
    from app.research.lab.pit import LabData
    from tests.p16_world import AS_OF
    d=LabData(w.archive,archive_as_of=AS_OF,universe_id='U_FIXTURE',benchmark_id='BENCH:NIFTY_FIXTURE',signal_source='PIT_FACTORS',saved_method_id=None)
    assert 'EVENT_EVIDENCE' not in d.view.refs
    assert 'PIT_SECTOR_MEMBERSHIP' not in d.view.refs
    assert d.snapshot(P.W.after_close(300)).state=='OK'

def test_stored_spec_version_cannot_be_substituted(world):
    s=copy.deepcopy(world.spec);s['spec_version']='P17_FORGED'
    with pytest.raises(ValueError):S.register(world.lab,world.archive,s)

def test_capacity_boundary_is_atomic_and_existing_registration_remains_readable(world,monkeypatch):
    w=world;sid=registered(w);monkeypatch.setattr(S,'MAX_STUDIES',1)
    assert registered(w)==sid
    s={**w.spec,'title':'Different registered study'}
    with pytest.raises(EventStudyError,match='STUDY_CAPACITY_REACHED'):S.register(w.lab,w.archive,s)
    assert len(S.list_studies(w.lab)['studies'])==1


def test_text_export_rights_are_separate_from_display_and_archive(world,monkeypatch):
    w=world
    from app.finance.service import EvidenceAccess
    access=EvidenceAccess(w.sourceenv.store,w.sourceenv.blobs,w.sourceenv.registry,w.clock())
    assert w.current_evidence() and not S.evidence_export_allowed(access,w.current_evidence())
    sid=locked(w);v=S.search(w.lab,w.archive,sid)
    assert v['selection']['selected']
    S.run_test(w.lab,w.archive,sid)
    with pytest.raises(EventStudyError,match='EXPORT_REFUSED'):S.export(w.lab,w.archive,sid)
    calls=[]
    def revoke_mid_export(a,expected):calls.append(1);return len(calls)==1
    monkeypatch.setattr(S,'source_export_provider',revoke_mid_export)
    with pytest.raises(EventStudyError,match='EXPORT_REFUSED'):S.export(w.lab,w.archive,sid)
    assert len(calls)==2


def test_interrupted_test_reservation_is_durable_and_cannot_reopen(world,monkeypatch):
    w=world;sid=locked(w);S.search(w.lab,w.archive,sid)
    def interrupted(*args):raise RuntimeError('simulated process interruption')
    monkeypatch.setattr(S,'_report',interrupted)
    with pytest.raises(RuntimeError):S.run_test(w.lab,w.archive,sid)
    assert S.run_test(w.lab,w.archive,sid)['state']=='TEST_RESERVED'
    assert len(w.lab.records(sid,'TEST_STARTED'))==1 and not w.lab.records(sid,'TEST')


def test_export_source_subset_or_empty_is_never_a_rights_allowance(world,monkeypatch):
    w=world
    from app.finance.service import EvidenceAccess
    access=EvidenceAccess(w.sourceenv.store,w.sourceenv.blobs,w.sourceenv.registry,w.clock())
    records=w.current_evidence();expected=S._projection_digest(records)
    assert not S.evidence_export_allowed(access,[],expected)
    assert not S.evidence_export_allowed(access,records[:-1],expected)
    # Original-source projection and redistribution must share one genuinely
    # fresh entitlement snapshot. A second provider read could lose a source.
    from app.finance import service as finance
    made=[];projected=[];original_access=finance.EvidenceAccess;original_project=S.project_events
    def fresh_access(*args):
        value=original_access(*args);made.append(value);return value
    def project(knowledge,value,at):
        projected.append((value,at));return original_project(knowledge,value,at)
    monkeypatch.setattr(finance,'configured',lambda:(w.sourceenv.store,w.sourceenv.knowledge,w.sourceenv.blobs))
    monkeypatch.setattr(finance,'registry_provider',lambda:w.sourceenv.registry)
    monkeypatch.setattr(finance,'EvidenceAccess',fresh_access)
    monkeypatch.setattr(S,'project_events',project)
    assert S._source_export(w.archive,expected) is False  # actual original text export rights are denied
    assert len(made)==len(projected)==1
    assert projected[0][0] is made[0] and projected[0][1]==made[0].at
