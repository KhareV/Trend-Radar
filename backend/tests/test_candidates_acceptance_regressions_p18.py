"""Final independent-review regressions; no model/provider or production calls."""
from types import SimpleNamespace

import pytest

from app.research.candidates import evaluation as E, service as S, monitor as OPS, observation as O
from app.research.candidates.contracts import coerce_spec
from tests import p18_synth as SY
from tests.test_candidates_evaluation_p18 import RULE, base_metrics, ctrl


def test_optional_legacy_with_too_few_dates_cannot_reject_a_candidate():
    legacy = {'n_dates':3,'mean_ic':.09,'candidate_mean_ic':.01}
    out = E.adoption(RULE,base_metrics(),base_metrics(mean_ic=0),legacy,ctrl(),{'breaches':[],'psi_evaluable_share':1})
    assert out['state'] == 'UNVERIFIED_SHADOW_ONLY'
    assert 'PAIRED_LEGACY_INCREMENT_AT_LEAST_DESCRIPTIVE_MARGIN' not in out['passed']


@pytest.mark.parametrize('omit', [False, True])
def test_validation_statistic_is_date_weighted_on_paired_dates(monkeypatch, omit):
    ids = list('abcde')
    labels = dict(zip(ids,range(5)))
    plan = {'folds':[{'fold_id':'F1','train':[0,0],'validation':[0,9]}, {'fold_id':'F2','train':[0,0],'validation':[10,39]}]}
    panel = SimpleNamespace(decisions=lambda seg:list(range(seg[0],seg[1]+1)),labels=lambda d:labels)
    monkeypatch.setattr(S,'_fit',lambda *a:({'fit':{},'artifact_hash':'a'*64},None))
    def scores(rows,art,dates):
        cand = {d:dict(zip(ids,(0,3,4,2,1) if d<10 else (0,2,4,3,1))) for d in dates}
        base = {d:dict(zip(ids,(0,4,3,2,1))) for d in dates}
        if omit and 0 in base: base[0] = dict.fromkeys(ids,1)
        return cand,base
    monkeypatch.setattr(S,'_scores',scores)
    record, values, pops, labs = S._run_trial(None,panel,None,{},plan)
    assert record['validation_score'] == pytest.approx((.1*(9 if omit else 10)+.3*30)/(39 if omit else 40))
    assert record['baseline_validation_score'] == pytest.approx(0)
    if omit: assert pops[0] == [] and 0 not in E.ic_series(values,labs,pops,sorted(labs))


def test_test_controls_share_paired_dates_and_keep_fixed_calendar_boundaries(monkeypatch):
    out = SY.run_pipeline(SY.make_spec(),seed=7100,signal=.5)
    real = S._scores
    def scores(rows,art,dates):
        cand,base = real(rows,art,dates)
        for d in sorted(dates)[3*len(dates)//4:]: base[d] = dict.fromkeys(base[d],1)
        return cand,base
    monkeypatch.setattr(S,'_scores',scores)
    report = S._evaluate_test(out['rows'],out['panel'],out['spec'],out['selection']['artifact'],out['manifest'],with_diagnostics=False)
    dates = out['panel'].decisions(tuple(out['plan']['test']))
    n = 3*len(dates)//4
    assert report['controls']['paired_evaluation']['n_dates'] == report['metrics']['candidate']['n_dates'] == n
    assert report['controls']['label_permutation']['dates'] == n
    assert report['controls']['directional_stability']['windows'][3]['n_dates'] == 0
    assert report['controls']['directional_stability']['state'] == 'UNDERPOWERED'
    assert report['drift']['psi_evaluable_share'] == pytest.approx(n/len(dates))
    assert report['adoption']['state'] == 'BLOCKED'


@pytest.mark.parametrize('alter', ['hash','rights','missing'])
def test_private_catalogue_mismatch_cannot_grant_a_fixture_domain(alter):
    panel = SY.SyntheticPanel(coerce_spec(SY.make_spec()),sessions=20)
    ref = panel.data.view.refs['PRICE_BARS'][0]
    row = dict(ref)
    if alter == 'hash': row['manifest_hash'] = 'b'*64
    if alter == 'rights': row['rights_mode'] = 'LICENSED'
    panel.data.store = SimpleNamespace(datasets=lambda **kw:[] if alter=='missing' else [row])
    panel.data.archive_at = None
    assert O.attestation(panel.data)['state'] == 'BLOCKED'


@pytest.mark.parametrize('sessions,expected_n,adverse', [([10]*8,1,False),(list(range(10,18)),8,True),([3,7]*4,0,False)])
def test_shadow_outcomes_require_distinct_post_test_sessions(monkeypatch,sessions,expected_n,adverse):
    out = SY.run_pipeline(SY.make_spec(),seed=7100,signal=.5)
    panel = out['panel']
    panel.saved_generations = lambda:[{'session_date':panel.sessions[d].date,'scan_run_id':f'run{i}','manifest_sha256':'a'*64,'published_at':'2024-02-01T00:00:00Z'} for i,d in enumerate(sessions)]
    spec = out['spec'].model_dump(mode='json')
    selection = {'artifact':out['selection']['artifact']}
    manifest = {'plan':{'final_pool':[0,4],'test':[5,9]},'manifest_hash':'b'*64}
    monkeypatch.setattr(S,'model_view',lambda *a:{'state':'SHADOW_ACTIVE','serves_inference':True})
    monkeypatch.setattr(S,'_find',lambda *a:('eid',selection,{'reference_turnover':None}))
    monkeypatch.setattr(S,'_live',lambda *a:({'spec':spec},manifest,{},[]))
    monkeypatch.setattr(S,'_open',lambda *a:(panel.data,panel))
    monkeypatch.setattr(S,'_rights_ok',lambda *a:True)
    monkeypatch.setattr(OPS,'drift_metrics',lambda *a,**k:{'breaches':[],'coverage':1,'top_ids':[]})
    monkeypatch.setattr(E,'_ic',lambda *a:-.25)
    class Events:
        def __init__(self): self.rows=[]
        def events(self,*a): return list(self.rows)
        def append(self,mid,kind,key,payload):
            self.rows.append({'kind':kind,'key':key,'payload':payload})
    ops = Events()
    S.shadow(None,None,ops,'mid')
    runs = [e['payload'] for e in ops.rows if e['kind']=='SHADOW_RUN']
    assert runs[-1]['outcome_stability']['n_dates'] == expected_n
    assert runs[-1]['outcome_stability']['state'] == ('OBSERVED' if adverse else 'UNVERIFIED')
    assert ('ADVERSE_MATURED_OUTCOME_DIRECTION' in runs[-1]['breaches']) is adverse
    assert any(e['kind']=='DRIFT_BREACH' for e in ops.rows) is adverse
