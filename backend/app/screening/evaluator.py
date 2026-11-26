"""Three-valued pure array evaluation over one complete verified generation."""
from collections import defaultdict
from functools import cmp_to_key
from math import floor, isfinite
from app.screening.validator import FIELDS, LIMITS, REGISTRY, rule_hash, validate
from app.scans.generations import GenerationPin
from app.serving.service import ServingError, envelope, verified


def derived(items, session_date, scope):
    def binary64(value):
        if type(value) not in (int,float):
            return value
        try:
            number=float(value)
        except OverflowError:
            return None
        return number if isfinite(number) else None
    records = []
    for item in items:
        values = {field: (binary64(item.get(field)) if FIELDS[field]['type'] == 'number'
                          else item.get(field))
                  for field in FIELDS}
        bars = (item.get('chart') or [])[-20:]
        turnover = None
        if (len(bars) == 20 and bars[-1]['session_date'] == session_date
                and all(bars[index-1]['session_date'] < bars[index]['session_date'] for index in range(1,20))):
            products=[]
            for bar in bars:
                close, volume = bar.get('close'), bar.get('volume')
                if type(close) not in (int,float) or type(volume) not in (int,float):
                    break
                try:
                    close,volume=float(close),float(volume)
                except OverflowError:
                    break
                if not isfinite(close) or not isfinite(volume) or close <= 0 or volume < 0:
                    break
                product=close*volume
                if not isfinite(product):
                    break
                products.append(product)
            if len(products)==20:
                # Divide before summing to avoid intermediate sum overflow. The
                # explicit left-to-right loop is bit-identical to the browser;
                # Python 3.12's built-in float sum() is compensated and is not.
                value=0.0
                for product in products:
                    value+=product/20
                if isfinite(value):
                    turnover=value
        values['avg_turnover_20']=turnover
        change = None
        recent = bars[-2:]
        if (len(recent) == 2 and recent[-1]['session_date'] == session_date
                and recent[0]['session_date'] < recent[1]['session_date']):
            previous, current = recent[0].get('close'), recent[1].get('close')
            if type(previous) in (int, float) and type(current) in (int, float):
                try:
                    previous, current = float(previous), float(current)
                except OverflowError:
                    previous, current = float('nan'), float('nan')
            if (type(previous) is float and type(current) is float
                    and isfinite(previous) and isfinite(current) and previous > 0 and current > 0):
                candidate = (current - previous) / previous
                if isfinite(candidate) and -1 <= candidate <= 1000000:
                    # Normalize to 12 decimal places with operations that are
                    # bit-identical in ECMAScript so a true 5% (7 -> 7.35)
                    # satisfies a decimal 0.05 threshold in API and browser.
                    change = floor(candidate*1e12+0.5)/1e12
        values['return_1_fraction'] = change
        records.append({'item':item,'values':values})
    for source, target in [('composite_score','composite_rank'),('rs_rank','rs_rank_position')]:
        groups=defaultdict(list)
        for record in records:
            values=record['values']
            sector=values['sector']
            if values[source] is not None and (scope=='UNIVERSE' or sector is not None):
                groups[sector if scope=='SECTOR' else None].append(record)
        for group in groups.values():
            group.sort(key=lambda record: (-record['values'][source],record['values']['listing_id']))
            previous=None
            rank=None
            for index, record in enumerate(group,1):
                value=record['values'][source]
                if index==1 or value!=previous:
                    rank=index
                record['values'][target]=rank
                previous=value
    return records


def matches(node, values):
    if node['kind']=='group':
        results=[matches(child,values) for child in node['children']]
        if node['op']=='not':
            return None if results[0] is None else not results[0]
        if node['op']=='and':
            return False if False in results else (None if None in results else True)
        return True if True in results else (None if None in results else False)
    value=values[node['field']]
    op=node['op']
    if op=='is_missing':
        return value is None
    if op=='is_valid':
        return value is not None
    if value is None:
        return None
    expected=node['value']
    if op=='eq':
        return value==expected
    if op=='in':
        return value in expected
    if op=='gte':
        return value>=expected
    if op=='lte':
        return value<=expected
    return expected[0]<=value<=expected[1]


def evaluate_array(items, screen, session_date):
    screen,nodes=validate(screen)
    if len(items)>LIMITS['universe'] or nodes*len(items)>LIMITS['evaluations'] or sum(len(item.get('chart') or []) for item in items)>LIMITS['chart_bars']:
        raise ServingError('SCREEN_LIMIT_EXCEEDED')
    records=derived(items,session_date,screen['rank_scope'])
    selected=[]
    excluded=unknown=0
    for record in records:
        result=matches(screen['root'],record['values'])
        if result is True:
            selected.append(record)
        elif result is False:
            excluded+=1
        else:
            unknown+=1
    def compare(a,b):
        for order in screen['sort']:
            x,y=a['values'][order['field']],b['values'][order['field']]
            if x is None or y is None:
                if x is None and y is None:
                    continue
                return 1 if x is None else -1
            comparison=(x>y)-(x<y)
            if comparison:
                return comparison if order['direction']=='asc' else -comparison
        x,y=a['values']['listing_id'],b['values']['listing_id']
        return (x>y)-(x<y)
    selected.sort(key=cmp_to_key(compare))
    return {'screen_version':screen['version'],'rule_hash':rule_hash(screen),
        'items':selected[:screen['limit']],'total':len(selected),'eligible':len(items),
        'excluded':excluded,'unknown':unknown,'columns':screen['columns'],'sort':screen['sort'],
        'limit':screen['limit'],'rank_scope':screen['rank_scope'],
        'rank_basis':REGISTRY['rank_basis'][screen['rank_scope']],'field_registry_version':REGISTRY['version']}


def evaluate(store, scan_run_id, manifest_sha256, screen):
    screen,_=validate(screen)
    pin=GenerationPin(0,scan_run_id,manifest_sha256)
    manifest,items,published=verified(store,pin)
    data=evaluate_array(items,screen,manifest['session_date'])
    # Revalidate the pinned evidence and rights immediately before release.
    verified(store,pin)
    return envelope(pin,manifest,published,data)
