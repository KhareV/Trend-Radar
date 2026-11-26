"""Codex takeover reproductions of final P16 security audit findings."""
import threading
from concurrent.futures import ThreadPoolExecutor
import pytest
from app.research.lab import service as S
from app.research.lab.contracts import LabError
from tests import p16_world as P
from tests.test_lab_lifecycle_p16 import spec_of, RightsDenied
from tests.test_archive_p15 import licensed_registry
from app.research import replay

@pytest.fixture
def world(tmp_path):
    w=P.lab_world(tmp_path);return w,P.lab_store(tmp_path/'lab',w.clock)


def test_interruption_after_computation_consumes_the_test_forever(world,monkeypatch):
    w,lab=world;eid=P.run_all(S,w,lab,parameter_grid={'top_n':[2]})
    original=lab.append;calls=[];detail=S.detail_report
    def count(*a,**k):calls.append(1);return detail(*a,**k)
    def interrupt(eid,kind,key,payload):
        if kind=='TEST':raise KeyboardInterrupt('after computation before final result')
        return original(eid,kind,key,payload)
    monkeypatch.setattr(S,'detail_report',count);monkeypatch.setattr(lab,'append',interrupt)
    with pytest.raises(KeyboardInterrupt):S.run_test(lab,w.store,eid)
    assert len(calls)==1 and lab.records(eid,'TEST_STARTED') and not lab.records(eid,'TEST')
    monkeypatch.setattr(lab,'append',original)
    v=S.run_test(lab,w.store,eid)
    assert len(calls)==1 and v['state']=='TEST_RESERVED' and v['test'] is None and v['test_already_evaluated']
    with pytest.raises(LabError):S.reproduce(lab,w.store,eid,'TEST')


def test_concurrent_callers_compute_a_reserved_test_at_most_once(world,monkeypatch):
    w,lab=world;eid=P.run_all(S,w,lab,parameter_grid={'top_n':[2]})
    entered=threading.Event();release=threading.Event();calls=[];original=S.detail_report
    def pause(*a,**k):calls.append(1);entered.set();assert release.wait(30);return original(*a,**k)
    monkeypatch.setattr(S,'detail_report',pause)
    with ThreadPoolExecutor(2) as pool:
        first=pool.submit(S.run_test,lab,w.store,eid)
        assert entered.wait(30)
        second=pool.submit(S.run_test,lab,w.store,eid).result(30)
        assert second['state']=='TEST_RESERVED' and second['test_already_evaluated']
        release.set();done=first.result(60)
    assert len(calls)==1 and done['state']=='TEST_EVALUATED' and len(lab.records(eid,'TEST'))==1


def test_revocation_after_load_withholds_the_final_read(world,monkeypatch):
    w,lab=world;eid=P.run_all(S,w,lab,parameter_grid={'top_n':[2]});S.run_test(lab,w.store,eid)
    # Every release must ask the fresh rights checker, even if load_view was allowed.
    original=S.open_data
    def revoked(*a,**k):
        d=original(*a,**k);d.rights_revoked=lambda:True;return d
    monkeypatch.setattr(S,'open_data',revoked)
    v=S.get(lab,w.store,eid)
    assert v['validity']['status']=='INVALIDATED' and not v['validity']['results_visible']
    assert v['test'] is None and v['selection'] is None and not v['trials'] and v['manifest'] is None
    assert S.compare(lab,w.store,[eid,eid])['experiments'][0]['test'] is None
    assert not S.reproduce(lab,w.store,eid,'TEST')['reproducible']
    with pytest.raises(LabError):S.export(lab,w.store,eid,'json')


def test_revocation_during_selection_persists_no_selection(world,monkeypatch):
    w,lab=world;eid=S.register(lab,w.store,spec_of(parameter_grid={'top_n':[2]}))['experiment_id'];S.lock(lab,w.store,eid)
    original=S.detail_report;revoked=[False];data_open=S.open_data
    def data(*a,**k):
        d=data_open(*a,**k);d.rights_revoked=lambda:revoked[0];return d
    def flip(*a,**k):
        r=original(*a,**k);revoked[0]=True;return r
    monkeypatch.setattr(S,'open_data',data);monkeypatch.setattr(S,'detail_report',flip)
    with pytest.raises(LabError,match='RIGHTS_REVOKED_DURING_SEARCH'):S.search(lab,w.store,eid)
    assert not lab.records(eid,'SELECTION')


def test_reproduction_checks_rights_after_long_calculation(world,monkeypatch):
    w,lab=world;eid=P.run_all(S,w,lab,parameter_grid={'top_n':[2]});S.run_test(lab,w.store,eid)
    original=S.detail_report;allowed=[True]
    monkeypatch.setattr(S,'current_release_allowed',lambda *a,**k:allowed[0])
    def revoke(*a,**k):
        result=original(*a,**k);allowed[0]=False;return result
    monkeypatch.setattr(S,'detail_report',revoke)
    result=S.reproduce(lab,w.store,eid,'TEST')
    assert result=={'target':'TEST','reproducible':False,'match':False,'reasons':['RIGHTS_BLOCKED']}


def test_comparison_checks_all_rows_together_at_release(world,monkeypatch):
    w,lab=world;a=P.run_all(S,w,lab,parameter_grid={'top_n':[2]});S.run_test(lab,w.store,a)
    b=P.run_all(S,w,lab,title='Another synthetic experiment',parameter_grid={'top_n':[2]});S.run_test(lab,w.store,b)
    real_get=S.get;allowed=[True];calls=[]
    monkeypatch.setattr(S,'current_release_allowed',lambda *a,**k:allowed[0])
    def get(*args,**kwargs):
        calls.append(args[2])
        if args[2]==b:allowed[0]=False
        return real_get(*args,**kwargs)
    monkeypatch.setattr(S,'get',get)
    result=S.compare(lab,w.store,[a,b])
    assert all(r['test'] is None and r['selected'] is None and r['validity']=='INVALIDATED' for r in result['experiments'])


def test_withdrawal_during_export_serialization_refuses_the_export(world,monkeypatch):
    w,lab=world;eid=P.run_all(S,w,lab,parameter_grid={'top_n':[2]});S.run_test(lab,w.store,eid)
    original=S.json.dumps
    def withdraw(obj,*a,**k):
        body=original(obj,*a,**k)
        if isinstance(obj,dict) and obj.get('watermark')=='SYNTHETIC_EXAMPLE':
            ds=next(r for r in w.store.datasets() if r['kind']=='PRICE_BARS');w.store.rollback(ds['dataset_id'],reason='test mid-export withdrawal')
        return body
    monkeypatch.setattr(S.json,'dumps',withdraw)
    with pytest.raises(LabError,match='EXPORT_NOT_LICENSED'):S.export(lab,w.store,eid,'json')
