"""Independent security/quant review regressions on actual accepted fixtures."""
from datetime import datetime, timedelta, timezone
from dataclasses import replace
import json
import time

import pytest

from app.ai import budget, policy, tools, service, authorization
from app.ai.contracts import ResearchPlan, StoredResearchArgs, StoredResearchStep, Eligibility, StepLimits
from app.ai.store import AssistantStore, StoreError
from tests.p19_fixtures import URL, claims, no_network, world  # noqa: F401


@pytest.mark.parametrize("kind",["PLAN","ANSWER","CITATION"])
def test_every_active_work_kind_shares_the_trusted_concurrency_limit(world,monkeypatch,kind):
    monkeypatch.setattr(budget,"POLICY",replace(budget.POLICY,requests_per_minute=1000))
    for _ in range(2):budget.reserve(world.store,kind,0,ai_mode="NO_AI",provider_id="none")
    with pytest.raises(StoreError,match="CONCURRENCY_LIMITED"):
        budget.reserve(world.store,"ANSWER",0,ai_mode="NO_AI",provider_id="none")
    assert budget.summary(world.store)["in_flight"]==2


def test_reservation_cannot_expire_before_the_whole_request_deadline(world,monkeypatch):
    start=datetime.now(timezone.utc)
    monkeypatch.setattr(policy,"now",lambda:start)
    ids=[budget.reserve(world.store,"ANSWER",0,ai_mode="NO_AI",provider_id="none").usage_id for _ in range(2)]
    monkeypatch.setattr(policy,"now",lambda:start+timedelta(seconds=61))
    rows=budget.summary(world.store)
    assert all(r["status"]=="RESERVED" for r in rows["rows"] if r["usage_id"] in ids)
    with pytest.raises(StoreError,match="CONCURRENCY_LIMITED"):
        budget.reserve(world.store,"PLAN",0,ai_mode="NO_AI",provider_id="none")
    assert budget.reservation_seconds()>=budget.POLICY.total_timeout_ms/1000+30


@pytest.mark.parametrize("change",["source_rights","optional_phase","workspace_binding"])
def test_later_fresh_read_cannot_revoke_an_earlier_claim_and_still_serve_it(world,monkeypatch,change):
    original=tools.TOOLS["get_coverage"]
    calls=[]
    def last_read(ctx,step):
        result=original(ctx,step);calls.append(1)
        if len(calls)==2:
            if change=="source_rights":
                from tests.test_assistant_evidence_p19 import revoke_all
                revoke_all(world)
            elif change=="optional_phase":monkeypatch.setenv("TR_ASSISTANT_OPTIONAL","P13")
            else:monkeypatch.setenv("TR_ASSISTANT_FIXTURE_WORKSPACE","other_disposable_fixture_binding_1234567890")
        return result
    monkeypatch.setitem(tools.TOOLS,"get_coverage",last_read)
    plan=world.plan("review alerts for NSE:AAA","MONITOR",workspace=True)
    if change=="source_rights":
        answer=world.answer(plan)
        assert answer["final_authorization"]=="WITHHELD" and claims(answer)==[]
    else:
        denied=world.answer(plan,status=409)
        assert denied["detail"]["code"] == ("CAPABILITY_SCOPE_CHANGED" if change=="optional_phase" else "WORKSPACE_REBOUND")
    assert len(calls)==2


def test_permission_change_after_serialization_still_refuses_all_evidence(world,monkeypatch):
    original=authorization.signature
    calls=[]
    def changed(plan):
        calls.append(1)
        if len(calls)==3:monkeypatch.setenv("TR_ASSISTANT_OPTIONAL","")
        return original(plan)
    monkeypatch.setattr(authorization,"signature",changed)
    plan=world.plan("Investigate NSE:AAA")
    r=world.client.post(URL+"/answer",json={"session_id":plan["session_id"],"plan_id":plan["plan_id"]})
    assert len(calls)==3 and r.status_code==503 and r.json()["detail"]["code"]=="INVALID_RESPONSE_CONTRACT" and "claims" not in r.text


@pytest.mark.parametrize("validity",[None,{}, {"status":"VALID"},{"status":"VALID","results_visible":False}])
def test_unavailable_upstream_validation_never_becomes_an_available_research_result(world,monkeypatch,validity):
    from app.research.lab import service as lab
    monkeypatch.setattr(tools,"_lab_readers",lambda:(object(),object()))
    monkeypatch.setattr(lab,"get",lambda *_:{"state":"TEST_EVALUATED","test":{"result_hash":"a"*64},"validity":validity,"results_withheld":False})
    ctx=tools.ToolContext(cutoff=datetime.now(timezone.utc),workspace_consent=False,max_calls=12,deadline=time.monotonic()+20)
    step=StoredResearchStep(tool="run_existing_research",step_id="s1",reason="Read stored result",eligibility=Eligibility(state="ELIGIBLE"),right_requirements=[],limits=StepLimits(max_results=1,timeout_ms=1000),args=StoredResearchArgs(experiment_id="exp_"+"a"*24,as_known_at=datetime.now(timezone.utc)))
    with pytest.raises(tools.ToolFailure) as exc:tools.run_existing_research(ctx,step)
    assert exc.value.code=="RESULT_INVALIDATED_OR_WITHHELD"


@pytest.mark.parametrize("retained,method",[(False,"delete_session"),(True,"record_answer")])
def test_unconfirmed_retention_cleanup_is_an_error_and_never_a_completed_audit(world,monkeypatch,retained,method):
    plan=world.plan("Investigate NSE:AAA",retain=retained)
    def failed(*a,**k):raise StoreError("STORE_UNAVAILABLE")
    monkeypatch.setattr(AssistantStore,method,failed)
    r=world.client.post(URL+"/answer",json={"session_id":plan["session_id"],"plan_id":plan["plan_id"]})
    assert r.status_code==503 and r.json()["detail"]["code"]=="STORE_UNAVAILABLE" and "claims" not in r.text
    usage=world.client.get(URL+"/usage").json()
    answer=next(row for row in usage["recent"] if row["kind"]=="ANSWER")
    assert answer["status"]=="FAILED"


def test_historical_source_totals_never_include_future_documents_or_fake_a_snapshot(world):
    from tests.p10_fixture import ISIN_A,raw
    plan=world.plan("Investigate NSE:AAA")
    parsed=ResearchPlan.model_validate(plan["plan"])
    step=next(s for s in parsed.steps if s.tool=="get_coverage")
    def read():
        ctx=tools.ToolContext(cutoff=datetime.fromisoformat(plan["pins"]["context_cutoff"]),workspace_consent=False,max_calls=12,deadline=time.monotonic()+20)
        return tools.get_coverage(ctx,step)
    before=read()
    world.env.tick(hours=3)
    world.env.ctx.ingest_and_normalize("synthetic_filings",[raw("post-cutoff-filing",body=b"A later filing is newly published.",mime="text/plain",refs=(("ISIN",ISIN_A),))])
    after=read()
    assert before.reason_code==after.reason_code=="SOURCE_COVERAGE_AS_OF_UNAVAILABLE"
    assert [i.content_hash for i in before.items]==[i.content_hash for i in after.items]
    assert all(i.source_id is None and i.known_at < datetime.fromisoformat(plan["pins"]["context_cutoff"]) for i in after.items)


def test_bank_ratio_units_are_percent_points_and_money_remains_base_currency(world):
    from tests.p11_fixture import stmt
    from tests.p10_fixture import ISIN_B
    world.env.ctx.ingest_and_normalize("synthetic_financial_reports",[stmt("bank-gross-npa",[("Gross NPA ratio","1.8","2.1"),("Net interest income","900","800")],refs=(("ISIN",ISIN_B),))])
    answer=world.ask("Investigate NSE:CCC")[1]
    bank=[c for c in claims(answer) if c["numeric"] and "Gross NPA" in c["text"]]
    assert bank and {c["numeric"]["unit"] for c in bank}=={"percent points"} and {c["numeric"]["value"] for c in bank}=={"1.8","2.1"}
    money=[c for c in claims(answer) if c["numeric"] and "Net interest income" in c["text"]]
    assert money and {c["numeric"]["unit"] for c in money}=={"INR"} and {c["numeric"]["value"] for c in money}=={"9000000000","8000000000"}


def test_post_cutoff_alert_action_is_withheld_instead_of_backdated(world):
    from app.monitoring import engine
    from tests.p14_fixture import KEY
    plan=world.plan("review alerts","MONITOR",workspace=True)
    existing=engine.list_alerts(world.env.store,KEY,limit=20,status=None)["alerts"]
    shown=next(a for a in existing if a["display"]=="SHOWN")
    world.env.tick(hours=1)
    engine.act(world.env.store,KEY,shown["alert_id"],"ACKNOWLEDGE")
    answer=world.answer(plan)
    assert not any(r["record_id"]==shown["alert_id"] for c in claims(answer) for r in c["source_refs"])


def test_no_current_source_coverage_probe_reads_real_credentials(world,monkeypatch):
    from app.context.adapters import EnvCredentialProvider
    def forbidden(*a,**k):raise AssertionError("P19 must not inspect source credentials")
    monkeypatch.setattr(EnvCredentialProvider,"get",forbidden)
    answer=world.ask("Investigate NSE:AAA")[1]
    assert claims(answer)


def test_missing_material_passages_and_their_derived_dependents_are_withheld():
    now=datetime.now(timezone.utc)
    base=tools.Evidence(tool="get_issuer_financials",kind="FACT",side="CONTEXT",direct_type="VERIFIED_SOURCE",subject="iss_a",text_core="Revenue fact",known_at=now,quote=None,quote_flags=["SENSITIVE_SOURCE_WITHHELD"]).seal()
    derived=tools.Evidence(tool="get_issuer_financials",kind="FACT",side="CONTEXT",direct_type="QUANT_MEASUREMENT",subject="iss_a",text_core="Derived ratio",known_at=now,depends_on=[base.evidence_id]).seal()
    result=tools.filter_sensitive_result(tools.ToolResult("get_issuer_financials","s1",state="AVAILABLE",items=[base,derived]))
    assert result.items==[] and result.withheld==2 and result.state=="UNAVAILABLE"


def test_metric_units_do_not_call_sharpe_or_correlation_a_return_fraction():
    assert "annualised" in tools.research_metric_unit("SHARPE")
    assert tools.research_metric_unit("MEAN_IC")=="mean_ic (Spearman correlation coefficient)"
    assert tools.research_metric_unit("TOTAL_RETURN")=="total_return (fraction)"


def test_plan_timeout_has_no_late_session_or_unbounded_background_work(world,monkeypatch):
    import threading
    from app.ai import planner
    original=planner.compile_plan
    release,done=threading.Event(),threading.Event()
    def slow(req):
        try:
            release.wait(2)
            return original(req)
        finally:done.set()
    monkeypatch.setattr(planner,"compile_plan",slow)
    monkeypatch.setattr(budget,"POLICY",replace(budget.POLICY,total_timeout_ms=10))
    try:
        r=world.client.post(URL+"/plan",json=world.body("Investigate NSE:AAA"))
        assert r.status_code==503 and r.json()["detail"]["code"]=="REQUEST_TIMEOUT"
    finally:
        release.set();assert done.wait(3)
    assert world.store.active_sessions()==0
    assert next(row for row in budget.summary(world.store)["rows"] if row["kind"]=="PLAN")["status"]=="FAILED"
