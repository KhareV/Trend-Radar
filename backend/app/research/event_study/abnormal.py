"""P17 total-return event windows. Input estimation and archive-realized labels stay separate."""
from __future__ import annotations
import math
from datetime import date
from app.research import asof
from app.research.archive_contracts import parse_instant
from app.research.event_study.contracts import StudySpec, coerce_spec, EventCandidate


def ols(y, x):
    """OLS with intercept; zero benchmark variance is unsupported, never beta=0."""
    if len(y)!=len(x) or len(x)<3 or any(not math.isfinite(v) for v in [*y,*x]):
        return None
    n=len(x); mx=sum(x)/n; my=sum(y)/n
    xx=sum((v-mx)**2 for v in x)
    if xx<=1e-20:return None
    beta=sum((a-mx)*(b-my) for a,b in zip(x,y))/xx
    alpha=my-beta*mx
    residuals=[b-alpha-beta*a for a,b in zip(x,y)]
    sse=sum(v*v for v in residuals); tss=sum((v-my)**2 for v in y)
    return {'alpha':alpha,'beta':beta,'n':n,'residual_variance':sse/(n-2),'r_squared':None if tss<=1e-20 else 1-sse/tss,'benchmark_variance':xx/(n-1)}


def total_return(previous, current, actions=(), *, intraday=False):
    """P16 convention: cash dividends per pre-action share, split/bonus terms are share multipliers."""
    if previous is None or current is None or previous<=0 or current<=0:return None
    shares=1.0; cash=0.0
    for a in actions:
        kind=a['action_type'] if isinstance(a,dict) else a.action_type
        if kind in ('RIGHTS','MERGER'):return None
        if not intraday and kind in ('SPLIT','BONUS','DIVIDEND'):
            terms=float(a['terms'] if isinstance(a,dict) else a.terms)   # a SYMBOL change has textual terms and no price effect
            if kind=='DIVIDEND':cash+=terms
            else:shares*=terms
    return (current*shares+cash)/previous-1


def _actions(data, listing, sessions, cutoff):
    rows=[]
    for r in data.view.grouped('CORPORATE_ACTIONS','instrument_id').get(listing['instrument_id'],()):
        if r['available_at'] is None:
            if sessions[0].date<=r['effective_date']<=sessions[-1].date or sessions[0].date<=r['ex_date']<=sessions[-1].date:
                return None
            continue
        if parse_instant(r['available_at'])<=cutoff:rows.append(r)
    corrected={r.get('correction_of') for r in rows if r.get('correction_of')}
    rows=[r for r in rows if r['revision_id'] not in corrected]
    if any(r['action_type'] in ('SPLIT','BONUS') and r['effective_date']!=r['ex_date'] for r in rows):return None
    # An action whose ex-date falls inside the window but on no actual session cannot be applied; leaving it out would let a raw price drop pose as an abnormal return.
    session_dates={x.date for x in sessions}
    if any(r['action_type']!='SYMBOL' and sessions[0].date<=r['ex_date']<=sessions[-1].date and r['ex_date'] not in session_dates for r in rows):return None
    return rows


def _series(data, listing, sessions, cutoff, benchmark_id=None):
    kind='BENCHMARK_BARS' if benchmark_id else 'PRICE_BARS'
    key=benchmark_id or listing['listing_id']
    inst=data.reg_archive.instruments.get(listing['instrument_id']) if data.reg_archive else None
    lst=data.reg_archive.listings.get(listing['listing_id']) if data.reg_archive else None
    series=asof.as_known_series(data.view,kind,key,None if benchmark_id else listing['instrument_id'],cutoff,data._records(sessions),adjust=False,currency=inst.currency if inst else None,exchange=lst.exchange if lst else None)
    bars={b.session_date.isoformat():b for b in series.get('bars',[])}
    return bars,series


def evaluate_event(data,event,config,spec):
    spec=coerce_spec(spec)
    config=EventCandidate.model_validate(config) if isinstance(config,dict) else config
    method=config.method; info=parse_instant(event['information_at']); idx=event['event_index']; listing=event['listing']
    out={'event_id':event['event_id'],'issuer_id':event['issuer_id'],'listing_id':event['listing_id'],'cluster_key':event.get('cluster_key'),'method':method,'state':'UNAVAILABLE','car':None,'post_window_return':None,'rows':[],'coverage':{'expected':config.event_end-config.event_start+1,'available':0},'estimation':None,'exclusions':[], 'input_cutoff':event['information_at'],'outcome_cutoff':data.archive_at.isoformat(),'convention':spec.convention,'benchmark_return_basis':'RAW_INDEX_PRICE_RETURN_NO_UNDECLARED_DISTRIBUTIONS','return_basis':'RAW_RECONSTRUCTED_TOTAL_RETURN_DIVIDENDS_PRE_ACTION_SHARES','delisting_recovery_fraction':0.0}
    if data.rights_revoked():out['exclusions']=['RIGHTS_REVOKED'];return out
    shift=1 if spec.convention=='NEXT_CLOSE' else 0
    if idx+config.event_start+shift<1 or idx+config.event_end+shift>=len(data.sessions):
        out['exclusions']=['EVENT_WINDOW_OUTSIDE_ARCHIVE'];return out
    benchmark_id=spec.benchmark_id
    if method=='SECTOR_ADJUSTED':
        mappings=[r for r in data.view.get('PIT_SECTOR_MEMBERSHIP') if r['issuer_id']==event['issuer_id'] and parse_instant(r['known_at'])<=info and r['valid_from']<=event['first_eligible_session'] and (r['valid_to'] is None or r['valid_to']>event['first_eligible_session']) and (not spec.sector_benchmark_id or r['benchmark_id']==spec.sector_benchmark_id)]
        if len({(r['sector_id'],r['benchmark_id']) for r in mappings})!=1:
            out['exclusions']=['SECTOR_UNAVAILABLE'];return out
        benchmark_id=mappings[0]['benchmark_id']
        prior=asof.trading_sessions(data.view,info)[-2:]
        known=asof.as_known_series(data.view,'BENCHMARK_BARS',benchmark_id,None,info,prior,adjust=False)
        if len(prior)<2 or known['state']!='AVAILABLE' or known['missing_sessions']:
            out['exclusions']=['SECTOR_BENCHMARK_NOT_KNOWN_AT_INFORMATION_TIME'];return out
    alpha,beta=0.0,1.0
    if method=='MARKET_MODEL':
        # End before BOTH event-window start and information cutoff, separated by preregistered gap.
        eligible=[i for i,s in enumerate(data.sessions) if s.close_utc<info and i<idx+config.event_start-spec.estimation_gap]
        eligible=eligible[-(spec.estimation_sessions+1):]
        if len(eligible)<spec.minimum_estimation+1:
            out['exclusions']=['INSUFFICIENT_ESTIMATION_HISTORY'];return out
        ss=[data.sessions[i] for i in eligible]
        calendar=asof.resolved_sessions(data.view,info)
        if any(sess.date not in calendar or calendar[sess.date]['kind']=='CLOSED' or parse_instant(calendar[sess.date]['open_at_utc'])!=sess.open_utc or parse_instant(calendar[sess.date]['close_at_utc'])!=sess.close_utc for sess in ss):
            out['exclusions']=['ESTIMATION_CALENDAR_NOT_KNOWN_AT_INFORMATION_TIME'];return out
        stock,stock_state=_series(data,listing,ss,info)
        bench,bench_state=_series(data,listing,ss,info,benchmark_id)
        acts=_actions(data,listing,ss,info)
        if acts is None:
            out['exclusions']=['UNKNOWN_OR_UNSUPPORTED_ESTIMATION_ACTION'];return out
        y=[];x=[];gaps=[]
        for a,b in zip(ss,ss[1:]):
            pa,pb=stock.get(a.date),stock.get(b.date); ba,bb=bench.get(a.date),bench.get(b.date)
            if pa is None or pb is None or ba is None or bb is None:
                gaps.append(b.date);continue
            action=[r for r in acts if (r['ex_date'] if r['action_type']=='DIVIDEND' else r['effective_date'])==b.date]
            sr=total_return(pa.close,pb.close,action);br=total_return(ba.close,bb.close)
            if sr is None or br is None:gaps.append(b.date);continue
            y.append(sr);x.append(br)
        fit=ols(y,x) if len(y)>=spec.minimum_estimation else None
        out['estimation']={'start':ss[0].date,'end':ss[-1].date,'n':len(y),'missing_sessions':gaps,'stock_revisions':stock_state.get('revisions',[]),'benchmark_revisions':bench_state.get('revisions',[]),'state':'AVAILABLE' if fit else 'UNSUPPORTED','fit':fit}
        if fit is None:
            out['exclusions']=['ZERO_BENCHMARK_VARIANCE_OR_INSUFFICIENT_ESTIMATION'];return out
        alpha,beta=fit['alpha'],fit['beta']
    first=idx+config.event_start+shift-1;last=idx+config.event_end+shift
    ss=data.sessions[first:last+1]
    data._guard(ss)
    stock,stock_state=_series(data,listing,ss,data.archive_at)
    bench,bench_state=_series(data,listing,ss,data.archive_at,benchmark_id)
    acts=_actions(data,listing,ss,data.archive_at)
    if acts is None:
        out['exclusions']=['UNKNOWN_OR_UNSUPPORTED_OUTCOME_ACTION'];return out
    from app.research.lab.contracts import LabError
    try:
        gone=data.delist_date(listing['listing_id'])
    except LabError as exc:
        out['exclusions']=[exc.code];return out
    running=0.0; complete=True
    for offset in range(config.event_start,config.event_end+1):
        j=idx+offset+shift
        current=data.sessions[j];previous=data.sessions[j-1]
        p,c=stock.get(previous.date),stock.get(current.date); bp,bc=bench.get(previous.date),bench.get(current.date)
        intraday=False  # daily descriptive response includes announcement overnight gap; never an execution return
        action=[r for r in acts if (r['ex_date'] if r['action_type']=='DIVIDEND' else r['effective_date'])==current.date]
        sr=total_return(c.open if intraday and c else p.close if p else None,c.close if c else None,action,intraday=intraday)
        br=total_return(bc.open if intraday and bc else bp.close if bp else None,bc.close if bc else None)
        reason=None
        if gone is not None and previous.date<gone<=current.date and p is not None:
            sr=-1.0;reason='EXPLICIT_DELISTING_ZERO_RECOVERY'
        elif gone is not None and current.date>=gone:
            sr=None;reason='RETURN_UNDEFINED_AFTER_DELISTING'
        if sr is None or br is None:
            complete=False;running=None
            reason=reason or ('BENCHMARK_SESSION_MISSING' if br is None else 'STOCK_SESSION_OR_ACTION_MISSING')
            ar=None
        else:
            ar=sr-(alpha+beta*br)
            if running is not None:running+=ar
            out['coverage']['available']+=1
        out['rows'].append({'offset':offset,'session_date':current.date,'stock_return':sr,'benchmark_return':br,'expected_return':None if br is None else alpha+beta*br,'abnormal_return':ar,'car':running,'state':'AVAILABLE' if ar is not None else 'UNDEFINED','reason':reason})
    out['state']='AVAILABLE' if complete else 'PARTIAL'
    out['car']=running if complete else None
    post=[r['stock_return'] for r in out['rows'] if r['offset']>=0]
    out['post_window_return']=math.prod(1+r for r in post)-1 if post and all(r is not None for r in post) else None
    out['coverage']['fraction']=out['coverage']['available']/out['coverage']['expected']
    out['coverage']['stock_revisions']=stock_state.get('revisions',[])
    out['coverage']['benchmark_revisions']=bench_state.get('revisions',[])
    out['estimation_method']={'alpha':alpha,'beta':beta,'benchmark_id':benchmark_id}
    if not complete:out['exclusions']=['STRICT_WINDOW_INCOMPLETE_NO_CAR']
    return out
