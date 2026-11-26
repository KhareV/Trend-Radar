"""The read-only tool gateway: the ONLY way the copilot touches data, always through the accepted P08/P09/P11/P12(/P13/P14/P16/P17) services.

* The allow-list is closed (ten tool ids). There is no SQL, HTTP, file or hidden tool, and no write path: nothing registers, locks, searches, tests,
  reproduces, changes a score or watchlist, activates monitoring, acknowledges an alert, sends or trades.
* Every call re-checks the phase/optional gate, consent, the compiled argument shape, identity and the service's own CURRENT per-use rights.
* Results are converted into ``Evidence`` items. Sentences are built here from STRUCTURED fields only; untrusted source text appears solely as a
  sanitised ``quote`` of an excerpt that was actually retrieved and authorised in this very call.
"""
from __future__ import annotations

import hashlib
import json
import time
from concurrent.futures import TimeoutError as FutureTimeout
from copy import deepcopy
from app.ai.workers import TOOL_WORKERS, WorkerCapacity
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Callable

from app.ai import budget, policy
from app.ai.contracts import Identity, NumericFact, Scope, SpanRef, Vintage
from app.ai.safety import injection_markers, sanitize_untrusted, source_contains_sensitive
from app.context import service as context_service
from app.context.sources import EXCERPT, TEXT, decide, source_by_id
from app.data.rights import Decision, Operation
from app.finance import service as finance
from app.scans.generations import GenerationError, GenerationPin
from app.serving.service import ServingError, configured_store as generation_store, verified

MAX_QUOTE = 600


class ToolFailure(Exception):
    """A typed, content-free failure. ``state`` is a CoverageState; ``code`` a stable constant (never an upstream message)."""
    def __init__(self, state: str, code: str):
        super().__init__(code)
        self.state, self.code = state, code


@dataclass
class Evidence:
    tool: str
    kind: str
    side: str
    direct_type: str
    subject: str
    text_core: str
    known_at: datetime
    record_id: str | None = None
    quote: str | None = None
    quote_flags: list[str] = field(default_factory=list)
    source_id: str | None = None
    document_id: str | None = None
    document_revision: int | None = None
    document_hash: str | None = None
    span: tuple[int, int, str] | None = None
    scan_run_id: str | None = None
    manifest_sha256: str | None = None
    published_at: datetime | None = None
    available_at: datetime | None = None
    vintage: list[Vintage] = field(default_factory=list)
    identity: Identity = field(default_factory=Identity)
    scope: Scope = field(default_factory=lambda: Scope(kind="UNIVERSE"))
    numeric: NumericFact | None = None
    limitations: list[str] = field(default_factory=list)
    depends_on: list[str] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)
    ai_third_party: bool = False
    priority: float = 50
    step_id: str = ""
    evidence_id: str = ""
    content_hash: str = ""
    retention_until: datetime | None = None
    read_at: datetime | None = None

    def seal(self) -> "Evidence":
        material = {key:value for key,value in self.__dict__.items() if key not in ("step_id", "evidence_id", "content_hash", "read_at")}
        self.content_hash = hashlib.sha256(json.dumps(material, sort_keys=True, separators=(",", ":"),
                                                     default=lambda value: value.model_dump(mode="json") if hasattr(value,"model_dump") else str(value)).encode()).hexdigest()
        self.evidence_id = "ev_" + self.content_hash[:24]
        return self


@dataclass
class ToolResult:
    tool: str
    step_id: str
    state: str = "NOT_RUN"
    reason_code: str | None = None
    items: list[Evidence] = field(default_factory=list)
    visible: int = 0
    withheld: int = 0
    truncated: bool = False
    stale: bool = False
    listings: list[str] = field(default_factory=list)


@dataclass
class ToolContext:
    cutoff: datetime
    workspace_consent: bool
    max_calls: int
    deadline: float
    calls: int = 0
    memo: dict = field(default_factory=dict)
    log: list[tuple[str, str]] = field(default_factory=list)
    results: dict[str, ToolResult] = field(default_factory=dict)
    bound_workspace_hash: str | None = None

    def charge(self, n: int = 1) -> None:
        if self.calls + n > self.max_calls:
            raise ToolFailure("PARTIAL", "RETRIEVAL_EXHAUSTED")
        if time.monotonic() > self.deadline:
            raise ToolFailure("ERROR", "REQUEST_TIMEOUT")
        self.calls += n


# ------------------------------------------------------------------ helpers
def dec(value: Any) -> str | None:
    """Exact bounded decimal text. Never normalize under the ambient precision."""
    if value is None or isinstance(value,bool):return None
    try:d=Decimal(repr(value) if isinstance(value,float) else str(value))
    except (InvalidOperation,ValueError,TypeError):return None
    if not d.is_finite():return None
    if not d:return "0"
    text=format(d,"f") if -32<=d.adjusted()<=38 and len(d.as_tuple().digits)<=40 else str(d)
    if "." in text and "E" not in text and "e" not in text:text=text.rstrip("0").rstrip(".")
    return text if len(text)<=40 else None


def instant(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc) if value.tzinfo else None
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return None
        return parsed.astimezone(timezone.utc) if parsed.tzinfo else None
    return None


def _day(value: Any) -> str:
    stamp = instant(value)
    return stamp.strftime("%Y-%m-%d") if stamp else "unknown date"


def quote_of(text: str | None) -> tuple[str | None, list[str]]:
    if text and source_contains_sensitive(text):
        return None, ["SENSITIVE_SOURCE_WITHHELD"]
    clean = sanitize_untrusted(text, MAX_QUOTE)
    if not clean or not clean.strip():
        return None, []
    return clean, injection_markers(clean)


def classify(status: int, code: str) -> ToolFailure:
    if status == 403:
        return ToolFailure("RIGHTS_WITHHELD", code)
    if status in (404, 422):
        return ToolFailure("UNAVAILABLE", code)
    return ToolFailure("ERROR", code)


def guarded(call: Callable[[], Any]):
    try:
        return call()
    except ToolFailure:
        raise
    except (ServingError, finance.FinanceError, context_service.ContextError) as exc:
        raise classify(exc.status, exc.code) from exc
    except GenerationError as exc:
        raise ToolFailure("ERROR", "GENERATION_INTEGRITY_FAILED") from exc
    except Exception as exc:                                   # noqa: BLE001 - typed fail-closed; the message is never surfaced
        code = getattr(exc, "code", None)
        status = getattr(exc, "status", None)
        if isinstance(code, str) and isinstance(status, int) and code.replace("_", "").isalnum():
            raise classify(status, code) from exc
        raise ToolFailure("ERROR", "TOOL_INTERNAL_ERROR") from exc


def ai_rights(source_id: str | None, at: datetime) -> bool:
    """Whether THIRD_PARTY_AI processing of this source's text is currently granted. Unknown is a denial; the fixture registry grants none."""
    source = source_by_id(source_id) if source_id else None
    if source is None:
        return False
    try:
        return decide(finance.registry_provider(), source, Operation.THIRD_PARTY_AI, TEXT, policy.now()).decision is Decision.ALLOW
    except Exception:                                          # noqa: BLE001
        return False


def stale(cutoff: datetime, stamp: datetime | None) -> bool:
    return stamp is not None and cutoff - stamp > timedelta(days=budget.POLICY.stale_after_days)


def _vgen(run: str, digest: str, published: datetime | None, method: str | None) -> Vintage:
    return Vintage(kind="GENERATION", ref_id=run, content_hash=digest, published_at=published, available_at=published, method_version=method)


# ------------------------------------------------------------------ P08: search_screen_ast
def search_screen_ast(ctx: ToolContext, step: Any) -> ToolResult:
    from app.screening.evaluator import evaluate
    args = step.args
    result = ToolResult("search_screen_ast", step.step_id)
    ctx.charge()
    store = guarded(generation_store)
    env = guarded(lambda: evaluate(store, args.scan_run_id, args.manifest_sha256, args.screen.model_dump(mode="json", exclude_none=True)))
    guarded(generation_store)                                  # fail closed if fixture rights were withdrawn during evaluation
    published = instant(env["published_at"])
    if published is None or published > ctx.cutoff:
        raise ToolFailure("UNAVAILABLE", "GENERATION_NOT_KNOWN_AT_CUTOFF")
    data = env["data"]
    rows = data["items"][: args.max_results]
    total = len(data["items"])
    session = date.fromisoformat(str(env["as_of_session_date"]))
    for position, rec in enumerate(rows):
        values = rec["values"]
        score = dec(values.get("composite_score"))
        if score is None:
            continue
        listing = values["listing_id"]
        rank = dec(values.get("composite_rank"))
        item = Evidence(
            tool="search_screen_ast", kind="QUANT_METRIC", side="CONTEXT", direct_type="QUANT_MEASUREMENT", subject=listing, record_id=f"{listing}:composite_score", known_at=published,
            text_core=(f"{values.get('ticker') or listing} ({listing}) has composite_score {score} (legacy_v1 weighted score)"
                       + (f", competition rank {rank}" if rank else "") + f" among {data['eligible']} eligible listings in generation {env['scan_run_id']}, session {session.isoformat()}."),
            scan_run_id=env["scan_run_id"], manifest_sha256=env["manifest_sha256"], published_at=published, available_at=published,
            vintage=[_vgen(env["scan_run_id"], env["manifest_sha256"], published, env["method_version"])], identity=Identity(listing_id=listing),
            scope=Scope(kind="LISTING", basis=env["method_version"]),
            numeric=NumericFact(value=score, unit="legacy_v1 weighted score", as_of_session_date=session),
            limitations=["A measurement of a published synthetic-fixture generation; the legacy_v1 composite is not a forecast or a recommendation."], priority=30 + position * 0.01)
        result.items.append(item.seal())
        result.listings.append(listing)
    summary = Evidence(
        tool="search_screen_ast", kind="COVERAGE", side="CONTEXT", direct_type="QUANT_MEASUREMENT", subject="UNIVERSE", record_id=f"{env['scan_run_id']}:screen:{data['rule_hash'][:16]}", known_at=published,
        text_core=(f"The typed screen (rule {data['rule_hash'][:12]}) matched {data['total']} of {data['eligible']} eligible listings; {data['excluded']} were excluded and "
                   f"{data['unknown']} could not be decided because evidence was missing."),
        scan_run_id=env["scan_run_id"], manifest_sha256=env["manifest_sha256"], published_at=published, available_at=published,
        vintage=[_vgen(env["scan_run_id"], env["manifest_sha256"], published, env["method_version"])], scope=Scope(kind="UNIVERSE", basis=data["rank_basis"]),
        numeric=NumericFact(value=str(data["total"]), unit="listings", as_of_session_date=session),
        limitations=["Unknown means missing, stale or insufficient evidence; it is neither a pass nor a fail."], priority=20)
    result.items.append(summary.seal())
    result.visible = len(rows)
    result.truncated = total > len(rows)
    result.state = "PARTIAL" if result.truncated or data["unknown"] else ("AVAILABLE" if rows else "UNAVAILABLE")
    result.reason_code = None if rows else "NO_MATCHING_LISTINGS"
    return result


# ------------------------------------------------------------------ P09: get_stock_evidence
def _stock_items(env: dict, listing: str, cutoff: datetime) -> list[Evidence]:
    from app.analytics.evidence_contracts import StockEvidenceEnvelope
    env = StockEvidenceEnvelope.model_validate(env).model_dump(mode="json")
    data, published = env["data"], instant(env["published_at"])
    if published is None or published > cutoff:
        raise ToolFailure("UNAVAILABLE", "GENERATION_NOT_KNOWN_AT_CUTOFF")
    ident = data["identity"]
    identity = Identity(issuer_id=ident["issuer_id"], instrument_id=ident["instrument_id"], listing_id=ident["listing_id"])
    run, digest, method = env["scan_run_id"], env["manifest_sha256"], env["method_version"]
    session = date.fromisoformat(env["as_of_session_date"])
    base = dict(tool="get_stock_evidence", subject=listing, known_at=published, scan_run_id=run, manifest_sha256=digest, published_at=published, available_at=published,
                vintage=[_vgen(run, digest, published, method)], identity=identity)
    out: list[Evidence] = []
    legacy = data["legacy_score"]
    label = ident["ticker"] or listing
    if legacy["published_composite"] is not None:
        value = dec(legacy["published_composite"])
        lims = ["legacy_v1 is a frozen descriptive composite, not a forecast."]
        if legacy["status"] != "AVAILABLE":
            lims.append(f"Reproduction status {legacy['status']}: the published composite could not be fully recomputed from its factors.")
        if legacy["neutral_fallback_weight"]:
            lims.append(f"{dec(legacy['neutral_fallback_weight'])} of the composite weight used a neutral stand-in instead of an observation.")
        out.append(Evidence(**base, kind="QUANT_METRIC", side="CONTEXT", direct_type="QUANT_MEASUREMENT", record_id=f"{listing}:legacy_composite",
                            text_core=f"{label} ({listing}): published legacy_v1 composite is {value} points out of 100 in generation {run}, session {session.isoformat()}.",
                            scope=Scope(kind="LISTING", basis="legacy_v1"), numeric=NumericFact(value=value, unit="points of 100", as_of_session_date=session), limitations=lims, priority=10).seal())
    for line in data["factors"]:
        leg = line["legacy"]
        if leg["counted_as"] == "NEUTRAL_FALLBACK":
            out.append(Evidence(**base, kind="QUANT_METRIC", side="CONTRADICTING", direct_type="QUANT_MEASUREMENT", record_id=f"{listing}:{line['factor_id']}:fallback",
                                text_core=(f"{label} ({listing}): factor {line['factor_id']} was {leg['state']}; the legacy_v1 composite consumed a neutral stand-in of {dec(leg['stand_in_score'])} "
                                           "rather than an observed value."),
                                scope=Scope(kind="LISTING", basis="legacy_v1"), numeric=NumericFact(value=dec(leg["stand_in_score"]) or "0", unit="points of 100 (stand-in, not an observation)", as_of_session_date=session),
                                limitations=["The stand-in is not evidence about this listing."], priority=5).seal())
    for crit in data["setup"]["criteria"]:
        if crit["status"] in ("MET", "NOT_MET"):
            met = crit["status"] == "MET"
            out.append(Evidence(**base, kind="QUANT_METRIC", side="SUPPORTING" if met else "CONTRADICTING", direct_type="QUANT_MEASUREMENT", record_id=f"{listing}:setup:{crit['criterion_id']}",
                                text_core=f"{label} ({listing}): setup criterion '{crit['label']}' is {crit['status']} (rule P09_SETUP_V1) in generation {run}.",
                                scope=Scope(kind="LISTING", basis="P09_SETUP_V1"), limitations=["A descriptive rule check on published data; not a trade signal."], priority=15 if not met else 25,
                                meta={"criterion": crit["criterion_id"], "status": crit["status"]}).seal())
    for inv in data["setup"]["invalidations"]:
        if inv["status"] == "TRIGGERED":
            out.append(Evidence(**base, kind="QUANT_METRIC", side="CONTRADICTING", direct_type="QUANT_MEASUREMENT", record_id=f"{listing}:invalidation:{inv['condition_id']}",
                                text_core=f"{label} ({listing}): invalidation condition '{inv['label']}' is TRIGGERED in generation {run}.",
                                scope=Scope(kind="LISTING", basis="P09_SETUP_V1"), limitations=["A descriptive rule check on published data."], priority=4,
                                meta={"condition": inv["condition_id"]}).seal())
    risk_shown = 0
    for metric in data["risk"]["metrics"]:
        value = dec(metric["value"])
        if metric["status"] == "AVAILABLE" and value is not None and risk_shown < 4:
            risk_shown += 1
            out.append(Evidence(**base, kind="QUANT_METRIC", side="CONTEXT", direct_type="QUANT_MEASUREMENT", record_id=f"{listing}:risk:{metric['name']}",
                                text_core=f"{label} ({listing}): {metric['name']} over {metric['window']} is {value} {metric['unit']} from {metric['observations']} observations (method {metric['method']}).",
                                scope=Scope(kind="LISTING", basis=data["risk"]["method_version"]), numeric=NumericFact(value=value, unit=metric["unit"], as_of_session_date=session),
                                limitations=["A historical statistic of synthetic fixture prices; not a prediction."], priority=40).seal())
    available_risk=sum(m["status"]=="AVAILABLE" for m in data["risk"]["metrics"])
    unavailable_risk=[f"{m['name']}: {str(m.get('reason') or m['status']).replace('_',' ')}" for m in data["risk"]["metrics"] if m["status"]!="AVAILABLE"]
    incomplete=available_risk>risk_shown or bool(unavailable_risk) or legacy["status"]!="AVAILABLE" or data["price_series"]["state"]!="AVAILABLE"
    basis=f"Price basis {data['price_series']['price_basis']}; adjustment vintage {data['price_series']['adjustment_vintage']}; benchmark {data['risk']['benchmark'].get('listing_or_index_id')}; price-series state {data['price_series']['state']}."
    for item in out:
        item.limitations += [basis]+[f"P09 warning: {w}" for w in data.get("warnings",[])[:3]]
        item.seal()
    out.append(Evidence(**base,kind="COVERAGE",side="CONTRADICTING" if incomplete else "CONTEXT",direct_type="QUANT_MEASUREMENT",record_id=f"{listing}:risk-coverage",
                        text_core=f"Risk coverage for {listing}: {risk_shown} of {available_risk} available metrics included; {len(unavailable_risk)} metrics unavailable. Additional metrics are not silently treated as valid.",
                        scope=Scope(kind="LISTING",basis=data["risk"]["method_version"]),numeric=NumericFact(value=str(risk_shown),unit="included risk metrics",as_of_session_date=session),
                        limitations=[basis]+unavailable_risk[:6],priority=6,meta={"coverage_incomplete":incomplete,"available_risk_metrics":available_risk,"included_risk_metrics":risk_shown}).seal())
    return out


def get_stock_evidence(ctx: ToolContext, step: Any) -> ToolResult:
    from app.analytics.stock_evidence import evidence
    args = step.args
    result = ToolResult("get_stock_evidence", step.step_id)
    if args.listing_ids is not None:
        listings = list(args.listing_ids)
    else:
        earlier = ctx.results.get(args.from_step)
        if earlier is None or earlier.step_id == step.step_id:
            raise ToolFailure("UNAVAILABLE", "SELECTOR_UNAVAILABLE")
        listings = earlier.listings[: args.from_limit]
    if not listings:
        raise ToolFailure("UNAVAILABLE", "NO_LISTINGS_SELECTED")
    failures = 0
    for listing in listings[:5]:
        try:
            ctx.charge()
            store = guarded(generation_store)
            env = guarded(lambda: evidence(store, listing, args.scan_run_id, args.manifest_sha256))
            guarded(generation_store)
            expanded=_stock_items(env, listing, ctx.cutoff)
            result.items.extend(expanded)
            if any(i.meta.get("coverage_incomplete") for i in expanded):result.truncated=True
            result.visible += 1
        except ToolFailure as exc:
            if exc.code == "RETRIEVAL_EXHAUSTED":
                result.truncated = True
                break
            failures += 1
            result.withheld += 1
            result.reason_code = exc.code
            if exc.state == "RIGHTS_WITHHELD":
                result.state = "RIGHTS_WITHHELD"
    if result.visible == 0:
        if result.state != "RIGHTS_WITHHELD":
            result.state = "UNAVAILABLE" if not result.truncated else "PARTIAL"
        return result
    result.state = "PARTIAL" if failures or result.truncated or len(listings) > 5 else "AVAILABLE"
    return result


# ------------------------------------------------------------------ P11/P12: research composition (memoised per request)
def _research(ctx: ToolContext, args: Any) -> dict:
    from app.research.service import research
    key = ("research", args.issuer_id, args.listing_id, args.scan_run_id, args.manifest_sha256, args.consolidation, args.as_known_at.isoformat())
    if key not in ctx.memo:
        ctx.charge()
        ctx.memo[key] = guarded(lambda: research(issuer_id=args.issuer_id, listing_id=args.listing_id, scan_run_id=args.scan_run_id, manifest_sha256=args.manifest_sha256,
                                                 as_known_at=args.as_known_at, consolidation=args.consolidation))
    return ctx.memo[key]


def _passage(ev: dict) -> tuple[str | None, list[str], tuple[int, int, str]]:
    quote, flags = quote_of(ev["passage"])
    return quote, flags, (ev["span_start"], ev["span_end"], ev["span_digest"])


def reported_fact_unit(fact: dict) -> str | None:
    from app.finance.taxonomy import concept, Kind
    definition = concept(fact["concept"])
    if definition.kind is Kind.RATIO:
        return "percent points" if "percent points" in definition.definition else "dimensionless ratio"
    return fact["currency"] or None


def get_issuer_financials(ctx: ToolContext, step: Any) -> ToolResult:
    args = step.args
    env = _research(ctx, args)
    result = ToolResult("get_issuer_financials", step.step_id)
    ident = Identity(issuer_id=env["issuer_id"], instrument_id=env["instrument_id"], listing_id=env["listing_id"])
    fact_ev: dict[str, str] = {}
    result.truncated = len(env["facts"]) > policy_cap("get_issuer_financials")
    for fact in env["facts"][: policy_cap("get_issuer_financials")]:
        value = dec(fact["value_base"])
        unit = reported_fact_unit(fact)
        if fact["value_state"] not in ("REPORTED", "DERIVED") or value is None or unit is None:
            result.withheld += 1
            continue
        quote, flags, span = _passage(fact["evidence"])
        ref = fact["evidence"]
        source = ref["source_id"]
        is_derived = fact["derivation"] == "DERIVED"
        limits = [f"Audit status: {fact['audit_status']}."]
        if fact["revision_no"] > 1:
            limits.append(f"Revision {fact['revision_no']}: an earlier reported value was superseded.")
        known = instant(fact["first_known_at"])
        if known is None or known > ctx.cutoff or not fact["pit_eligible"]:
            result.withheld += 1
            continue
        if stale(ctx.cutoff, known):
            limits.append(f"STALE: first known more than {budget.POLICY.stale_after_days} days before the cutoff.")
            result.stale = True
        if not fact["pit_eligible"]:
            limits.append("Not point-in-time eligible: its availability time is uncertain.")
        item = Evidence(
            tool="get_issuer_financials", kind="FACT", side="CONTEXT", direct_type="QUANT_MEASUREMENT" if is_derived else "VERIFIED_SOURCE", subject=env["listing_id"], record_id=fact["revision_id"], known_at=known,
            text_core=(f"{fact['concept_label']} for the {fact['period_type'].lower()} period {fact['period_start']} to {fact['period_end']} ({fact['consolidation'].lower()}) is {value} "
                       f"{unit} ({'base currency units' if fact['currency'] else 'as reported, not currency-scaled'}; {fact['derivation'].lower()}), revision {fact['revision_no']}."),
            quote=quote, quote_flags=flags, source_id=source, document_id=ref["document_id"], document_revision=ref["document_revision"], document_hash=ref["document_hash"], span=span,
            published_at=instant(fact["filing_published_at"]), available_at=known,
            vintage=[Vintage(kind="DOCUMENT", ref_id=ref["document_id"], revision=ref["document_revision"], content_hash=ref["document_hash"], published_at=instant(fact["filing_published_at"]), available_at=known)],
            identity=ident, scope=Scope(kind="ISSUER", consolidation=fact["consolidation"], basis=fact["taxonomy_version"]),
            numeric=NumericFact(value=value, unit=unit, period_start=date.fromisoformat(str(fact["period_start"])), period_end=date.fromisoformat(str(fact["period_end"])), period_type=fact["period_type"]),
            limitations=limits, ai_third_party=ai_rights(source, ctx.cutoff), priority=35, meta={"concept": fact["concept"], "revision_id": fact["revision_id"]})
        result.items.append(item.seal())
        fact_ev[fact["revision_id"]] = item.evidence_id
    for metric in env["derived_metrics"]:
        if metric["state"] != "AVAILABLE" or dec(metric["value"]) is None or not metric["input_revision_ids"]:
            continue
        needed = [fact_ev[r] for r in metric["input_revision_ids"] if r in fact_ev]
        if len(needed) != len(metric["input_revision_ids"]):
            result.withheld += 1
            continue
        first = next(i for i in result.items if i.evidence_id == needed[0])
        item = Evidence(
            tool="get_issuer_financials", kind="FACT", side="CONTEXT", direct_type="QUANT_MEASUREMENT", subject=env["listing_id"], record_id=f"{metric['metric_id']}:{metric['period_end']}:{metric['consolidation']}",
            known_at=max(i.known_at for i in result.items if i.evidence_id in needed),
            text_core=(f"{metric['metric_id']} ({metric['definition']}) for the {metric['period_type'].lower()} period {metric['period_start']} to {metric['period_end']} "
                       f"({metric['consolidation'].lower()}) is {dec(metric['value'])} ({metric['unit']}), method {metric.get('method_version', 'P12_METRICS_V1')}."),
            vintage=first.vintage, identity=ident, scope=Scope(kind="ISSUER", consolidation=metric["consolidation"], basis=metric.get("method_version", "P12_METRICS_V1")),
            numeric=NumericFact(value=dec(metric["value"]) or "0", unit=metric["unit"], period_start=date.fromisoformat(str(metric["period_start"])), period_end=date.fromisoformat(str(metric["period_end"])),
                                period_type=metric["period_type"]),
            limitations=["Computed from the cited reported facts; a derived ratio is not a forecast."], depends_on=needed, priority=36, meta={"metric": metric["metric_id"]})
        result.items.append(item.seal())
    cov = env["coverage"]["financials"]
    result.visible, result.withheld, result.truncated = len(result.items), result.withheld + cov["withheld"], result.truncated or bool(cov["truncated"])
    result.state = "UNAVAILABLE" if not result.items else ("PARTIAL" if cov["state"] == "PARTIAL" or result.withheld or result.truncated else "AVAILABLE")
    result.reason_code = cov["reason"] if cov["state"] != "AVAILABLE" else None
    return result


def policy_cap(tool: str) -> int:
    return policy.tool_policy(tool).budget.max_results


_EVENT_TYPE = {"CONFIRMED_FILING_FACT": "VERIFIED_SOURCE", "UNVERIFIED_REPORT": "UNVERIFIED_REPORT", "CONTESTED": "UNVERIFIED_REPORT", "WITHDRAWN": "UNVERIFIED_REPORT", "INFERENCE": "MODEL_INFERENCE"}


def get_event_evidence(ctx: ToolContext, step: Any) -> ToolResult:
    args = step.args
    env = _research(ctx, args)
    result = ToolResult("get_event_evidence", step.step_id)
    ident = Identity(issuer_id=env["issuer_id"], instrument_id=env["instrument_id"], listing_id=env["listing_id"])
    def adverse(event):
        return any(c["verification_state"] in ("CONTESTED","WITHDRAWN") or c["contradicted_by"] for c in event["claims"])
    for event in sorted(env["events"], key=lambda e:(adverse(e),str(e["available_at"] or ""),e["event_id"]),reverse=True):
        if not event["pit_eligible"]:
            result.withheld += 1
            continue
        available = instant(event["available_at"])
        if available is None or available > ctx.cutoff:
            result.withheld += 1
            continue
        for claim in sorted(event["claims"],key=lambda c:(c["verification_state"] in ("CONTESTED","WITHDRAWN") or bool(c["contradicted_by"])),reverse=True):
            if len(result.items) >= policy_cap("get_event_evidence"):
                result.truncated = True
                break
            state = claim["verification_state"]
            quote, flags, span = _passage(claim["evidence"])
            ref = claim["evidence"]
            claim_known = instant(claim["first_known_at"])
            if claim_known is None or claim_known > ctx.cutoff:
                result.withheld += 1
                continue
            known = max(available, claim_known)
            contested = state in ("CONTESTED", "WITHDRAWN") or bool(claim["contradicted_by"]) or event["status"] != "ACTIVE" or claim["status"] != "ACTIVE"
            limits = [f"Verification state: {state}; extraction method {claim['extraction_method']}."]
            if event["time_state"] == "AMBIGUOUS":
                limits.append("The event time is ambiguous; availability may be later than stated.")
            if stale(ctx.cutoff, known):
                limits.append(f"STALE: available more than {budget.POLICY.stale_after_days} days before the cutoff.")
                result.stale = True
            if contested:
                limits.append("Contested, superseded or withdrawn: do not treat as established.")
            core = f"{event['event_type']} event {event['event_id']} (available {_day(known)}, source {event['source_id']}): claim {claim['relation']}"
            core += f" = {sanitize_untrusted(claim['object'], 80)}" if claim["object"] else ""
            core += f" {sanitize_untrusted(claim['unit'], 20)}" if claim["unit"] else ""
            core += f", state {state}" + (", withdrawn" if state == "WITHDRAWN" or claim["status"] == "WITHDRAWN" else "") + "."
            item = Evidence(
                tool="get_event_evidence", kind="EVENT_CLAIM", side="CONTRADICTING" if contested else "SUPPORTING", direct_type=_EVENT_TYPE[state], subject=env["listing_id"], record_id=claim["claim_id"],
                known_at=known, text_core=core, quote=quote, quote_flags=flags, source_id=ref["source_id"], document_id=ref["document_id"], document_revision=ref["document_revision"],
                document_hash=ref["document_hash"], span=span, published_at=instant(event["published_at"]), available_at=available,
                vintage=[Vintage(kind="DOCUMENT", ref_id=ref["document_id"], revision=ref["document_revision"], content_hash=ref["document_hash"], published_at=instant(event["published_at"]), available_at=available)],
                identity=ident, scope=Scope(kind="ISSUER", basis=event["taxonomy_version"]), limitations=limits, ai_third_party=ai_rights(ref["source_id"], ctx.cutoff),
                priority=12 if contested else 22, meta={"event_id": event["event_id"], "event_type": event["event_type"], "contested": contested, "state": state,
                                                         "contradicted_by": sorted(claim["contradicted_by"])})
            result.items.append(item.seal())
    cov = env["coverage"]["events"]
    result.visible, result.withheld = len(result.items), max(result.withheld, cov["withheld"])
    result.truncated = result.truncated or bool(cov["truncated"])
    result.state = "UNAVAILABLE" if not result.items else ("PARTIAL" if cov["state"] == "PARTIAL" or result.truncated or result.withheld else "AVAILABLE")
    result.reason_code = cov["reason"] if cov["state"] != "AVAILABLE" else None
    return result


# ------------------------------------------------------------------ P10/P11: get_public_sources
def get_public_sources(ctx: ToolContext, step: Any) -> ToolResult:
    """Existing RETAINED, authorised documents only: P10's rights-filtered read. No URL is fetched, none is returned."""
    args = step.args
    result = ToolResult("get_public_sources", step.step_id)
    types = list(args.source_priorities) or [None]
    seen: set[str] = set()
    for source_type in types:
        ctx.charge()
        page = guarded(lambda: context_service.documents(context_service.configured_store(), context_service.registry_provider(), context_service.now(), source_id=None, source_type=source_type,
                                                         issuer_id=args.issuer_id, limit=args.max_documents, cursor=None, as_of=args.as_of))
        result.withheld = max(result.withheld, page["withheld"] + page["withheld_on_page"])
        result.truncated = result.truncated or bool(page.get("next_cursor")) or page.get("total",len(page["documents"])) > len(page["documents"])
        for doc in page["documents"]:
            if doc["document_id"] in seen or len(result.items) >= args.max_documents:
                result.truncated = result.truncated or len(result.items) >= args.max_documents
                continue
            seen.add(doc["document_id"])
            shown = doc["display_allowed"]["excerpt"] and bool(doc["excerpt"])
            quote, flags = quote_of(doc["excerpt"]) if shown else (None, [])
            if quote is None:
                shown = False
            published, available = instant(doc["published_at"]), instant(doc["available_at"])
            if available is None or available > ctx.cutoff or (published is not None and published > ctx.cutoff):
                result.withheld += 1
                continue
            confirmed = doc["source_type"] in ("CORPORATE_FILING", "OFFICIAL_MACRO", "EXCHANGE_DISCLOSURE")
            limits = [f"Source type {doc['source_type']}; document state {doc['state']}."]
            if not shown:
                limits.append("Excerpt text is not available to display under the current rights; only metadata is cited.")
            if not confirmed:
                limits.append("Licensed news is an unverified report, not a confirmed fact.")
            if stale(ctx.cutoff, published or available):
                limits.append(f"STALE: published more than {budget.POLICY.stale_after_days} days before the cutoff.")
                result.stale = True
            item = Evidence(
                tool="get_public_sources", kind="SOURCE_EXCERPT", side="CONTEXT", direct_type="VERIFIED_SOURCE" if confirmed and shown else "UNVERIFIED_REPORT", subject=args.issuer_id, record_id=doc["document_id"], known_at=available,
                text_core=(f"{doc['source_type']} document {doc['document_id']} (revision {doc['revision_no']}) from {doc['source_id']}, published {_day(published)}, available {_day(available)}"
                           + (", quoted passage below." if shown else ", text not displayable.")),
                quote=quote, quote_flags=flags, source_id=doc["source_id"], document_id=doc["document_id"], document_revision=doc["revision_no"], document_hash=doc["content_hash"],
                published_at=published, available_at=available,
                vintage=[Vintage(kind="DOCUMENT", ref_id=doc["document_id"], revision=doc["revision_no"], content_hash=doc["content_hash"], published_at=published, available_at=available)],
                identity=Identity(issuer_id=args.issuer_id), scope=Scope(kind="ISSUER", basis=doc["source_type"]), limitations=limits, ai_third_party=ai_rights(doc["source_id"], ctx.cutoff), priority=45)
            result.items.append(item.seal())
    result.visible = len(result.items)
    result.state = "UNAVAILABLE" if not result.items else ("PARTIAL" if result.withheld or result.truncated else "AVAILABLE")
    result.reason_code = "NO_VISIBLE_DOCUMENTS" if not result.items else ("WITHHELD_INPUTS" if result.withheld else None)
    return result


# ------------------------------------------------------------------ get_coverage
def get_coverage(ctx: ToolContext, step: Any) -> ToolResult:
    args = step.args
    result = ToolResult("get_coverage", step.step_id)
    ctx.charge()
    store = guarded(generation_store)
    manifest, _, published_s = guarded(lambda: verified(store, GenerationPin(0, args.scan_run_id, args.manifest_sha256)))
    published = instant(published_s)
    if published is None or published > ctx.cutoff:
        raise ToolFailure("UNAVAILABLE", "GENERATION_NOT_KNOWN_AT_CUTOFF")
    session = date.fromisoformat(manifest["session_date"])
    result.items.append(Evidence(
        tool="get_coverage", kind="COVERAGE", side="CONTEXT", direct_type="QUANT_MEASUREMENT", subject="UNIVERSE", record_id=f"{args.scan_run_id}:quality", known_at=published,
        text_core=(f"Generation {args.scan_run_id} accounts for {manifest['accounted_count']} of {manifest['expected_count']} expected listings; {manifest['eligible_count']} have eligible payloads "
                   f"(session {session.isoformat()}). Accounted does not mean every factor is valid."),
        scan_run_id=args.scan_run_id, manifest_sha256=args.manifest_sha256, published_at=published, available_at=published,
        vintage=[_vgen(args.scan_run_id, args.manifest_sha256, published, manifest["method_version"])], scope=Scope(kind="COVERAGE", basis=manifest["method_version"]),
        numeric=NumericFact(value=str(manifest["eligible_count"]), unit="eligible listings", as_of_session_date=session),
        limitations=["Coverage describes the published synthetic fixture generation only."], priority=8).seal())
    # P10's source readiness totals have no as-of argument. Never backdate today's
    # documents, quarantine totals or latest publication as historical knowledge.
    result.visible = len(result.items)
    result.state = "PARTIAL"
    result.reason_code = "SOURCE_COVERAGE_AS_OF_UNAVAILABLE"
    result.items[0].limitations.append("Source-wide operational coverage has no accepted historical snapshot contract and is unavailable here; issuer document reads remain as-of filtered.")
    result.items[0].seal()
    return result


# ------------------------------------------------------------------ P13: get_relationships (optional)
def pinned_sector_ids(pin: tuple[str, str], at: datetime) -> frozenset[str]:
    """Adapter for P13's `sector_loader`: the canonical sector IDs of ONE verified generation published no later than ``at``.
    (`app.research.relationship_pin` compares the publication string with a datetime; this adapter parses the instant first and leaves that module untouched.)"""
    from app.analytics.service import load
    _, _, published, evidence = load(generation_store(), GenerationPin(0, *pin))
    stamp = instant(published)
    if stamp is None or stamp > at:
        raise ServingError("GENERATION_NOT_KNOWN_AT_CUTOFF", 422)
    if evidence is None:
        raise ServingError("PINNED_CLASSIFICATION_UNAVAILABLE", 503)
    return frozenset(entry.sector_id for entry in evidence.classifications.values())


def get_relationships(ctx: ToolContext, step: Any) -> ToolResult:
    from app.context import relationship_service as rel
    args = step.args
    result = ToolResult("get_relationships", step.step_id)
    ctx.charge()
    try:
        env = guarded(lambda: rel.explore(entity_id=args.entity_id, as_known_at=args.as_known_at, max_hops=args.max_hops, max_nodes=args.max_nodes, scan_run_id=args.scan_run_id,
                                          manifest_sha256=args.manifest_sha256, sector_loader=pinned_sector_ids))
    except ToolFailure:
        raise
    known = args.as_known_at
    for edge in env["edges"]:
        if len(result.items) >= policy_cap("get_relationships"):
            result.truncated = True
            break
        edge_known = instant(edge["available_at"])
        if edge_known is None or edge_known > ctx.cutoff:
            result.withheld += 1
            continue
        hypothesis = edge["relationship_class"] == "SECTOR_HYPOTHESIS"
        contested = edge["verification_state"] == "CONTESTED" or bool(edge["conflicts_with"]) or edge["conflict_withheld"]
        direct = "RESEARCH_HYPOTHESIS" if hypothesis else ("UNVERIFIED_REPORT" if contested else "VERIFIED_SOURCE")
        ev = edge["evidence"][0] if edge["evidence"] else None
        if not hypothesis and ev is None:
            result.withheld += 1
            continue                                       # a "verified" relationship without a retrieved passage is never cited
        quote, flags, span = _passage(ev) if ev else (None, [], None)
        item = Evidence(
            tool="get_relationships", kind="RELATIONSHIP", side="CONTRADICTING" if contested else "CONTEXT", direct_type=direct, subject=args.entity_id, record_id=edge["revision_id"],
            known_at=edge_known,
            text_core=(f"{'Sector hypothesis' if hypothesis else ('Contested sourced relationship' if contested else 'Source-confirmed relationship')} {edge['type']}: {edge['from_entity']} -> {edge['to_entity']} "
                       f"(effective from {edge['effective_from']}, revision {edge['revision_no']}, state {edge['verification_state']}); magnitude is unestimated."),
            quote=quote, quote_flags=flags, source_id=ev["source_id"] if ev else None, document_id=ev["document_id"] if ev else None, document_revision=ev["document_revision"] if ev else None,
            document_hash=ev["document_hash"] if ev else None, span=span, scan_run_id=args.scan_run_id, manifest_sha256=args.manifest_sha256, available_at=instant(edge["available_at"]),
            vintage=[Vintage(kind="REGISTRY", ref_id=edge["revision_id"], revision=edge["revision_no"], available_at=instant(edge["available_at"]))]
                    + ([Vintage(kind="DOCUMENT", ref_id=ev["document_id"], revision=ev["document_revision"], content_hash=ev["document_hash"])] if ev else []),
            identity=Identity(), scope=Scope(kind="SECTOR" if hypothesis else "ISSUER", basis=edge["relationship_class"]),
            limitations=["Correlation or exposure is not causation; magnitude is not estimated."] + [f"Countervailing: {sanitize_untrusted(c, 160)}" for c in edge["countervailing_channels"][:2]],
            ai_third_party=ai_rights(ev["source_id"], known) if ev else False, priority=14 if contested else 38,
            meta={"class": edge["relationship_class"], "mechanism": sanitize_untrusted(edge["mechanism"], 240), "counter": [sanitize_untrusted(c, 160) for c in edge["countervailing_channels"][:2]]})
        result.items.append(item.seal())
    for obs in env["macro_observations"]:
        if len(result.items) >= policy_cap("get_relationships"):
            result.truncated = True
            break
        ev = obs["evidence"]
        quote, flags, span = _passage(ev)
        value = dec(obs["value"])
        observation_known = instant(obs["available_at"])
        if observation_known is None or observation_known > ctx.cutoff:
            result.withheld += 1
            continue
        if value is None:
            continue
        item = Evidence(
            tool="get_relationships", kind="MACRO_OBSERVATION", side="CONTEXT", direct_type="VERIFIED_SOURCE", subject=f"macro:{obs['series_id']}", record_id=obs["observation_id"],
            known_at=observation_known, text_core=f"Macro series {obs['series_id']} for {obs['period']} is {value} {obs['unit']} (release {obs['release_vintage']}, {obs['quality'].lower()}).",
            quote=quote, quote_flags=flags, source_id=ev["source_id"], document_id=ev["document_id"], document_revision=ev["document_revision"], document_hash=ev["document_hash"], span=span,
            published_at=instant(obs["published_at"]), available_at=instant(obs["available_at"]),
            vintage=[Vintage(kind="DOCUMENT", ref_id=ev["document_id"], revision=ev["document_revision"], content_hash=ev["document_hash"], published_at=instant(obs["published_at"]),
                             available_at=instant(obs["available_at"]))],
            scope=Scope(kind="MACRO", basis=obs["clock_basis"], note=obs["geography"]),
            numeric=NumericFact(value=value, unit=obs["unit"], period_start=date.fromisoformat(str(obs["period"])), period_end=date.fromisoformat(str(obs["period"])), period_type="POINT"),
            limitations=([f"Benchmark session state {obs['benchmark_state']}: no forward-fill."] if obs["benchmark_state"] == "HOLIDAY_MISMATCH" else []),
            ai_third_party=ai_rights(ev["source_id"], known), priority=42)
        result.items.append(item.seal())
    cov = env["coverage"]
    result.visible, result.withheld, result.truncated = len(result.items), result.withheld + cov["withheld"], result.truncated or bool(cov["truncated"])
    result.state = "UNAVAILABLE" if not result.items else ("PARTIAL" if result.withheld or result.truncated else "AVAILABLE")
    result.reason_code = None if result.items else "NO_VISIBLE_EDGES"
    return result


# ------------------------------------------------------------------ P14: get_watchlist_alerts (optional, server-bound workspace)
def get_watchlist_alerts(ctx: ToolContext, step: Any) -> ToolResult:
    """READ ONLY: ``list_alerts`` is a SELECT. It never evaluates a workspace, acknowledges, dismisses, delivers or erases anything."""
    from app.monitoring import engine
    from app.monitoring.store import MonitorError, configured_store as monitor_store
    args = step.args
    result = ToolResult("get_watchlist_alerts", step.step_id)
    if not ctx.workspace_consent:
        raise ToolFailure("UNAVAILABLE", "CONSENT_REQUIRED")
    key = policy.fixture_workspace()
    if key is None:
        raise ToolFailure("UNAVAILABLE", "FIXTURE_WORKSPACE_UNCONFIGURED")
    if ctx.bound_workspace_hash is not None and hashlib.sha256(key.encode()).hexdigest()!=ctx.bound_workspace_hash:
        raise ToolFailure("UNAVAILABLE","WORKSPACE_REBOUND")
    ctx.charge()
    try:
        store = monitor_store()
        env = guarded(lambda: engine.list_alerts(store, key, status=args.status, limit=args.limit))
    except MonitorError as exc:
        raise classify(exc.status, exc.code) from exc
    result.truncated = len(env["alerts"]) >= args.limit
    for alert in env["alerts"]:
        if alert["display"] != "SHOWN":
            result.withheld += 1
            continue
        created = instant(alert["created_at"])
        available = instant(alert["available_at"])
        status_at = instant(alert.get("status_at"))
        if created is None or available is None or status_at is None or max(created,available,status_at) > ctx.cutoff:
            result.withheld += 1
            continue                                         # an alert that did not yet exist at the cutoff is not evidence at that cutoff
        available = max(created,available,status_at)
        summary = alert["summary"]
        cls = summary.get("class")
        technical = cls == "TECHNICAL_OBSERVATION"
        source = summary.get("source", {}) if isinstance(summary.get("source"), dict) else {}
        item = Evidence(
            tool="get_watchlist_alerts", kind="ALERT", side="CONTEXT", direct_type="QUANT_MEASUREMENT" if technical else "UNVERIFIED_REPORT", subject=str(alert["subject"])[:60], record_id=alert["alert_id"],
            known_at=available,
            text_core=f"Alert {alert['alert_id']} ({alert['kind']}, {cls}) for {str(alert['subject'])[:60]} is {alert['status']}: {sanitize_untrusted(summary.get('headline'), 200)}.",
            source_id=source.get("source_id"), document_id=source.get("document_id"), scan_run_id=source.get("scan_run_id"), manifest_sha256=source.get("manifest_sha256"),
            available_at=available, vintage=[Vintage(kind="REGISTRY", ref_id=alert["alert_id"], revision=alert["rule_version"], available_at=available)],
            identity=Identity(issuer_id=alert["issuer_id"], listing_id=str(alert["subject"])[:60] if ":" in str(alert["subject"]) and cls == "TECHNICAL_OBSERVATION" else None),
            scope=Scope(kind="WORKSPACE_FIXTURE", basis="P14_V1", note="disposable single-user fixture; not production authentication"),
            limitations=["Descriptive monitoring of published data; not a recommendation, forecast or probability.", "Nothing was acknowledged, dismissed, evaluated or sent by this read."] + ([] if technical else ["Monitoring registry metadata only: the underlying source passage was not retrieved or independently verified by this alert read."]),
            priority=18, meta={"alert_status": alert["status"], "kind": alert["kind"]})
        result.items.append(item.seal())
    result.visible = len(result.items)
    result.state = "UNAVAILABLE" if not result.items and not result.withheld else ("PARTIAL" if result.withheld or result.truncated else "AVAILABLE")
    result.reason_code = "NO_VISIBLE_ALERTS" if not result.items else ("WITHHELD_INPUTS" if result.withheld else None)
    return result


# ------------------------------------------------------------------ P16 / P17: stored results, READ ONLY (overridable readers for tests)
def _lab_readers():
    from app.research.archive import configured_archive
    from app.research.lab.registry import configured_lab
    return configured_lab(), configured_archive()


def _result_available(lab, experiment_id: str, kind: str, cutoff: datetime) -> bool:
    rows = lab.records(experiment_id, kind)
    stamp = instant(rows[0]["at"]) if rows else None
    return stamp is not None and stamp <= cutoff


def research_metric_unit(metric: str) -> str:
    return {"TOTAL_RETURN":"total_return (fraction)", "EXCESS_TOTAL_RETURN":"excess_total_return (fraction)",
            "SHARPE":"sharpe (annualised sqrt(252), dimensionless)", "MEAN_IC":"mean_ic (Spearman correlation coefficient)"}.get(metric,"unknown metric unit")


def run_existing_research(ctx: ToolContext, step: Any) -> ToolResult:
    """Reads ONE stored P16 result. ``lab.service.get`` only SELECTs the registry and archive; register/lock/search/run_test/reproduce are never imported here."""
    from app.research.lab import service as lab_service
    args = step.args
    result = ToolResult("run_existing_research", step.step_id)
    ctx.charge()
    lab, archive = guarded(_lab_readers)
    view = guarded(lambda: lab_service.get(lab, archive, args.experiment_id))
    if view.get("results_withheld"):
        raise ToolFailure("RIGHTS_WITHHELD", "RESULT_INVALIDATED_OR_WITHHELD")
    if view["state"] != "TEST_EVALUATED" or view["test"] is None:
        raise ToolFailure("UNAVAILABLE", "NO_STORED_TEST_RESULT")
    validity = view.get("validity")
    if not isinstance(validity,dict) or validity.get("status") != "VALID" or validity.get("results_visible") is not True or view.get("results_withheld"):
        raise ToolFailure("RIGHTS_WITHHELD", "RESULT_INVALIDATED_OR_WITHHELD")
    if not guarded(lambda: _result_available(lab, args.experiment_id, "TEST", args.as_known_at)):
        raise ToolFailure("UNAVAILABLE", "RESULT_NOT_AVAILABLE_AT_CUTOFF")
    spec, test = view["spec"], view["test"]
    if not isinstance(test,dict) or test.get("status") in ("FAILED","INSUFFICIENT_SAMPLE","UNDEFINED") or dec(test.get("primary_value")) is None:
        raise ToolFailure("UNAVAILABLE","STORED_TEST_FAILED_OR_UNDEFINED")
    stamp = instant(lab.records(args.experiment_id, "TEST")[0]["at"])
    if stamp is None or stamp > ctx.cutoff:
        raise ToolFailure("UNAVAILABLE", "RESULT_NOT_AVAILABLE_AT_CUTOFF")
    primary = dec(test.get("primary_value")) if isinstance(test, dict) else None
    labels = list(view["labels"])
    try:
        tw = (view.get("manifest") or {}).get("test_window") or {}
        window = (date.fromisoformat(str(tw["first"])[:10]), date.fromisoformat(str(tw["last"])[:10])) if "first" in tw and "last" in tw else None
    except (ValueError, TypeError):
        window = None
    if primary is not None and window is None:
        raise ToolFailure("UNAVAILABLE","RESULT_PERIOD_UNAVAILABLE")
    item = Evidence(
        tool="run_existing_research", kind="RESEARCH_RESULT", side="CONTEXT", direct_type="QUANT_MEASUREMENT", subject=args.experiment_id, record_id=args.experiment_id, known_at=stamp,
        text_core=(f"Stored fixture experiment {args.experiment_id} ('{sanitize_untrusted(spec.get('title'), 100)}', mode {spec.get('mode')}) has a single-use held-out test result "
                   f"(result hash {str(test.get('result_hash'))[:16]})" + (f" with {spec.get('primary_metric')} = {primary}." if primary is not None else ".")),
        available_at=stamp, vintage=[Vintage(kind="RESULT", ref_id=args.experiment_id, content_hash=str(test.get("result_hash")), available_at=stamp, method_version=str(view["spec_hash"])[:16])],
        scope=Scope(kind="STUDY", basis="P16_V1", note=",".join(labels)[:190]),
        numeric=NumericFact(value=primary, unit=research_metric_unit(spec.get("primary_metric")), period_start=window[0], period_end=window[1],
                            period_type="TEST_WINDOW") if primary is not None and window else (NumericFact(value=primary, unit=research_metric_unit(spec.get("primary_metric"))) if primary is not None else None),
        limitations=["A descriptive result on a synthetic fixture archive; it is not evidence of predictive power or statistical superiority."] + [f"Label: {x}" for x in labels[:3]],
        priority=44, meta={"result_hash": test.get("result_hash"), "labels": labels})
    result.items.append(item.seal())
    if spec.get("primary_metric")=="SHARPE":
        item.limitations.append(f"Annualised Sharpe = mean(daily return - daily risk-free)/sample standard deviation * sqrt(252); annual risk-free assumption {spec['execution']['risk_free_annual']} (fraction), converted by (1+rf_annual)^(1/252)-1.")
        item.seal()
    nc=test.get("negative_control") or {}
    p_control=dec(nc.get("p_value_control_at_least_strategy"))
    if p_control is not None:
        control_text=(f"Stored negative-control comparison for {args.experiment_id}: p_control = {p_control}; {nc.get('draws_defined')} defined seeded controls. "
                      "The stored value uses (1 + controls at least as good as the strategy)/(1 + defined controls); it is not adjusted for configuration search and establishes no market skill.")
        result.items.append(replace(item,record_id=args.experiment_id+":negative-control",side="CONTRADICTING",text_core=control_text,
                                    numeric=NumericFact(value=p_control,unit="control comparison fraction",period_start=window[0],period_end=window[1],period_type="TEST_WINDOW"),
                                    priority=6,meta={"result_hash":test.get("result_hash"),"control_values":nc.get("control_values"),"draws_defined":nc.get("draws_defined")}).seal())
    else:
        result.items.append(replace(item,record_id=args.experiment_id+":negative-control-unavailable",side="CONTRADICTING",numeric=None,priority=6,
                                   text_core=f"Stored negative-control comparison for {args.experiment_id} is unavailable; no baseline superiority claim is supported.",meta={"result_hash":test.get("result_hash"),"control_state":"UNAVAILABLE"}).seal())
    uncertainty=test.get("uncertainty") or {}
    inference=uncertainty.get("primary_inference") or {}
    status=str(inference.get("state") or "UNAVAILABLE")
    series_unit={"SHARPE":"mean daily excess return","TOTAL_RETURN":"mean log daily return","EXCESS_TOTAL_RETURN":"mean log relative return","MEAN_IC":"mean IC coefficient"}[spec["primary_metric"]]
    result.items.append(replace(item,record_id=args.experiment_id+":inference-state",side="CONTRADICTING",numeric=None,priority=6,
                               text_core=f"Stored primary inference for {args.experiment_id} is {status}, method {inference.get('method') or 'unavailable'}; inferential-series unit {series_unit}. This is not an interval for the headline portfolio metric. Synthetic results do not validate predictive skill.",
                               meta={"result_hash":test.get("result_hash"),"inference_state":status}).seal())
    for key in ("low","high","p_value"):
        value=dec(inference.get(key))
        if value is not None:
            unit="p-value fraction" if key=="p_value" else series_unit
            result.items.append(replace(item,record_id=args.experiment_id+":inference:"+key,side="CONTRADICTING",priority=6,
                                       text_core=f"Stored primary inference {key} for {args.experiment_id} = {value} ({unit}); state {status}, method {inference.get('method') or 'unavailable'}.",
                                       numeric=NumericFact(value=value,unit=unit,period_start=window[0],period_end=window[1],period_type="TEST_WINDOW"),
                                       meta={"result_hash":test.get("result_hash"),"inference_field":key,"inference_state":status}).seal())
    result.visible, result.state = 1, "AVAILABLE"
    return result


def read_event_studies(ctx: ToolContext, step: Any) -> ToolResult:
    """Reads ONE stored P17 event-study result. ``event_study.service.get`` only reads; register/lock/search/run_test/reproduce/export are never imported here."""
    from app.research.event_study import service as study_service
    args = step.args
    result = ToolResult("read_event_studies", step.step_id)
    ctx.charge()
    lab, archive = guarded(_lab_readers)
    view = guarded(lambda: study_service.get(lab, archive, args.experiment_id))
    validity = view.get("validity")
    if not isinstance(validity,dict) or validity.get("status") != "VALID" or validity.get("results_visible") is not True:
        raise ToolFailure("RIGHTS_WITHHELD", "RESULT_INVALIDATED_OR_WITHHELD")
    if view["state"] != "TEST_EVALUATED" or view["test"] is None:
        raise ToolFailure("UNAVAILABLE", "NO_STORED_TEST_RESULT")
    if not guarded(lambda: _result_available(lab, args.experiment_id, "TEST", args.as_known_at)):
        raise ToolFailure("UNAVAILABLE", "RESULT_NOT_AVAILABLE_AT_CUTOFF")
    spec, test, cohort = view["spec"], view["test"], view.get("cohort") or {}
    aggregate=test.get("aggregate",{}) if isinstance(test,dict) else {}
    if not isinstance(test,dict) or test.get("state") in ("FAILED","INSUFFICIENT_SAMPLE","UNDEFINED") or aggregate.get("state") != "AVAILABLE" or dec(aggregate.get("mean_car")) is None:
        raise ToolFailure("UNAVAILABLE","STORED_TEST_FAILED_OR_UNDEFINED")
    stamp = instant(lab.records(args.experiment_id, "TEST")[0]["at"])
    if stamp is None or stamp > ctx.cutoff:
        raise ToolFailure("UNAVAILABLE", "RESULT_NOT_AVAILABLE_AT_CUTOFF")
    counts = (cohort.get("counts") or {}) if isinstance(cohort, dict) else {}
    eligible = counts.get("eligible")
    labels = list(view["labels"])
    item = Evidence(
        tool="read_event_studies", kind="EVENT_STUDY_RESULT", side="CONTEXT", direct_type="QUANT_MEASUREMENT", subject=args.experiment_id, record_id=args.experiment_id, known_at=stamp,
        text_core=(f"Stored fixture event study {args.experiment_id} ('{sanitize_untrusted(spec.get('title'), 100)}') has a single-use held-out result (result hash {str(test.get('result_hash'))[:16]})"
                   + (f". The full archived cohort contains {eligible} eligible events; this is not the held-out subset count." if isinstance(eligible, int) else ".")
                   + f" Cohort cutoff {spec['cohort_as_of']}; archive as-of {spec['archive_as_of']}.") ,
        available_at=stamp, vintage=[Vintage(kind="RESULT", ref_id=args.experiment_id, content_hash=str(test.get("result_hash")), available_at=stamp)],
        scope=Scope(kind="STUDY", basis="P17_V1", note=",".join(labels)[:190]),
        numeric=NumericFact(value=str(eligible), unit="full archived-cohort eligible events",period_type="FULL_ARCHIVED_COHORT") if isinstance(eligible, int) and not isinstance(eligible, bool) else None,
        limitations=["A descriptive event chronology on synthetic fixtures; it establishes no causal, predictive or investable effect."] + [f"Label: {x}" for x in labels[:3]],
        priority=46, meta={"result_hash": test.get("result_hash"), "labels": labels})
    result.items.append(item.seal())
    result.visible, result.state = 1, "AVAILABLE"
    return result


TOOLS: dict[str, Callable[[ToolContext, Any], ToolResult]] = {
    "search_screen_ast": search_screen_ast, "get_stock_evidence": get_stock_evidence, "get_issuer_financials": get_issuer_financials, "get_event_evidence": get_event_evidence,
    "get_public_sources": get_public_sources, "get_coverage": get_coverage, "get_relationships": get_relationships, "get_watchlist_alerts": get_watchlist_alerts,
    "run_existing_research": run_existing_research, "read_event_studies": read_event_studies,
}


def probe(tool_id: str) -> bool:
    """Cheap, side-effect-free check that the accepted service behind the tool is configured and active."""
    try:
        if tool_id in ("search_screen_ast", "get_stock_evidence", "get_coverage"):
            generation_store()
        elif tool_id in ("get_issuer_financials", "get_event_evidence"):
            generation_store()
            finance.configured()
        elif tool_id == "get_public_sources":
            context_service.configured_store()
        elif tool_id == "get_relationships":
            return context_service.fixture_mode()
        elif tool_id == "get_watchlist_alerts":
            from app.monitoring.store import configured_store as monitor_store
            return monitor_store().state() == "ACTIVE"
        elif tool_id == "run_existing_research":
            _lab_readers()
        elif tool_id == "read_event_studies":
            import os
            if os.getenv("TR_EVENT_STUDIES_FIXTURE_MODE") != "1":
                return False
            _lab_readers()
        return True
    except Exception:                                          # noqa: BLE001
        return False


def gate(tool_id: str, consents_workspace: bool) -> str | None:
    """Re-evaluated at EXECUTION time, whatever the stored plan says. Returns a reason code, or None when the tool may run."""
    ok, state = policy.tool_state(tool_id)
    if not ok:
        return state
    if not probe(tool_id):
        return "STORE_UNAVAILABLE"
    if tool_id == "get_watchlist_alerts" and not consents_workspace:
        return "CONSENT_REQUIRED"
    return None


def retention_current(items: list[Evidence]) -> bool:
    try:
        docs={i.document_id for i in items if i.document_id and i.quote is not None}
        if not docs:return True
        store=context_service.configured_store()
        at=finance.now()
        for document_id in docs:
            row=store.get(document_id)
            if row is None or row["state"]=="REVOKED" or row["text_state"]!="HELD":return False
            if any(i.document_id==document_id and i.document_hash and i.document_hash!=row["content_hash"] for i in items):return False
            raw=row["retention_until"]
            due=instant(raw) if raw else None
            if raw and due is None:return False
            if due is not None and due<=at:return False
        return all(i.retention_until is None or i.retention_until>at for i in items)
    except Exception:return False


def stamp_read_metadata(result: ToolResult, started: datetime, cutoff: datetime) -> ToolResult:
    rows={}
    original_ids=[i.evidence_id for i in result.items]
    original_deps=[list(i.depends_on) for i in result.items]
    for item in result.items:
        item.read_at=started
        if item.document_id and item.quote is not None:
            try:
                if item.document_id not in rows:rows[item.document_id]=context_service.configured_store().get(item.document_id)
                row=rows[item.document_id]
                if not row:raise ValueError("DOCUMENT_UNAVAILABLE")
                raw=row["retention_until"]
                item.retention_until=instant(raw) if raw else None
                if raw and item.retention_until is None:raise ValueError("RETENTION_UNKNOWN")
                if item.retention_until is not None and item.retention_until<=finance.now():raise ValueError("RETENTION_EXPIRED")
            except Exception:
                item.quote=None;item.quote_flags=["SENSITIVE_SOURCE_WITHHELD"]
        if item.published_at is not None and item.scan_run_id and stale(cutoff,item.published_at):
            item.limitations.append(f"STALE: the selected quantitative generation was published more than {budget.POLICY.stale_after_days} days before the requested cutoff.")
            result.stale=True
        item.seal()
    for _ in range(len(result.items)+1):
        mapping={old:item.evidence_id for old,item in zip(original_ids,result.items)}
        changed=False
        for item,deps in zip(result.items,original_deps):
            updated=[mapping.get(d,d) for d in deps]
            if updated!=item.depends_on:
                item.depends_on=updated;item.seal();changed=True
        if not changed:break
    if result.stale and result.state=="AVAILABLE":result.state="PARTIAL"
    return result


def filter_sensitive_result(result: ToolResult) -> ToolResult:
    """Withhold untrusted sensitive prose before inventory construction or ANY provider."""
    kept = []
    for item in result.items:
        if (item.kind in ("FACT","EVENT_CLAIM","RELATIONSHIP","MACRO_OBSERVATION") and item.direct_type != "RESEARCH_HYPOTHESIS" and not item.depends_on and not item.quote) or ("SENSITIVE_SOURCE_WITHHELD" in item.quote_flags and item.kind not in ("SOURCE_EXCERPT","COVERAGE")):
            result.withheld += 1
            continue
        references = [item.record_id, item.source_id, item.document_id, item.document_hash, item.scan_run_id, item.manifest_sha256,
                      item.identity.issuer_id, item.identity.instrument_id, item.identity.listing_id]
        references += [v.ref_id for v in item.vintage] + [v.content_hash for v in item.vintage]
        if item.span:
            references.append(item.span[2])
        def leaves(value):
            if isinstance(value,str):return [value]
            if isinstance(value,list):return [s for x in value for s in leaves(x)]
            if isinstance(value,dict):return [s for x in value.values() for s in leaves(x)]
            return []
        references += [s for key,value in item.meta.items() if key.endswith(("_hash","_id","_ids")) for s in leaves(value)]
        trusted = tuple(r for r in references if isinstance(r,str))
        prose = [item.text_core,item.quote or "",item.scope.note or "",*item.limitations,*leaves(item.meta)]
        if any(source_contains_sensitive(text,trusted) for text in prose):
            result.withheld += 1
            continue
        if "SENSITIVE_SOURCE_WITHHELD" in item.quote_flags:
            item.limitations.append("Sensitive source passage was withheld before model processing and display; only the non-sensitive structured fact or metadata is shown.")
            result.withheld += 1
            item.seal()
        kept.append(item)
    while True:
        ids = {i.evidence_id for i in kept}
        complete = [i for i in kept if set(i.depends_on) <= ids]
        if len(complete) == len(kept):
            break
        result.withheld += len(kept)-len(complete)
        kept = complete
    if (result.withheld and len(kept) != len(result.items)) or any("SENSITIVE_SOURCE_WITHHELD" in i.quote_flags for i in kept):
        result.state = "PARTIAL" if kept else "UNAVAILABLE"
        result.reason_code = "SENSITIVE_SOURCE_WITHHELD"
    result.items = kept
    result.visible = min(result.visible,len(kept))
    return result


def run_step(ctx: ToolContext, step: Any) -> ToolResult:
    result = ToolResult(step.tool, step.step_id)
    reason = gate(step.tool, ctx.workspace_consent)
    if reason is not None:
        result.state, result.reason_code = "DISABLED" if reason in ("PHASE_NOT_ACCEPTED", "CAPABILITY_DISABLED") else "UNAVAILABLE", reason
        ctx.results[step.step_id] = result
        return result
    if step.tool not in TOOLS or step.eligibility.state != "ELIGIBLE":
        result.state, result.reason_code = "NOT_RUN", (step.eligibility.reason_code or "NOT_ELIGIBLE")
        ctx.results[step.step_id] = result
        return result
    if sum(tool_id == step.tool for _, tool_id in ctx.log) >= policy.tool_policy(step.tool).budget.max_calls_per_request:
        result.state, result.reason_code = "PARTIAL", "RETRIEVAL_EXHAUSTED"
        ctx.results[step.step_id] = result
        return result
    ctx.log.append((step.step_id, step.tool))
    timeout = min(step.limits.timeout_ms, policy.tool_policy(step.tool).budget.timeout_ms) / 1000          # the smaller of the plan's and the trusted policy's limit
    # A timed-out tool must never mutate the caller's live context, memo or prior results.
    read_started=finance.now()
    isolated = deepcopy(ctx)
    try:
        future = TOOL_WORKERS.submit(TOOLS[step.tool], isolated, step)
        try:
            result = future.result(timeout=max(0.001, min(timeout, ctx.deadline - time.monotonic())))
            ctx.calls, ctx.memo = isolated.calls, isolated.memo
        except FutureTimeout:
            future.cancel()
            ctx.calls = ctx.max_calls  # unknown work is conservatively charged; no further retrieval this request
            result.state, result.reason_code = "ERROR", "TOOL_TIMEOUT"
    except WorkerCapacity:
        result.state, result.reason_code = "ERROR", "WORKER_CAPACITY_EXHAUSTED"
    except ToolFailure as exc:
        ctx.calls = isolated.calls
        result.state, result.reason_code = exc.state, exc.code
    except Exception:                                           # noqa: BLE001
        ctx.calls = isolated.calls
        result.state, result.reason_code = "ERROR", "TOOL_INTERNAL_ERROR"
    result = stamp_read_metadata(result,read_started,ctx.cutoff)
    result = filter_sensitive_result(result)
    ctx.results[step.step_id] = result
    return result
