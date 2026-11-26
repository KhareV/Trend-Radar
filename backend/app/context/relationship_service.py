"""P13 private fixture reader over existing P01 rights and P10/P11 evidence. Fail closed on changing inputs."""
import json
import re
from datetime import datetime
from zoneinfo import ZoneInfo
from sqlalchemy import select
from app.context import knowledge as K
from app.context import service as context
from app.context.relationships import RelationshipStore, EdgeInput, edge, observation, CANONICAL_SECTORS, SECTOR_ALIASES
from app.context.macro_series import SERIES, CATALOG, ObservationInput
from app.context.transmission import traverse
from app.serving.service import ServingError
from app.context.sources import source_by_id, decide, META, TEXT
from app.context.quarantine import check_url
from app.context.store import parse_iso
from app.finance import service as finance
from app.data.rights import Decision, Operation

LIMITATIONS = ['Synthetic fixtures only; real sources and public distribution are blocked.',
    'Sector hypotheses never establish company-specific exposure or issuer sensitivity.',
    'All effects, forecasts and materiality are UNESTIMATED; no score or legacy_v1 weight is changed.',
    'Traversal is undirected for discovery; each relationship retains its stated from/to direction.',
    'No alias or company-name matching; use exact entity IDs. No correlation creates a supplier/customer edge.',
    'Macro observations retain their source period and benchmark session; no holiday forward-fill or FX conversion.',
    'A withheld latest correction suppresses older vintages rather than silently resurrecting obsolete values.',
    'Revoked or retracted sources are withheld for every cutoff, including replays before the revocation: current rights govern historical access.',
    'Benchmark sessions follow a previous-weekday rule refined only by exchange-closed dates that evidence has established; a weekday holiday declared as an aligned session may not be detectable.',
    'Only a single sourced relationship is source-confirmed; a chain of sourced edges is composed from facts and is not itself stated by any source.']

EXCHANGE_ZONE = ZoneInfo('Asia/Kolkata')


def resolve_alias(entity_id):
    """Canonical IDs only. A known alias resolves iff it names exactly one canonical sector; an overlapping alias abstains."""
    if not entity_id.startswith('sector:'):
        return entity_id, None
    name = entity_id[7:]
    if name in CANONICAL_SECTORS:
        return entity_id, None
    if name.upper() in CANONICAL_SECTORS:
        return f'sector:{name.upper()}', entity_id
    owners = sorted(canonical for canonical, aliases in SECTOR_ALIASES.items() if name.upper() in aliases)
    if len(owners) > 1:
        raise RelationshipError('AMBIGUOUS_SECTOR_ALIAS')
    return (f'sector:{owners[0]}', entity_id) if owners else (entity_id, None)


class RelationshipError(ValueError):
    def __init__(self, code, status=422):
        self.code, self.status = code, status
        super().__init__(code)

def configured():
    docs, knowledge, blobs = finance.configured()
    store = RelationshipStore(docs.engine)
    try:
        store.require_active()
    except RuntimeError:
        raise RelationshipError('RELATIONSHIPS_NOT_ACTIVE', 503) from None
    return docs, knowledge, blobs, store

def access_at(docs, blobs, current):
    return finance.EvidenceAccess(docs, blobs, finance.registry_provider(), current)

def historical_ok(access, doc_id, historical):
    row = access.context.get(doc_id)
    source = source_by_id(row['source_id']) if row else None
    return bool(source and (not historical or decide(access.registry, source, Operation.HISTORICAL_RESEARCH, META, access.at).decision is Decision.ALLOW))

def source_current(doc, at):
    # Original immutable vintage remains usable before a correction became known.
    return doc and doc.row['state'] not in ('REVOKED', 'RETRACTED') and not (
        doc.row['state'] == 'SUPERSEDED' and parse_iso(doc.row.get('superseded_at')) is not None and parse_iso(doc.row['superseded_at']) <= at)

def safe_url(row):
    source = source_by_id(row['source_id'])
    url = row.get('source_url')
    problems = check_url(url, source.allowed_hosts, lambda host: []) if source and url else ['NO_URL']
    return url if set(problems) <= {'URL_UNRESOLVABLE'} else None

def load_claims(knowledge, claim_ids, at):
    """Claim rows plus the IDs contradicted by a live P11 claim, in a bounded number of queries (not one connection per claim)."""
    ids = sorted(set(claim_ids))
    rows, contested = {}, set()
    def live(row):
        return bool(row) and not row['withheld_at'] and parse_iso(row['first_known_at']) <= at and (row['status'] == 'ACTIVE' or (parse_iso(row['status_at']) or at) > at)
    with knowledge.engine.connect() as conn:
        for i in range(0, len(ids), 400):
            chunk = ids[i:i + 400]
            rows.update({r['claim_id']: dict(r) for r in conn.execute(select(K.claim).where(K.claim.c.claim_id.in_(chunk))).mappings()})
            links = conn.execute(select(K.claim_link).where(K.claim_link.c.link_type == 'CONTRADICTS', (K.claim_link.c.claim_id.in_(chunk)) | (K.claim_link.c.other_claim_id.in_(chunk)))).mappings().all()
            involved = {l['claim_id'] for l in links} | {l['other_claim_id'] for l in links}
            known = {r['claim_id']: r for r in conn.execute(select(K.claim).where(K.claim.c.claim_id.in_(sorted(involved)))).mappings()} if involved else {}
            for l in links:                                              # a contradiction is symmetric: each LIVE side contests the other
                for mine, theirs in ((l['claim_id'], l['other_claim_id']), (l['other_claim_id'], l['claim_id'])):
                    if mine in chunk and live(known.get(theirs)):
                        contested.add(mine)
    return rows, contested

def resolved_at(doc, moment, issuers):
    history = [entry for entry in json.loads(doc.row['links_history_json']) if parse_iso(entry['at']) <= moment]
    if not history:
        return False
    links = max(history, key=lambda entry: parse_iso(entry['at']))['links']
    return issuers <= {link.get('issuer_id') for link in links if link['resolution'] == 'RESOLVED'}

PEER_TYPES = ('SUPPLIER', 'CUSTOMER')
ISSUER_ORIGINATED = frozenset({'SUPPLIER', 'CUSTOMER', 'COMPETITOR', 'COMMODITY_OUTPUT', 'GEOGRAPHIC_SALES', 'SECTOR_CLASSIFICATION', 'REGULATORY_ADJACENCY'})
NEGATION = re.compile(r"\b(?:not|no|none|nothing|never|neither|nor|cannot|hardly|denied|denies|deny|disputed|dispute|refuted|rejected|incorrect|invalid|retracted|revoked|rescinded|terminated|"
                      r"cancelled|canceled|ceased|ended|discontinued|expired|former|withdrawn|false|untrue|alleged|allegedly|purportedly|supposedly|reportedly|rumou?red|unconfirmed|unverified|without|non-existent)\b|(?<=n)'t\b|\bno\s+longer\b", re.I)
# Modal, future, conditional and hedged wording does not state a present, confirmed fact either (a stricter, structured polarity field on the claim is the real fix: R-P13).
HEDGE = re.compile(r"\b(?:will|would|shall|planned|planning|plans?|proposed|proposal|expected|anticipated|intends?|intended|if|unless|until|formerly|lapsed|myth|erroneous|erroneously|mistaken|may|might|could|pending|prospective|potential|subject to)\b", re.I)
WARNED = re.compile(r"\b(?:false|untrue|incorrect|retracted|disputed|denied|myth|erroneous|rumou?r|hoax)\b", re.I)


def claim_evidence(knowledge, access, candidate, at, historical, loaded=None):
    """(passages, links, clocks, contested) when EVERY cited claim authorises the edge now, else None."""
    rows, contested_ids = loaded or load_claims(knowledge, candidate.source_claim_ids, at)
    passages, links, clocks, contested = [], [], [], False
    for claim_id in candidate.source_claim_ids:
        row = rows.get(claim_id)
        if not row or row['withheld_at'] or parse_iso(row['first_known_at']) > at:
            return None
        status_at = parse_iso(row['status_at'])
        if row['status'] != 'ACTIVE' and (status_at is None or status_at <= at):
            return None
        if row['verification_state'] not in ('CONFIRMED_FILING_FACT', 'CONTESTED') or row['relation'] != candidate.type:
            return None
        if candidate.verification_state == 'CONFIRMED_FILING_FACT' and row['verification_state'] != 'CONFIRMED_FILING_FACT':
            return None                                                                      # an edge cannot claim more certainty than its source
        issuer_entities = {e[7:] for e in (candidate.from_entity, candidate.to_entity) if e.startswith('issuer:')}
        if row['subject'] not in issuer_entities:
            return None
        subject_entity = f"issuer:{row['subject']}"
        if candidate.from_entity.startswith('issuer:') and candidate.to_entity.startswith('issuer:') and candidate.from_entity != subject_entity:
            return None
        other = candidate.to_entity if candidate.from_entity == subject_entity else candidate.from_entity
        if row['object'] != other:
            return None
        # Direction: a supplier/customer statement runs from its subject; a macro or sector channel runs INTO the issuer that is exposed to it.
        # Peer and issuer-originated facts (what it supplies, produces, sells where, how it is classified) run FROM the subject; exposures to a macro or sector channel run INTO it.
        if candidate.type in ISSUER_ORIGINATED and candidate.from_entity != subject_entity:
            return None
        if candidate.type not in ISSUER_ORIGINATED and not other.startswith('issuer:') and candidate.to_entity != subject_entity:
            return None
        doc = access.document(row['document_id'])
        source = source_by_id(doc.row['source_id']) if doc else None
        if not source or not source.synthetic:
            return None
        if not source_current(doc, at) or not historical_ok(access, row['document_id'], historical):
            return None
        if (row['document_hash'] != doc.row['content_hash'] or parse_iso(doc.row['available_at']) > at
                or parse_iso(doc.row['available_at']) > candidate.available_at or parse_iso(row['first_known_at']) > candidate.available_at):
            return None
        # The issuer must have been resolved when the edge became known AND must still be resolved now (a later unlink withdraws support).
        if not (resolved_at(doc, min(at, candidate.available_at), issuer_entities) and resolved_at(doc, at, issuer_entities)):
            return None
        passage = access.evidence(row['document_id'], row['span_start'], row['span_end'], row['span_digest'], row['view_digest'])
        # The source must state exactly "subject RELATION object" in that order (so a negation, a reversal or a mere co-mention fails).
        statement = re.compile(r'(?<![A-Za-z0-9_.-])(?:issuer:)?' + re.escape(f"{row['subject']} {candidate.type} {other}") + r'(?!\.?[A-Za-z0-9_:-])')
        found = statement.search(passage['passage']) if passage else None
        if not found:
            return None
        if candidate.verification_state == 'CONFIRMED_FILING_FACT':
            text_ = passage['passage']
            start = max((text_.rfind(mark, 0, found.start()) for mark in '.!?;\n'), default=-1) + 1
            ends = [i for i in (text_.find(mark, found.end()) for mark in '.!?;\n') if i >= 0]
            sentence = text_[start:found.start()] + ' ' + text_[found.end():min(ends) if ends else len(text_)]     # the statement itself (entity IDs may contain 'no') is not prose
            before = text_[:start].rstrip()
            previous = before[max((before[:-1].rfind(mark) for mark in '.!?;\n'), default=-1) + 1:] if before else ''           # the sentence before it may disown it ("The following statement is false.")
            sentence = sentence.replace('\u2019', "'").replace('\u2018', "'").replace('\u02bc', "'")             # typographic apostrophes are apostrophes
            if NEGATION.search(sentence) or HEDGE.search(sentence) or WARNED.search(previous):
                return None                                                                  # "…is NOT a supplier relationship": the sentence retracts what it states
        passages.append(passage)
        url = safe_url(doc.row)
        if url:
            links.append(url)
        clocks.extend([parse_iso(row['first_known_at']), parse_iso(doc.row['available_at'])])
        contested = contested or claim_id in contested_ids or row['verification_state'] == 'CONTESTED'
    return passages, links, clocks, contested

def macro_evidence(access, value, at, historical):
    doc = access.document(value.document_id)
    source = source_by_id(value.source_id)
    if (not source or not source.synthetic or not source_current(doc, at) or not historical_ok(access, value.document_id, historical)
            or doc.row['content_hash'] != value.document_hash or doc.row['source_id'] != value.source_id
            or doc.row['rights_id'] != value.rights_id
            or decide(access.registry, source, Operation.RETAIN, META, access.at).rights_id != value.rights_id
            or decide(access.registry, source, Operation.RETAIN, META, access.at).decision is not Decision.ALLOW or parse_iso(doc.row['available_at']) > value.available_at
            or parse_iso(doc.row['published_at']) != value.published_at or parse_iso(doc.row['retrieved_at']) != value.observed_at
            or parse_iso(doc.row['available_at']) > at):
        return None
    metadata = json.loads(doc.row['context_json'])
    if doc.row['source_type'] != 'OFFICIAL_MACRO' or any(metadata.get(key) != expected for key, expected in (('series_id', value.series_id), ('reference_period', value.period.isoformat()), ('release_vintage', value.release_vintage), ('unit', value.unit))):
        return None
    result = access.evidence(value.document_id, value.span_start, value.span_end, value.span_digest, value.view_digest)
    # Units, FX base, vintage and period are source claims too, never guessed from a number alone.
    tokens = [value.series_id, value.value, value.unit, value.period.isoformat(), value.release_vintage]
    if value.index_base:
        tokens.append(value.index_base)
    if not result:
        return None
    # The passage must BEGIN with the canonical observation sentence "series value unit period vintage [base]": a number cannot be borrowed from
    # a comparison, a forecast, a negation or another series' sentence.
    canonical = re.compile(re.escape(' '.join(tokens)) + r'(?![A-Za-z0-9_+-]|\.[A-Za-z0-9])')
    return result if canonical.match(result['passage'].lstrip()) else None

def _snapshot(at, historical, pin=None, sector_loader=None, scope=None):
    """One consistent read. ``scope`` = (root, hops, nodes) evaluates evidence ONLY for the edges that traversal can reach (bounded cost); None skips edges."""
    docs, knowledge, blobs, store = configured()
    access = access_at(docs, blobs, finance.now())
    raw_observations, macro_truncated = store.observation_candidates(at)
    raw_edges, edge_truncated = store.edge_candidates(at) if scope else ([], False)
    sector_ids = None
    if pin:
        if sector_loader is None:
            raise RelationshipError('PINNED_CLASSIFICATION_UNAVAILABLE', 503)
        sector_ids = set(sector_loader(pin, at))
    seen, eligible, withheld, expired, early, declared, dated = set(), [], 0, 0, 0, {}, []
    local_day = at.astimezone(EXCHANGE_ZONE).date()
    for raw in raw_edges:
        value = EdgeInput.model_validate(raw)
        if value.edge_id in seen or value.status in ('PENDING', 'REJECTED'):
            continue                                    # a proposal or a rejected proposal never hides the approved revision behind it
        seen.add(value.edge_id)
        if value.status == 'WITHDRAWN':
            continue
        if value.effective_from > local_day:
            dated.append(('early', value))
            continue
        if value.effective_to is not None and value.effective_to <= local_day:
            dated.append(('expired', value))
            continue
        if sector_ids is not None and any(e[7:] not in sector_ids for e in (value.from_entity, value.to_entity) if e.startswith('sector:')):
            continue
        declared[value.edge_id] = set(value.conflicts_with)
        eligible.append(value)
    edges, cut_short, nodes_seen = [], False, None
    if scope:
        root, hops, node_cap = scope
        by_id = {v.edge_id: v for v in eligible}
        verdicts, excluded = {}, set()
        for _ in range(8):
            # Structure first, then evidence, repeated until stable: a withheld edge must never consume the budget a visible edge could use.
            shapes = sorted(({**v.model_dump(mode='json'), 'conflict_withheld': False} for v in eligible if v.edge_id not in excluded), key=lambda e: e['edge_id'])
            nodes_seen, reachable, _, cut_short = traverse(root, shapes, hops, node_cap)
            pending = [by_id[e['edge_id']] for e in reachable if by_id[e['edge_id']].relationship_class == 'VERIFIED_ISSUER' and e['edge_id'] not in verdicts]
            if pending:
                loaded = load_claims(knowledge, [c for v in pending for c in v.source_claim_ids], at)
                for value in pending:
                    verdicts[value.edge_id] = claim_evidence(knowledge, access, value, at, historical, loaded)
            failed = {e['edge_id'] for e in reachable if e['edge_id'] in verdicts and verdicts[e['edge_id']] is None}
            if not failed:
                break
            excluded |= failed
            withheld += len(failed)
        else:
            cut_short = True                                                                  # did not stabilise within the pass budget: say so, then recompute without the failures
            shapes = sorted(({**v.model_dump(mode='json'), 'conflict_withheld': False} for v in eligible if v.edge_id not in excluded), key=lambda e: e['edge_id'])
            nodes_seen, reachable, _, _ = traverse(root, shapes, hops, node_cap)
        for edge_id in sorted(e['edge_id'] for e in reachable):
            value = by_id[edge_id]
            passages, links, contested = [], [], False
            if value.relationship_class == 'VERIFIED_ISSUER':
                if verdicts.get(edge_id) is None:                                             # not yet evaluated after the final pass: never shown unverified
                    cut_short = True
                    continue
                passages, links, _, contested = verdicts[edge_id]
            result = value.model_dump(mode='json', exclude={'status', 'review_reason'})
            result.update(evidence=passages, source_links=links, conflict_withheld=contested)
            edges.append(result)
        # Conflicts are symmetric. A partner that is not shown here (withheld, or outside this query) is never named, but the conflict is never dropped.
        visible = {e['edge_id'] for e in edges}
        for e in edges:
            partners = set(declared.get(e['edge_id'], ())) | {other for other, targets in declared.items() if e['edge_id'] in targets}
            e['conflicts_with'] = sorted(partners & visible)
            e['conflict_withheld'] = e['conflict_withheld'] or bool(partners - visible)
    # Counters describe what this query could have reached, not the whole store (a count of hidden items elsewhere is itself information).
    for kind, value in dated:
        if nodes_seen is None or {value.from_entity, value.to_entity} & nodes_seen:
            if kind == 'early':
                early += 1
            else:
                expired += 1
    seen, observations, failed_series = set(), [], []
    for raw in raw_observations:
        value = ObservationInput.model_validate(raw)
        key = value.series_id, value.period
        if key in seen:
            continue
        seen.add(key)
        passage = macro_evidence(access, value, at, historical)
        if not passage:
            if nodes_seen is None or f'macro:{value.series_id}' in nodes_seen:
                withheld += 1
            continue
        result = value.model_dump(mode='json', exclude={'document_id', 'document_hash', 'span_start', 'span_end', 'span_digest', 'view_digest'})
        observations.append({**result, 'evidence': passage})
    return edges, observations, withheld, expired, early, edge_truncated or macro_truncated or cut_short

def read_snapshot(at, historical, pin=None, sector_loader=None, scope=None):
    try:
        first = _snapshot(at, historical, pin, sector_loader, scope)
        final = _snapshot(at, historical, pin, sector_loader, scope)
    except (ValueError, RuntimeError) as exc:
        if isinstance(exc, (RelationshipError, finance.FinanceError, context.ContextError, ServingError)):
            raise
        raise RelationshipError('INVALID_RELATIONSHIP_DATA', 503) from exc
    if first != final:
        raise RelationshipError('RELATIONSHIPS_CHANGED_RETRY', 503)
    # Release barrier: rebuild with fresh registry/document/blob/claim/review/pin reads after
    # composition. The comparison cannot rely on EvidenceAccess caches from that composition.
    released = _snapshot(at, historical, pin, sector_loader, scope)
    if final != released:
        raise RelationshipError('RELATIONSHIPS_CHANGED_RETRY', 503)
    return released

def cutoff(as_known_at):
    current = finance.now()
    return finance._utc(as_known_at, current, 'INVALID_AS_KNOWN_AT'), current

def explore(*, entity_id, as_known_at=None, max_hops=2, max_nodes=30, scan_run_id=None, manifest_sha256=None, sector_loader=None):
    at, current = cutoff(as_known_at)
    if max_hops not in (1, 2) or not 2 <= max_nodes <= 50:
        raise RelationshipError('INVALID_GRAPH_CAP')
    if bool(scan_run_id) != bool(manifest_sha256):
        raise RelationshipError('PIN_REQUIRED')
    if not entity_id.startswith(('macro:', 'sector:', 'issuer:')) or len(entity_id) > 140:
        raise RelationshipError('INVALID_ENTITY')
    entity_id, resolved_from = resolve_alias(entity_id)
    edges, observations, withheld, expired, early, cost_cap = read_snapshot(at, as_known_at is not None, (scan_run_id, manifest_sha256) if scan_run_id else None, sector_loader, (entity_id, max_hops, max_nodes))
    nodes, visible, paths, graph_cap = traverse(entity_id, sorted(edges, key=lambda e: e['edge_id']), max_hops, max_nodes)
    warnings = ['UNSUPPORTED_EXPANSION: missing edges mean unknown coverage, never no economic exposure.']
    if resolved_from:
        warnings.append(f'ALIAS_RESOLVED: {resolved_from} is not canonical; results use {entity_id}.')
    if withheld:
        warnings.append('WITHHELD_INPUTS: current rights, source, revision or evidence checks failed; older revisions are not substituted.')
    if cost_cap or graph_cap:
        warnings.append('BOUNDED_RESULT: query cost, hop, node or path cap reached; coverage is partial.')
    if any(edge['conflicts_with'] or edge['conflict_withheld'] or edge['verification_state'] == 'CONTESTED' for edge in visible):
        warnings.append('CONFLICTING_CLAIMS: competing source assertions are retained and must be reviewed.')
    observations = [o for o in observations if f"macro:{o['series_id']}" in nodes]
    if any(o['benchmark_state'] == 'HOLIDAY_MISMATCH' for o in observations):
        warnings.append('BENCHMARK_HOLIDAY_MISMATCH: observation and benchmark sessions differ; no forward-fill.')
    return dict(schema_version='P13_V1', rights_mode='SYNTHETIC_ONLY', method_version='P13_RULES_V1', as_known_at=at, generated_at=current,
        root_entity_id=entity_id, scan_run_id=scan_run_id, manifest_sha256=manifest_sha256,
        nodes=[{'entity_id': n, 'kind': n.split(':',1)[0].upper(), 'label': CATALOG[n[6:]].label if n.startswith('macro:') and n[6:] in CATALOG else n.split(':',1)[1]} for n in sorted(nodes)],
        edges=visible, paths=paths, macro_observations=observations,
        coverage={'visible_edges': len(visible), 'verified_issuer_edges': sum(e['relationship_class'] == 'VERIFIED_ISSUER' for e in visible),
            'sector_hypotheses': sum(e['relationship_class'] == 'SECTOR_HYPOTHESIS' for e in visible), 'withheld': withheld, 'expired': expired, 'not_yet_effective': early,
            'truncated': cost_cap or graph_cap},
        warnings=warnings, limitations=LIMITATIONS)

def macro_series(as_known_at=None):
    at, _ = cutoff(as_known_at)
    _, observations, withheld, _, _, truncated = read_snapshot(at, as_known_at is not None)
    return {'schema_version': 'P13_V1', 'rights_mode': 'SYNTHETIC_ONLY', 'series': SERIES, 'observations': observations, 'withheld': withheld, 'truncated': truncated}

def capabilities():
    # Discovery does not implicitly migrate or require an active P13 store.
    docs, _, _ = finance.configured()
    return {'schema_version': 'P13_V1', 'rights_mode': 'SYNTHETIC_ONLY', 'state': RelationshipStore(docs.engine).state()}

REVIEW_CAP = 200
LATE_RECORDING_SECONDS = 3600

def review(as_known_at=None):
    at, _ = cutoff(as_known_at)
    docs, knowledge, blobs, store = configured()
    audited, truncated = store.revisions_with_audit(at)
    recorded, latest = {}, {}
    for r, stamp in audited:
        recorded[r['revision_id']] = stamp
        if r['edge_id'] not in latest or r['revision_no'] > latest[r['edge_id']]['revision_no']:      # the newest revision of each edge, exactly as the reader sees it
            latest[r['edge_id']] = r
    ordered = sorted(latest.values(), key=lambda r: r['edge_id'])
    truncated = truncated or len(ordered) > REVIEW_CAP
    ordered = ordered[:REVIEW_CAP]
    def permitted(raw):
        value = EdgeInput.model_validate(raw)
        return value.relationship_class == 'SECTOR_HYPOTHESIS' or claim_evidence(knowledge, access_at(docs, blobs, finance.now()), value, at, as_known_at is not None) is not None
    try:
        first = [r for r in ordered if permitted(r)]
        final = [r for r in ordered if permitted(r)]
    except (ValueError, KeyError, TypeError) as exc:
        if isinstance(exc, (RelationshipError, finance.FinanceError, context.ContextError, ServingError)):
            raise
        raise RelationshipError('INVALID_RELATIONSHIP_DATA', 503) from exc
    if first != final:
        raise RelationshipError('RELATIONSHIPS_CHANGED_RETRY', 503)
    # No source-derived content in queue; only immutable review bookkeeping, including when the store recorded each revision (backdating is visible, not prevented).
    def audit(r):
        stamp = recorded.get(r['revision_id']) or None
        if stamp is None:
            return None, None, 'UNRECORDED'
        gap = int((parse_iso(stamp) - parse_iso(r['available_at'])).total_seconds())
        return stamp, gap, 'RECORDED_BEFORE_AVAILABLE' if gap < -1 else 'RECORDED_LATE' if gap > LATE_RECORDING_SECONDS else 'OK'
    items = []
    for r in final:
        stamp, gap, flag = audit(r)
        items.append({'edge_id': r['edge_id'], 'revision_id': r['revision_id'], 'revision_no': r['revision_no'], 'status': r['status'], 'available_at': r['available_at'],
                      'recorded_at': stamp, 'recorded_late_seconds': gap, 'audit_flag': flag, 'reason': 'Local relationship review revision; inspect rights-cleared explorer evidence.'})
    return {'schema_version': 'P13_V1', 'rights_mode': 'SYNTHETIC_ONLY', 'items': items, 'truncated': truncated}
