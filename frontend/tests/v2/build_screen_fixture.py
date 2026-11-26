"""Disposable 601-row P08 API/cache/snapshot parity producer; no providers."""
from datetime import date, timedelta
import json
from pathlib import Path
import sys
from sqlalchemy import create_engine
from app.scans.generations import GenerationStore
from app.screening.evaluator import evaluate
from app.serving.query import Query
from app.serving.service import leaderboard
from app.serving.snapshot import build_snapshot

root=Path(sys.argv[1]); root.mkdir(parents=True,exist_ok=True)
engine=create_engine(f"sqlite:///{root/'fixture.sqlite'}")
store=GenerationStore(engine,root/'private'); store.upgrade()
owner='p08-parity-owner'; ids=tuple(f'NSE:{i:04d}' for i in range(601))
run=store.create_run(idempotency_key='p08-parity',owner_id=owner,universe_revision_id='p08-parity-universe',session_date=date(2026,1,2),expected_listings=ids,provider_vintages={'fixture':'p08'})
store.transition(run,owner,'INGESTING');store.transition(run,owner,'CALCULATING')
for listing in ids: store.record_member(run,owner,listing,'VALID','SYNTHETIC_FIXTURE')
store.transition(run,owner,'STAGING')
for i,listing in enumerate(ids):
    chart=None
    if i<5:
        # Fractional prices/volumes: integer-only fixtures cannot expose binary64 summation or boundary differences.
        chart=[{'session_date':(date(2026,1,2)-timedelta(days=19-j)).isoformat(),'close':round(100.07+i*0.13+j*0.11,2),'volume':49_000_000+i*7+j} for j in range(20)]
        if i==4:
            chart[-2]['close'],chart[-1]['close']=7,7.35
    raw={'listing_id':listing,'ticker':f'T{i:04d}','sector':None if i%11==0 else 'A' if i%2 else 'B','name':f'Synthetic {i}',
        'last_price':None if i%17==0 else i,'rs_rank':None if i%13==0 else i%100,
        'composite_score':None if i%7==0 else i%5,'trend_template_pass':None if i%3==0 else bool(i%2),
        'vcp_detected':None if i%5==0 else bool(i%2),'chart':chart,'rights_mode':'SYNTHETIC_ONLY'}
    store.stage_payload(run,owner,listing,raw)
store.stage_artifact(run,owner,'p08-fixture.json',b'{}')
store.validate(run,owner); pin=store.publish(run,owner,expected_pointer_version=0)
build_snapshot(store,root/'snapshot',pin)
screen={'version':'P08_AST_V1','root':{'kind':'group','op':'or','children':[
    {'kind':'predicate','field':'trend_template_pass','op':'eq','value':False},
    {'kind':'predicate','field':'return_1_fraction','op':'gte','value':0.05}]},
    'sort':[{'field':'composite_rank','direction':'asc'},{'field':'ticker','direction':'asc'}],
    'columns':['ticker','composite_score','composite_rank','avg_turnover_20','return_1_fraction'],
    'limit':10000,'rank_scope':'SECTOR'}
value={'screen':screen,'api':evaluate(store,pin.scan_run_id,pin.manifest_digest,screen),'leaderboard':leaderboard(store,Query(),limit=1000)}
(root/'comparison.json').write_text(json.dumps(value,ensure_ascii=False))
print(json.dumps({'rows':601,'screen_hash':value['api']['data']['rule_hash']}))
engine.dispose()
