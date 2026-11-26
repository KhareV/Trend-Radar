"""Completed Sonnet/Opus P19 review findings: local controlled regressions only."""
from datetime import datetime,timedelta,timezone
from dataclasses import replace
from decimal import Decimal
import json
import time

import pytest

from app.ai import budget,policy,tools,providers,evidence as ev,authorization
from app.ai.contracts import ResearchPlan, ModelSelection, Eligibility, StepLimits, StoredResearchArgs, StoredResearchStep, EventStudyStep
from app.ai.store import AssistantStore
from tests.p19_fixtures import world,no_network,claims,URL  # noqa: F401


class SavedLab:
    def records(self,*_):return [{"at":"2026-01-01T00:00:00+00:00"}]


def stored_view(primary=.04):
    return {"state":"TEST_EVALUATED","validity":{"status":"VALID","results_visible":True},"results_withheld":False,
            "spec":{"title":"Controlled stored research","mode":"PAPER_SIMULATION","primary_metric":"TOTAL_RETURN","execution":{"risk_free_annual":0.02},"archive_as_of":"2026-01-01T00:00:00+00:00","cohort_as_of":"2026-01-01T00:00:00+00:00"},
            "spec_hash":"a"*64,"labels":["SYNTHETIC_EXAMPLE","UNVERIFIED"],"manifest":{"test_window":{"first":"2025-01-01","last":"2025-01-31"}},"cohort":{"counts":{"eligible":7}},
            "test":{"primary_value":primary,"result_hash":"b"*64,"negative_control":{"draws_defined":4,"control_values":[.01,.05,.09,.02],"p_value_control_at_least_strategy":.6},
                    "uncertainty":{"primary_inference":{"state":"UNVERIFIED","method":"FIXTURE","low":-.1,"high":.2,"p_value":.6}},"aggregate":{"state":"AVAILABLE","mean_car":.01}}}


def saved_call(monkeypatch,view,event=False):
    from app.research.lab import service as lab
    from app.research.event_study import service as study
    monkeypatch.setattr(tools,"_lab_readers",lambda:(SavedLab(),object()))
    monkeypatch.setattr(study if event else lab,"get",lambda *_:view)
    now=datetime(2026,2,1,tzinfo=timezone.utc)
    common={"step_id":"s1","reason":"Read saved fixture result","eligibility":Eligibility(state="ELIGIBLE"),"right_requirements":[],"limits":StepLimits(max_results=1,timeout_ms=1000),"args":StoredResearchArgs(experiment_id="exp_"+"a"*24,as_known_at=now)}
    step=EventStudyStep(tool="read_event_studies",**common) if event else StoredResearchStep(tool="run_existing_research",**common)
    ctx=tools.ToolContext(cutoff=now,workspace_consent=False,max_calls=12,deadline=time.monotonic()+10)
    return (tools.read_event_studies if event else tools.run_existing_research)(ctx,step)


@pytest.mark.parametrize("event,status",[(False,"FAILED"),(False,"UNDEFINED"),(True,"FAILED"),(True,"INSUFFICIENT_SAMPLE")])
def test_failed_or_undefined_stored_test_is_unavailable(monkeypatch,event,status):
    view=stored_view()
    if event:view["test"]["state"]=status
    else:view["test"].update(status=status,primary_value=None)
    with pytest.raises(tools.ToolFailure) as exc:saved_call(monkeypatch,view,event)
    assert exc.value.state=="UNAVAILABLE" and exc.value.code=="STORED_TEST_FAILED_OR_UNDEFINED"


def test_saved_control_p_and_intervals_are_reported_as_counterevidence(monkeypatch):
    result=saved_call(monkeypatch,stored_view())
    counter=[i for i in result.items if i.side=="CONTRADICTING"]
    assert any(i.numeric and Decimal(i.numeric.value)==Decimal("0.6") and "control comparison" in i.numeric.unit for i in counter)
    assert {Decimal(i.numeric.value) for i in counter if i.numeric and i.meta.get("inference_field") in ("low","high")}=={Decimal("-.1"),Decimal(".2")}
    assert all("Four of five" not in i.text_core for i in result.items)
    # Hand derivation: two of four controls >= .04, plus the correction = 3/5.
    assert (1+sum(v>=.04 for v in [.01,.05,.09,.02]))/(4+1)==.6
    view=stored_view();view["spec"]["primary_metric"]="SHARPE"
    sharpe=saved_call(monkeypatch,view).items[0]
    assert "annualised" in sharpe.numeric.unit and "sqrt(252)" in sharpe.numeric.unit
    assert any("0.02" in x and "risk-free" in x for x in sharpe.limitations)


@pytest.mark.parametrize("listings",[["NSE:AAA","NSE:CCC"],["NSE:AAA","NSE:BBB","NSE:CCC"]])
def test_multi_security_plan_reserves_the_entire_fresh_pass(world,listings):
    plan,answer=world.ask("Investigate selected securities",selected_universe=listings)
    assert answer["final_authorization"]=="PASSED" and claims(answer)
    assert any(s["eligibility"]["reason_code"]=="PLANNED_BUDGET_LIMIT" for s in plan["plan"]["steps"])
    assert not any(c["reason_code"]=="RETRIEVAL_EXHAUSTED" for c in answer["answer"]["coverage"])
    row=next(r for r in world.client.get(URL+"/usage").json()["recent"] if r["kind"]=="ANSWER")
    assert row["tool_calls"]<=12


def test_five_security_flow_keeps_primary_evidence_and_marks_context_unavailable(world):
    from tests.p09_fixture import publish
    listings=("NSE:AAA","NSE:BBB","NSE:CCC","NSE:DDD","NSE:EEE")
    def identity(v):
        v["identity"]={name:{"issuer_id":"iss_b" if name=="NSE:CCC" else "iss_a","instrument_id":"ins_iss_b" if name=="NSE:CCC" else "ins_iss_a"} for name in listings}
    publish(world.env.gens,"five",at=293,listings=listings,p09_transform=identity)
    plan,answer=world.ask("Investigate selected securities",selected_universe=list(listings))
    assert answer["final_authorization"]=="PASSED" and claims(answer)
    stock=next(s for s in plan["plan"]["steps"] if s["tool"]=="get_stock_evidence")
    assert stock["eligibility"]["state"]=="ELIGIBLE" and len(stock["args"]["listing_ids"])==5
    row=next(r for r in world.client.get(URL+"/usage").json()["recent"] if r["kind"]=="ANSWER")
    assert row["tool_calls"]==12
    assert any(s["eligibility"]["reason_code"]=="PLANNED_BUDGET_LIMIT" for s in plan["plan"]["steps"])


def test_strict_and_inclusive_score_boundaries_use_actual_p08_evaluator(world):
    from tests.p09_fixture import publish
    def identities(v):
        v["identity"]={"NSE:AAA":{"issuer_id":"iss_a","instrument_id":"ins_iss_a"},"NSE:BBB":{"issuer_id":"iss_a","instrument_id":"ins_iss_a"},"NSE:CCC":{"issuer_id":"iss_b","instrument_id":"ins_iss_b"}}
    publish(world.env.gens,"boundary",at=292,scores={"NSE:AAA":55.,"NSE:BBB":55.01,"NSE:CCC":54.99},p09_transform=identities)
    for phrase,expected in (("above",{"NSE:BBB"}),("over",{"NSE:BBB"}),("at least",{"NSE:AAA","NSE:BBB"})):
        plan=world.plan(f"composite score {phrase} 55","DISCOVER")
        screen=next(s for s in ResearchPlan.model_validate(plan["plan"]).steps if s.tool=="search_screen_ast")
        from app.screening.evaluator import evaluate
        result=evaluate(world.env.gens,screen.args.scan_run_id,screen.args.manifest_sha256,screen.args.screen.model_dump(mode="json",exclude_none=True))
        assert {r["values"]["listing_id"] for r in result["data"]["items"]}==expected


@pytest.mark.parametrize("operation",["answer","citation"])
def test_plan_workspace_binding_cannot_be_rebound_before_use(world,monkeypatch,operation):
    from tests.p14_fixture import OTHER_KEY
    plan,answer=world.ask("review alerts","MONITOR",workspace=True)
    evidence=claims(answer)[0]["source_refs"][0]["evidence_id"]
    monkeypatch.setenv("TR_ASSISTANT_FIXTURE_WORKSPACE",OTHER_KEY)
    response=world.client.post(URL+"/answer",json={"session_id":plan["session_id"],"plan_id":plan["plan_id"]}) if operation=="answer" else world.client.get(URL+f"/sessions/{plan['session_id']}/citations/{evidence}")
    assert response.status_code==409 and response.json()["detail"]["code"]=="WORKSPACE_REBOUND"


def test_post_serialization_refusal_has_no_success_audit_or_citation_update(world,monkeypatch):
    from app.ai import service
    plan=world.plan("Investigate NSE:AAA")
    monkeypatch.setattr(service,"response_authorized",lambda _:False)
    r=world.client.post(URL+"/answer",json={"session_id":plan["session_id"],"plan_id":plan["plan_id"]})
    assert r.status_code==503
    row=next(r for r in world.client.get(URL+"/usage").json()["recent"] if r["kind"]=="ANSWER")
    assert row["status"]=="FAILED" and row["claims"]==0
    assert json.loads(world.store.get_session(plan["session_id"])["cited_json"])==[]


@pytest.mark.parametrize("payload",[{"selections":[],"pad":"x"*8000},{"bad":{1,2}}])
def test_returned_oversized_or_unserializable_model_output_charges_full_reservation(world,monkeypatch,payload):
    from tests.test_assistant_budget_p19 import Priced,PRICE_IN,PRICE_OUT
    class Bad(Priced):
        def complete(self,view):return providers.ProviderResult(payload,100,10)
    monkeypatch.setattr(providers,"factory",lambda _:Bad())
    answer=world.ask("Investigate NSE:AAA")[1]
    assert answer["ai"]["fallback"]=="INVALID_MODEL_OUTPUT"
    row=next(r for r in world.client.get(URL+"/usage").json()["recent"] if r["kind"]=="ANSWER")
    assert row["cost_micros"]==budget.price(budget.POLICY.max_input_tokens,budget.POLICY.max_output_tokens,PRICE_IN,PRICE_OUT)
    assert row["input_tokens"]>0


def test_failed_opt_out_answer_does_not_leave_a_session(world,monkeypatch):
    plan=world.plan("Investigate NSE:AAA",retain=False)
    monkeypatch.setattr(budget,"POLICY",replace(budget.POLICY,max_response_bytes=1000))
    r=world.client.post(URL+"/answer",json={"session_id":plan["session_id"],"plan_id":plan["plan_id"]})
    assert r.status_code==503
    from app.ai.store import StoreError
    with pytest.raises(StoreError,match="SESSION_NOT_FOUND"):world.store.get_session(plan["session_id"])


def test_operator_wipe_works_with_ai_off_and_logical_rollback(world,monkeypatch):
    from app.ai.sessions import clean
    world.plan("Investigate NSE:AAA")
    before=len(budget.summary(world.store)["rows"])
    world.store.downgrade();monkeypatch.setenv("AI_ENABLED","false")
    assert clean(wipe=True)["sessions_deleted"]==1
    world.store.upgrade()
    assert world.store.active_sessions()==0 and len(budget.summary(world.store)["rows"])==before


def test_question_fragments_are_not_retained_in_compiled_plans(world):
    marker="PRIVATE:ANALYST-NOTE-7531"
    plan=world.plan(f"Investigate {marker}")
    assert marker not in json.dumps(plan) and marker.encode() not in open(world.store.path,"rb").read()
    assert plan["plan"]["unresolved_references"]==["UNRESOLVED_REFERENCE_1"]


@pytest.mark.parametrize("kind",["html","unicode","hex"])
def test_encoded_source_and_input_secrets_are_screened(kind):
    from app.ai.safety import contains_secret,source_contains_sensitive
    value="sk-abcdefgh1234567890abcdefgh"
    encoded="".join(f"&#{ord(c)};" for c in value) if kind=="html" else "".join(("\\u%04x" if kind=="unicode" else "\\x%02x")%ord(c) for c in value)
    assert contains_secret(encoded) and source_contains_sensitive(encoded)


def test_monitory_template_cannot_be_added_in_investigate_without_p14(world):
    from app.ai import service
    plan=world.plan("Investigate NSE:AAA")
    p=ResearchPlan.model_validate(plan["plan"])
    _,catalog,_=service.execute(p,datetime.fromisoformat(plan["pins"]["context_cutoff"]),False)
    item=next(i for i in catalog.values() if ev.role_of(i)=="COMPOSITE")
    selection=ModelSelection.model_validate({"selections":[],"templates":[{"template_id":"MONITOR_DRAFT","claim_type":"RESEARCH_HYPOTHESIS","evidence_ids":[item.evidence_id]}]})
    with pytest.raises(ev.SelectionInvalid):ev.validate_selection(selection,catalog,offered=set(catalog),max_claims=24,mode="INVESTIGATE")


def test_decimal_precision_does_not_use_ambient_normalize_rounding():
    value="12345678901234567890.123456789012345678"
    assert tools.dec(value)==value
    assert Decimal(tools.dec("1E-200"))==Decimal("1E-200")
    assert tools.dec("1."+"1"*100) is None
    assert tools.dec(55.00000000000001)=="55.00000000000001"


def test_citation_deleted_during_retrieval_is_not_served(world,monkeypatch):
    plan,answer=world.ask("Investigate NSE:AAA")
    ref=claims(answer)[0]["source_refs"][0]["evidence_id"]
    original=tools.TOOLS["get_coverage"]
    def deleted(ctx,step):
        result=original(ctx,step);world.store.delete_session(plan["session_id"]);return result
    monkeypatch.setitem(tools.TOOLS,"get_coverage",deleted)
    r=world.client.get(URL+f"/sessions/{plan['session_id']}/citations/{ref}")
    assert r.status_code==404 and "source_ref" not in r.text
    row=next(r for r in world.client.get(URL+"/usage").json()["recent"] if r["kind"]=="CITATION")
    assert row["status"]=="FAILED"


def test_document_retention_expiry_during_final_pass_withholds_passages(world,monkeypatch):
    from app.context.store import document
    from sqlalchemy import update
    from app.finance import service as finance
    from app.context import service as context_service
    current=[finance.now()]
    monkeypatch.setattr(finance,"now",lambda:current[0])
    monkeypatch.setattr(context_service,"now",lambda:current[0])
    due=current[0]+timedelta(hours=1)
    with world.env.ctx.base.engine.begin() as conn:
        conn.execute(update(document).values(retention_until=due.isoformat()))
    original=tools.TOOLS["get_coverage"];calls=[]
    def expired(ctx,step):
        result=original(ctx,step);calls.append(1)
        if len(calls)==2:current[0]+=timedelta(hours=2)
        return result
    monkeypatch.setitem(tools.TOOLS,"get_coverage",expired)
    answer=world.ask("Investigate NSE:AAA")[1]
    assert answer["final_authorization"]=="WITHHELD" and claims(answer)==[]


def test_many_actual_financial_facts_are_explicitly_truncated(world):
    from tests.p11_fixture import stmt
    rows=[("Revenue from operations","100","90"),("EBITDA","20","18"),("Net profit attributable to owners","10","8"),("Net cash from operating activities","30","25"),("Capital expenditure","5","4")]
    for year in (2024,2022,2020):
        world.env.ctx.ingest_and_normalize("synthetic_financial_reports",[stmt(f"historical-{year}",rows,fiscal_year=year,period_end=f"{year}-09-30",periods=f"c1={year}-07-01..{year}-09-30 QUARTER; c2={year-1}-07-01..{year-1}-09-30 QUARTER")])
    plan=world.plan("Investigate NSE:AAA")
    parsed=ResearchPlan.model_validate(plan["plan"])
    step=next(s for s in parsed.steps if s.tool=="get_issuer_financials")
    ctx=tools.ToolContext(cutoff=datetime.fromisoformat(plan["pins"]["context_cutoff"]),workspace_consent=False,max_calls=12,deadline=time.monotonic()+20)
    retrieved=tools._research(ctx,step.args)
    assert len(retrieved["facts"])>25
    result=tools.get_issuer_financials(ctx,step)
    assert result.truncated and result.state=="PARTIAL"


def test_tentative_catalyst_alert_is_metadata_not_verified_source_passage(tmp_path,monkeypatch):
    from app.monitoring import service as monitoring
    from app.monitoring.contracts import RulesRequest,EvaluateRequest
    from tests.p14_fixture import KEY,Clock,T0
    from tests.p19_world import inject_monitor_clock,make_world,pin_clocks
    # The catalyst (2026-11-11) and the rule "within 14 days" are statements about the fixture timeline, so the whole world (monitor store, finance, assistant
    # policy and generations) runs on one injected present, 2026-11-01 + 30 minutes; on the real clock the date passes on 2026-11-11 and no alert can fire.
    world=make_world(tmp_path,monkeypatch,controlled_clock=True,gen_clock=Clock(T0))
    pin_clocks(monkeypatch,T0)
    inject_monitor_clock(monkeypatch,world.env.clock)
    world.env.schedule("tentative","2026-11-11",category="TENTATIVE")
    monitoring.put_rules(KEY,RulesRequest.model_validate({"rules":[world.env.rule("tentative",condition={"kind":"CATALYST_WITHIN","days":14,"min_confidence":"ESTIMATED"},first_crossing=False)]}))
    monitoring.evaluate(KEY,EvaluateRequest.model_validate({"watchlists":[{"watchlist_id":"w1","listing_ids":["NSE:AAA"]}],"include_context":True}))
    answer=world.ask("review alerts","MONITOR",workspace=True)[1]
    alerts=[c for c in claims(answer) if c["source_refs"][0]["tool"]=="get_watchlist_alerts"]
    assert alerts and all(c["claim_type"]!="VERIFIED_SOURCE" for c in alerts)
    assert any("metadata only" in " ".join(c["limitations"]) for c in alerts)


def test_quant_omissions_basis_and_old_publication_are_explicit(world,monkeypatch):
    from app.ai import service
    plan=world.plan("Investigate NSE:AAA")
    parsed=ResearchPlan.model_validate(plan["plan"])
    cutoff=datetime.fromisoformat(plan["pins"]["context_cutoff"])+timedelta(days=120)
    _,catalog,coverage=service.execute(parsed,cutoff,False)
    stock=[i for i in catalog.values() if i.tool=="get_stock_evidence"]
    assert stock and any("Price basis" in " ".join(i.limitations) and "adjustment vintage" in " ".join(i.limitations) and "benchmark" in " ".join(i.limitations) for i in stock)
    assert any(i.meta.get("coverage_incomplete") for i in stock)
    assert any(e.stale for e in coverage if e.tool=="get_stock_evidence")
    assert any("STALE" in " ".join(i.limitations) for i in stock)


def test_alert_limit_before_cutoff_is_honestly_partial(world,monkeypatch):
    from app.monitoring import engine
    plan=world.plan("review alerts","MONITOR",workspace=True)
    step=next(s for s in ResearchPlan.model_validate(plan["plan"]).steps if s.tool=="get_watchlist_alerts")
    cutoff=datetime.fromisoformat(plan["pins"]["context_cutoff"])
    future=(cutoff+timedelta(days=1)).isoformat()
    monkeypatch.setattr(engine,"list_alerts",lambda *a,**k:{"alerts":[{"display":"SHOWN","created_at":future,"status_at":future,"available_at":future} for _ in range(step.args.limit)]})
    ctx=tools.ToolContext(cutoff=cutoff,workspace_consent=True,max_calls=12,deadline=time.monotonic()+10)
    result=tools.get_watchlist_alerts(ctx,step)
    assert result.items==[] and result.truncated and result.state=="PARTIAL"


@pytest.mark.parametrize("tokens", [None, "not-a-count", float("nan"), float("inf")])
def test_returned_malformed_token_metadata_charges_full_reservation(world, monkeypatch, tokens):
    from tests.test_assistant_budget_p19 import Priced, PRICE_IN, PRICE_OUT
    class BadMetadata(Priced):
        def complete(self, view):
            return providers.ProviderResult({"selections": []}, tokens, tokens)
    monkeypatch.setattr(providers, "factory", lambda _: BadMetadata())
    answer = world.ask("Investigate NSE:AAA")[1]
    assert answer["ai"]["fallback"] == "INVALID_MODEL_OUTPUT"
    row = next(r for r in world.client.get(URL + "/usage").json()["recent"] if r["kind"] == "ANSWER")
    assert row["cost_micros"] == budget.price(budget.POLICY.max_input_tokens, budget.POLICY.max_output_tokens, PRICE_IN, PRICE_OUT)


def test_secret_decoding_exhaustion_is_sensitive_even_after_invalid_filler():
    import base64
    from app.ai.safety import contains_secret, source_contains_sensitive
    text = " ".join(["/" * 24] * 21 + [base64.b64encode(b"sk-abcdefghijklmnop").decode()])
    assert contains_secret(text)
    assert source_contains_sensitive(text)


@pytest.mark.parametrize("depth", [5, 6, 12])
def test_secret_decoding_depth_exhaustion_is_sensitive(depth):
    from app.ai.safety import contains_secret, source_contains_sensitive
    hyphen = "%2D"
    for _ in range(depth - 1):
        hyphen = hyphen.replace("%", "%25")
    text = "sk" + hyphen + "abcdefghijklmnop"
    assert contains_secret(text)
    assert source_contains_sensitive(text)


def test_duplicate_opt_out_answer_cannot_delete_the_active_requests_session(world, monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor
    plan = world.plan("Investigate NSE:AAA", retain=False)
    entered, release = threading.Event(), threading.Event()
    original = tools.TOOLS["get_coverage"]
    def held(ctx, step):
        entered.set()
        assert release.wait(10)
        return original(ctx, step)
    monkeypatch.setitem(tools.TOOLS, "get_coverage", held)
    payload = {"session_id": plan["session_id"], "plan_id": plan["plan_id"]}
    with ThreadPoolExecutor(max_workers=1) as pool:
        active = pool.submit(world.client.post, URL + "/answer", json=payload)
        try:
            assert entered.wait(10)
            duplicate = world.client.post(URL + "/answer", json=payload)
            assert duplicate.status_code == 409
            assert duplicate.json()["detail"]["code"] == "ALREADY_ANSWERED"
            assert world.store.get_session(plan["session_id"])
        finally:
            release.set()
        assert active.result(timeout=20).status_code == 200
