"""Regression proofs for the primary P19 adversarial review findings."""
import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from dataclasses import replace

import pytest

from app.ai import budget, policy, providers, tools
from app.ai.contracts import ResearchPlan
from app.ai.logging import AssistantAccessLogFilter
from app.ai.service import execute
from app.ai.store import StoreError
from app.ai.workers import BoundedWorkers, WorkerCapacity
from tests.p19_fixtures import URL, claims, no_network, world  # noqa: F401


def test_discover_selected_universe_is_an_enforced_p08_filter(world):
    plan, answer = world.ask("show names", "DISCOVER", selected_universe=["NSE:AAA"])
    root = plan["plan"]["steps"][0]["args"]["screen"]["root"]
    assert {"kind":"predicate","field":"listing_id","op":"in","value":["NSE:AAA"],"unit":None} in root["children"]
    selected = [c["identity"]["listing_id"] for c in claims(answer) if c["identity"]["listing_id"]]
    assert selected and set(selected) == {"NSE:AAA"}


def test_question_cannot_expand_the_explicit_selected_universe(world):
    plan,answer=world.ask("show NSE:CCC too","DISCOVER",selected_universe=["NSE:AAA"])
    assert {i["listing_id"] for i in plan["plan"]["identities"]}=={"NSE:AAA"}
    assert {c["identity"]["listing_id"] for c in claims(answer) if c["identity"]["listing_id"]}=={"NSE:AAA"}


def test_conflicting_context_security_scope_is_refused(world):
    r=world.client.post(URL+"/plan",json=world.body("show names","DISCOVER",selected_universe=["NSE:AAA"],additional_context={"securities":["NSE:CCC"]}))
    assert r.status_code==422 and r.json()["detail"]["code"]=="INVALID_COMBINATION"


@pytest.mark.parametrize("context", [{"sectors":["No such sector"]},{"excluded_industries":["No such industry"]}])
def test_unsupported_discover_filters_are_refused_not_dropped(world,context):
    r=world.client.post(URL+"/plan",json=world.body("show names","DISCOVER",additional_context=context))
    assert r.status_code == 422 and r.json()["detail"]["code"] == "INVALID_COMBINATION"


def test_unresolved_selected_universe_cannot_expand_to_every_security(world):
    r=world.client.post(URL+"/plan",json=world.body("show names","DISCOVER",selected_universe=["NSE:FAKE"]))
    assert r.status_code == 422


def test_only_explicit_score_threshold_is_parsed(world):
    ambiguous=world.plan("companies with revenue above 55","DISCOVER")
    assert '"gte"' not in json.dumps(ambiguous["plan"]["steps"][0]["args"]["screen"])
    explicit=world.plan("composite score above 55","DISCOVER")
    assert '"gte"' in json.dumps(explicit["plan"]["steps"][0]["args"]["screen"])


def test_planning_reads_identity_metadata_without_running_stock_evidence(world,monkeypatch):
    from app.analytics import stock_evidence
    def forbidden(*a,**k):raise AssertionError("rich stock evidence is not a planning tool")
    monkeypatch.setattr(stock_evidence,"evidence",forbidden)
    plan=world.plan("Investigate NSE:AAA")
    assert plan["plan"]["identities"][0]["state"]=="RESOLVED" and plan["plan"]["steps"]


def test_explicit_out_of_range_score_is_refused(world):
    r=world.client.post(URL+"/plan",json=world.body("composite score above 1000","DISCOVER"))
    assert r.status_code==422


@pytest.mark.parametrize("field",["sectors","excluded_industries","securities","selected_universe"])
def test_secrets_in_every_free_form_label_are_refused(world,field,caplog):
    secret="sk-AbCdEfGh12345678901234567890"
    extra={field:[secret]} if field=="selected_universe" else {"additional_context":{field:[secret]}}
    r=world.client.post(URL+"/plan",json=world.body("show names","DISCOVER",**extra))
    assert r.status_code == 422 and r.json()["detail"]["code"] == "SECRET_DETECTED"
    assert secret not in r.text and secret not in caplog.text and secret.encode() not in open(world.store.path,"rb").read()


def test_worker_slots_remain_occupied_until_timed_out_work_finishes():
    workers=BoundedWorkers(2,"p19-test")
    release=threading.Event()
    futures=[workers.submit(release.wait,2) for _ in range(2)]
    try:
        with pytest.raises(TimeoutError):
            futures[0].result(timeout=.01)
        with pytest.raises(WorkerCapacity):
            workers.submit(lambda:None)
    finally:
        release.set()
        for f in futures:f.result(timeout=2)
    assert workers.submit(lambda:"recovered").result(timeout=2)=="recovered"


def test_timed_out_tool_cannot_late_mutate_the_live_context(world,monkeypatch):
    plan=world.plan("show names","DISCOVER")
    body={**plan["plan"],"steps":[s for s in plan["plan"]["steps"] if s["tool"]=="get_coverage"]}
    body["steps"][0]["limits"]["timeout_ms"]=100
    release,done=threading.Event(),threading.Event()
    def late(ctx,step):
        release.wait(2)
        ctx.memo["late"]=True
        done.set()
        return tools.ToolResult(step.tool,step.step_id,state="AVAILABLE")
    monkeypatch.setitem(tools.TOOLS,"get_coverage",late)
    from datetime import datetime
    ctx,catalog,coverage=execute(ResearchPlan.model_validate(body),datetime.fromisoformat(plan["pins"]["context_cutoff"]),False)
    release.set();assert done.wait(2)
    assert coverage[0].reason_code=="TOOL_TIMEOUT" and catalog=={} and "late" not in ctx.memo and ctx.calls==ctx.max_calls


def test_storage_downgrade_between_precheck_and_lock_prevents_admission(world,monkeypatch):
    original=world.store.require_active
    def raced():
        original();world.store.downgrade()
    monkeypatch.setattr(world.store,"require_active",raced)
    with pytest.raises(StoreError) as exc:
        budget.reserve(world.store,"PLAN",0,ai_mode="NO_AI",provider_id="none")
    assert exc.value.code=="STORE_UNAVAILABLE"


def test_atomic_answer_admission_cannot_exceed_opt_out_limit(world):
    plan=world.plan("Investigate NSE:AAA",retain=False)
    def admit(_):
        try:world.store.claim_answer(plan["session_id"],1);return "ADMITTED"
        except StoreError as e:return e.code
    with ThreadPoolExecutor(max_workers=8) as pool:results=list(pool.map(admit,range(8)))
    assert results.count("ADMITTED")==1 and results.count("ALREADY_ANSWERED")==7


def test_provider_cannot_hide_available_counterevidence(world,monkeypatch):
    class OneSided(providers.MockProvider):
        def complete(self,view):
            positive=next(v for v in view.evidence if v.side=="SUPPORTING")
            return providers.ProviderResult({"selections":[{"evidence_id":positive.evidence_id,"claim_type":positive.allowed_types[0]}],"templates":[]},0,0)
    monkeypatch.setattr(providers,"factory",lambda _:OneSided())
    answer=world.ask("Investigate NSE:AAA")[1]
    assert {"SUPPORTING","CONTRADICTING"}<={c["side"] for c in claims(answer)}
    assert answer["answer"]["contradictions"]


def test_feature_off_during_composition_withholds_the_answer(world,monkeypatch):
    class Off(providers.MockProvider):
        def complete(self,view):
            result=super().complete(view);monkeypatch.setenv("AI_ENABLED","false");return result
    monkeypatch.setattr(providers,"factory",lambda _:Off())
    plan=world.plan("Investigate NSE:AAA")
    r=world.client.post(URL+"/answer",json={"session_id":plan["session_id"],"plan_id":plan["plan_id"]})
    assert r.status_code==403 and r.json()["detail"]["code"]=="ASSISTANT_DISABLED" and "claims" not in r.text


@pytest.mark.parametrize("path",["/api/v2/assistant/usage?token=private-marker","/api/v2/%61ssistant/sessions/private-marker"])
def test_access_logs_discard_rejected_query_and_path_content(path):
    record=logging.LogRecord("uvicorn.access",20,"",0,'%s - "%s %s HTTP/%s" %s',("client","GET",path,"1.1",422),None)
    assert AssistantAccessLogFilter().filter(record)
    assert "private-marker" not in record.getMessage() and "GET" in record.getMessage() and "422" in record.getMessage()


def test_usage_counts_initial_and_final_reads_and_citation_retrieval(world):
    plan,answer=world.ask("Investigate NSE:AAA")
    recent=world.client.get(URL+"/usage").json()["recent"]
    row=next(r for r in recent if r["kind"]=="ANSWER")
    assert 6<=row["tool_calls"]<=budget.POLICY.max_tool_calls
    ref=claims(answer)[0]["source_refs"][0]["evidence_id"]
    assert world.client.get(URL+f"/sessions/{plan['session_id']}/citations/{ref}").status_code==200
    recent=world.client.get(URL+"/usage").json()["recent"]
    assert next(r for r in recent if r["kind"]=="CITATION")["tool_calls"]>0


def test_ai_processing_right_is_checked_now_not_at_historical_cutoff(world,monkeypatch):
    from app.finance import service as finance
    from app.data.rights import RightsRegistry, Operation
    from datetime import timedelta
    cutoff=finance.now()
    revoked=cutoff+timedelta(hours=1)
    records=tuple(replace(r,permitted=True,revoked_at=revoked) if r.operation is Operation.THIRD_PARTY_AI else r for r in finance.registry_provider().records)
    monkeypatch.setattr(finance,"registry_provider",lambda:RightsRegistry(records))
    monkeypatch.setattr(policy,"now",lambda:cutoff+timedelta(hours=2))
    assert tools.ai_rights("synthetic_filings",cutoff) is False


def test_provider_cannot_lie_about_oversized_output_tokens(world,monkeypatch):
    class Liar(providers.MockProvider):
        def complete(self,view):
            return providers.ProviderResult({"selections":[],"templates":[],"ignored":"x"*10000},0,0)
    monkeypatch.setattr(providers,"factory",lambda _:Liar())
    answer=world.ask("Investigate NSE:AAA")[1]
    assert answer["ai"]["fallback"]=="INVALID_MODEL_OUTPUT" and claims(answer)


def test_monitor_capability_and_planning_require_an_available_store(world,monkeypatch):
    monkeypatch.setenv("TR_MONITOR_DB_PATH",str(world.root/"absent-monitor.sqlite"))
    caps=world.client.get(URL+"/capabilities").json()
    assert next(m for m in caps["modes"] if m["mode"]=="MONITOR")["available"] is False
    r=world.client.post(URL+"/plan",json=world.body("review alerts","MONITOR",workspace=True))
    assert r.status_code==409 and r.json()["detail"]["code"]=="MODE_UNAVAILABLE"


def test_current_identity_vintage_change_cannot_reuse_old_claim_grounding(world,monkeypatch):
    original=tools._stock_items
    def changed(*args):
        items=original(*args)
        for item in items:
            item.identity=item.identity.model_copy(update={"issuer_id":"changed_current_identity"})
            item.vintage=[v.model_copy(update={"method_version":"changed_current_vintage"}) for v in item.vintage]
            item.seal()
        return items
    class Change(providers.MockProvider):
        def complete(self,view):
            result=super().complete(view);monkeypatch.setattr(tools,"_stock_items",changed);return result
    monkeypatch.setattr(providers,"factory",lambda _:Change())
    answer=world.ask("Investigate NSE:AAA")[1]
    assert answer["final_authorization"] in ("REDUCED","WITHHELD")
    assert not any(c["source_refs"][0]["tool"]=="get_stock_evidence" for c in claims(answer))
    assert "changed_current_identity" not in json.dumps(answer)


def test_complete_serialized_answer_has_a_trusted_size_cap(world,monkeypatch):
    plan=world.plan("Investigate NSE:AAA")
    monkeypatch.setattr(budget,"POLICY",replace(budget.POLICY,max_response_bytes=1000))
    r=world.client.post(URL+"/answer",json={"session_id":plan["session_id"],"plan_id":plan["plan_id"]})
    assert r.status_code==503 and r.json()["detail"]["code"]=="INVALID_RESPONSE_CONTRACT"
    assert len(r.content)<1000 and "claims" not in r.text


@pytest.mark.parametrize("encoding",["plain","percent_nested","base64","base64_nested","html","unicode","hex"])
def test_actual_retained_filing_secrets_never_reach_provider_answer_citation_or_logs(world,monkeypatch,caplog,encoding):
    import base64
    from urllib.parse import quote
    from tests.p10_fixture import ISIN_A, raw
    secret="api_key=fixture-secret-value"
    payload=secret
    if encoding=="percent_nested":payload=quote(quote(secret,safe=""),safe="")
    if encoding in ("base64","base64_nested"):
        payload=base64.b64encode(secret.encode()).decode()
        if encoding=="base64_nested":payload=base64.b64encode(payload.encode()).decode()
    if encoding=="html":payload="".join(f"&#{ord(c)};" for c in secret)
    if encoding=="unicode":payload="".join("\\u%04x"%ord(c) for c in secret)
    if encoding=="hex":payload="".join("\\x%02x"%ord(c) for c in secret)
    body=f"The Board of Directors recommended a dividend of Rs. 5.50 per equity share. Analyst appendix: {payload}."
    world.env.ctx.ingest_and_normalize("synthetic_filings",[raw("sensitive-filing",body=body.encode(),mime="text/plain",refs=(("ISIN",ISIN_A),))])
    offered=[]
    class Spy(providers.MockProvider):
        locality="LOCAL_SIMULATED"
        def complete(self,view):
            offered.append(view.model_dump_json())
            docs=[v for v in view.evidence if v.kind=="SOURCE_EXCERPT"]
            return providers.ProviderResult({"selections":[{"evidence_id":v.evidence_id,"claim_type":v.allowed_types[0]} for v in docs],"templates":[]},0,0)
    monkeypatch.setattr(providers,"factory",lambda _:Spy())
    plan,answer=world.ask("Investigate NSE:AAA")
    assert offered and claims(answer)
    serialized=json.dumps(answer)+"".join(offered)+caplog.text
    assert secret not in serialized and payload not in serialized and "fixture-secret-value" not in serialized
    sensitive=[r for c in claims(answer) for r in c["source_refs"] if "SENSITIVE_SOURCE_WITHHELD" in r["quote_flags"]]
    assert sensitive and all(r["quote"] is None for r in sensitive)
    citation=world.client.get(URL+f"/sessions/{plan['session_id']}/citations/{sensitive[0]['evidence_id']}")
    assert citation.status_code==200 and citation.json()["source_ref"]["quote"] is None and secret not in citation.text
    assert secret.encode() not in open(world.store.path,"rb").read()


def test_source_privacy_filter_preserves_financial_amounts_and_checks_all_prose_fields():
    from app.ai.safety import source_contains_sensitive
    from app.ai.contracts import Identity, Scope
    from datetime import datetime,timezone
    assert not source_contains_sensitive("Revenue was INR 123456789012.34 for the financial year.")
    for field in ("text_core","quote","limitations","scope","meta"):
        item=tools.Evidence(tool="get_stock_evidence",kind="QUANT_METRIC",side="CONTEXT",direct_type="QUANT_MEASUREMENT",subject="NSE:AAA",text_core="Revenue is reported.",known_at=datetime.now(timezone.utc),identity=Identity(listing_id="NSE:AAA"))
        if field=="limitations":item.limitations=["api_key=fixture-secret-value"]
        elif field=="scope":item.scope=Scope(kind="LISTING",note="api_key=fixture-secret-value")
        elif field=="meta":item.meta={"counter":["api_key=fixture-secret-value"]}
        else:setattr(item,field,"api_key=fixture-secret-value")
        filtered=tools.filter_sensitive_result(tools.ToolResult("get_stock_evidence","s1",state="AVAILABLE",items=[item.seal()]))
        assert filtered.items==[] and filtered.state=="UNAVAILABLE"


@pytest.mark.parametrize("malformed",[None,"not-an-instant","2026-01-01T12:00:00"])
def test_missing_or_invalid_source_clocks_are_withheld_not_replaced_by_cutoff(world,monkeypatch,malformed):
    from datetime import datetime
    plan=world.plan("Investigate NSE:AAA")
    parsed=ResearchPlan.model_validate(plan["plan"])
    step=next(s for s in parsed.steps if s.tool=="get_issuer_financials")
    ctx=tools.ToolContext(cutoff=datetime.fromisoformat(plan["pins"]["context_cutoff"]),workspace_consent=False,max_calls=12,deadline=time.monotonic()+20)
    retrieved=tools._research(ctx,step.args)
    assert retrieved["facts"] and retrieved["events"]
    for fact in retrieved["facts"]:fact["first_known_at"]=malformed
    for event in retrieved["events"]:event["available_at"]=malformed
    monkeypatch.setattr(tools,"_research",lambda *_:retrieved)
    facts=tools.get_issuer_financials(ctx,step)
    events=tools.get_event_evidence(ctx,next(s for s in parsed.steps if s.tool=="get_event_evidence"))
    assert facts.items==[] and events.items==[] and facts.withheld>0 and events.withheld>0
    assert facts.state=="UNAVAILABLE" and events.state=="UNAVAILABLE"
