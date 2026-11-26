"""Independent context diagnostics and controlled alternatives."""
from app.research.event_study.incremental import compare
from app.research.event_study.confounders import annotate
from app.research.event_study.alignment import cohort
from app.research.event_study.data import load_data
from app.research.event_study.contracts import StudySpec
from tests import p17_world as P
import numpy as np


def test_context_math_has_controlled_power_and_no_inference():
    rows=[dict(technical_value=float(i%13),context=float(i%2),car=.3+.2*(i%13)+.7*(i%2)) for i in range(200)]
    r=compare(rows[:100],rows[120:],[1,2,3,4])
    assert r['context_mse']<1e-20 and r['technical_mse']>.1
    assert r['delta_mse']>.1 and r['ablation_mse']>.1
    assert all(x<r['delta_mse'] for x in r['negative_control_delta_mse'])
    assert not any(k in r for k in ('p_value','low','high'))


def test_varied_synthetic_nulls_never_create_inference():
    rng=np.random.default_rng(1717)
    for world in range(250):
        x=rng.normal(size=200);y=rng.standard_t(3,size=200);context=rng.integers(0,2,size=200)
        rows=[dict(technical_value=float(x[i]),context=float(context[i]),car=float(y[i]+.4*x[i])) for i in range(200)]
        r=compare(rows[:100],rows[140:],[world])
        assert 'p_value' not in r and 'confidence_interval' not in r


def test_small_or_unmatched_context_is_not_inferred():
    rows=[dict(technical_value=float(i),context=1.,car=float(i)) for i in range(20)]
    r=compare(rows[:10],rows[10:],[1])
    assert r['state']=='INSUFFICIENT_SAMPLE' and r['delta_mse'] is None


def test_global_macro_records_are_diagnostics_not_issuer_observations(tmp_path):
    a=P.event_record(300)
    g=P.event_record(300,event_id='global-policy',issuer_id=None,scope='GLOBAL',event_type='POLICY',identity_resolved=False)
    w=P.study_world(tmp_path,records=[a,g]);s=StudySpec(**P.base_spec())
    d=load_data(w.store,s);c=annotate(d,cohort(d,s),s)
    assert len(c['events'])==1 and c['events'][0]['issuer_id']=='iss_aaa'
    assert any(x['kind']=='GLOBAL_POLICY_MACRO_OR_COMMODITY_EVENT' for x in c['events'][0]['confounders'])
    assert c['counts']['eligible']+c['counts']['excluded']==c['counts']['available']==2
    assert c['confounder_coverage']['unlinked_macro_events']=='CHECKED'
    s=StudySpec(**P.base_spec(confounder_policy='EXCLUDE'));d=load_data(w.store,s);c=annotate(d,cohort(d,s),s)
    assert not c['events'] and c['counts']['excluded']==2


def test_estimation_future_benchmark_cannot_affect_prior_volatility(tmp_path):
    w=P.study_world(tmp_path,records=[P.event_record(300)])
    s=StudySpec(**P.base_spec());d=load_data(w.store,s)
    a=annotate(d,cohort(d,s),s)['events'][0]['volatility_diagnostic']
    for r in d.view.get('BENCHMARK_BARS'):
        if r['session_date']>P.W.DAYS[300].isoformat():r['close']=9999999
    b=annotate(d,cohort(d,s),s)['events'][0]['volatility_diagnostic']
    assert a==b

def test_future_announcement_cannot_choose_a_matched_control(monkeypatch):
    from types import SimpleNamespace
    from app.research.event_study import service as S
    from tests.p15_world import after_close
    from app.research.archive_contracts import iso_instant
    members=[{'listing_id':f'lst_{x}','issuer_id':f'iss_{x}'} for x in ('aaa','bbb','ccc')]
    d=SimpleNamespace(view=None,snapshot=lambda t:SimpleNamespace(members=members,leaves={'lst_aaa':{'factor:momentum_12_1':1.},'lst_bbb':{'factor:momentum_12_1':1.},'lst_ccc':{'factor:momentum_12_1':10.}}))
    def event(x,i):return {'event_id':x,'issuer_id':f'iss_{x}','listing_id':f'lst_{x}','listing':members[0],'event_index':i,'information_at':iso_instant(after_close(i)),'technical_value':1.,'cluster_id':x}
    c={'events':[event('aaa',300),event('bbb',301)]}
    monkeypatch.setattr(S.asof,'build_registry',lambda *args:SimpleNamespace(listings={m['listing_id']:SimpleNamespace(exchange='NSE') for m in members}))
    monkeypatch.setattr(S,'evaluate_event',lambda *args:{'state':'AVAILABLE','car':0.})
    rows,_,_=S._observations(d,c,{'method':'MARKET_ADJUSTED','event_start':0,'event_end':1},P.base_spec(),[290,310])
    assert rows[1]['issuer_id']=='iss_bbb'

def test_widest_candidate_window_governs_confounders_and_exclusion(tmp_path):
    a=P.event_record(300);b=P.event_record(303,event_id='earnings',event_type='QUARTERLY_RESULTS')
    w=P.study_world(tmp_path,records=[a,b]);s=StudySpec(**P.base_spec(event_start=0,event_end=0,parameter_candidates=[{'method':'MARKET_ADJUSTED','event_start':0,'event_end':5}],confounder_policy='EXCLUDE'))
    d=load_data(w.store,s);got=cohort(d,s)
    assert got['diagnostic_window']==[0,5]
    assert not got['events'] and any(e['reason']=='CONFOUNDER_POLICY' for e in got['exclusions'])

def test_shared_estimation_history_is_flagged_and_grouped(tmp_path):
    w=P.study_world(tmp_path,records=[P.event_record(300,'AAA'),P.event_record(310,'BBB')])
    s=StudySpec(**P.base_spec(event_start=0,event_end=0,parameter_candidates=[{'method':'MARKET_MODEL','event_start':0,'event_end':0}]))
    d=load_data(w.store,s);c=cohort(d,s)
    assert len(c['events'])==2 and c['counts']['independent_clusters']==1
    assert all(any(f['kind']=='OVERLAPPING_ESTIMATION_WINDOWS' for f in e['confounders']) for e in c['events'])


def test_control_matching_obeys_chosen_exchange(monkeypatch):
    from types import SimpleNamespace
    from app.research.event_study import service as S
    from app.research.archive_contracts import iso_instant
    members=[{'listing_id':'bse','issuer_id':'other1'},{'listing_id':'nse','issuer_id':'other2'}]
    d=SimpleNamespace(view=None,snapshot=lambda t:SimpleNamespace(members=members,leaves={'bse':{'factor:momentum_12_1':1.},'nse':{'factor:momentum_12_1':2.}}))
    monkeypatch.setattr(S.asof,'build_registry',lambda *args:SimpleNamespace(listings={'bse':SimpleNamespace(exchange='BSE'),'nse':SimpleNamespace(exchange='NSE')}))
    monkeypatch.setattr(S,'evaluate_event',lambda *args:{'state':'AVAILABLE','car':0.})
    e={'event_id':'a','issuer_id':'issuer','listing_id':'issuer-nse','listing':{},'event_index':300,'information_at':iso_instant(P.W.after_close(300)),'technical_value':1.,'cluster_id':'a'}
    rows,_,_=S._observations(d,{'events':[e]},{'method':'MARKET_ADJUSTED','event_start':0,'event_end':1},P.base_spec(),[290,310])
    assert rows[1]['issuer_id']=='other2'

def test_ar_cluster_denominator_does_not_require_technical_features(monkeypatch):
    from types import SimpleNamespace
    from app.research.event_study import service as S
    events=[{'event_id':'a','issuer_id':'ia','listing_id':'la','event_index':10},{'event_id':'b','issuer_id':'ib','listing_id':'lb','event_index':50}]
    results=[{'state':'AVAILABLE','event_id':'a','issuer_id':'ia','listing_id':'la','cluster_key':'g1','car':.1},{'state':'AVAILABLE','event_id':'b','issuer_id':'ib','listing_id':'lb','cluster_key':'g2','car':.2}]
    monkeypatch.setattr(S,'_observations',lambda *args:([],results,[]))
    spec=S.canonical_spec(StudySpec(**P.base_spec()))
    r=S._report(SimpleNamespace(labels=lambda:['SYNTHETIC_EXAMPLE']),{'events':events},{},spec,[0,9],[10,60])
    assert r['aggregate']['n_events']==2 and r['aggregate']['n_clusters']==2
    assert r['aggregate']['incremental_event_clusters']==0
    assert r['aggregate']['mean_car']==__import__('pytest').approx(.15)
    assert r['inference']['n']==2 and r['inference']['p_value'] is None


def test_p17_oos_identity_survives_archive_repackaging():
    from types import SimpleNamespace
    from app.research.event_study import service as S
    old={'schedule':{'first':'2024-01-01'},'test_window':{'first':'2025-01-01','last':'2025-03-01'},'fingerprint':{'cohort_version':'old-dataset-manifest'}}
    repacked={'test_window':old['test_window'],'fingerprint':{'cohort_version':'new-dataset-manifest'}}
    lab=SimpleNamespace(all_records=lambda kind:[{'experiment_id':'prior','payload':old}] if kind=='LOCK' else [{'experiment_id':'prior'}],records=lambda eid,kind:[{'payload':old}],experiment=lambda eid:{'family':'p17:other'})
    assert S._prior_exposure(lab,{'experiment_id':'new','family':'p17:new'},repacked)[0]['experiment_id']=='prior'

def test_prior_volatility_uses_only_genuinely_known_calendar_records(tmp_path):
    from app.research.archive_contracts import iso_instant
    w=P.study_world(tmp_path,records=[P.event_record()]);s=StudySpec(**P.base_spec());d=load_data(w.store,s)
    events=cohort(d,s)
    for r in d.view.get('SESSIONS'):
        if r['session_date']==P.W.DAYS[280].isoformat():r['available_at']=iso_instant(P.W.after_close(350))
    got=annotate(d,events,s)['events'][0]['volatility_diagnostic']
    assert got['state']=='UNAVAILABLE' and got['reason']=='PRIOR_CALENDAR_NOT_DOCUMENTED_AT_INFORMATION_TIME'
