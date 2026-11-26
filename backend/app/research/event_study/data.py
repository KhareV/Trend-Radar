"""P11 evidence projection into P15, and P17 access through the P16 PIT adapter."""
from __future__ import annotations
import json
from datetime import date, datetime
from typing import Literal
from pydantic import Field, field_validator, model_validator
from app.serving.contracts import StrictModel
from app.research.archive_contracts import KINDS, iso_instant, parse_instant, digest_json, normalise_record
from app.research.lab.pit import LabData
from app.research.lab.execution import SessionInfo
from app.research.event_study.contracts import StudySpec, coerce_spec

class ContradictionEvidence(StrictModel):
    claim_id: str
    first_known_at: datetime
    status: Literal["ACTIVE", "SUPERSEDED", "WITHDRAWN"]
    status_at: datetime | None = None
    @field_validator("first_known_at", "status_at")
    @classmethod
    def _aware(cls,value):
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("aware instant required")
        return value

class ClaimEvidence(StrictModel):
    claim_id: str = Field(min_length=1, max_length=80)
    document_id: str = Field(min_length=1, max_length=80)
    document_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    span_start: int | None = Field(default=None, ge=0)
    span_end: int | None = Field(default=None, ge=0)
    span_digest: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    view_digest: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    first_known_at: datetime
    verification_state: Literal["CONFIRMED_FILING_FACT", "UNVERIFIED_REPORT", "INFERENCE", "CONTESTED"]
    status: Literal["ACTIVE", "SUPERSEDED", "WITHDRAWN"]
    status_at: datetime | None = None
    supersedes_claim_id: str | None = None
    contradicted_by: list[str] = Field(default_factory=list, max_length=1000)
    contradictions: list[ContradictionEvidence] = Field(default_factory=list, max_length=1000)
    subject: str | None = Field(default=None, max_length=200)
    relation: str | None = Field(default=None, max_length=64)
    object: str | None = Field(default=None, max_length=400)
    passage: str | None = Field(default=None, max_length=2000)
    evidence_valid: bool
    @field_validator("first_known_at", "status_at")
    @classmethod
    def _aware(cls, value):
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("aware instant required")
        return value

class EventEvidenceRecord(StrictModel):
    record_key: str = Field(min_length=1, max_length=300)
    event_id: str = Field(min_length=1, max_length=80)
    cluster_id: str = Field(min_length=1, max_length=80)
    event_type: str = Field(min_length=1, max_length=40)
    taxonomy_version: Literal["EVENT_TAXONOMY_V1"] = "EVENT_TAXONOMY_V1"
    rule_version: Literal["EVENT_RULES_V1"] = "EVENT_RULES_V1"
    issuer_id: str | None = Field(default=None, min_length=1, max_length=80)
    scope: Literal["ISSUER", "GLOBAL"] = "ISSUER"
    source_id: str = Field(min_length=1, max_length=128)
    document_id: str = Field(min_length=1, max_length=80)
    document_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    published_at: datetime | None
    disseminated_at: datetime | None
    retrieved_at: datetime
    first_seen_at: datetime
    available_at: datetime
    known_at: datetime
    time_state: Literal["CLEAR", "AMBIGUOUS"]
    pit_eligible: bool
    verification_state: Literal["VERIFIED", "UNVERIFIED_REPORT", "INFERENCE", "CONTESTED"]
    status: Literal["ACTIVE", "SUPERSEDED", "WITHDRAWN"]
    status_at: datetime | None
    supersedes_event_id: str | None
    revision_no: int = Field(ge=1)
    claims: list[ClaimEvidence] = Field(max_length=1000)
    source_history_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    history_known_at: datetime
    withheld: bool
    identity_resolved: bool
    occurred_date: date | None = None
    effective_date: date | None = None
    source_authority: int = Field(default=0, ge=0, le=3)
    public_time_uncertain: bool = False
    dissemination_basis: Literal["EXPLICIT", "VERIFIED_ORIGINAL_PUBLIC_RETRIEVAL", "UNKNOWN"] = "EXPLICIT"
    time_flags: list[str] = Field(default_factory=list, max_length=30)
    @field_validator("published_at", "disseminated_at", "retrieved_at", "first_seen_at", "available_at", "known_at", "status_at", "history_known_at")
    @classmethod
    def _aware(cls, value):
        return ClaimEvidence._aware(value)
    @model_validator(mode="after")
    def _clocks(self):
        if self.scope=="GLOBAL":
            if self.issuer_id is not None or self.identity_resolved or self.event_type not in ("POLICY","MACRO_RELEASE","COMMODITY_MOVEMENT"):
                raise ValueError("global diagnostics cannot claim issuer identity")
        elif self.issuer_id is None:
            raise ValueError("issuer event needs original issuer identity")
        if self.available_at < max(self.retrieved_at, self.first_seen_at) or self.known_at < self.available_at:
            raise ValueError("event availability precedes trusted retrieval/first-known")
        if any(t is not None and t>self.known_at for t in (self.published_at,self.disseminated_at)) or any(c.first_known_at>self.known_at for c in self.claims):
            raise ValueError("known_at precedes documented source or claim clocks")
        if self.history_known_at < self.known_at:
            raise ValueError("history snapshot precedes event")
        return self

class SectorMembershipRecord(StrictModel):
    record_key: str = Field(min_length=1,max_length=300)
    issuer_id: str = Field(min_length=1,max_length=80)
    sector_id: str = Field(min_length=1,max_length=80)
    benchmark_id: str = Field(min_length=1,max_length=80)
    valid_from: date
    valid_to: date | None
    known_at: datetime
    source_id: str = Field(min_length=1,max_length=128)
    @field_validator("known_at")
    @classmethod
    def _aware(cls,value):return ClaimEvidence._aware(value)
    @model_validator(mode="after")
    def _ordered(self):
        if self.valid_to is not None and self.valid_to<=self.valid_from:
            raise ValueError("invalid sector interval")
        return self


def project_events(knowledge, access, at: datetime) -> list[dict]:
    """Snapshot actual P11 IDs and history after checking original spans and current source rights.

    Returns archive records with bounded, rights-checked primary excerpts only.
    Callers commit using P15 normal rights-gated commit_dataset; no identity
    guessing or additional database exists.
    A new snapshot gets new record keys so audit history is never overwritten.
    """
    from app.context import knowledge as K
    from app.context.sources import source_by_id, decide, META, TEXT
    from app.data.rights import Operation, Decision
    from app.context.relationship_service import resolved_at
    knowledge.require_active()
    events, claims, links = knowledge.all(K.event), knowledge.all(K.claim), knowledge.all(K.claim_link)
    documents=[{k:d.get(k) for k in ('document_id','state','text_state','content_hash','available_at','retrieved_at','retention_until','revoked_at','superseded_at','links_history_json')} for d in access.context.all_documents()]
    history_hash = digest_json({"events":events,"claims":claims,"links":links,"documents":documents})
    claim_index={c['claim_id']:c for c in claims}
    out = []
    for event in events:
        if parse_instant(event['available_at']) > at:
            continue
        doc = access.document(event['document_id'])
        source = source_by_id(event['source_id'])
        if not doc or not source or not access.calculation_ok(event['document_id']):
            continue
        if any(decide(access.registry,source,op,field,access.at).decision is not Decision.ALLOW for op,field in ((Operation.HISTORICAL_RESEARCH,META),(Operation.RETAIN,TEXT))):
            continue
        relevant = [c for c in claims if c['event_id']==event['event_id']]
        evidence = []
        for c in relevant:
            if parse_instant(c['first_known_at']) > at:
                continue
            primary=access.evidence(c['document_id'],c['span_start'],c['span_end'],c['span_digest'],c['view_digest'])
            valid = c['document_id']==event['document_id'] and not c['withheld_at'] and c['document_hash']==doc.row['content_hash'] and bool(primary)
            contradicted = sorted({l['other_claim_id'] if l['claim_id']==c['claim_id'] else l['claim_id'] for l in links if l['link_type']=='CONTRADICTS' and c['claim_id'] in (l['claim_id'],l['other_claim_id'])})
            evidence.append({k:c.get(k) for k in ('claim_id','document_id','document_hash','span_start','span_end','span_digest','view_digest','first_known_at','verification_state','status','status_at','supersedes_claim_id','subject','relation','object')} | {'passage':primary['passage'] if valid else None,'evidence_valid':valid,'contradicted_by':contradicted,'contradictions':[{k:claim_index[cid][k] for k in ('claim_id','first_known_at','status','status_at')} for cid in contradicted if cid in claim_index]})
        states={c['verification_state'] for c in evidence}
        state = 'CONTESTED' if 'CONTESTED' in states else 'VERIFIED' if states=={'CONFIRMED_FILING_FACT'} else 'UNVERIFIED_REPORT' if 'UNVERIFIED_REPORT' in states else 'INFERENCE'
        known=max([parse_instant(event['available_at']),parse_instant(event['retrieved_at']),parse_instant(event['first_seen_at']),*[parse_instant(c['first_known_at']) for c in evidence]])
        issuers=json.loads(event['issuer_ids_json'])
        if not issuers and event['event_type'] in ('POLICY','MACRO_RELEASE','COMMODITY_MOVEMENT'):
            issuers=[None]
        for issuer in issuers:
            record={k:event.get(k) for k in ('event_id','cluster_id','event_type','source_id','document_id','published_at','disseminated_at','retrieved_at','first_seen_at','available_at','time_state','pit_eligible','status','status_at','supersedes_event_id','revision_no','occurred_date','effective_date','source_authority')}
            record.update(taxonomy_version=event.get('taxonomy_version','EVENT_TAXONOMY_V1'),rule_version=event.get('rule_version','EVENT_RULES_V1'),record_key=f"{event['event_id']}|{issuer}|{history_hash[:16]}",issuer_id=issuer,scope='GLOBAL' if issuer is None else 'ISSUER',document_hash=doc.row['content_hash'],known_at=iso_instant(known),verification_state=state,claims=evidence,source_history_hash=history_hash,history_known_at=iso_instant(at),withheld=bool(event['withheld_at'] or doc.row['state'] in ('REVOKED','RETRACTED')),identity_resolved=issuer is not None and resolved_at(doc,known,{issuer}) and resolved_at(doc,access.at,{issuer}),time_flags=json.loads(event['time_flags_json']))
            record['pit_eligible']=bool(record['pit_eligible'])
            record['public_time_uncertain']=event['disseminated_at'] is None
            record['dissemination_basis']='EXPLICIT' if event['disseminated_at'] else 'VERIFIED_ORIGINAL_PUBLIC_RETRIEVAL' if doc.row['source_type'] in ('CORPORATE_FILING','FINANCIAL_STATEMENT','OFFICIAL_MACRO') and doc.row.get('source_url') else 'UNKNOWN'
            out.append(normalise_record('EVENT_EVIDENCE',record))
    return out

class EventData(LabData):
    def __init__(self, archive, spec: StudySpec, rights=None):
        super().__init__(archive,archive_as_of=spec.archive_as_of,universe_id=spec.universe_id,benchmark_id=spec.benchmark_id,signal_source='PIT_FACTORS',saved_method_id=None,registry=rights,archive_kinds=KINDS)
        from app.research import asof
        self.spec=spec
        self.session_records=[r for _,r in sorted(asof.resolved_sessions(self.view,self.archive_at).items()) if r['kind']!='CLOSED' and parse_instant(r['close_at_utc'])<=self.archive_at]
        self.sessions=[SessionInfo(r['session_date'],parse_instant(r['open_at_utc']),parse_instant(r['close_at_utc'])) for r in self.session_records]

def load_data(archive, spec, rights=None):
    return EventData(archive,coerce_spec(spec),rights)
