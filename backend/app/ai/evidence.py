"""Evidence composition: deterministic server-side rendering of claims from RETRIEVED items, strict selection validation and post-hoc verification.

A provider can only choose retrieved evidence IDs, the claim type each item permits, and allow-listed template IDs. Every sentence, number, quote, date,
identity, scope and vintage is copied by this module from the retrieved ``Evidence``. ``validate_answer`` re-derives each claim from the catalog and rejects
any difference, so a fabricated source/document/listing/ticker/value/time/period/relationship/study cannot survive even if it carries a real-looking ID.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime

from app.ai.contracts import (Claim, Contradiction, EvidenceAnswer, Identity, ModelEvidenceView, ModelInput, ModelSelection, NumericFact, RightsStatement, Scope, SelectedEvidence,
                              SelectedTemplate, SourceRef, SpanRef, Vintage)
from app.ai.tools import Evidence, dec
from app.ai import policy

TEMPLATES = ("CONTRADICTION_NOTE", "COOCCURRENCE_NOTE", "COVERAGE_GAP_NOTE", "HYPOTHESIS_CHANNEL", "MONITOR_DRAFT")
TEMPLATE_TYPE = {"CONTRADICTION_NOTE": "MODEL_INFERENCE", "COOCCURRENCE_NOTE": "MODEL_INFERENCE", "COVERAGE_GAP_NOTE": "MODEL_INFERENCE", "HYPOTHESIS_CHANNEL": "RESEARCH_HYPOTHESIS",
                 "MONITOR_DRAFT": "RESEARCH_HYPOTHESIS"}
INSTRUCTION_LIMITATION = "The quoted passage contains instruction-like text; it is untrusted data and was not acted on."


class SelectionInvalid(ValueError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def group_key(item: Evidence) -> str:
    return item.identity.listing_id or item.identity.issuer_id or item.subject


def role_of(item: Evidence) -> str:
    if item.kind == "COVERAGE":
        return "COVERAGE"
    if item.kind == "EVENT_CLAIM":
        return "EVENT"
    if item.kind == "RELATIONSHIP" and item.meta.get("class") == "SECTOR_HYPOTHESIS":
        return "SECTOR_HYPOTHESIS"
    if item.record_id and (item.record_id.endswith(":legacy_composite") or item.record_id.endswith(":composite_score")):
        return "COMPOSITE"
    return "OTHER"


def source_ref(item: Evidence) -> SourceRef:
    return SourceRef(evidence_id=item.evidence_id, tool=item.tool, kind=item.kind, record_id=item.record_id, source_id=item.source_id, document_id=item.document_id,
                     document_revision=item.document_revision, document_hash=item.document_hash,
                     span=SpanRef(start=item.span[0], end=item.span[1], digest=item.span[2]) if item.span else None, scan_run_id=item.scan_run_id, manifest_sha256=item.manifest_sha256,
                     quote=item.quote, quote_flags=list(item.quote_flags), published_at=item.published_at, available_at=item.available_at)


def rights_statement(checked_at: datetime, processing: str) -> RightsStatement:
    return RightsStatement(display="ALLOWED", basis="SYNTHETIC_FIXTURE_ONLY", checked_at=checked_at, processing=processing)


def _claim_id(parts: list) -> str:
    return "clm_" + hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:16]


def _limits(items: list[Evidence], extra: list[str] | None = None) -> list[str]:
    out: list[str] = list(extra or [])
    for item in items:
        for text in item.limitations:
            if text not in out:
                out.append(text)
        if any(flag != "SENSITIVE_SOURCE_WITHHELD" for flag in item.quote_flags) and INSTRUCTION_LIMITATION not in out:
            out.append(INSTRUCTION_LIMITATION)
    return out[:10]


def render_template(template_id: str, items: list[Evidence]) -> tuple[str, str]:
    """(text, side). Raises SelectionInvalid when the cited items do not satisfy the template's structural rule."""
    if template_id not in TEMPLATES or not items:
        raise SelectionInvalid("UNKNOWN_TEMPLATE")
    keys = {group_key(i) for i in items}
    subject = sorted(keys)[0]
    if template_id == "CONTRADICTION_NOTE":
        contra = [i for i in items if i.side == "CONTRADICTING"]
        other = [i for i in items if i.side != "CONTRADICTING"]
        if not contra or not other or len(keys) != 1:
            raise SelectionInvalid("TEMPLATE_RULE_UNMET")
        return (f"For {subject}, the cited evidence includes both supporting or contextual items ({len(other)}) and contradicting items ({len(contra)}). "
                "They are shown side by side and are not reconciled here."), "CONTRADICTING"
    if template_id == "COOCCURRENCE_NOTE":
        events = [i for i in items if i.kind == "EVENT_CLAIM"]
        quant = [i for i in items if i.kind == "QUANT_METRIC"]
        if not events or not quant or len(keys) != 1:
            raise SelectionInvalid("TEMPLATE_RULE_UNMET")
        e = events[0]
        return (f"For {subject}, the {e.meta.get('event_type', 'event')} event (available {e.known_at:%Y-%m-%d}) and published score or factor observations were both available at the cutoff. "
                "This co-occurrence is descriptive; no causal link is established."), "CONTEXT"
    if template_id == "COVERAGE_GAP_NOTE":
        if not any(i.kind == "COVERAGE" for i in items):
            raise SelectionInvalid("TEMPLATE_RULE_UNMET")
        return ("Coverage is bounded or incomplete for the cited coverage item(s). An absence of evidence here is unknown, not evidence of absence."), "CONTEXT"
    if template_id == "HYPOTHESIS_CHANNEL":
        if len(items) != 1 or items[0].meta.get("class") != "SECTOR_HYPOTHESIS":
            raise SelectionInvalid("TEMPLATE_RULE_UNMET")
        meta = items[0].meta
        counters = " ".join(meta.get("counter") or [])
        return (f"Unverified hypothesis (not a source-confirmed fact, no magnitude estimated): {meta.get('mechanism')}" + (f" Countervailing channels: {counters}" if counters else "")), "CONTEXT"
    if len(items) != 1 or role_of(items[0]) != "COMPOSITE" or items[0].numeric is None:
        raise SelectionInvalid("TEMPLATE_RULE_UNMET")
    return (f"A level-crossing watch on {subject} composite score at its published value {items[0].numeric.value} {items[0].numeric.unit} in the selected generation {items[0].scan_run_id} could be drafted in the monitoring workspace. "
            "This assistant has not created, enabled or sent any rule or alert."), "CONTEXT"


def render_evidence_claim(item: Evidence, checked_at: datetime, processing: str, deps: dict[str, Evidence]) -> Claim:
    refs_items = [item] + [deps[d] for d in item.depends_on if d in deps]
    return _build(item.text_core, item.direct_type, item.side, refs_items, item, checked_at, processing, None, [item.evidence_id])


def render_template_claim(template_id: str, claim_type: str, items: list[Evidence], checked_at: datetime, processing: str) -> Claim:
    text, side = render_template(template_id, items)
    if claim_type != TEMPLATE_TYPE[template_id]:
        raise SelectionInvalid("TEMPLATE_TYPE_MISMATCH")
    return _build(text, claim_type, side, items, None, checked_at, processing, template_id, [i.evidence_id for i in items])


def _build(text: str, claim_type: str, side: str, items: list[Evidence], primary: Evidence | None, checked_at: datetime, processing: str, template_id: str | None, ids: list[str]) -> Claim:
    anchor = primary or items[0]
    vintages: list[Vintage] = []
    for i in items:
        for v in i.vintage:
            if v not in vintages:
                vintages.append(v)
    refs, seen = [], set()
    for i in items:
        if i.evidence_id not in seen:
            seen.add(i.evidence_id)
            refs.append(source_ref(i))
    return Claim(claim_id=_claim_id([claim_type, template_id, ids, side]), claim_type=claim_type, side=side, text=text[:900], source_refs=refs[:8], known_at=max(i.known_at for i in items),
                 document_vintage=vintages[:8], identity=anchor.identity if primary else _merge_identity(items), scope=anchor.scope if primary else Scope(kind="UNIVERSE" if len({group_key(i) for i in items}) > 1 else anchor.scope.kind),
                 numeric=primary.numeric if primary else None, limitations=_limits(items, [] if primary else ["Rendered from a fixed template over the cited retrieved items; it adds no new fact."]),
                 rights=RightsStatement(display="ALLOWED", basis="SYNTHETIC_FIXTURE_ONLY", checked_at=checked_at, processing=processing), template_id=template_id)


def _merge_identity(items: list[Evidence]) -> Identity:
    def one(values):
        distinct = {v for v in values if v}
        return distinct.pop() if len(distinct) == 1 else None
    return Identity(issuer_id=one(i.identity.issuer_id for i in items), instrument_id=one(i.identity.instrument_id for i in items), listing_id=one(i.identity.listing_id for i in items))


# ------------------------------------------------------------------ provider boundary
def balanced_order(items) -> list[Evidence]:
    """Priority order, interleaved across tools in rounds of three, so a small claim budget cannot be consumed by one verbose tool and hide the others."""
    by_tool: dict[str, list[Evidence]] = {}
    for item in sorted(items, key=lambda i: (i.priority, i.evidence_id)):
        by_tool.setdefault(item.tool, []).append(item)
    rounds: list[tuple[int, int, str, Evidence]] = []
    for tool, group in by_tool.items():
        for index, item in enumerate(group):
            rounds.append((index // 3, item.priority, item.evidence_id, item))
    return [r[3] for r in sorted(rounds, key=lambda r: r[:3])]


def provider_view(catalog: dict[str, Evidence], *, mode: str, locality: str, max_claims: int, max_input_tokens: int, max_output_tokens: int, prompt_version: str,
                  coverage_incomplete: bool = False) -> ModelInput:
    """What a provider may see. An EXTERNAL provider would see only items whose THIRD_PARTY_AI right is currently granted (default deny)."""
    ordered = balanced_order(catalog.values())
    views: list[ModelEvidenceView] = []
    used = 0
    for item in ordered:
        if locality == "EXTERNAL" and not item.ai_third_party:
            continue
        view = ModelEvidenceView(evidence_id=item.evidence_id, kind=item.kind, tool=item.tool, side=item.side, allowed_types=[item.direct_type], role=role_of(item), subject=group_key(item),
                                 quote=item.quote if locality == "LOCAL_SIMULATED" else None)
        size = len(view.model_dump_json()) // 4 + 1
        if used + size > max_input_tokens or len(views) >= 200:
            break
        used += size
        views.append(view)
    return ModelInput(mode=mode, prompt_version=prompt_version, evidence=views, max_claims=max_claims, max_output_tokens=max_output_tokens, coverage_incomplete=coverage_incomplete)


def validate_selection(selection: ModelSelection, catalog: dict[str, Evidence], *, offered: set[str], max_claims: int, mode: str | None = None) -> None:
    """Every identifier must be one that was OFFERED from this request's retrieval; every type must be the one the item permits; templates must satisfy their rule."""
    if len(selection.selections) + len(selection.templates) > max_claims:
        raise SelectionInvalid("TOO_MANY_CLAIMS")
    seen: set[str] = set()
    for sel in selection.selections:
        item = catalog.get(sel.evidence_id)
        if item is None or sel.evidence_id not in offered:
            raise SelectionInvalid("UNKNOWN_EVIDENCE_ID")
        if sel.evidence_id in seen:
            raise SelectionInvalid("DUPLICATE_SELECTION")
        seen.add(sel.evidence_id)
        if sel.claim_type != item.direct_type:
            raise SelectionInvalid("CLAIM_TYPE_NOT_PERMITTED")
    for tpl in selection.templates:
        if tpl.template_id=="MONITOR_DRAFT" and (mode!="MONITOR" or not policy.mode_state("MONITOR")[0]):
            raise SelectionInvalid("TEMPLATE_MODE_OR_CAPABILITY_DENIED")
        if tpl.template_id=="HYPOTHESIS_CHANNEL" and (mode!="INVESTIGATE" or not policy.tool_state("get_relationships")[0]):
            raise SelectionInvalid("TEMPLATE_MODE_OR_CAPABILITY_DENIED")
        items = []
        for eid in tpl.evidence_ids:
            if eid not in catalog or eid not in offered:
                raise SelectionInvalid("UNKNOWN_EVIDENCE_ID")
            items.append(catalog[eid])
        render_template(tpl.template_id, items)
        if tpl.claim_type != TEMPLATE_TYPE[tpl.template_id]:
            raise SelectionInvalid("TEMPLATE_TYPE_MISMATCH")


def deterministic_selection(catalog: dict[str, Evidence], *, max_claims: int, include_templates: bool, mode: str, coverage_incomplete: bool) -> ModelSelection:
    """The evidence-only (no-AI) selection: items in priority order. With templates it is also what the deterministic mock "model" decides."""
    ordered = balanced_order(catalog.values())
    templates: list[SelectedTemplate] = []
    if include_templates:
        groups: dict[str, list[Evidence]] = {}
        for item in ordered:
            groups.setdefault(group_key(item), []).append(item)
        for key in sorted(groups):
            g = groups[key]
            contra, other = [i for i in g if i.side == "CONTRADICTING"][:2], [i for i in g if i.side != "CONTRADICTING"][:2]
            if contra and other:
                templates.append(SelectedTemplate(template_id="CONTRADICTION_NOTE", claim_type="MODEL_INFERENCE", evidence_ids=[i.evidence_id for i in contra + other]))
            events, quant = [i for i in g if i.kind == "EVENT_CLAIM"][:1], [i for i in g if i.kind == "QUANT_METRIC"][:1]
            if events and quant:
                templates.append(SelectedTemplate(template_id="COOCCURRENCE_NOTE", claim_type="MODEL_INFERENCE", evidence_ids=[events[0].evidence_id, quant[0].evidence_id]))
        for item in ordered:
            if item.kind == "RELATIONSHIP" and item.meta.get("class") == "SECTOR_HYPOTHESIS" and len([t for t in templates if t.template_id == "HYPOTHESIS_CHANNEL"]) < 2:
                templates.append(SelectedTemplate(template_id="HYPOTHESIS_CHANNEL", claim_type="RESEARCH_HYPOTHESIS", evidence_ids=[item.evidence_id]))
        if mode == "MONITOR":
            for item in [i for i in ordered if role_of(i) == "COMPOSITE" and i.numeric is not None][:2]:
                templates.append(SelectedTemplate(template_id="MONITOR_DRAFT", claim_type="RESEARCH_HYPOTHESIS", evidence_ids=[item.evidence_id]))
        cov = [i for i in ordered if i.kind == "COVERAGE"]
        if coverage_incomplete and cov:
            templates.append(SelectedTemplate(template_id="COVERAGE_GAP_NOTE", claim_type="MODEL_INFERENCE", evidence_ids=[cov[0].evidence_id]))
    templates = templates[: max(0, max_claims // 3)]
    selections = [SelectedEvidence(evidence_id=i.evidence_id, claim_type=i.direct_type) for i in ordered[: max(0, max_claims - len(templates))]]
    return ModelSelection(selections=selections, templates=templates)


def preserve_counterevidence(selection: ModelSelection, catalog: dict[str, Evidence], *, max_claims: int) -> tuple[ModelSelection, bool]:
    """The provider cannot suppress retrieved adverse evidence for a cited subject.

    Include the complete retrieved counter set and one supporting/contextual item
    for every represented mixed subject. If a group cannot fit, withhold that
    group and report partial coverage instead of emitting a one-sided answer.
    """
    direct = {s.evidence_id:s for s in selection.selections}
    groups = {group_key(catalog[eid]) for eid in direct}
    groups.update(group_key(catalog[eid]) for t in selection.templates for eid in t.evidence_ids)
    required: dict[str, SelectedEvidence] = {}
    denied = set()
    for group in sorted(groups):
        members = [i for i in catalog.values() if group_key(i) == group]
        adverse = sorted((i for i in members if i.side == "CONTRADICTING"), key=lambda i:(i.priority,i.evidence_id))
        if not adverse:
            continue
        other = sorted((i for i in members if i.side != "CONTRADICTING"), key=lambda i:(i.priority,i.evidence_id))[:1]
        needed = adverse + other
        if len(required) + len(needed) > max_claims:
            denied.add(group)
            continue
        required.update({i.evidence_id:SelectedEvidence(evidence_id=i.evidence_id,claim_type=i.direct_type) for i in needed})
    direct = {eid:s for eid,s in direct.items() if group_key(catalog[eid]) not in denied}
    templates = [t for t in selection.templates if not any(group_key(catalog[eid]) in denied for eid in t.evidence_ids)]
    templates = templates[:max(0,max_claims-len(required))]
    ordered = list(required.values()) + [s for eid,s in direct.items() if eid not in required]
    selected = ordered[:max_claims-len(templates)]
    return ModelSelection(selections=selected, templates=templates), bool(denied or len(selected) < len(ordered))


def compose(catalog: dict[str, Evidence], selection: ModelSelection, *, checked_at: datetime, processing: str) -> list[Claim]:
    claims: list[Claim] = []
    for sel in selection.selections:
        claims.append(render_evidence_claim(catalog[sel.evidence_id], checked_at, processing, catalog))
    for tpl in selection.templates:
        claims.append(render_template_claim(tpl.template_id, tpl.claim_type, [catalog[e] for e in tpl.evidence_ids], checked_at, processing))
    unique: dict[str, Claim] = {}
    for c in claims:
        unique.setdefault(c.claim_id, c)
    return list(unique.values())


def contradictions_of(claims: list[Claim], catalog: dict[str, Evidence]) -> list[Contradiction]:
    out: list[Contradiction] = []
    by_group: dict[str, list[Claim]] = {}
    for claim in claims:
        if claim.template_id is None and claim.source_refs:
            by_group.setdefault(group_key(catalog[claim.source_refs[0].evidence_id]), []).append(claim)
    for group, members in sorted(by_group.items()):
        for claim in [c for c in members if c.side == "CONTRADICTING"][:5]:
            primary = catalog[claim.source_refs[0].evidence_id]
            related = [c for c in members if c.side != "CONTRADICTING"][:2]
            basis = ("CONTESTED_CLAIM" if primary.meta.get("contested") and primary.kind == "EVENT_CLAIM" else
                     "NOT_MET_CRITERION" if primary.meta.get("status") == "NOT_MET" else
                     "SUPERSEDED_OR_WITHDRAWN" if primary.meta.get("state") == "WITHDRAWN" else "COUNTER_EVIDENCE")
            ids = [claim.claim_id] + [c.claim_id for c in related]
            evidence = [claim.source_refs[0].evidence_id] + [c.source_refs[0].evidence_id for c in related]
            out.append(Contradiction(contradiction_id="ctr_" + hashlib.sha256(json.dumps([group, ids]).encode()).hexdigest()[:16], basis=basis, claim_ids=ids,
                                     description=f"Counter-evidence for {group}: {claim.text}"[:400], evidence_ids=list(dict.fromkeys(evidence))))
    return out[:20]


def validate_answer(answer: EvidenceAnswer | dict, catalog: dict[str, Evidence]) -> list[str]:
    """Post-hoc verification: re-derive every claim from the retrieved catalog and report any difference. An empty list means nothing was invented."""
    problems: list[str] = []
    try:
        parsed = answer if isinstance(answer, EvidenceAnswer) else EvidenceAnswer.model_validate(answer)
    except ValueError:
        return ["SCHEMA_INVALID"]
    ids = {c.claim_id for c in parsed.claims}
    for claim in parsed.claims:
        refs = claim.source_refs
        if any(r.evidence_id not in catalog for r in refs):
            problems.append(f"{claim.claim_id}:UNKNOWN_EVIDENCE_ID")
            continue
        items = [catalog[r.evidence_id] for r in refs]
        for ref, item in zip(refs, items):
            if ref != source_ref(item):
                problems.append(f"{claim.claim_id}:SOURCE_REF_MISMATCH")
        try:
            if claim.template_id is None:
                expected = render_evidence_claim(items[0], claim.rights.checked_at, claim.rights.processing, catalog)
            else:
                expected = render_template_claim(claim.template_id, claim.claim_type, items, claim.rights.checked_at, claim.rights.processing)
        except (SelectionInvalid, KeyError):
            problems.append(f"{claim.claim_id}:CLAIM_NOT_DERIVABLE")
            continue
        if expected != claim:
            for field in ("text", "claim_type", "side", "known_at", "document_vintage", "identity", "scope", "numeric", "limitations"):
                if getattr(expected, field) != getattr(claim, field):
                    problems.append(f"{claim.claim_id}:{field.upper()}_MISMATCH")
            if not any(p.startswith(claim.claim_id) for p in problems):
                problems.append(f"{claim.claim_id}:CLAIM_MISMATCH")
    for c in parsed.contradictions:
        if any(cid not in ids for cid in c.claim_ids):
            problems.append(f"{c.contradiction_id}:UNKNOWN_CLAIM")
        if any(eid not in catalog for eid in c.evidence_ids):
            problems.append(f"{c.contradiction_id}:UNKNOWN_EVIDENCE_ID")
    return sorted(set(problems))


__all__ = ["SelectionInvalid", "compose", "contradictions_of", "deterministic_selection", "provider_view", "validate_answer", "validate_selection", "dec", "NumericFact"]
