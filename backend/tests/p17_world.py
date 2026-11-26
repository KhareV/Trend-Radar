"""Invented P17 events over P16/P15's invented prices, calendar and identities."""
from datetime import datetime, timezone
from tests import p15_world as W, p16_world as L
from app.research.archive_contracts import iso_instant, digest_json
from app.research.event_study.contracts import StudySpec
UTC=timezone.utc

def base_spec(**over):
    value={'title':'Synthetic event chronology','hypothesis':'Verified disclosures have no supported causal or forward implication.','research_family':'fixture_events','archive_as_of':L.AS_OF.isoformat(),'cohort_as_of':W.after_close(415).isoformat(),'universe_id':'U_FIXTURE','benchmark_id':'BENCH:NIFTY_FIXTURE','event_types':['ORDER_WIN'],'verification_states':['VERIFIED'],'source_ids':[],'event_start':-1,'event_end':5,'estimation_sessions':30,'estimation_gap':2,'minimum_estimation':20,'listing_exchange':'NSE','convention':'NEXT_OPEN','confounder_policy':'LABEL','parameter_candidates':[{'method':'MARKET_ADJUSTED','event_start':-1,'event_end':1}], 'split_plan':{'mode':'EXPANDING','train_sessions':260,'validation_sessions':30,'step_sessions':30,'embargo_sessions':2,'test_sessions':40},'negative_control':{'draws':4,'seed':11},'uncertainty':{'resamples':100,'seed':7}}
    value.update(over)
    return value

def event_record(k=300,name='AAA',event_id=None,**over):
    eid=event_id or f'evt-{name}-{k}'
    at=iso_instant(W.after_close(k))
    claim={'claim_id':f'claim-{eid}','document_id':f'doc-{eid}','document_hash':'a'*64,'span_start':0,'span_end':10,'span_digest':'b'*64,'view_digest':'c'*64,'first_known_at':at,'verification_state':'CONFIRMED_FILING_FACT','status':'ACTIVE','status_at':None,'supersedes_claim_id':None,'contradicted_by':[],'evidence_valid':True}
    value={'record_key':eid,'event_id':eid,'cluster_id':f'cluster-{eid}','event_type':'ORDER_WIN','issuer_id':f'iss_{name.lower()}','source_id':'synthetic_fixture','document_id':f'doc-{eid}','document_hash':'a'*64,'published_at':at,'disseminated_at':at,'retrieved_at':at,'first_seen_at':at,'available_at':at,'known_at':at,'time_state':'CLEAR','pit_eligible':True,'verification_state':'VERIFIED','status':'ACTIVE','status_at':None,'supersedes_event_id':None,'revision_no':1,'claims':[claim],'source_history_hash':digest_json([eid]),'history_known_at':at,'withheld':False,'identity_resolved':True,'source_authority':3}
    value.update(over)
    return value

def study_world(tmp_path,records=None,**kw):
    w=L.lab_world(tmp_path,**kw)
    w.clock.now=datetime(2026,2,20,tzinfo=UTC)
    if records is None:
        records, sourceenv = actual_p11_events(tmp_path / 'p11',w)
        w.sourceenv=sourceenv
        w.current_evidence=lambda: current_projection(w)
    else:
        w.sourceenv=None
        w.current_evidence=lambda: records
    w.commit('EVENT_EVIDENCE',records,'p17-events-v1')
    w.clock.now=L.NOW
    w.archive=w.store
    w.lab=L.lab_store(tmp_path / 'p17-lab',w.clock)
    w.spec=base_spec()
    return w

def current_projection(w):
    from app.finance.service import EvidenceAccess
    from app.research.event_study.data import project_events
    env=w.sourceenv
    return project_events(env.knowledge,EvidenceAccess(env.store,env.blobs,env.registry,w.clock()),w.clock())

def actual_p11_events(path,w):
    from types import SimpleNamespace
    from app.data.identity import SymbolAlias
    from app.context.knowledge import KnowledgeStore
    from app.finance.pipeline import Normalizer
    from app.finance.service import EvidenceAccess
    from app.research.event_study.data import project_events
    from tests.p10_fixture import make_env,raw
    from tests.p11_fixture import rights11
    path.mkdir(parents=True,exist_ok=True)
    # The fixture explicitly declares both adapter namespaces for the SAME P01 IDs.
    for alias in list(w.reg.aliases):
        if alias.provider=='nse':
            w.reg.add_alias(SymbolAlias('NSE',alias.code,alias.listing_id,alias.valid_from,alias.valid_to,alias.known_at,alias.source_id))
    from dataclasses import replace
    from app.data.rights import RightsRegistry,Operation
    from app.context.sources import SYNTHETIC_SOURCES,META
    grants=[replace(r,reviewed_at=datetime(2023,1,1,tzinfo=UTC)) for r in rights11().records]
    for source in SYNTHETIC_SOURCES:
        template=next(r for r in grants if r.provider==source.provider and r.operation is Operation.RETAIN and r.asset_field==META and r.permitted)
        grants.append(replace(template,rights_id='p17_hist_'+source.source_id,operation=Operation.HISTORICAL_RESEARCH))
    env=make_env(path,ident=w.reg,registry=RightsRegistry(tuple(grants)))
    # Explicit synthetic-history retention declaration; no real source policy is changed.
    env.runner._retention_until=lambda source,now,rights_id:datetime(2030,1,1,tzinfo=UTC)
    env.knowledge=KnowledgeStore(env.engine);env.knowledge.upgrade()
    env.normalizer=Normalizer(env.store,env.knowledge,env.blobs,lambda:env.holder['rights'],w.reg,clock=env.clock)
    for k in range(252,416,2):
        name=('AAA','BBB','CCC')[(k//2)%3]
        env.clock.now=W.after_close(k,45)
        item=raw(f'p17-{name}-{k}',body=f'The company has received an order worth Rs. {100+k} crore from the Ministry of Defence.'.encode(),mime='text/plain',refs=(('NSE_SYMBOL',name),),published=iso_instant(env.clock()),event_date_raw=W.DAYS[k].isoformat())
        env.ingest('synthetic_filings',[item])
        for doc in env.docs(source_item_id=item.source_item_id):env.normalizer.normalize_document(doc['document_id'])
    env.clock.now=w.clock()
    return project_events(env.knowledge,EvidenceAccess(env.store,env.blobs,env.registry,w.clock()),w.clock()),env
