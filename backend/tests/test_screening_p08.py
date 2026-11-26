"""P08 bounded AST, truth logic and pinned fixture API acceptance."""
from copy import deepcopy
from datetime import date, timedelta
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update
from app.main import app
from app.scans.generations import artifacts
from app.screening.evaluator import evaluate, evaluate_array, matches
from app.screening.validator import validate, rule_hash
from app.serving.service import ServingError
from tests.test_serving_p05 import fixture_store, publish


def pred(field='listing_id', op='is_valid', **value):
    return {'kind':'predicate','field':field,'op':op,**value}


def screen(root=None, **values):
    return {'version':'P08_AST_V1','root':root or pred(),**values}


def row(listing='NSE:1', **values):
    return {'listing_id':listing,'ticker':listing,'sector':'A','name':None,'last_price':1,
        'rs_rank':50,'composite_score':10,'trend_template_pass':None,'vcp_detected':False,
        'chart':None,'rights_mode':'SYNTHETIC_ONLY',**values}


@pytest.mark.parametrize('size',[0,500,601])
def test_complete_universe_without_hidden_cap(fixture_store,size):
    pin=publish(fixture_store,size,f'p08-{size}')
    data=evaluate(fixture_store,pin.scan_run_id,pin.manifest_digest,screen())['data']
    assert data['eligible']==data['total']==len(data['items'])==size
    assert data['unknown']==data['excluded']==0
    limited=evaluate(fixture_store,pin.scan_run_id,pin.manifest_digest,screen(limit=1))['data']
    assert limited['total']==size and len(limited['items'])==min(1,size)


@pytest.mark.parametrize('root,expected',[
    (pred('trend_template_pass','eq',value=False),None),
    ({'kind':'group','op':'not','children':[pred('trend_template_pass','eq',value=False)]},None),
    ({'kind':'group','op':'and','children':[pred('trend_template_pass','eq',value=False),pred('vcp_detected','eq',value=True)]},False),
    ({'kind':'group','op':'or','children':[pred('trend_template_pass','eq',value=False),pred('vcp_detected','eq',value=False)]},True),
    (pred('trend_template_pass','is_missing'),True), (pred('trend_template_pass','is_valid'),False),
])
def test_strict_three_valued_logic(root,expected):
    assert matches(root,row()) is expected


def test_counts_sort_ties_and_nulls():
    rows=[row('Z',composite_score=None),row('B'),row('A'),row('C',composite_score=5)]
    data=evaluate_array(rows,screen(), '2026-01-02')
    assert [r['item']['listing_id'] for r in data['items']]==['A','B','C','Z']
    data=evaluate_array(rows,screen(pred('composite_score','gte',value=10)), '2026-01-02')
    assert (data['total'],data['excluded'],data['unknown'])==(2,1,1)
    data=evaluate_array(rows,screen(sort=[{'field':'composite_score','direction':'asc'}]),'2026-01-02')
    assert [r['item']['listing_id'] for r in data['items']]==['C','A','B','Z']


def test_rank_precedes_filter_and_uses_exact_labels():
    rows=[row('A',composite_score=20),row('B'),row('C'),row('D',sector='a',composite_score=30),row('E',sector=None,composite_score=40)]
    data=evaluate_array(rows,screen(pred('sector','eq',value='A')),'2026-01-02')
    assert [r['values']['composite_rank'] for r in data['items']]==[3,4,4]
    data=evaluate_array(rows,screen(rank_scope='SECTOR'),'2026-01-02')
    assert {r['item']['listing_id']:r['values']['composite_rank'] for r in data['items']}=={'A':1,'B':2,'C':2,'D':1,'E':None}
    assert data['rank_basis']=='RAW_P05_SECTOR_LABEL_UNVERIFIED'


def test_turnover_observed_bars_missing_current_and_negative():
    bars=[{'session_date':(date(2026,1,2)-timedelta(days=19-i)).isoformat(),'close':2,'volume':10} for i in range(20)]
    def value(chart,session='2026-01-02'):
        return evaluate_array([row(chart=chart)],screen(),session)['items'][0]['values']['avg_turnover_20']
    assert value(bars)==20
    assert value(bars[:-1]) is None
    bad=deepcopy(bars);bad[-1]['volume']=-1
    assert value(bad) is None
    bad=deepcopy(bars);bad[-1]['close']=None
    assert value(bad) is None
    assert value(bars,'2026-01-03') is None


@pytest.mark.parametrize('mutation',[
    lambda s:s.update(limit=0),lambda s:s.update(limit=True),lambda s:s.update(limit=10001),
    lambda s:s.update(columns=['last_price','last_price']),
    lambda s:s.update(sort=[{'field':'x; DROP TABLE rows;--','direction':'asc'}]),
    lambda s:s.update(root=pred('last_price','eq',value=float('nan'))),
    lambda s:s.update(root=pred('last_price','eq',value=True)),
    lambda s:s.update(root=pred('last_price','between',value=[5,1])),
    lambda s:s.update(root=pred('last_price','is_valid',value=None)),
    lambda s:s.update(root=pred('last_price','eq',value=2,unit='USD/share')),
    lambda s:s.update(root=pred('sector','gte',value='A')),
    lambda s:s.update(root={'kind':'group','op':'not','children':[pred(),pred()]}),
    lambda s:s.update(root=pred('ticker','in',value=['x']*101)),
    lambda s:s.update(root=pred('ticker','eq',value='x'*257)),
])
def test_malformed_allowlist_and_bounds(mutation):
    value=screen();mutation(value)
    with pytest.raises(ServingError):
        validate(value)


def test_canonical_defaults_units_depth_and_budget():
    a,_=validate(screen(pred('last_price','eq',value=1.0)))
    b,_=validate(screen(pred('last_price','eq',value=1)))
    assert rule_hash(a)==rule_hash(b)
    validate(screen(pred('last_price','gte',value=1,unit='INR/share')))
    root=pred()
    for _ in range(8):
        root={'kind':'group','op':'not','children':[root]}
    with pytest.raises(ServingError,match='SCREEN_LIMIT_EXCEEDED'):
        validate(screen(root))
    with pytest.raises(ServingError,match='SCREEN_LIMIT_EXCEEDED'):
        evaluate_array([row()]*10001,screen(),'2026-01-02')


def test_pin_churn_and_integrity(fixture_store):
    pin=publish(fixture_store,601,'original')
    publish(fixture_store,2,'replacement')
    result=evaluate(fixture_store,pin.scan_run_id,pin.manifest_digest,screen())
    assert result['scan_run_id']==pin.scan_run_id and result['data']['total']==601
    with pytest.raises(ServingError,match='GENERATION_INTEGRITY_FAILED'):
        evaluate(fixture_store,pin.scan_run_id,'0'*64,screen())


def test_late_rights_recheck(fixture_store,monkeypatch):
    import app.screening.evaluator as module
    pin=publish(fixture_store,2,'rights')
    original=module.evaluate_array
    def revoked(*args):
        data=original(*args)
        with fixture_store.engine.begin() as conn:
            conn.execute(update(artifacts).where(artifacts.c.scan_run_id==pin.scan_run_id).values(rights_class='UNKNOWN'))
        return data
    monkeypatch.setattr(module,'evaluate_array',revoked)
    # A rights revocation is not an integrity failure: it must be a 403 so the
    # client revokes cached data instead of falling back to it.
    with pytest.raises(ServingError,match='RIGHTS_BLOCKED') as caught:
        evaluate(fixture_store,pin.scan_run_id,pin.manifest_digest,screen())
    assert caught.value.status==403


def test_api_typed_errors_size_nan_and_default_deny(fixture_store,monkeypatch, tmp_path):
    client=ops_client(app, tmp_path, monkeypatch)
    pin=publish(fixture_store,2,'api')
    body={'scan_run_id':pin.scan_run_id,'manifest_sha256':pin.manifest_digest,'screen':screen()}
    result=client.post('/api/v2/screening/evaluate',json=body)
    assert result.status_code==200,result.text
    assert result.json()['data']['total']==2
    bad=deepcopy(body);bad['manifest_sha256']='invalid'
    invalid_pin=client.post('/api/v2/screening/evaluate',json=bad)
    assert invalid_pin.status_code==422
    assert invalid_pin.json()['detail']['code']=='INVALID_SCREEN'
    assert client.post('/api/v2/screening/evaluate',content='{"screen":NaN}',headers={'Content-Type':'application/json'}).status_code==422
    assert client.post('/api/v2/screening/evaluate',content='x'*(32768+4096+1)).json()['detail']['code']=='SCREEN_LIMIT_EXCEEDED'
    monkeypatch.delenv('TR_SERVING_FIXTURE_MODE')
    assert client.post('/api/v2/screening/evaluate',json=body).status_code==403
    schema=app.openapi()['paths']['/api/v2/screening/evaluate']['post']
    assert {'403','404','422','503'}<=schema['responses'].keys()


def test_ecmascript_canonical_numeric_spellings_and_oversize_integer():
    from app.screening.validator import canonical
    assert canonical([1e-7,1e-6,1e20,1e21,-0.0,1.25]) == '[1e-7,0.000001,100000000000000000000,1e+21,0,1.25]'
    with pytest.raises(ServingError):
        validate(screen(pred('last_price','eq',value=10**1000)))


def test_turnover_duplicate_observation_is_missing():
    bars=[{'session_date':'2026-01-02','close':2,'volume':10} for _ in range(20)]
    data=evaluate_array([row(chart=bars)],screen(),'2026-01-02')
    assert data['items'][0]['values']['avg_turnover_20'] is None


def test_valid_zero_false_and_inclusive_between():
    rows=[row(last_price=0,trend_template_pass=False)]
    root={'kind':'group','op':'and','children':[pred('last_price','between',value=[0,0]),pred('trend_template_pass','eq',value=False)]}
    data=evaluate_array(rows,screen(root),'2026-01-02')
    assert data['total']==1 and data['unknown']==0


def test_duplicate_json_key_is_rejected(fixture_store, tmp_path, monkeypatch):
    response=ops_client(app, tmp_path, monkeypatch).post('/api/v2/screening/evaluate',content='{"screen":{},"screen":{}}')
    assert response.status_code==422
    assert response.json()['detail']['code']=='INVALID_SCREEN'


def test_fractional_return_005_means_five_percent_not_five():
    bars=[{'session_date':'2026-01-01','close':100}, {'session_date':'2026-01-02','close':105}]
    rows=[row(chart=bars)]
    data=evaluate_array(rows,screen(pred('return_1_fraction','gte',value=0.05,unit='fraction')),'2026-01-02')
    assert data['total']==1
    assert data['items'][0]['values']['return_1_fraction']==pytest.approx(0.05)
    data=evaluate_array(rows,screen(pred('return_1_fraction','gte',value=5,unit='fraction')),'2026-01-02')
    assert data['total']==0 and data['excluded']==1
    with pytest.raises(ServingError):
        validate(screen(pred('return_1_fraction','gte',value=5,unit='percent')))


@pytest.mark.parametrize('previous,current,operator,bound',[
    (100,105,'eq',0.05), (100,105,'lte',0.05),
    (100,115,'gte',0.15), (100,115,'eq',0.15),
])
def test_fractional_return_exact_boundary(previous,current,operator,bound):
    bars=[{'session_date':'2026-01-01','close':previous},
          {'session_date':'2026-01-02','close':current}]
    data=evaluate_array([row(chart=bars)],screen(pred('return_1_fraction',operator,value=bound)),'2026-01-02')
    assert data['total']==1


@pytest.mark.parametrize('chart,session',[
    (None,'2026-01-02'),
    ([{'session_date':'2026-01-02','close':105}],'2026-01-02'),
    ([{'session_date':'2026-01-01','close':0},{'session_date':'2026-01-02','close':105}],'2026-01-02'),
    ([{'session_date':'2026-01-01','close':None},{'session_date':'2026-01-02','close':105}],'2026-01-02'),
    ([{'session_date':'2026-01-01','close':100},{'session_date':'2026-01-02','close':-1}],'2026-01-02'),
    ([{'session_date':'2026-01-02','close':100},{'session_date':'2026-01-02','close':105}],'2026-01-02'),
    ([{'session_date':'2026-01-01','close':100},{'session_date':'2026-01-02','close':105}],'2026-01-03'),
    ([{'session_date':'2026-01-01','close':1},{'session_date':'2026-01-02','close':1000002}],'2026-01-02'),
])
def test_fractional_return_invalid_evidence_is_unknown(chart,session):
    data=evaluate_array([row(chart=chart)],screen(pred('return_1_fraction','gte',value=0)),session)
    assert data['total']==0 and data['unknown']==1


def test_fractional_return_loss_and_zero_are_valid():
    # A genuine loss is a valid fraction; a zero close is a data fault, not a -100% return.
    bars=[{'session_date':'2026-01-01','close':100},{'session_date':'2026-01-02','close':25}]
    data=evaluate_array([row(chart=bars)],screen(pred('return_1_fraction','eq',value=-0.75)),'2026-01-02')
    assert data['total']==1
    bars[-1]['close']=0
    data=evaluate_array([row(chart=bars)],screen(pred('return_1_fraction','is_missing')),'2026-01-02')
    assert data['total']==1
    bars[-1]['close']=100
    data=evaluate_array([row(chart=bars)],screen(pred('return_1_fraction','eq',value=0)),'2026-01-02')
    assert data['total']==1


def test_numeric_predicates_follow_javascript_binary64_equality():
    # JSON integer spelling can denote a value beyond the safe integer range.
    # Both evaluators must compare its binary64 value, not Python's exact int.
    threshold=1000000000000000100
    dates=[f'2026-01-{day:02d}' for day in range(1,21)]
    bars=[{'session_date':date,'close':float(threshold),'volume':1} for date in dates]
    data=evaluate_array([row(chart=bars)],screen(pred('avg_turnover_20','eq',value=threshold)),'2026-01-20')
    assert data['total']==1
    assert data['items'][0]['values']['avg_turnover_20']==float(threshold)


def test_integer_chart_operands_use_javascript_binary64_before_return_math():
    bars=[{'session_date':'2026-01-01','close':1000000000000000100},
          {'session_date':'2026-01-02','close':1000000000000000200}]
    bars[1]['close']=1100000000000000100
    data=evaluate_array([row(chart=bars)],screen(pred('return_1_fraction','between',value=[0.0999999,0.1000001])),'2026-01-02')
    assert data['total']==1


def test_extreme_integer_chart_product_is_missing_without_overflow():
    dates=[f'2026-01-{day:02d}' for day in range(1,21)]
    bars=[{'session_date':date,'close':10**200,'volume':10**200} for date in dates]
    data=evaluate_array([row(chart=bars)],screen(pred('avg_turnover_20','is_missing')),'2026-01-20')
    assert data['total']==1


def test_text_predicates_use_javascript_length_and_reject_controls():
    for value in ('A\x00B', '🙂'*129):
        with pytest.raises(ServingError,match='INVALID_SCREEN'):
            validate(screen(pred('sector','eq',value=value)))
    assert validate(screen(pred('sector','eq',value='🙂'*128)))[0]['root']['value']=='🙂'*128


def test_turnover_accumulation_is_left_to_right_and_bit_identical_to_the_browser():
    # Python 3.12 sum() is compensated (12.34); ECMAScript's loop is 12.340000000000007.
    bars=[{'session_date':f'2026-01-{day:02d}','close':12.34,'volume':1} for day in range(1,21)]
    value=evaluate_array([row(chart=bars)],screen(),'2026-01-20')['items'][0]['values']['avg_turnover_20']
    assert repr(value)=='12.340000000000007'
    # Realistic two-decimal prices with integer volumes (auditor vector class).
    bars=[{'session_date':f'2026-01-{day:02d}','close':round(100.07+day*0.13,2),'volume':49_000_000+day} for day in range(1,21)]
    total=0.0
    for bar in bars:
        total+=(bar['close']*bar['volume'])/20
    value=evaluate_array([row(chart=bars)],screen(),'2026-01-20')['items'][0]['values']['avg_turnover_20']
    assert value==total


@pytest.mark.parametrize('previous,current',[(7,7.35),(20,21),(1234.56,1296.288),(100,105)])
def test_decimal_five_percent_boundary_is_selected_by_gte_eq_and_lte(previous,current):
    bars=[{'session_date':'2026-01-01','close':previous},{'session_date':'2026-01-02','close':current}]
    for op in ('gte','eq','lte'):
        data=evaluate_array([row(chart=bars)],screen(pred('return_1_fraction',op,value=0.05)),'2026-01-02')
        assert data['total']==1,(previous,current,op)


def test_zero_close_is_missing_for_turnover_and_return():
    bars=[{'session_date':f'2026-01-{day:02d}','close':0,'volume':10} for day in range(1,21)]
    values=evaluate_array([row(chart=bars)],screen(),'2026-01-20')['items'][0]['values']
    assert values['avg_turnover_20'] is None and values['return_1_fraction'] is None


def test_validator_compares_integers_after_binary64_conversion_like_the_browser():
    # 2**53+1 rounds to 2**53; the reversed pair is therefore equal, not reversed.
    validate(screen(pred('avg_turnover_20','between',value=[9007199254740993,9007199254740992])))
    # 10**30+19884624838657 is within binary64 rounding of the 1e30 bound.
    validate(screen(pred('avg_turnover_20','gte',value=1000000000000000019884624838657)))


def test_screen_near_validator_limit_is_accepted_by_the_api(fixture_store, tmp_path, monkeypatch):
    pin=publish(fixture_store,2,'near-limit')
    words=lambda tag,count:[(tag+str(index)).ljust(256,'x') for index in range(count)]
    root={'kind':'group','op':'or','children':[pred('ticker','in',value=words('a',100)),pred('sector','in',value=words('b',25))]}
    request=screen(root)
    from app.screening.validator import canonical
    assert 32000<len(canonical(request).encode())<=32768
    body={'scan_run_id':pin.scan_run_id,'manifest_sha256':pin.manifest_digest,'screen':request}
    assert ops_client(app, tmp_path, monkeypatch).post('/api/v2/screening/evaluate',json=body).status_code==200


def test_artifact_rights_revocation_is_403_before_integrity_and_not_cacheable(fixture_store, tmp_path, monkeypatch):
    pin=publish(fixture_store,2,'artifact-rights')
    body={'scan_run_id':pin.scan_run_id,'manifest_sha256':pin.manifest_digest,'screen':screen()}
    client=ops_client(app, tmp_path, monkeypatch)
    assert client.post('/api/v2/screening/evaluate',json=body).status_code==200
    with fixture_store.engine.begin() as conn:
        conn.execute(update(artifacts).where(artifacts.c.scan_run_id==pin.scan_run_id).values(rights_class='UNKNOWN'))
    for response in (client.post('/api/v2/screening/evaluate',json=body),
                     client.get('/api/v2/serving/leaderboard'),
                     client.get(f'/api/v2/serving/stocks/NSE:0000?scan_run_id={pin.scan_run_id}&manifest_sha256={pin.manifest_digest}')):
        assert response.status_code==403 and response.json()['detail']['code']=='RIGHTS_BLOCKED'


def test_compact_chart_dates_and_future_publication_are_typed_503s(fixture_store, tmp_path, monkeypatch):
    from sqlalchemy import text
    pin=publish(fixture_store,2,'compact-date',chart_session='20260102')
    body={'scan_run_id':pin.scan_run_id,'manifest_sha256':pin.manifest_digest,'screen':screen()}
    response=ops_client(app, tmp_path, monkeypatch).post('/api/v2/screening/evaluate',json=body)
    assert response.status_code==503 and response.json()['detail']['code'] in {'INVALID_GENERATION_PAYLOAD','INVALID_CHART_CHRONOLOGY'}
    pin=publish(fixture_store,2,'future-published')
    with fixture_store.engine.begin() as conn:
        conn.execute(text("UPDATE tr_scan_run SET finished_at='2030-01-01T00:00:00+00:00' WHERE scan_run_id=:r"),{'r':pin.scan_run_id})
    body['scan_run_id'],body['manifest_sha256']=pin.scan_run_id,pin.manifest_digest
    response=ops_client(app, tmp_path, monkeypatch).post('/api/v2/screening/evaluate',json=body)
    assert response.status_code==503 and response.json()['detail']['code']=='GENERATION_INTEGRITY_FAILED'


def test_oversize_integer_in_stored_payload_is_rejected_not_an_overflow():
    from app.serving.query import normalize
    with pytest.raises(ValueError):
        normalize({'listing_id':'NSE:1','rights_mode':'SYNTHETIC_ONLY','last_price':10**400})


def test_revoked_artifact_with_missing_file_is_still_a_rights_denial(fixture_store, tmp_path, monkeypatch):
    pin=publish(fixture_store,2,'rights-before-missing-file')
    with fixture_store.engine.begin() as conn:
        conn.execute(update(artifacts).where(artifacts.c.scan_run_id==pin.scan_run_id).values(rights_class='UNKNOWN'))
    for path in (fixture_store.private_root/pin.scan_run_id).glob('snapshot.json'):
        path.unlink()
    body={'scan_run_id':pin.scan_run_id,'manifest_sha256':pin.manifest_digest,'screen':screen()}
    response=ops_client(app, tmp_path, monkeypatch).post('/api/v2/screening/evaluate',json=body)
    assert response.status_code==403 and response.json()['detail']['code']=='RIGHTS_BLOCKED'


from tests.ops_fixture import ops_client  # Explicit disposable operator capability for actual-main fixtures.
