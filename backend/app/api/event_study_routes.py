"""Default-denied, bounded P17 event research; no providers or production mutations."""
import os,threading
from datetime import datetime
from typing import Any,Literal
from pydantic import Field
from fastapi import APIRouter,Depends,HTTPException,Path,Query
from fastapi.responses import Response
from app.serving.contracts import StrictModel
from app.research.archive import configured_archive
from app.research.archive_contracts import ArchiveError,iso_instant
from app.research.lab.registry import configured_lab
from app.research.lab.contracts import LabError
from app.research.event_study import service as S
from app.research.event_study.contracts import StudySpec,EventStudyError
from app.research import replay

NO_STORE={'Cache-Control':'no-store'}
def deny():
    if os.getenv('TR_EVENT_STUDIES_FIXTURE_MODE')!='1':raise HTTPException(403,detail={'schema_version':'P17_V1','code':'EVENT_STUDIES_DISABLED'},headers=NO_STORE)
router=APIRouter(prefix='/api/v2/event-studies',tags=['fixture-event-studies'],dependencies=[Depends(deny)])
slots=threading.BoundedSemaphore(2)

def guard(fn):
    if not slots.acquire(False):raise HTTPException(429,detail={'schema_version':'P17_V1','code':'STUDY_BUSY'},headers=NO_STORE)
    try:return fn()
    except (EventStudyError,LabError,ArchiveError) as ex:raise HTTPException(ex.status,detail={'schema_version':'P17_V1','code':ex.code},headers=NO_STORE) from ex
    except HTTPException:raise
    except Exception as ex:raise HTTPException(503,detail={'schema_version':'P17_V1','code':'STUDY_INPUTS_UNAVAILABLE'},headers=NO_STORE) from ex
    finally:slots.release()
def stores():return configured_lab(),configured_archive()
def defaults(archive):
    view=replay.load_view(archive,archive_as_of=archive.clock(),universe_id=None,registry=replay.registry_provider())
    universes=sorted({r['universe_id'] for r in view.records.get('UNIVERSE_MEMBERSHIP',[])})
    benchmarks=sorted(view.grouped('BENCHMARK_BARS','listing_id'))
    return StudySpec(title='Synthetic event chronology',hypothesis='This descriptive event comparison makes no causal or investment-performance claim.',research_family='event_fixture',archive_as_of=archive.clock(),cohort_as_of=archive.clock(),universe_id=universes[0] if universes else 'UNCONFIGURED',benchmark_id=benchmarks[0] if benchmarks else 'UNCONFIGURED',event_types=['ORDER_WIN'],split_plan={'mode':'EXPANDING','train_sessions':260,'validation_sessions':30,'step_sessions':30,'embargo_sessions':2,'test_sessions':40},estimation_sessions=30,minimum_estimation=20,negative_control={'draws':4,'seed':11})
class Confirm(StrictModel):confirm_single_use:Literal[True]
class Reproduce(StrictModel):target:str=Field(default='TEST',pattern=r'^(TEST|t_[a-f0-9]{16})$')
class StudyView(StrictModel):
    schema_version:Literal['P17_V1'];study_id:str;state:Literal['REGISTERED','LOCKED','SELECTED_TEST_PENDING','SELECTED_NO_VALID_CANDIDATE','TEST_RESERVED','TEST_EVALUATED'];spec:dict[str,Any];manifest:dict[str,Any]|None;cohort:dict[str,Any]|None;trials:list[dict[str,Any]];selection:dict[str,Any]|None;test:dict[str,Any]|None;validity:dict[str,Any];labels:list[str];claims:dict[str,bool];limitations:list[str];test_status:str
class Capabilities(StrictModel):
    schema_version:Literal['P17_V1'];state:str;mode:str;defaults:dict[str,Any];taxonomy:list[str];studies:int;coverage:dict[str,Any];claims:dict[str,bool];limitations:list[str]
@router.get('/capabilities',response_model=Capabilities)
def capabilities():
    def call():
        l,a=stores();return S.capabilities(l,a,defaults(a))
    return guard(call)
@router.get('/studies')
def studies():return guard(lambda:S.list_studies(configured_lab()))
@router.post('/studies',response_model=StudyView)
def register(spec:StudySpec):return guard(lambda:S.register(*stores(),spec))
@router.get('/studies/{eid}',response_model=StudyView)
def get(eid:str=Path(pattern=r'^exp_[0-9a-f]{24}$')):return guard(lambda:S.get(*stores(),eid))
@router.post('/studies/{eid}/lock',response_model=StudyView)
def lock(eid:str=Path(pattern=r'^exp_[0-9a-f]{24}$')):return guard(lambda:S.lock(*stores(),eid))
@router.post('/studies/{eid}/search',response_model=StudyView)
def search(eid:str=Path(pattern=r'^exp_[0-9a-f]{24}$')):return guard(lambda:S.search(*stores(),eid))
@router.post('/studies/{eid}/test',response_model=StudyView)
def test(body:Confirm,eid:str=Path(pattern=r'^exp_[0-9a-f]{24}$')):return guard(lambda:S.run_test(*stores(),eid))
@router.post('/studies/{eid}/reproduce')
def reproduce(body:Reproduce,eid:str=Path(pattern=r'^exp_[0-9a-f]{24}$')):return guard(lambda:{'schema_version':'P17_V1',**S.reproduce(*stores(),eid,body.target)})
@router.get('/studies/{eid}/export')
def export(eid:str=Path(pattern=r'^exp_[0-9a-f]{24}$'),format:Literal['json','csv']=Query('json')):
    mime,body=guard(lambda:S.export(*stores(),eid,format));return Response(body,media_type=mime,headers=NO_STORE)
