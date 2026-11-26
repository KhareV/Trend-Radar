"""Conservative event clocks, exact PIT identities and connected dependence clusters."""
from __future__ import annotations
from datetime import date
from app.research import asof, replay
from app.research.archive_contracts import parse_instant, iso_instant, digest_json
from app.research.event_study.contracts import StudySpec, coerce_spec, LIMITATIONS


def live_at(row, at):
    return row['status']=='ACTIVE' or (row.get('status_at') is not None and parse_instant(row['status_at'])>at)


def cohort(data, spec):
    spec=coerce_spec(spec)
    from app.research.event_study.contracts import diagnostic_window
    window_start,window_end=diagnostic_window(spec)
    rows, excluded = [], []
    gaps=replay._gaps(data.view, replay.REQUIRED_KINDS+('EVENT_EVIDENCE', 'CORPORATE_ACTIONS'))
    if not data.view.get('EVENT_EVIDENCE'):
        gaps.append({'kind':'EVENT_EVIDENCE','reason':data.view.unavailable.get('EVENT_EVIDENCE','NO_DATASET')})
    if len(data.view.get('EVENT_EVIDENCE'))>2000:
        gaps.append({'kind':'EVENT_EVIDENCE','reason':'EVENT_RECORD_LIMIT_EXCEEDED','limit':2000})
    if gaps or data.rights_revoked():
        return {'state':'BLOCKED','blocked':gaps or [{'reason':'RIGHTS_REVOKED'}],'events':[],'exclusions':[],'counts':{'available':0,'eligible':0,'excluded':0},'clusters':[],'limitations':list(LIMITATIONS)}
    # A projection snapshot updates audit history, not event identity. Preserve distinct issuer/type definitions.
    latest={}
    for r in data.view.get('EVENT_EVIDENCE'):
        k=(r['event_id'],r['issuer_id'],r['event_type'])
        if k not in latest or (r['history_known_at'],r['record_key'])>(latest[k]['history_known_at'],latest[k]['record_key']):
            latest[k]=r
    for r in sorted(latest.values(),key=lambda r:(r['known_at'],r['event_id'],r['issuer_id'])):
        def reject(reason):
            excluded.append({'event_id':r['event_id'],'issuer_id':r['issuer_id'],'event_type':r['event_type'],'reason':reason})
        if parse_instant(r['known_at'])>spec.cohort_as_of:
            reject('NOT_KNOWN_AT_COHORT_CUTOFF'); continue
        if r['withheld']:
            reject('EVIDENCE_WITHDRAWN'); continue
        if not live_at(r,spec.cohort_as_of):
            reject('EVENT_'+r['status']); continue
        if not r['published_at'] or (not r['disseminated_at'] and r.get('dissemination_basis')!='VERIFIED_ORIGINAL_PUBLIC_RETRIEVAL') or r['time_state']!='CLEAR' or not r['pit_eligible']:
            reject('TIMESTAMP_UNCERTAIN'); continue
        claims=r['claims']
        if not claims or any(not c['evidence_valid'] for c in claims):
            reject('PRIMARY_EVIDENCE_UNVERIFIED'); continue
        info=max(parse_instant(r[k]) for k in ('published_at','disseminated_at','retrieved_at','first_seen_at','available_at','known_at') if r[k] is not None)
        info=max(info,*[parse_instant(c['first_known_at']) for c in claims])
        if info>spec.cohort_as_of:
            reject('NOT_KNOWN_AT_COHORT_CUTOFF'); continue
        verification='CONTESTED' if any(parse_instant(c['first_known_at'])<=info and live_at(c,info) for claim in claims for c in claim.get('contradictions',[])) else r['verification_state']
        if not r['identity_resolved']:
            reject('P11_IDENTITY_UNRESOLVED'); continue
        if any(not live_at(c,info) for c in claims):
            reject('CLAIM_WITHDRAWN_OR_SUPERSEDED'); continue
        # Information alignment uses ONLY calendar versions documented by the information instant.
        calendar=asof.resolved_sessions(data.view,info)
        future=[rec for _,rec in sorted(calendar.items()) if rec['kind']!='CLOSED' and parse_instant(rec['open_at_utc'] if spec.convention=='NEXT_OPEN' else rec['close_at_utc'])>info]
        if not future:
            reject('FIRST_ELIGIBLE_SESSION_UNAVAILABLE'); continue
        first=future[0]['session_date']
        # Missing intervening weekdays must not move an event to the next known day.
        start=info.astimezone(asof.IST).date()
        if asof.calendar_state(data.view,start,date.fromisoformat(first),info)['weekdays_without_record']:
            reject('CALENDAR_NOT_KNOWN_AT_INFORMATION_TIME'); continue
        try:
            reg=asof.build_registry(data.view,info)
            uni=asof.pit_universe(data.view,spec.universe_id,info,date.fromisoformat(first),reg)
        except (ValueError,KeyError,TypeError):
            reject('IDENTITY_CONFLICT'); continue
        issuer=reg.issuers.get(r['issuer_id'])
        choices=[m for m in uni['listings'] if m['issuer_id']==r['issuer_id'] and reg.listings[m['listing_id']].exchange==spec.listing_exchange]
        if issuer is None or str(issuer.identity_state.value)!='VERIFIED' or len(choices)!=1:
            reject('NO_EXACT_VERIFIED_P15_IDENTITY'); continue
        listing=choices[0]
        lid=listing['listing_id']
        # Tradability is an outcome diagnostic: an actual positive-volume RAW bar, plus ACTIVE PIT listing status.
        possible=[(i,s) for i,s in enumerate(data.sessions) if s.date>=first]
        tradable=None
        for i,s in possible:
            latest_reg=asof.build_registry(data.view,min(s.open_utc,data.archive_at))
            lst=latest_reg.listings.get(lid)
            if not lst or (lst.valid_to is not None and date.fromisoformat(s.date)>=lst.valid_to):
                break
            if lst.market_status.value not in ('ACTIVE','DELISTED') or (lst.market_status.value=='DELISTED' and lst.valid_to is None):
                continue
            bar=data.realized_bars(listing,[s],adjust=False).get(s.date)
            if bar and bar.volume is not None and bar.volume>0:
                tradable=(i,s); break
        if tradable is None:
            reject('NO_TRADABLE_SESSION'); continue
        i,s=tradable
        anchor=calendar.get(s.date)
        if not anchor or anchor['kind']=='CLOSED' or parse_instant(anchor['open_at_utc'])!=s.open_utc or parse_instant(anchor['close_at_utc'])!=s.close_utc or (s.open_utc if spec.convention=='NEXT_OPEN' else s.close_utc)<=info:
            reject('TRADABLE_CALENDAR_NOT_KNOWN_AT_INFORMATION_TIME'); continue
        snapshot=data.snapshot(info)
        technical=snapshot.leaves.get(lid,{}).get('factor:momentum_12_1') if snapshot.state=='OK' else None
        rows.append({'event_id':r['event_id'],'cluster_id':r['cluster_id'],'event_type':r['event_type'],'issuer_id':r['issuer_id'],'listing_id':lid,'listing':listing,'information_at':iso_instant(info),'first_eligible_session':first,'first_tradable_session':s.date,'event_index':i,'technical_value':technical,'technical_state':'AVAILABLE' if technical is not None else 'UNAVAILABLE','verification_state':verification,'source_id':r['source_id'],'primary_evidence':{'document_id':r['document_id'],'document_hash':r['document_hash'],'claims':claims,'published_at':r['published_at'],'disseminated_at':r['disseminated_at'],'retrieved_at':r['retrieved_at'],'first_seen_at':r['first_seen_at'],'available_at':r['available_at'],'source_history_hash':r['source_history_hash'],'taxonomy_version':r['taxonomy_version'],'rule_version':r['rule_version'],'occurred_date':r['occurred_date'],'effective_date':r['effective_date'],'status':r['status'],'status_at':r['status_at'],'supersedes_event_id':r['supersedes_event_id'],'revision_no':r['revision_no'],'dissemination_basis':r.get('dissemination_basis'),'public_time_uncertain':r.get('public_time_uncertain',False)},'confounders':[]})
    # Shared market-model fit data and another event's estimation period create
    # dependence even when outcome windows do not overlap.
    for r in rows:
        spans=[]
        for candidate in spec.parameter_candidates:
            if candidate.method!='MARKET_MODEL':continue
            eligible=[i for i,sess in enumerate(data.sessions) if sess.close_utc<parse_instant(r['information_at']) and i<r['event_index']+candidate.event_start-spec.estimation_gap]
            chosen=eligible[-(spec.estimation_sessions+1):]
            if chosen:spans.append((chosen[0],chosen[-1]))
        r['estimation_window_diagnostic']=[min(x[0] for x in spans),max(x[1] for x in spans)] if spans else None
        r['dependence_event_ids']=[]
    def intersects(a,b):return bool(a and b and max(a[0],b[0])<=min(a[1],b[1]))
    def story(r):return (r['issuer_id'],r['cluster_id'],r['event_type'])
    for i,a in enumerate(rows):
        for b in rows[:i]:
            if story(a)==story(b) or a['event_id']==b['event_id']:continue   # also: participants of ONE canonical multi-issuer event are not confounders of each other   # syndicated copies of ONE story are not confounders of each other (they stay one dependence group via cluster_id)
            aw,bw=a['estimation_window_diagnostic'],b['estimation_window_diagnostic']
            ae=[a['event_index']+window_start,a['event_index']+window_end];be=[b['event_index']+window_start,b['event_index']+window_end]
            kinds=[]
            if intersects(aw,bw):kinds.append('OVERLAPPING_ESTIMATION_WINDOWS')
            if intersects(aw,be) or intersects(bw,ae):kinds.append('ESTIMATION_EVENT_WINDOW_OVERLAP')
            for kind in kinds:
                a['confounders'].append({'kind':kind,'event_ids':[b['event_id']]})
                b['confounders'].append({'kind':kind,'event_ids':[a['event_id']]})
            if kinds:
                a['dependence_event_ids'].append(b['event_id']);b['dependence_event_ids'].append(a['event_id'])
    # Keep all event types for confounder diagnostics BEFORE applying selected type/source filters.
    # Cohort definition first, then the canonical as-known representative of each syndicated story, and only THEN the confounder policy: choosing the representative by
    # a window property (a clean later copy replacing a confounded first report) would select on the design and date the event after the market had already reacted.
    filtered=[]
    for r in rows:
        if r['event_type'] not in spec.event_types or r['verification_state'] not in spec.verification_states or (spec.source_ids and r['source_id'] not in spec.source_ids):
            excluded.append({'event_id':r['event_id'],'reason':'COHORT_FILTER'}); continue
        filtered.append(r)
    dedup={}
    for r in filtered:
        k=(r['issuer_id'],r['cluster_id'],r['event_type'])
        if k not in dedup:
            r['deduplicated_event_ids']=[r['event_id']]; dedup[k]=r
        else:
            dedup[k]['deduplicated_event_ids'].append(r['event_id'])
            excluded.append({'event_id':r['event_id'],'reason':'SYNDICATED_DUPLICATE'})
    selected=[]
    for r in dedup.values():
        same=[o for o in rows if o is not r and (o['cluster_id'],o['event_type'])!=(r['cluster_id'],r['event_type']) and o['issuer_id']==r['issuer_id'] and abs(o['event_index']-r['event_index'])<=max(1,window_end-window_start)]
        if same:
            r['confounders'].append({'kind':'CONCURRENT_CORPORATE_EVENTS','event_ids':sorted({o['event_id'] for o in same})})
        macro=[o for o in rows if o is not r and story(o)!=story(r) and o['event_id']!=r['event_id'] and o['event_type'] in ('MACRO_RELEASE','POLICY','COMMODITY_MOVEMENT') and r['event_index']+window_start<=o['event_index']<=r['event_index']+window_end]
        if macro:
            r['confounders'].append({'kind':'MACRO_OR_SECTOR_SHOCK','event_ids':sorted({o['event_id'] for o in macro})})
        if spec.confounder_policy=='EXCLUDE' and r['confounders']:
            excluded.append({'event_id':r['event_id'],'reason':'CONFOUNDER_POLICY'}); continue
        selected.append(r)
    if len(selected)>1000:
        return {'state':'BLOCKED','blocked':[{'reason':'ELIGIBLE_EVENT_LIMIT_EXCEEDED','limit':1000}],'events':[],'exclusions':excluded,'counts':{'available':len(latest),'eligible':0,'excluded':len(excluded)},'clusters':[],'limitations':list(LIMITATIONS)}
    # Connected components: dependence is transitive through shared issuer, date or overlapping windows.
    parent=list(range(len(selected)))
    def root(i):
        while parent[i]!=i:
            parent[i]=parent[parent[i]]; i=parent[i]
        return i
    for i,a in enumerate(selected):
        for j,b in enumerate(selected[:i]):
            overlap=max(a['event_index']+window_start,b['event_index']+window_start)<=min(a['event_index']+window_end,b['event_index']+window_end)
            if a['issuer_id']==b['issuer_id'] or a['event_id']==b['event_id'] or a['cluster_id']==b['cluster_id'] or overlap or b['event_id'] in a['dependence_event_ids']:
                parent[root(i)]=root(j)
    groups={}
    for i,r in enumerate(selected):
        groups.setdefault(root(i),[]).append(r)
    clusters=[]
    for members in groups.values():
        key=digest_json(sorted((r['event_id'],r['issuer_id']) for r in members))[:24]
        clusters.append({'cluster_key':key,'event_ids':sorted({r['event_id'] for r in members}),'observations':[{'event_id':r['event_id'],'issuer_id':r['issuer_id'],'listing_id':r['listing_id']} for r in members],'n':len(members)})
        for r in members:r['cluster_key']=key
    return {'state':'AVAILABLE' if selected else 'EMPTY','blocked':[],'events':selected,'exclusions':excluded,'counts':{'available':len(latest),'eligible':len(selected),'excluded':len(excluded),'independent_clusters':len(clusters)},'clusters':clusters,'diagnostic_window':[window_start,window_end],'confounder_coverage':{'issuer_linked_archived_events':'CHECKED','unlinked_macro_events':'UNAVAILABLE','sector_shocks':'UNAVAILABLE','volatility_regime':'NOT_ESTIMATED','concentrated_dates':len({r['first_tradable_session'] for r in selected})},'limitations':list(LIMITATIONS)+['Macro/sector shocks without a verified archived issuer link and volatility regimes are unavailable; confounder coverage is incomplete.']}
