"""Deterministic diagnostics, never causal attribution or a significance test."""
from datetime import date
import statistics
from app.research import asof
from app.research.archive_contracts import parse_instant


def annotate(data, cohort, spec):
    if cohort['state']=='BLOCKED':return cohort
    from app.research.event_study.contracts import diagnostic_window
    window_start,window_end=diagnostic_window(spec)
    globals_=[r for r in data.view.get('EVENT_EVIDENCE') if r.get('scope')=='GLOBAL' and not r['withheld'] and r['status']=='ACTIVE' and r['verification_state']=='VERIFIED' and r['time_state']=='CLEAR' and r['pit_eligible'] and r['claims'] and all(c['evidence_valid'] and c['status']=='ACTIVE' for c in r['claims'])]
    memberships=data.view.get('PIT_SECTOR_MEMBERSHIP')
    def sector(e):
        rows=[r for r in memberships if r['issuer_id']==e['issuer_id'] and r['known_at']<=e['information_at'] and r['valid_from']<=e['first_eligible_session'] and (not r['valid_to'] or r['valid_to']>e['first_eligible_session'])]
        ids={r['sector_id'] for r in rows}
        return next(iter(ids)) if len(ids)==1 else None
    for e in cohort['events']:
        info=parse_instant(e['information_at']); nearby=[]
        for r in globals_:
            if not r['published_at'] or not (r['disseminated_at'] or r.get('dissemination_basis')=='VERIFIED_ORIGINAL_PUBLIC_RETRIEVAL'):continue
            known=max(parse_instant(r[k]) for k in ('published_at','disseminated_at','retrieved_at','first_seen_at','available_at','known_at') if r[k])
            if known>spec.cohort_as_of:continue
            cal=asof.resolved_sessions(data.view,known)
            eligible=[d for d,s in sorted(cal.items()) if s['kind']!='CLOSED' and parse_instant(s['open_at_utc'] if spec.convention=='NEXT_OPEN' else s['close_at_utc'])>known]
            if not eligible:continue
            if asof.calendar_state(data.view,known.astimezone(asof.IST).date(),date.fromisoformat(eligible[0]),known)['weekdays_without_record']:continue
            index=next((i for i,s in enumerate(data.sessions) if s.date==eligible[0]),None)
            if index is not None and e['event_index']+window_start<=index<=e['event_index']+window_end:
                nearby.append({'event_id':r['event_id'],'source_id':r['source_id'],'information_at':known.isoformat()})
        if nearby:e['confounders'].append({'kind':'GLOBAL_POLICY_MACRO_OR_COMMODITY_EVENT','events':nearby})
        sec=sector(e)
        same=[o['event_id'] for o in cohort['events'] if o['issuer_id']!=e['issuer_id'] and sec is not None and sector(o)==sec and o['first_tradable_session']==e['first_tradable_session']]
        if same:e['confounders'].append({'kind':'SECTOR_DATE_CONCENTRATION','sector_id':sec,'event_ids':sorted(same)})
        # Uses only genuinely available prior benchmark closes; future outcomes
        # cannot establish the decision-time volatility regime.
        calendar=asof.resolved_sessions(data.view,info)
        records=[r for _,r in sorted(calendar.items()) if r['kind']!='CLOSED' and parse_instant(r['close_at_utc'])<info][-121:]
        calendar_complete=bool(records) and not asof.calendar_state(data.view,date.fromisoformat(records[0]['session_date']),date.fromisoformat(records[-1]['session_date']),info)['weekdays_without_record']
        series=asof.as_known_series(data.view,'BENCHMARK_BARS',spec.benchmark_id,None,info,records,adjust=False)
        bars={b.session_date.isoformat():float(b.close) for b in series.get('bars',[])}
        returns=[bars[b['session_date']]/bars[a['session_date']]-1 for a,b in zip(records,records[1:]) if a['session_date'] in bars and b['session_date'] in bars and bars[a['session_date']]>0]
        diag={'state':'UNAVAILABLE','reason':'REQUIRES_120_COMPLETE_PRIOR_RETURNS'}
        if not calendar_complete:diag={'state':'UNAVAILABLE','reason':'PRIOR_CALENDAR_NOT_DOCUMENTED_AT_INFORMATION_TIME'}
        if calendar_complete and len(returns)==120:
            old=statistics.stdev(returns[:-20]);recent=statistics.stdev(returns[-20:])
            ratio=recent/old if old>1e-12 else None
            diag={'state':'AVAILABLE' if ratio is not None else 'UNAVAILABLE','recent_sessions':20,'prior_sessions':100,'volatility_ratio':ratio,'threshold':2.0}
            if ratio is not None and ratio>2:e['confounders'].append({'kind':'PRIOR_VOLATILITY_REGIME_SHIFT','ratio':ratio,'threshold':2.0})
        e['volatility_diagnostic']=diag
        e['sector_diagnostic']={'state':'AVAILABLE' if sec else 'UNAVAILABLE','sector_id':sec}
    if spec.confounder_policy=='EXCLUDE':
        removed=[e for e in cohort['events'] if e['confounders']]
        cohort['exclusions'] += [{'event_id':e['event_id'],'reason':'CONFOUNDER_POLICY'} for e in removed]
        cohort['events']=[e for e in cohort['events'] if not e['confounders']]
        retained=[]
        for group in cohort['clusters']:
            members=[e for e in cohort['events'] if e['cluster_key']==group['cluster_key']]
            if members:retained.append({**group,'event_ids':sorted({e['event_id'] for e in members}),'observations':[{'event_id':e['event_id'],'issuer_id':e['issuer_id'],'listing_id':e['listing_id']} for e in members],'n':len(members)})
        cohort['clusters']=retained
    cohort['counts'].update(eligible=len(cohort['events']),excluded=len(cohort['exclusions']),independent_clusters=len(cohort['clusters']))
    cohort['state']='AVAILABLE' if cohort['events'] else 'EMPTY'
    cohort['confounder_coverage'].update(unlinked_macro_events='CHECKED' if globals_ else 'NO_AUTHORIZED_RECORDS',sector_shocks='CHECKED_CONCENTRATION_ONLY' if memberships else 'NO_AUTHORIZED_MEMBERSHIP',volatility_regime='PRIOR_120_RETURN_DIAGNOSTIC')
    cohort['limitations']=[x for x in cohort['limitations'] if not x.startswith('Macro/sector shocks')]+['Confounder flags describe observed timing/concentration, not causes. Missing macro or sector coverage cannot establish absence of confounding.']
    return cohort
