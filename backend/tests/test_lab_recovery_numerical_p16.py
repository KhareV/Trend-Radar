"""Independent recovery goldens: share units, ruin, log-growth and separated means."""
from decimal import Decimal
from types import SimpleNamespace
import math
import pytest
from app.research.lab import execution as X, service as S, stats
from app.research.lab.evaluate import Evaluator
from tests import p16_oracles as O


def test_missing_split_day_mark_conserves_value_and_delisting_recovery():
    for terminal in (False, True):
        env = O.world(12, {'X': [(100,100)]*10+[None]+([(50,50)] if not terminal else [None])})
        env.actions={'X':[O.action('SPLIT',env.sessions[10].date,2,'split')]}
        result=X.simulate(env,[O.decision(env,0,[('X',1)])],O.cost(),O.rule(),'split')
        assert all(row['equity']==Decimal(10000) for row in result['curve'])
        assert result['reconciliation']['ok']
        env.delist_on={'X':env.sessions[11].date}
        result=X.simulate(env,[O.decision(env,0,[('X',1)])],O.cost(),O.rule(delisting_recovery_fraction=.5),'split_delist')
        assert result['curve'][-1]['equity']==Decimal(5000)  # 200 post-split shares * 50 adjusted mark * .5


def test_gap_batch_student_t_has_independent_closed_form_oracle():
    # 8 retained blocks of16, equal gaps16. Batch means are 1..8 exactly.
    obs={i:float(i//32+1) for i in range(256)}
    r=stats.gap_batch_inference(obs,batch_length=16, domain="SYNTHETIC_APPROX_GAUSSIAN_INDEPENDENT_BATCH_MEANS")
    # mean4.5; sample variance6; standard error sqrt(6/8); t(.975,7)=2.3646242510103.
    se=math.sqrt(6/8);critical=2.3646242510103
    assert r['batches']==8 and r['retained']==128 and r['discarded']==128 and r['df']==7
    assert r['point']==4.5 and r['se']==pytest.approx(se)
    assert r['low']==pytest.approx(4.5-critical*se) and r['high']==pytest.approx(4.5+critical*se)
    obs.pop(0)
    assert stats.gap_batch_inference(obs,batch_length=16, domain="SYNTHETIC_APPROX_GAUSSIAN_INDEPENDENT_BATCH_MEANS")['state']=='INSUFFICIENT_SAMPLE'
    assert stats.gap_batch_inference({i:1. for i in range(239)},batch_length=16, domain="SYNTHETIC_APPROX_GAUSSIAN_INDEPENDENT_BATCH_MEANS")['state']=='INSUFFICIENT_SAMPLE'


def test_dated_gaps_are_never_compressed_into_independence():
    obs={i:math.sin(i) for i in range(512) if i%46!=0}
    r=stats.gap_batch_inference(obs, domain="SYNTHETIC_APPROX_GAUSSIAN_INDEPENDENT_BATCH_MEANS")
    assert r['state']=='INSUFFICIENT_SAMPLE' and r['p_value'] is None


def test_terminal_return_null_uses_log_growth_and_ruin_is_not_removed():
    ev=SimpleNamespace(spec={'primary_metric':'TOTAL_RETURN'},rule=SimpleNamespace(risk_free_annual=0))
    summary={'kind':'SIGNAL','returns':[.5,-.4]*20,'dates':[str(i) for i in range(40)],'bench':[100]*41}
    x=S._series(summary,ev)
    assert stats.mean(list(x.values()))==pytest.approx(math.log(.9)/2)
    assert stats.mean(list(x.values()))<0
    summary['returns'][1]=-1
    assert S._series(summary,ev)=={}
    summary['returns']=[.5,-.4]*20;ev.spec['primary_metric']='EXCESS_TOTAL_RETURN'
    assert stats.mean(list(S._series(summary,ev).values()))<0


def test_reporting_a_wipeout_does_not_divide_by_zero():
    env=O.world(12,{'X':[(100,100)]*12},delist_on={'X':'2026-01-10'})
    decisions=[O.decision(env,i,[('X',1)]) for i in (0,2,4,6,8)]
    result=X.simulate(env,decisions,O.cost(),O.rule(),'ruin')
    spec={'cost_model':O.cost().model_dump(),'execution':O.rule().model_dump(),'signal':{'op':'factor','name':'rs_raw'},'parameter_grid':{},'eligibility':{},'hit_target':'POSITIVE_RETURN'}
    ev=Evaluator(SimpleNamespace(),spec,env.sessions)
    eq=[float(c['equity']) for c in result['curve']]
    dates=[c['session'] for c in result['curve']]
    p={'top_n':1,'every_n_sessions':2,'holding_horizon_sessions':2}
    metrics=ev.metrics(eq,stats.returns_from_equity(eq),[100.]*len(eq),dates,p,result,result['portfolio'],decisions,{d:'TEST' for d in dates},{}, {'covered':5,'decisions':5,'empty_target':0,'thin':0,'skipped':0})
    assert metrics['total_return']['value']==-1 and metrics['max_drawdown']['depth']==-1


def test_delisted_listing_cannot_fill_even_with_a_contradictory_stored_bar():
    env=O.world(4,{'X':[(100,100)]*4},delist_on={'X':'2026-01-06'})
    result=X.simulate(env,[O.decision(env,0,[('X',1)])],O.cost(),O.rule(),'no_delisted_fill')
    assert not result['portfolio'].fills
    assert result['portfolio'].orders[0]['reason']=='DELISTED_AT_EXECUTION'
    assert result['portfolio'].cash==Decimal(10000)


def test_nested_train_winner_is_not_filtered_by_validation_failure(monkeypatch):
    from tests import p16_world as P
    records=[]
    for tid,tr,va,status in [('t_train_best',10,None,'FAILED'),('t_validation_best',5,2,'COMPLETED')]:
        records.append({'key':tid,'payload':{'trial_id':tid,'params':{'top_n':2},'status':status,'validation_score':va,'folds':[{'train':{'primary':tr},'validation':{'primary':va}}], 'pooled_validation_series':{}}})
    saved=[]
    lab=SimpleNamespace(records=lambda *a:records,family_size=lambda *a:1,experiments=lambda *a,**kw:[{}],append=lambda *a:saved.append(a[-1]))
    ev=SimpleNamespace(sched=[],spec={**P.lab_spec(), "uncertainty": {"level": .95, "resamples": 200, "seed": 7}},resolve=lambda p:{**p,'every_n_sessions':5,'holding_horizon_sessions':5},data=SimpleNamespace(view=SimpleNamespace(synthetic_only=True,refs={}),rights_revoked=lambda:False))
    monkeypatch.setattr(S,'detail_report',lambda *a:{'labels':[]})
    m={'plan':{'folds':[{'fold_id':'F1','validation':[0,1]}]},'trials':[{'trial_id':r['key']} for r in records],'manifest_hash':'x','labels':[]}
    S._select(lab,ev,{'experiment_id':'test','spec':ev.spec},m,[])
    assert saved[0]['nested_train_selected_validation']==[{'fold_id':'F1','chosen_on_train':'t_train_best','train_value':10,'validation_value':None}]
    assert saved[0]['nested_mean_validation'] is None


def test_unverified_domain_never_infers_even_from_an_apparently_strong_sample():
    x={i:1+.01*math.sin(i) for i in range(2048)}
    r=stats.gap_batch_inference(x)
    assert r['state']=='UNAVAILABLE' and r['reason']=='INFERENCE_DOMAIN_UNVERIFIED' and r['p_value'] is None and r['low'] is None


def test_missing_benchmark_never_drops_a_loss_from_terminal_excess_inference():
    ev=SimpleNamespace(spec={'primary_metric':'EXCESS_TOTAL_RETURN'},rule=SimpleNamespace(risk_free_annual=0))
    summary={'kind':'SIGNAL','returns':[.001]*512,'dates':[str(i) for i in range(512)],'bench':[100.]*513}
    summary['returns'][249]=-.9;summary['bench'][250]=None
    assert S._series(summary,ev)=={}
