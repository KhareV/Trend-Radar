"""Negative HTTP contracts cannot expose fixture data when P17 is disabled."""
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.research.event_study.contracts import StudySpec
from tests.p17_world import base_spec

@pytest.mark.parametrize('path',['/capabilities','/studies','/studies/exp_'+'a'*24,'/studies/exp_'+'a'*24+'/export'])
def test_disabled_p17_denies_before_data(monkeypatch,path, tmp_path):
    monkeypatch.delenv('TR_EVENT_STUDIES_FIXTURE_MODE',raising=False)
    r=ops_client(app, tmp_path, monkeypatch).get('/api/v2/event-studies'+path)
    assert r.status_code==403 and r.headers['cache-control']=='no-store'
    assert 'EVENT_STUDIES_DISABLED' in r.text

@pytest.mark.parametrize('field,value', [('parameter_candidates',[]),('estimation_sessions',1000),('source_ids',['x'*129]),('event_types',['NOT_A_TAXONOMY']),('title','x'*121),('cohort_as_of','2099-01-01T00:00:00Z')])
def test_bounded_study_inputs(field,value):
    from pydantic import ValidationError
    s=base_spec();s[field]=value
    with pytest.raises(ValidationError):StudySpec.model_validate(s)

def test_schema_has_real_typed_study_and_p17_paths():
    schema=app.openapi();paths=schema['paths']
    assert '/api/v2/event-studies/studies/{eid}/test' in paths
    assert 'StudySpec' in schema['components']['schemas']
    assert schema['components']['schemas']['StudySpec']['additionalProperties'] is False

def test_enabled_api_rejects_wrong_content_and_oversized_payload(monkeypatch, tmp_path):
    monkeypatch.setenv('TR_EVENT_STUDIES_FIXTURE_MODE','1')
    c=ops_client(app, tmp_path, monkeypatch)
    r=c.post('/api/v2/event-studies/studies',content='{}',headers={'content-type':'text/plain'})
    assert r.status_code==415
    r=c.post('/api/v2/event-studies/studies',json={'title':'x'*200000})
    assert r.status_code in (413,422)
    assert r.headers['cache-control']=='no-store'


from tests.ops_fixture import ops_client  # Explicit disposable operator capability for actual-main fixtures.
