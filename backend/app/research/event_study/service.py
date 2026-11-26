"""P17 lifecycle over the existing P16 registry and authoritative P11/P15 stores."""
from __future__ import annotations
import csv,io,json
from datetime import datetime
from app.research.archive_contracts import digest_json,iso_instant
from app.research.lab import service as lab_service,stats,walkforward
from app.research import asof
from app.research.lab.contracts import LabError
from app.research.event_study.contracts import StudySpec,coerce_spec,canonical_spec,spec_hash,CLAIMS,LIMITATIONS,ENGINE_VERSION,SPEC_VERSION,EventStudyError
from app.research.event_study.data import load_data,project_events
from app.research.event_study.alignment import cohort
from app.research.event_study.abnormal import evaluate_event
from app.research.event_study.incremental import compare

API='P17_V1'
PREFIX='p17:'
MAX_STUDIES=1000

def _current(archive):
    from app.finance import service as finance
    context,knowledge,blobs=finance.configured()
    access=finance.EvidenceAccess(context,blobs,finance.registry_provider(),archive.clock())
    return project_events(knowledge,access,archive.clock())
current_evidence_provider=_current

def evidence_export_allowed(access,records,expected_digest=None):
    from app.context.sources import source_by_id,decide,TEXT,META
    from app.data.rights import Operation,Decision
    if expected_digest is not None and _projection_digest(records)!=expected_digest:return False
    return bool(records) and all(source_by_id(r['source_id']) is not None and all(decide(access.registry,source_by_id(r['source_id']),Operation.REDISTRIBUTE,field,access.at).decision is Decision.ALLOW for field in (TEXT,META)) for r in records)

def _source_export(archive,expected_digest):
    from app.finance import service as finance
    context,knowledge,blobs=finance.configured()
    access=finance.EvidenceAccess(context,blobs,finance.registry_provider(),archive.clock())
    return evidence_export_allowed(access,project_events(knowledge,access,access.at),expected_digest)
source_export_provider=_source_export

def _projection_digest(records):
    return digest_json(sorted([(r['event_id'],r['issuer_id'] or '',r['source_history_hash'],r['document_hash']) for r in records]))

def source_digest(archive):
    return _projection_digest(current_evidence_provider(archive))

def _spec(value):
    return coerce_spec(value)

def _exp(lab,study_id):
    e=lab.experiment(study_id)
    if e['spec'].get('spec_version')!=SPEC_VERSION:raise EventStudyError('STUDY_NOT_FOUND',404)
    if e['family']!=PREFIX+e['spec']['research_family'] or spec_hash(_spec(e['spec']))!=e['spec_hash']:raise EventStudyError('REGISTRY_STUDY_BINDING_INVALID',503)
    return e

def _open(archive,spec):
    d=load_data(archive,_spec(spec))
    d.source_digest=_bind(archive,d)
    c=cohort(d,_spec(spec))
    from app.research.event_study.confounders import annotate
    c=annotate(d,c,_spec(spec))
    return d,c

def _bind(archive,data):
    """Archive integrity alone cannot attest fabricated P11 content. Bind every
    record to the current rights-checked original projection, excluding only
    snapshot receipt/key clocks. Corrections invalidate earlier studies."""
    def normalized(r):
        from app.research.event_study.data import EventEvidenceRecord
        v=EventEvidenceRecord.model_validate(r).model_dump(mode='json')
        return {k:x for k,x in v.items() if k not in ('record_key','history_known_at')}
    records=current_evidence_provider(archive)
    live={digest_json(normalized(r)) for r in records}
    if any(digest_json(normalized(r)) not in live for r in data.view.get('EVENT_EVIDENCE')):
        raise EventStudyError('EVENT_SOURCE_BINDING_INVALID',403)
    return _projection_digest(records)

def _fingerprint(archive,spec):
    d,c=_open(archive,spec)
    return d,c,{'archive':d.fingerprint(),'source_digest':d.source_digest,'cohort_digest':digest_json(c)}

def _safe(archive,spec,manifest):
    try:
        d=load_data(archive,_spec(spec));bound=_bind(archive,d);f={'archive':d.fingerprint(),'source_digest':bound}
        reasons=[]
        if f['archive']['digest']!=manifest['fingerprint']['digest']:reasons.append('ARCHIVE_CHANGED')
        if f['source_digest']!=manifest['source_digest']:reasons.append('SOURCE_CHANGED_OR_RIGHTS_BLOCKED')
        if manifest['code_hash']!=lab_service.code_hash():reasons.append('METHOD_CHANGED')
        if d.rights_revoked() or not lab_service.current_release_allowed(archive,spec,manifest['fingerprint']['datasets']):reasons.append('RIGHTS_BLOCKED')
        return reasons
    except Exception:
        return ['INPUTS_UNAVAILABLE_OR_RIGHTS_BLOCKED']

def _release(archive,spec,manifest,exporting=False):
    return not _safe(archive,spec,manifest) and lab_service.current_release_allowed(archive,spec,manifest['fingerprint']['datasets'],exporting=exporting) and (not exporting or source_export_provider(archive,manifest['source_digest']))

def capabilities(lab,archive,defaults):
    from app.context.events import EventType
    d,c=_open(archive,defaults)
    live={r['event_id'] for r in current_evidence_provider(archive)}
    if any(e['event_id'] not in live for e in c['events']):raise EventStudyError('EVIDENCE_RIGHTS_BLOCKED',403)
    return {'schema_version':API,'state':'ACTIVE','mode':'FIXTURE_SYNTHETIC_ONLY','defaults':_spec(defaults).model_dump(mode='json'),
            'taxonomy':[t.value for t in EventType],'studies':len(list_studies(lab)['studies']),
            'coverage':{'datasets':len(d.fingerprint()['datasets']),'events':c['counts'].get('eligible',len(c['events']))},'claims':CLAIMS,'limitations':LIMITATIONS}

def list_studies(lab):
    if len(lab.experiments(spec_version=SPEC_VERSION))>MAX_STUDIES:raise EventStudyError('STUDY_CAPACITY_EXCEEDED',503)
    return {'schema_version':API,'studies':[{'study_id':e['experiment_id'],'title':e['title'],'state':_state(lab.records(e['experiment_id']))} for e in lab.experiments(spec_version=SPEC_VERSION)]}

def register(lab,archive,spec):
    model=_spec(spec);s=canonical_spec(model)
    if model.archive_as_of>archive.clock():raise EventStudyError('CUTOFF_IN_FUTURE')
    d,c,f=_fingerprint(archive,s)
    if d.rights_revoked():raise EventStudyError('RIGHTS_BLOCKED',403)
    with lab._lock():
        entries=[e for e in lab.experiments(spec_version=SPEC_VERSION)]
        if len(entries)>=MAX_STUDIES and not any(e['spec_hash']==spec_hash(model) for e in entries):raise EventStudyError('STUDY_CAPACITY_REACHED',409)
        eid,_=lab.register(spec_hash=spec_hash(model),family=PREFIX+s['research_family'],spec=s,feasibility={'status':'FEASIBLE' if c['events'] else 'BLOCKED','fingerprint':f,'labels':d.labels()})
    return get(lab,archive,eid)

def _state(records):
    kinds={r['kind'] for r in records}
    return 'SELECTED_NO_VALID_CANDIDATE' if 'SELECTION'in kinds and not next(r['payload'] for r in records if r['kind']=='SELECTION')['selected'] else 'TEST_EVALUATED' if 'TEST'in kinds else 'TEST_RESERVED' if 'TEST_STARTED'in kinds else 'SELECTED_TEST_PENDING' if 'SELECTION'in kinds else 'LOCKED' if 'LOCK'in kinds else 'REGISTERED'

def _verify_lock(exp,manifest):
    if (manifest.get('experiment_id')!=exp['experiment_id'] or manifest.get('spec_hash')!=exp['spec_hash'] or manifest.get('engine_version')!=ENGINE_VERSION or manifest.get('manifest_hash')!=digest_json({k:v for k,v in manifest.items() if k!='manifest_hash'})):
        raise EventStudyError('REGISTRY_STUDY_BINDING_INVALID',503)


def _verify_record_bindings(exp,manifest,records):
    expected={item['trial_id']:item['candidate'] for item in manifest['candidates']}
    trials={}
    for record in records:
        p=record['payload'];kind=record['kind']
        if kind=='TRIAL':
            tid=p.get('trial_id')
            if tid!=record['key'] or tid not in expected or p.get('candidate')!=expected[tid] or p.get('lock_manifest_hash')!=manifest['manifest_hash'] or p.get('status') not in ('COMPLETED','FAILED'):
                raise EventStudyError('REGISTRY_STUDY_BINDING_INVALID',503)
            trials[tid]=p
        if kind in ('SELECTION','TEST') and p.get('lock_manifest_hash')!=manifest['manifest_hash']:
            raise EventStudyError('REGISTRY_STUDY_BINDING_INVALID',503)
        if kind=='TEST' and p.get('result_hash')!=digest_json({k:v for k,v in p.items() if k!='result_hash'}):
            raise EventStudyError('REGISTRY_RESULT_BINDING_INVALID',503)
        if kind=='TEST':
            sel=next((r['payload'] for r in records if r['kind']=='SELECTION'),None)
            chosen=(sel or {}).get('selected')
            # A result must belong to the registered selection: same selection record, same candidate, same segment.
            if sel is None or not chosen or p.get('selection_hash')!=digest_json(sel) or p.get('selected_trial_id')!=chosen['trial_id'] or p.get('test_segment')!=manifest['plan']['test'] or not isinstance(p.get('prior_test_exposure'),list):
                raise EventStudyError('REGISTRY_RESULT_BINDING_INVALID',503)
    for record in records:
        if record['kind']!='SELECTION':continue
        selection=record['payload'];chosen=selection.get('selected')
        if set(trials)!=set(expected):raise EventStudyError('REGISTRY_SEARCH_HISTORY_INCOMPLETE',503)
        if chosen:
            trial=trials.get(chosen.get('trial_id'))
            if not trial or trial['status']!='COMPLETED' or trial.get('validation_score') is None or chosen.get('candidate')!=trial['candidate'] or chosen.get('validation_score')!=trial['validation_score']:
                raise EventStudyError('REGISTRY_SELECTION_BINDING_INVALID',503)


def _lock(lab,eid):
    rows=lab.records(eid,'LOCK')
    if not rows:raise EventStudyError('STUDY_NOT_LOCKED',409)
    manifest=rows[0]['payload']
    exp=_exp(lab,eid)
    _verify_lock(exp,manifest)
    _verify_record_bindings(exp,manifest,lab.records(eid))
    return manifest

def _pool(manifest):
    # Exclusive upper endpoint: include all pre-test price bases and gaps.
    return manifest['schedule']['first'],manifest['test_window']['first']

def _pool_hits_test(pool,window):
    return pool[0]<=window['last'] and window['first']<pool[1]

def _locked_others(lab,eid):
    return [(r['experiment_id'],r['payload']) for r in lab.all_records('LOCK') if r['experiment_id']!=eid]

def _research_conflicts(lab,exp,manifest):
    pool=_pool(manifest)
    return [other for other,lock in _locked_others(lab,exp['experiment_id']) if _pool_hits_test(pool,lock['test_window'])]

def _prior_exposure(lab,exp,manifest):
    """Reserved research pools, plus consumed test windows, survive repackaging.
    An immutable LOCK reserves its entire pre-test calendar pool, including unused
    gaps. This conservative admission policy also covers concurrent P16 work.
    """
    mine=manifest['test_window'];out=[]
    used={r['experiment_id'] for r in lab.all_records('TEST_STARTED')}
    for other,lock in _locked_others(lab,exp['experiment_id']):
        window=lock['test_window'];reasons=[]
        if _pool_hits_test(_pool(lock),mine):reasons.append('RESERVED_PRE_TEST_RESEARCH_POOL')
        if other in used and window['first']<=mine['last'] and mine['first']<=window['last']:reasons.append('CONSUMED_TEST_WINDOW')
        if reasons:out.append({'experiment_id':other,'test_window':[window['first'],window['last']],'same_family':lab.experiment(other)['family']==exp['family'],'policy':'CONSERVATIVE_CALENDAR_WINDOWS_REGARDLESS_OF_ARCHIVE_REPACKAGING','reasons':reasons})
    return sorted(out,key=lambda r:r['experiment_id'])


def lock(lab,archive,eid):
    e=_exp(lab,eid);s=e['spec']
    if lab.records(eid,'LOCK'):return get(lab,archive,eid)
    d,c,f=_fingerprint(archive,s)
    if f!=e['feasibility']['fingerprint']:raise EventStudyError('INPUTS_CHANGED_SINCE_REGISTRATION',409)
    if not c['events']:raise EventStudyError('NO_ELIGIBLE_EVENTS',422)
    purge=max(x['event_end']-x['event_start']+2 for x in s['parameter_candidates'])
    plan=walkforward.build(len(d.sessions),s['split_plan'],purge_max=purge)
    walkforward.check_chronology(plan)
    candidates=[{'trial_id':'t_'+digest_json(x)[:16],'candidate':x} for x in s['parameter_candidates']]
    m={'experiment_id':eid,'engine_version':ENGINE_VERSION,'spec_hash':e['spec_hash'],'code_hash':lab_service.code_hash(),'runtime':lab_service.runtime_provenance(),
       'fingerprint':f['archive'],'source_digest':f['source_digest'],'cohort_digest':f['cohort_digest'],'candidates':candidates,'plan':plan,
       'schedule':{'first':d.sessions[0].date,'last':d.sessions[-1].date,'sessions':len(d.sessions)},'labels':d.labels(),
       'test_window':{'first':d.sessions[plan['test'][0]].date,'last':d.sessions[plan['test'][1]].date,'status':'LOCKED_UNTOUCHED'}}
    with lab._lock():
        prior=_prior_exposure(lab,e,m)
        if _research_conflicts(lab,e,m) or any('RESERVED_PRE_TEST_RESEARCH_POOL' in p['reasons'] for p in prior):raise EventStudyError('RESEARCH_SPLIT_CONFLICT',409)
        m['prior_test_exposure']=prior
        m['research_pool_policy']='ALL_PRE_TEST_CALENDAR_DATES_RESERVED_INCLUDING_UNUSED_GAPS_AND_PRICE_BASES'
        m['manifest_hash']=digest_json(m)
        if not _release(archive,s,m):raise EventStudyError('RIGHTS_OR_INPUTS_CHANGED',403)
        try:lab.append(eid,'LOCK','lock',m)
        except LabError as ex:
            if ex.code!='RECORD_ALREADY_EXISTS':raise
    return get(lab,archive,eid)

def _observations(d,c,candidate,s,seg):
    rows=[];study=[];missing=[];start,end=seg
    for e in c['events']:
        i=e['event_index']
        shift=1 if s['convention']=='NEXT_CLOSE' else 0
        if i+candidate['event_start']+shift<start or i+candidate['event_end']+shift>end:continue
        result=evaluate_event(d,e,candidate,_spec(s))
        study.append(result)
        if result.get('state')!='AVAILABLE' or e.get('technical_value') is None:
            missing.append({'event_id':e['event_id'],'reason':'OUTCOME_OR_TECHNICAL_INPUT_UNAVAILABLE'});continue
        row={'event_id':e['event_id'],'issuer_id':e['issuer_id'],'listing_id':e['listing_id'],'event_index':i,'technical_value':e['technical_value'],'context':1.,'car':result['car'],'cluster_key':e.get('cluster_key',e['cluster_id'])}
        rows.append(row)
        # A control is chosen on a frozen technical value, never on the realized target.
        snap=d.snapshot(datetime.fromisoformat(e['information_at'].replace('Z','+00:00')))
        involved={x['issuer_id'] for x in c['events'] if x['information_at']<=e['information_at'] and abs(x['event_index']-i)<=max(1,candidate['event_end']-candidate['event_start'])}
        controls=[]
        reg=asof.build_registry(d.view,datetime.fromisoformat(e['information_at'].replace('Z','+00:00')))
        eligible=[m for m in snap.members if reg and m['listing_id'] in reg.listings and reg.listings[m['listing_id']].exchange==s['listing_exchange']]
        issuer_counts={}
        for member in eligible:issuer_counts[member['issuer_id']]=issuer_counts.get(member['issuer_id'],0)+1
        for member in eligible:
            if issuer_counts[member['issuer_id']]!=1:continue
            val=snap.leaves.get(member['listing_id'],{}).get('factor:momentum_12_1')
            if member['issuer_id'] not in involved and val is not None:controls.append((abs(val-e['technical_value']),member['listing_id'],val,member))
        if controls:
            _,lid,val,member=min(controls,key=lambda x:(x[0],x[1]));control={**e,'listing':member,'listing_id':lid,'issuer_id':member['issuer_id'],'event_id':'CONTROL_FOR:'+e['event_id']}
            outcome=evaluate_event(d,control,candidate,_spec(s))
            if outcome.get('state')=='AVAILABLE':rows.append({**row,'event_id':control['event_id'],'issuer_id':member['issuer_id'],'listing_id':lid,'technical_value':val,'context':0.,'car':outcome['car']})
            else:missing.append({'event_id':e['event_id'],'reason':'MATCHED_CONTROL_OUTCOME_UNAVAILABLE'})
        else:missing.append({'event_id':e['event_id'],'reason':'NO_PRE_OUTCOME_TECHNICAL_MATCH'})
    return rows,study,missing

def _report(d,c,candidate,s,train_seg,seg):
    train,_,_= _observations(d,c,candidate,s,train_seg)
    rows,events,missing=_observations(d,c,candidate,s,seg)
    valid=[e for e in events if e.get('state')=='AVAILABLE']
    clustered={}
    for row in rows:
        if row['context']==1:clustered.setdefault(row['cluster_key'],[]).append(row)
    ar_clusters={r.get('cluster_key') or r['event_id'] for r in valid}
    index={(e['event_id'],e['issuer_id'],e['listing_id']):e['event_index'] for e in c['events']}
    ar_groups={}
    for result in valid:ar_groups.setdefault(result.get('cluster_key') or result['event_id'],[]).append(result)
    observations={min(index[(r['event_id'],r['issuer_id'],r['listing_id'])] for r in group):stats.mean([r['car'] for r in group]) for group in ar_groups.values()}
    # Event-date and issuer dependence have no verified inferential calibration.
    # P16 synthetic assumptions cannot certify this different estimator.
    domain='UNVERIFIED'
    inference=stats.gap_batch_inference(observations,level=s['uncertainty']['level'],domain=domain)
    inference['population']='AVAILABLE_AR_EVENT_CLUSTER_MEANS_NOT_INCREMENTAL_MATCHED_ROWS'
    seeds=[s['negative_control']['seed']+i for i in range(s['negative_control']['draws'])]
    inc=compare(train,rows,seeds)
    return {'candidate':candidate,'segment':list(seg),'events':events,'aggregate':{'state':'AVAILABLE' if valid else 'INSUFFICIENT_SAMPLE','mean_car':stats.mean([e['car'] for e in valid]) if valid else None,'n_events':len(valid),'n_clusters':len(ar_clusters),'incremental_event_clusters':len(clustered),'missing':missing,'matched_rows':len(rows)},
            'incremental':inc,'inference':inference,'claims':dict(CLAIMS),'labels':d.labels(),'limitations':LIMITATIONS}

def search(lab,archive,eid):
    e=_exp(lab,eid);s=e['spec'];m=_lock(lab,eid)
    if lab.records(eid,'SELECTION'):return get(lab,archive,eid)
    if _safe(archive,s,m):raise EventStudyError('STUDY_INVALIDATED',409)
    with lab._lock():
        if _research_conflicts(lab,e,m):raise EventStudyError('RESEARCH_SPLIT_CONFLICT',409)
    d,c=_open(archive,s);d.ceiling=d.sessions[m['plan']['final_pool'][1]].date
    done={r['key'] for r in lab.records(eid,'TRIAL')}
    for item in m['candidates']:
        if item['trial_id'] in done:continue
        try:
            folds=[{'fold_id':f['fold_id'],'report':_report(d,c,item['candidate'],s,f['train'],f['validation'])} for f in m['plan']['folds']]
            vals=[f['report']['incremental']['delta_mse'] for f in folds]
            score=stats.mean(vals) if vals and all(v is not None for v in vals) else None
            rec={**item,'status':'COMPLETED','folds':folds,'validation_score':score,'reason':None if score is not None else 'INCREMENTAL_COMPARISON_INSUFFICIENT'}
        except (ValueError,ArithmeticError,KeyError,TypeError) as exc:rec={**item,'status':'FAILED','folds':[],'validation_score':None,'reason':getattr(exc,'code',type(exc).__name__)}
        rec['lock_manifest_hash']=m['manifest_hash']
        if not _release(archive,s,m):raise EventStudyError('RIGHTS_OR_INPUTS_CHANGED',403)
        try:lab.append(eid,'TRIAL',item['trial_id'],rec)
        except LabError as exc:
            if exc.code not in ('RECORD_ALREADY_EXISTS','REGISTRY_ORDER_VIOLATION'):raise
            return get(lab,archive,eid)
    trials=[r['payload'] for r in lab.records(eid,'TRIAL')]
    eligible=[r for r in trials if r['validation_score'] is not None]
    best=min(eligible,key=lambda r:(-r['validation_score'],r['trial_id'])) if eligible else None
    # All attempts counted; predictive-comparison uncertainty is not established by CAR inference.
    table=[{k:r[k] for k in ('trial_id','candidate','status','validation_score','reason')}|{'p_value':None,'holm_adjusted_p':None,'by_adjusted_q':None} for r in trials]
    sel={'selected':None if best is None else {'trial_id':best['trial_id'],'candidate':best['candidate'],'validation_score':best['validation_score']},'table':table,
         'multiple_testing':{'state':'UNVERIFIED','family_size':len(trials),'registered_family_studies':len(lab.experiments(e['family'],spec_version=SPEC_VERSION)),'prior_family_trial_attempts':sum(1 for r in lab.all_records('TRIAL') if r['experiment_id']!=eid and lab.experiment(r['experiment_id'])['family']==e['family'] and lab.experiment(r['experiment_id'])['spec'].get('spec_version')==SPEC_VERSION),'p_value':None,'reason':'NO_VALIDATED_INFERENCE_FOR_INCREMENTAL_MSE_OR_POST_SELECTION','holm':'Current study attempted candidates plus separately disclosed prior family attempts; uncomputed p-values withheld','by':'Dependence-aware BY used only when marginal tests are justified'},
         'validation_report':best['folds'][-1]['report'] if best else None,'claims':CLAIMS,'lock_manifest_hash':m['manifest_hash']}
    if not _release(archive,s,m):raise EventStudyError('RIGHTS_OR_INPUTS_CHANGED',403)
    try:lab.append(eid,'SELECTION','selection',sel)
    except LabError as ex:
        if ex.code not in ('RECORD_ALREADY_EXISTS','REGISTRY_ORDER_VIOLATION'):raise
    return get(lab,archive,eid)

def _test_binding(selection,m):
    return {'selection_hash':digest_json(selection),'selected_trial_id':selection['selected']['trial_id'],'test_segment':m['plan']['test']}

def run_test(lab,archive,eid):
    e=_exp(lab,eid);s=e['spec'];m=_lock(lab,eid)
    if lab.records(eid,'TEST_STARTED'):return get(lab,archive,eid)
    records=lab.records(eid,'SELECTION')
    if not records or not records[0]['payload']['selected']:raise EventStudyError('NO_VALID_CANDIDATE',409)
    if _safe(archive,s,m):raise EventStudyError('STUDY_INVALIDATED',409)
    d,c=_open(archive,s)
    with lab._lock():
        if _prior_exposure(lab,e,m):raise EventStudyError('OOS_WINDOW_PREVIOUSLY_EXPOSED',409)
        if not lab.reserve_test(eid):return get(lab,archive,eid)
    selected=records[0]['payload']['selected']
    try:report=_report(d,c,selected['candidate'],s,m['plan']['final_pool'],m['plan']['test'])
    except (ValueError,ArithmeticError,KeyError,TypeError) as exc:report={'state':'FAILED','reason':getattr(exc,'code',type(exc).__name__),'claims':CLAIMS,'labels':d.labels()}
    report.update(lock_manifest_hash=m['manifest_hash'],prior_test_exposure=_prior_exposure(lab,e,m),**_test_binding(records[0]['payload'],m))
    report['result_hash']=digest_json(report)
    if not _release(archive,s,m):raise EventStudyError('RIGHTS_OR_INPUTS_CHANGED',403)
    lab.append(eid,'TEST','test',report)
    return get(lab,archive,eid)

def get(lab,archive,eid):
    e=_exp(lab,eid);s=e['spec'];recs=lab.records(eid);by={}
    for r in recs:by.setdefault(r['kind'],[]).append(r['payload'])
    m=by.get('LOCK',[None])[0]
    if m:
        _verify_lock(e,m)
        _verify_record_bindings(e,m,recs)
    reference=m or {'fingerprint':e['feasibility']['fingerprint']['archive'],'source_digest':e['feasibility']['fingerprint']['source_digest'],'code_hash':lab_service.code_hash()}
    reasons=_safe(archive,s,reference)
    visible=not reasons
    c=_open(archive,s)[1] if visible else None
    out={'schema_version':API,'study_id':eid,'state':_state(recs),'spec':s,'manifest':m if visible else None,'cohort':c,
         'trials':[{k:v for k,v in r.items() if k!='folds'} for r in by.get('TRIAL',[])] if visible else [],'selection':by.get('SELECTION',[None])[0] if visible else None,'test':by.get('TEST',[None])[0] if visible else None,
         'validity':{'status':'INVALIDATED' if reasons else 'VALID','reasons':reasons,'results_visible':visible},'labels':(m or e['feasibility']).get('labels',[]),'claims':dict(CLAIMS),'limitations':LIMITATIONS,'test_status':'EVALUATED' if 'TEST_STARTED'in by else 'PREVIOUSLY_EXPOSED_WINDOW' if m and _prior_exposure(lab,e,m) else 'LOCKED_UNTOUCHED' if m else 'NOT_LOCKED'}
    if not _release(archive,s,reference):out.update(manifest=None,cohort=None,trials=[],selection=None,test=None,validity={'status':'INVALIDATED','reasons':reasons or ['RIGHTS_OR_SOURCE_CHANGED'],'results_visible':False})
    return out

def reproduce(lab,archive,eid,target='TEST'):
    e=_exp(lab,eid);s=e['spec'];m=_lock(lab,eid)
    if _safe(archive,s,m):return {'schema_version':API,'target':target,'reproducible':False,'match':False,'reasons':['STUDY_INVALIDATED']}
    d,c=_open(archive,s)
    if target=='TEST':
        rows=lab.records(eid,'TEST')
        if not rows:raise EventStudyError('TEST_NOT_COMPLETED',409)
        stored=rows[0]['payload'];sel=lab.records(eid,'SELECTION')[0]['payload']['selected']
        if not isinstance(stored,dict) or 'result_hash' not in stored:raise EventStudyError('REGISTRY_RESULT_BINDING_INVALID',503)
        try:report=_report(d,c,sel['candidate'],s,m['plan']['final_pool'],m['plan']['test'])
        except (ValueError,ArithmeticError,KeyError,TypeError) as exc:report={'state':'FAILED','reason':getattr(exc,'code',type(exc).__name__),'claims':CLAIMS,'labels':d.labels()}
        report.update(lock_manifest_hash=m['manifest_hash'],prior_test_exposure=stored['prior_test_exposure'],**_test_binding(lab.records(eid,'SELECTION')[0]['payload'],m));before=stored['result_hash'];after=digest_json(report)
    else:
        with lab._lock():
            if _research_conflicts(lab,e,m):raise EventStudyError('RESEARCH_SPLIT_CONFLICT',409)
        stored_rows=[r['payload'] for r in lab.records(eid,'TRIAL') if r['key']==target]
        if not stored_rows:raise EventStudyError('TRIAL_NOT_FOUND',404)
        stored=stored_rows[0]
        if stored['status']!='COMPLETED':raise EventStudyError('FAILED_TRIAL_NOT_REPRODUCIBLE',409)
        d.ceiling=d.sessions[m['plan']['final_pool'][1]].date
        folds=[{'fold_id':f['fold_id'],'report':_report(d,c,stored['candidate'],s,f['train'],f['validation'])} for f in m['plan']['folds']]
        vals=[f['report']['incremental']['delta_mse'] for f in folds]
        score=stats.mean(vals) if vals and all(v is not None for v in vals) else None
        report={k:v for k,v in stored.items() if k not in ('folds','validation_score')}
        report.update(folds=folds,validation_score=score)
        before=digest_json(stored);after=digest_json(report)
    if not _release(archive,s,m):return {'schema_version':API,'target':target,'reproducible':False,'match':False,'reasons':['RIGHTS_OR_SOURCE_CHANGED']}
    return {'schema_version':API,'target':target,'reproducible':True,'match':before==after,'stored_hash':before,'recomputed_hash':after}

def _cell(x):
    # Numbers stay numbers (a negative CAR is data, not a formula); only text that a spreadsheet could execute is neutralised.
    return "'"+x if isinstance(x,str) and x and (x.lstrip()[:1] in '=+-@' or x[:1] in '\t\r\n') else x

def export(lab,archive,eid,format='json'):
    e=_exp(lab,eid);m=_lock(lab,eid);v=get(lab,archive,eid)
    if not v['test'] or not _release(archive,e['spec'],m,True):raise EventStudyError('EXPORT_REFUSED',403)
    if format=='json':body=json.dumps({'watermark':'SYNTHETIC_EXAMPLE','study':v},sort_keys=True);mime='application/json'
    else:
        buf=io.StringIO();w=csv.writer(buf);w.writerow(['watermark','event_id','issuer_id','listing_id','method','state','CAR_fraction'])
        for r in v['test'].get('events',[]):w.writerow([_cell(x) for x in ['SYNTHETIC_EXAMPLE',r['event_id'],r['issuer_id'],r['listing_id'],r['method'],r['state'],r.get('car')]])
        body=buf.getvalue();mime='text/csv'
    if not _release(archive,e['spec'],m,True):raise EventStudyError('EXPORT_REFUSED',403)
    return mime,body
