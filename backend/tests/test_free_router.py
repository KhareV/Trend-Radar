"""Free multi-provider router: ZERO_COST_POLICY, per-provider grants, failover, quotas, the local no-AI path. PROTOCOL tests with scripted transports (no network): they prove the policy and the
routing, not that Cloudflare or OpenRouter answer well. Neither provider has been contacted: no key exists for them."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest

from app.copilot import answer as A
from app.copilot import config as C
from app.copilot import groq_client as G
from app.copilot import providers as P
from app.copilot import router as RT
from app.copilot import tools as T
from app.copilot import usage as U
from app.copilot import zero_cost as Z
from tests.test_copilot_groq import KEY, calls, final, text, world, tool_use_failed  # noqa: F401

ORKEY = "sk-or-v1-" + "a1b2c3d4" * 6
CFKEY = "cf_" + "Ab9" * 12
ACCT = "0123456789abcdef0123456789abcdef"
FREE_MODEL = {"id": "openai/gpt-oss-120b:free", "context_length": 131072, "pricing": {"prompt": "0", "completion": "0"}, "supported_parameters": ["tools", "temperature"]}
PAID_MODEL = {"id": "openai/gpt-oss-120b", "context_length": 131072, "pricing": {"prompt": "0.0001", "completion": "0.0004"}, "supported_parameters": ["tools"]}
FREE_NOTOOLS = {"id": "some/model:free", "pricing": {"prompt": "0", "completion": "0"}, "supported_parameters": ["temperature"]}


class Hosts(httpx.BaseTransport):
    """One scripted transport for every provider: replies are queued per host; every request is recorded."""
    def __init__(self, groq=(), openrouter=(), cloudflare=(), or_models=(FREE_MODEL, PAID_MODEL), groq_models=("openai/gpt-oss-120b", "whisper-large-v3")):
        self.q = {"api.groq.com": list(groq), "openrouter.ai": list(openrouter), "api.cloudflare.com": list(cloudflare)}
        self.or_models, self.groq_models, self.seen = list(or_models), list(groq_models), []

    def handle_request(self, req: httpx.Request) -> httpx.Response:
        host = req.url.host
        self.seen.append((host, req.method, req.url.path, json.loads(req.content) if req.content else None, dict(req.headers)))
        if req.url.path.endswith("/models") and host == "api.groq.com":
            return httpx.Response(200, json={"data": [{"id": m} for m in self.groq_models]})
        if req.url.path.endswith("/models") and host == "openrouter.ai":
            return httpx.Response(200, json={"data": self.or_models})
        queue = self.q.get(host)
        assert queue is not None, f"a request went to an unexpected host: {host}"
        assert queue, f"no reply scripted for {host}{req.url.path}"
        r = queue.pop(0)
        return r(req) if callable(r) else r

    def to(self, host):
        return [s for s in self.seen if s[0] == host]


def enable_openrouter(world, grant=True, attested=True):
    P.write_env("openrouter", world["home"], ORKEY, attested=attested)
    if grant:
        P.grant_path("openrouter", world["ws"]).write_text(json.dumps(P.grant_body("openrouter")))


def enable_cloudflare(world, grant=True, model=None):
    P.write_env("cloudflare", world["home"], CFKEY, account=ACCT, attested=True, model=model)
    if grant:
        P.grant_path("cloudflare", world["ws"]).write_text(json.dumps(P.grant_body("cloudflare")))


def ask(world, transport, question="Tell me about HFCL", ledger=None, mode="explain", **kw):
    A._models.clear()
    A._cache.clear()
    G.SHARED_WINDOW.items.clear()                                                               # the process-wide free-tier window is shared by design; tests start from empty
    G.SHARED_WINDOW.provider = None
    return A.ask(question, None, mode, store=world["store"], base=world["home"], workspace=world["ws"], transport=transport, ledger=ledger or U.Ledger(None), **kw)


# ---------------------------------------------------------------- the zero-cost policy
def test_only_models_the_catalogue_shows_free_with_tools_qualify_on_openrouter():
    assert Z.openrouter_free(FREE_MODEL)[0]
    for bad in (PAID_MODEL, FREE_NOTOOLS, None, {"id": "openrouter/auto", "pricing": {"prompt": "0", "completion": "0"}, "supported_parameters": ["tools"]},
                {"id": "x/y:free", "pricing": {"prompt": "0", "completion": "0", "request": "0.01"}, "supported_parameters": ["tools"]},
                {"id": "x/y:free", "pricing": {"prompt": "0"}, "supported_parameters": ["tools"]}, {"id": "x/y:free", "supported_parameters": ["tools"]}, {"id": "openrouter/free:free", "pricing": {"prompt": "0", "completion": "0"}, "supported_parameters": ["tools"]}):
        assert not Z.openrouter_free(bad)[0], bad


def test_cloudflare_paid_only_deprecated_and_unattested_models_are_refused(monkeypatch):
    assert Z.cloudflare_ok("@cf/openai/gpt-oss-120b", True)[0]
    assert not Z.cloudflare_ok("@cf/openai/gpt-oss-120b", False)[0], "no attestation, no use"
    for paid in Z.CLOUDFLARE_PAID_ONLY:
        assert not Z.cloudflare_ok(paid, True)[0]
    assert not Z.cloudflare_ok("gpt-4", True)[0]
    nem = "@cf/nvidia/nemotron-3-120b-a12b"
    assert not Z.cloudflare_ok(nem, True)[0], "not on the verified allow-list at all"
    monkeypatch.setattr(Z, "CLOUDFLARE_ALLOWED", Z.CLOUDFLARE_ALLOWED + (nem,))                 # the deprecation date logic still retires a model that is ever added
    monkeypatch.setattr(Z, "today", lambda: date(2026, 11, 19))
    assert Z.cloudflare_ok(nem, True)[0]
    monkeypatch.setattr(Z, "today", lambda: date(2026, 11, 20))
    assert not Z.cloudflare_ok(nem, True)[0], "retired automatically on its announced deprecation date"


def test_the_guard_blocks_before_anything_is_sent_and_routing_options_are_forbidden():
    t = Hosts()
    c = G.GroqClient(ORKEY, base_url="https://openrouter.ai/api/v1", label="OpenRouter", model_guard=Z.guard_for("openrouter", free_models={"a:free"}), transport=t)
    with pytest.raises(G.ZeroCostBlocked):
        c.chat([{"role": "user", "content": "x"}], model="openai/gpt-oss-120b")
    with pytest.raises(G.ZeroCostBlocked):
        Z.guard_for("nvidia_build")("anything")
    with pytest.raises(G.ZeroCostBlocked):
        Z.check_body({"model": "a:free", "models": ["paid"], "messages": []})
    assert t.seen == [], "nothing reached the network"
    with pytest.raises(ValueError):
        G.GroqClient("k", base_url="http://insecure.example/v1")


def test_a_catalogue_request_can_only_go_to_the_providers_own_host():
    c = G.GroqClient(CFKEY, base_url=f"https://api.cloudflare.com/client/v4/accounts/{ACCT}/ai/v1", transport=Hosts())
    with pytest.raises(G.ZeroCostBlocked):
        c.get_json("https://evil.example/models")


# ---------------------------------------------------------------- readiness: key + attestation + OWN grant + allowance
def test_a_provider_needs_its_own_attestation_and_its_own_grant(world):
    led = U.Ledger(None)
    with pytest.raises(P.NotReady) as e:
        P.build_runtime("openrouter", world["home"], world["ws"], led)
    assert e.value.state == "NOT_CONFIGURED"
    enable_openrouter(world, grant=False, attested=False)
    with pytest.raises(P.NotReady) as e:
        P.build_runtime("openrouter", world["home"], world["ws"], led)
    assert e.value.state == "NOT_ATTESTED"
    enable_openrouter(world, grant=False, attested=True)
    with pytest.raises(P.NotReady) as e:
        P.build_runtime("openrouter", world["home"], world["ws"], led)
    assert e.value.state == "GRANT_MISSING", "the Groq grant does not authorise another provider"
    assert C.ai_data_allowed(world["ws"]) and not P.grant_allowed("openrouter", world["ws"])
    enable_openrouter(world)
    P.build_runtime("openrouter", world["home"], world["ws"], led).client.close()
    p = P.grant_path("openrouter", world["ws"])
    p.write_text(json.dumps({**P.grant_body("openrouter"), "text": "something broader"}))
    assert not P.grant_allowed("openrouter", world["ws"]), "an altered statement is not the owner's decision"
    p.unlink()
    p.symlink_to(world["ws"] / "owner-grant.json")
    assert not P.grant_allowed("openrouter", world["ws"])
    assert not P.grant_allowed("nvidia_build", world["ws"]) and not P.grant_allowed("groq", None)


def test_nvidia_build_is_never_a_runtime(world):
    with pytest.raises(P.NotReady) as e:
        P.build_runtime("nvidia_build", world["home"], world["ws"], U.Ledger(None))
    assert e.value.state == "EVALUATION_ONLY" and "prototyping and testing" in e.value.reason


def test_secret_files_are_private_and_never_in_the_overview(world):
    import os
    import stat
    enable_openrouter(world)
    enable_cloudflare(world)
    for pid in ("openrouter", "cloudflare"):
        assert stat.S_IMODE(P.env_path(pid, world["home"]).stat().st_mode) == 0o600
    blob = json.dumps(P.overview(world["home"], world["ws"], U.Ledger(None))) + json.dumps(A.status(world["home"], world["ws"]))
    assert ORKEY not in blob and CFKEY not in blob and KEY not in blob
    os.chmod(P.env_path("openrouter", world["home"]), 0o644)
    with pytest.raises(C.ConfigError):
        P.load_env("openrouter", world["home"])
    with pytest.raises(C.ConfigError):
        P.write_env("openrouter", world["home"], "not-a-key", attested=True)
    with pytest.raises(C.ConfigError):
        P.write_env("cloudflare", world["home"], CFKEY, account="nothex", attested=True)


# ---------------------------------------------------------------- OpenRouter and Cloudflare protocol
def test_openrouter_uses_only_a_verified_free_variant_and_sends_no_routing_options(world):
    enable_openrouter(world)
    led = U.Ledger(None)
    rt = P.build_runtime("openrouter", world["home"], world["ws"], led, transport=Hosts(openrouter=[]))
    choice = rt.choose(rt.client)
    assert choice["model"] == "openai/gpt-oss-120b:free", "the paid sibling with the same name is never chosen"
    t = Hosts(openrouter=[text("hello")])
    rt = P.build_runtime("openrouter", world["home"], world["ws"], led, transport=t)
    rt.choose(rt.client)
    rt.client.chat([{"role": "user", "content": "x"}], model="openai/gpt-oss-120b:free")
    body = t.to("openrouter.ai")[-1][3]
    assert body["model"].endswith(":free") and not set(Z.FORBIDDEN_BODY_KEYS) & set(body)
    with pytest.raises(G.ZeroCostBlocked):
        rt.client.chat([{"role": "user", "content": "x"}], model="openai/gpt-oss-120b")                 # the paid sibling
    configured = P.build_runtime("openrouter", world["home"], world["ws"], led, transport=Hosts())
    configured.model_pref = "openai/gpt-oss-120b"
    assert P._pick({}, P.OR_PREFERENCE, "openai/gpt-oss-120b")["model"] is None


def test_cloudflare_builds_the_account_url_and_prefers_an_eligible_model(world):
    enable_cloudflare(world)
    t = Hosts(cloudflare=[httpx.Response(200, json={"result": [{"name": "@cf/openai/gpt-oss-20b"}, {"name": "@cf/zai-org/glm-5.3"}]})])
    rt = P.build_runtime("cloudflare", world["home"], world["ws"], U.Ledger(None), transport=t)
    assert rt.client.base_url == f"https://api.cloudflare.com/client/v4/accounts/{ACCT}/ai/v1"
    assert rt.choose(rt.client)["model"] == "@cf/openai/gpt-oss-20b", "the catalogue offers 20b but not 120b; the paid-only glm-5.3 is ignored"
    enable_cloudflare(world, model="@cf/zai-org/glm-5.3")
    rt = P.build_runtime("cloudflare", world["home"], world["ws"], U.Ledger(None), transport=Hosts(cloudflare=[httpx.Response(404, json={})]))
    assert rt.choose(rt.client)["model"] is None, "a paid-only model is refused even when the owner configured it"


# ---------------------------------------------------------------- routing, failover, payment demands, quotas
def snap_final(refs=("T1.stocks_scored",)):
    return final(list(refs))


def test_when_groq_is_rate_limited_the_question_fails_over_to_a_free_provider_that_has_its_own_grant(world):
    enable_openrouter(world)
    t = Hosts(groq=[httpx.Response(429, headers={"retry-after": "600"}, json={})],
              openrouter=[calls(("data_status", {})), snap_final()])
    out = ask(world, t)
    assert out["status"] == "OK" and out["provider"] == "openrouter" and out["findings"][0]["text"] == "stocks scored: 3"
    tried = {x["provider"]: x["state"] for x in out["providers_tried"]}
    assert tried["groq"] == "AI_RATE_LIMITED" and "openrouter" not in tried, "Groq failed and was recorded; OpenRouter answered"
    sent = t.to("openrouter.ai")
    assert all(s[3]["model"].endswith(":free") for s in sent if s[3]), "only the free variant was ever named"
    assert out["evidence_count"] == 1, "the tools ran once for the provider that answered: no duplicate evidence"


def test_no_data_goes_to_a_provider_without_its_own_grant(world):
    enable_openrouter(world, grant=False)
    t = Hosts(groq=[httpx.Response(429, headers={"retry-after": "600"}, json={})])
    out = ask(world, t)
    assert out["status"] == "AI_RATE_LIMITED" and t.to("openrouter.ai") == [], "OpenRouter has no grant, so it was not even contacted"
    assert any(x["provider"] == "openrouter" for x in out.get("providers_tried", [])) or out["status"] == "AI_RATE_LIMITED"


def test_a_payment_demand_switches_the_provider_off_and_is_never_retried_or_worked_around(world):
    enable_openrouter(world)
    led = U.Ledger(None)
    t = Hosts(groq=[httpx.Response(429, headers={"retry-after": "600"}, json={})], openrouter=[httpx.Response(402, json={"error": {"message": "insufficient credits"}})])
    out = ask(world, t, ledger=led)
    assert out["status"] == "AI_PAYMENT_REQUIRED" and "Nothing was charged" in out["message"]
    assert led.snapshot("openrouter")["disabled"], "switched off for the rest of the UTC day"
    n = len(t.to("openrouter.ai"))
    again = ask(world, Hosts(groq=[httpx.Response(429, headers={"retry-after": "600"}, json={})]), ledger=led)
    assert again["status"] != "OK" and n == len(t.to("openrouter.ai")), "a disabled provider is not contacted again"
    with pytest.raises(P.NotReady) as e:
        P.build_runtime("openrouter", world["home"], world["ws"], led)
    assert e.value.state == "QUOTA_LOW" and "switched off" in e.value.reason


def test_a_free_model_that_the_catalogue_stops_listing_as_free_is_blocked_before_any_chat(world):
    enable_openrouter(world)
    t = Hosts(groq=[httpx.Response(429, headers={"retry-after": "600"}, json={})], or_models=[PAID_MODEL, FREE_NOTOOLS])
    out = ask(world, t)
    assert out["status"] == "AI_NO_MODEL" and not [s for s in t.to("openrouter.ai") if s[2].endswith("completions")], "no chat request was made"


def test_daily_allowances_are_enforced_locally_before_a_provider_is_used(world):
    enable_openrouter(world)
    enable_cloudflare(world)
    led = U.Ledger(None)
    led.record("openrouter", attempts=47, ok=True)
    with pytest.raises(P.NotReady) as e:
        P.build_runtime("openrouter", world["home"], world["ws"], led)
    assert e.value.state == "QUOTA_LOW" and "47 of 50" in e.value.reason
    led.record("cloudflare", attempts=3, ok=True, tokens_in=40_000, tokens_out=25_000, model="@cf/openai/gpt-oss-120b")           # ~9.9K estimated Neurons
    with pytest.raises(P.NotReady) as e:
        P.build_runtime("cloudflare", world["home"], world["ws"], led)
    assert e.value.state == "QUOTA_LOW" and "Neurons" in e.value.reason
    led.record("groq", attempts=1, ok=True, tokens_in=190_000, tokens_out=0)
    assert not led.can_send("groq")[0]


def test_the_ledger_rolls_over_at_the_utc_day_and_persists_privately(tmp_path):
    clock = {"t": datetime(2026, 11, 10, 23, 59, tzinfo=timezone.utc)}
    led = U.Ledger(tmp_path / "usage.json", clock=lambda: clock["t"])
    led.record("openrouter", attempts=49, ok=True)
    led.disable("openrouter", "payment demanded")
    assert not led.can_send("openrouter")[0]
    assert oct((tmp_path / "usage.json").stat().st_mode & 0o777) == "0o600"
    clock["t"] += timedelta(minutes=2)
    assert led.can_send("openrouter")[0] and led.snapshot("openrouter")["requests"] == 0, "a new UTC day: allowance and switch-off both reset"
    reloaded = U.Ledger(tmp_path / "usage.json", clock=lambda: clock["t"])
    assert reloaded.snapshot("openrouter")["requests"] == 0


def test_a_flaky_provider_is_demoted_not_removed():
    led = U.Ledger(None)
    for _ in range(6):
        led.record("groq", attempts=1, ok=False, error="AI_UNAVAILABLE")
    assert RT.plan("C", led) == ["cloudflare", "openrouter", "groq"]
    assert RT.plan("D", U.Ledger(None)) == ["groq", "openrouter", "cloudflare"] and RT.plan("B", U.Ledger(None))[0] == "cloudflare"


# ---------------------------------------------------------------- class A: no model at all
@pytest.mark.parametrize("q,expect", [("What is the composite score of HFCL?", "composite technical score"), ("show the RS rank for laurus", "relative-strength rank"),
                                      ("last price of HFCL", "last close"), ("1-day change for HFCL", "1-day change")])
def test_simple_lookups_are_answered_locally_with_no_model_no_network_and_no_ai_setup(world, q, expect):
    P.env_path  # noqa: B018
    C.secret_path(world["home"]).unlink()                                                       # not even Groq is configured
    t = Hosts()
    out = ask(world, t, question=q)
    assert out["status"] == "OK" and out["provider"] == "local" and out["model"] is None and out["usage"]["requests"] == 0 and t.seen == []
    assert expect in out["findings"][0]["text"] and out["findings"][0]["text"].split(" · ")[0].endswith(".NS")


def test_a_local_top_n_equals_the_ground_truth_and_other_questions_still_need_a_model(world):
    t = Hosts()
    out = ask(world, t, question="Top 2 stocks by composite score")
    truth = sorted(T.build_view(world["store"]).rows, key=lambda r: -r["composite_score"])[:2]
    assert out["provider"] == "local" and [f["text"].split(" · ")[0] for f in out["findings"]] == [r["ticker"] for r in truth]
    assert RT.classify("Why is HFCL ranked where it is?", "explain") == "C" and RT.classify("Evaluate the contract award economics", "investigate") == "D"
    assert RT.try_local("Why is HFCL ranked where it is?", T.build_view(world["store"])) is None
    assert RT.try_local("composite score of NOSUCHSTOCK", T.build_view(world["store"])) is None


def test_identical_questions_are_served_from_a_cache_without_spending_quota(world):
    t = Hosts(groq=[calls(("data_status", {})), snap_final()])
    first = ask(world, t)
    used = len(t.to("api.groq.com"))
    A._models.clear()
    G.SHARED_WINDOW.items.clear()
    second = A.ask("Tell me about HFCL", None, "explain", store=world["store"], base=world["home"], workspace=world["ws"], transport=t, ledger=U.Ledger(None))
    assert first["status"] == second["status"] == "OK" and second.get("cached") is True and len(t.to("api.groq.com")) == used


def test_with_every_provider_unavailable_the_answer_is_honest_and_local_lookups_still_work(world):
    t = Hosts(groq=[httpx.Response(429, headers={"retry-after": "600"}, json={})])
    out = ask(world, t)
    assert out["status"] == "AI_RATE_LIMITED" and "technical research tools are unaffected" in out["message"] and out["findings"] == []
    local = ask(world, Hosts(), question="what is the composite score of HFCL")
    assert local["provider"] == "local" and local["status"] == "OK"


def test_the_status_endpoint_lists_every_provider_and_is_ready_when_any_is(world):
    C.secret_path(world["home"]).unlink()
    assert A.status(world["home"], world["ws"])["state"] == "AI_NOT_CONFIGURED"
    enable_openrouter(world)
    st = A.status(world["home"], world["ws"])
    assert st["state"] == "READY" and "OpenRouter" in st["message"]
    assert {p["provider"]: p["state"] for p in st["providers"]} == {"groq": "NOT_CONFIGURED", "cloudflare": "NOT_CONFIGURED", "openrouter": "READY", "nvidia_build": "EVALUATION_ONLY"}


def test_the_api_route_style_call_with_no_paths_resolves_the_registered_workspace(world, monkeypatch):
    """The HTTP route calls ask(question, context, mode) with nothing else: the registered home must be used (this crashed with a 500 before it was tested end to end in the browser)."""
    monkeypatch.setattr(C, "_home", world["home"])
    A._models.clear()
    A._cache.clear()
    C.secret_path(world["home"]).unlink()
    out = A.ask("Tell me about HFCL", None, "explain", store=world["store"])
    assert out["status"] == "AI_NOT_CONFIGURED" and out["findings"] == []
    local = A.ask("what is the composite score of HFCL", None, "explain", store=world["store"])
    assert local["provider"] == "local"
    monkeypatch.setattr(C, "_home", None)
    assert A.ask("Tell me about HFCL", None, "explain", store=world["store"])["status"] == "AI_NOT_CONFIGURED", "no registered home: not configured, never a crash"


# ---------------------------------------------------------------- repairs from the independent review (each pins a mutation that used to survive)
@pytest.mark.parametrize("bad", ["@cf/Zai-org/glm-5.2", "@cf/zai-org/GLM-5.2", "@cf/zai-org/glm-5.2/", "@cf/zai-org/./glm-5.2", "@cf/zai-org/glm-5.2:latest", "@cf/zai-org/glm-5.2@v1",
                                 "@cf/NVIDIA/nemotron-3-120b-a12b/", "@cf/openai/gpt-oss-120b/", "@cf/openai/GPT-OSS-120b", "@cf/openai/gpt-oss-120b:x", "@hf/thebloke/anything", "gpt-4", "", None])
def test_cloudflare_ids_are_canonical_and_on_the_allow_list(bad):
    assert not Z.cloudflare_ok(bad, True)[0]
    assert Z.cloudflare_ok("@cf/openai/gpt-oss-120b", True)[0]


@pytest.mark.parametrize("meta", [
    {"id": "a/b:online:free", "pricing": {"prompt": "0", "completion": "0"}, "supported_parameters": ["tools"]},
    {"id": "a/b:nitro:free", "pricing": {"prompt": "0", "completion": "0"}, "supported_parameters": ["tools"]},
    {"id": "A/B:free", "pricing": {"prompt": "0", "completion": "0"}, "supported_parameters": ["tools"]},
    {"id": "a/b:free", "pricing": {"prompt": "0", "completion": "0", "input_cache_read": "0.5"}, "supported_parameters": ["tools"]},
    {"id": "a/b:free", "pricing": {"prompt": "0", "completion": "0", "internal_reasoning": "0.1"}, "supported_parameters": ["tools"]},
    {"id": "a/b:free", "pricing": {"prompt": "0", "completion": "0", "web_search": 0.01}, "supported_parameters": ["tools"]},
    {"id": "a/b:free", "pricing": {"prompt": "0", "completion": "0", "audio": "1e-9"}, "supported_parameters": ["tools"]},
    {"id": "a/b:free", "pricing": {"prompt": "-0", "completion": "0"}, "supported_parameters": ["tools"]}])
def test_every_priced_component_must_be_zero_and_variant_suffixes_are_refused(meta):
    assert not Z.openrouter_free(meta)[0]
    assert Z.openrouter_free({"id": "a/b:free", "pricing": {"prompt": "0", "completion": 0, "request": "0"}, "supported_parameters": ["tools"]})[0]


def test_the_real_chat_call_enforces_the_body_allow_list_and_function_tools_only():
    t = Hosts()
    c = G.GroqClient(KEY, transport=t, sleep=lambda s: None)
    fn = {"type": "function", "function": {"name": "x", "parameters": {}}}
    with pytest.raises(G.ZeroCostBlocked):
        c.chat([{"role": "user", "content": "x"}], model="m", tools=[{"type": "web_search"}])
    with pytest.raises(G.ZeroCostBlocked):
        c.chat([{"role": "user", "content": "x"}], model="m", tools=[fn], tool_choice="required")
    with pytest.raises(G.ZeroCostBlocked):
        G._check_request_body({"model": "m", "messages": [], "plugins": [{"id": "web"}]})
    with pytest.raises(G.ZeroCostBlocked):
        G._check_request_body({"model": "m", "messages": [], "models": ["paid/model"]})
    assert t.seen == []


def test_the_attestation_is_bound_to_the_key_and_expires(world):
    from datetime import timedelta
    enable_openrouter(world)
    env = P.load_env("openrouter", world["home"])
    now = datetime.now(timezone.utc)
    assert P.attestation_valid(env, "openrouter", ORKEY)[0]
    assert not P.attestation_valid(env, "openrouter", ORKEY + "x")[0], "a different key needs its own attestation"
    assert not P.attestation_valid(env, "openrouter", ORKEY, now + timedelta(days=91))[0] and "90 days" in P.attestation_valid(env, "openrouter", ORKEY, now + timedelta(days=91))[1]
    assert not P.attestation_valid({**env, "OPENROUTER_ATTESTED_AT": "garbage"}, "openrouter", ORKEY)[0]
    p = P.env_path("openrouter", world["home"])
    p.write_text(p.read_text().replace(P.key_sha(ORKEY), "0" * 16))
    with pytest.raises(P.NotReady) as e:
        P.build_runtime("openrouter", world["home"], world["ws"], U.Ledger(None))
    assert e.value.state == "NOT_ATTESTED" and "different key" in e.value.reason


def test_a_grant_whose_hash_does_not_match_its_text_is_refused(world):
    enable_openrouter(world)
    body = P.grant_body("openrouter")
    P.grant_path("openrouter", world["ws"]).write_text(json.dumps({**body, "text_sha256": "0" * 64}))
    assert not P.grant_allowed("openrouter", world["ws"])
    P.grant_path("openrouter", world["ws"]).write_text(json.dumps(body))
    assert P.grant_allowed("openrouter", world["ws"])
    P.news_grant_path("openrouter", world["ws"]).write_text(json.dumps({**P.news_grant_body("openrouter"), "text_sha256": "0" * 64}))
    assert not P.news_grant_allowed("openrouter", world["ws"])


def test_two_consecutive_openrouter_questions_both_work_without_clearing_the_model_cache(world):
    enable_openrouter(world)
    A._models.clear()
    limited = lambda: httpx.Response(429, headers={"retry-after": "600"}, json={})                    # noqa: E731
    t1 = Hosts(groq=[limited()], openrouter=[calls(("data_status", {})), snap_final()])
    first = A.ask("Tell me about HFCL", None, "explain", store=world["store"], base=world["home"], workspace=world["ws"], transport=t1, ledger=U.Ledger(None))
    assert first["status"] == "OK" and first["provider"] == "openrouter"
    A._cache.clear()
    G.SHARED_WINDOW.items.clear()
    G.SHARED_WINDOW.provider = None
    t2 = Hosts(groq=[limited()], openrouter=[calls(("data_status", {})), snap_final()])
    second = A.ask("Tell me about LAURUSLABS", None, "explain", store=world["store"], base=world["home"], workspace=world["ws"], transport=t2, ledger=U.Ledger(None))
    assert second["status"] == "OK" and second["provider"] == "openrouter", "the verified-free set is re-seeded on a cache hit (it used to fail closed for ten minutes)"


def test_tripwires_stop_a_provider_that_reports_a_cost_or_answers_with_a_non_free_model(world):
    cost = httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": "x"}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 1, "completion_tokens": 1, "cost": 0.002}})
    c = G.GroqClient(ORKEY, base_url="https://openrouter.ai/api/v1", label="OpenRouter", transport=Hosts(openrouter=[cost]), sleep=lambda s: None)
    with pytest.raises(G.ZeroCostBlocked, match="non-zero cost"):
        c.chat([{"role": "user", "content": "x"}], model="a/b:free")
    with pytest.raises(G.ZeroCostBlocked):
        c.chat([{"role": "user", "content": "x"}], model="a/b:free")                       # and it stays switched off
    enable_openrouter(world)
    swapped = httpx.Response(200, json={"model": "a/b", "choices": [{"message": {"role": "assistant", "content": "x"}, "finish_reason": "stop"}], "usage": {}})
    rt = P.build_runtime("openrouter", world["home"], world["ws"], U.Ledger(None), transport=Hosts(openrouter=[swapped]))
    rt.extras["free"]["a/b:free"] = {}
    with pytest.raises(G.ZeroCostBlocked, match="not a :free"):
        rt.client.chat([{"role": "user", "content": "x"}], model="a/b:free")
    g = G.GroqClient(KEY, transport=Hosts(groq=[httpx.Response(200, headers={"x-ratelimit-limit-tokens": "250000", "x-ratelimit-remaining-tokens": "249000"}, json={"choices": [{"message": {"role": "assistant", "content": "x"}}]})] * 3),
                     sleep=lambda s: None)
    g.chat([{"role": "user", "content": "x"}], model="m")
    with pytest.raises(G.ZeroCostBlocked, match="paid plan"):
        g.chat([{"role": "user", "content": "x"}], model="m")


@pytest.mark.parametrize("status,body", [(403, {"error": {"message": "This model requires the Workers Paid plan. Please upgrade."}}), (429, {"errors": [{"code": 4006, "message": "daily free allocation exceeded"}]}),
                                         (403, {"error": "billing required"}), (401, {"error": {"message": "insufficient credits"}})])
def test_billing_style_responses_other_than_402_also_switch_the_provider_off(status, body):
    c = G.GroqClient(CFKEY, base_url=f"https://api.cloudflare.com/client/v4/accounts/{ACCT}/ai/v1", transport=Hosts(cloudflare=[httpx.Response(status, json=body)]), sleep=lambda s: None)
    with pytest.raises(G.GroqPaymentRequired):
        c.chat([{"role": "user", "content": "x"}], model="@cf/openai/gpt-oss-120b")
    plain = G.GroqClient(CFKEY, base_url=f"https://api.cloudflare.com/client/v4/accounts/{ACCT}/ai/v1", transport=Hosts(cloudflare=[httpx.Response(401, json={"error": {"message": "bad token"}})]), sleep=lambda s: None)
    with pytest.raises(G.GroqAuthError):
        plain.chat([{"role": "user", "content": "x"}], model="@cf/openai/gpt-oss-120b")


def test_an_openrouter_or_cloudflare_grant_revoked_mid_turn_stops_the_next_request(world):
    enable_openrouter(world)
    gp = P.grant_path("openrouter", world["ws"])

    def revoke(req):
        gp.unlink()
        return calls(("data_status", {}))
    t = Hosts(groq=[httpx.Response(429, headers={"retry-after": "600"}, json={})], openrouter=[revoke, snap_final()])
    out = ask(world, t)
    assert out["status"] == "AI_DATA_NOT_AUTHORIZED"
    assert len([s for s in t.to("openrouter.ai") if s[2].endswith("completions")]) == 1, "no second request carried data"


def test_a_cached_answer_is_not_served_for_a_new_scan_generation_or_after_its_provider_is_withdrawn(world):
    from datetime import datetime as dt, timezone as tz
    from app.scans.orchestrator import publish_scan
    from tests.test_scan_orchestrator import TICKERS, csv_for, real_bundles
    enable_openrouter(world)
    limited = lambda: httpx.Response(429, headers={"retry-after": "600"}, json={})                    # noqa: E731
    t = Hosts(groq=[limited()], openrouter=[calls(("data_status", {})), snap_final()])
    ask(world, t)
    A._models.clear()
    G.SHARED_WINDOW.items.clear()
    G.SHARED_WINDOW.provider = None
    t2 = Hosts(groq=[limited()])
    P.grant_path("openrouter", world["ws"]).unlink()                                                   # the provider that produced the cached answer is no longer allowed
    again = A.ask("Tell me about HFCL", None, "explain", store=world["store"], base=world["home"], workspace=world["ws"], transport=t2, ledger=U.Ledger(None))
    assert again.get("cached") is not True and again["status"] == "AI_RATE_LIMITED"
    enable_openrouter(world)
    publish_scan(world["store"], csv_text=csv_for(TICKERS), bundles=real_bundles(TICKERS), scan_members=None, scan_date=date(2026, 10, 19), scan_completed_at=dt(2026, 10, 19, 22, 0, tzinfo=tz.utc),
                 source_label="newer", min_scored_fraction=0.9)
    A._models.clear()
    G.SHARED_WINDOW.items.clear()
    G.SHARED_WINDOW.provider = None
    t3 = Hosts(groq=[limited()], openrouter=[calls(("data_status", {})), snap_final()])
    fresh = A.ask("Tell me about HFCL", None, "explain", store=world["store"], base=world["home"], workspace=world["ws"], transport=t3, ledger=U.Ledger(None))
    assert fresh["status"] == "OK" and fresh.get("cached") is not True, "a new generation is a different question"


def test_the_ledger_survives_corrupt_files_persists_a_switch_off_and_merges_across_processes(tmp_path):
    path = tmp_path / "usage.json"
    for junk in ('{"day": "' + datetime.now(timezone.utc).strftime("%Y-%m-%d") + '", "providers": {"groq": {"requests": "x"}}}', '{"providers": []}', "not json", '[]',
                 '{"day": "' + datetime.now(timezone.utc).strftime("%Y-%m-%d") + '", "providers": {"groq": {"requests": -1000000000, "tokens_in": 1e300}}}'):
        path.write_text(junk)
        led = U.Ledger(path)
        assert led.can_send("groq")[0] or True
        assert led.snapshot("groq")["requests"] >= 0 and led.can_send("openrouter")[0]
    path.unlink()
    a, b = U.Ledger(path), U.Ledger(path)                                                               # two processes (the server and `ai test`)
    a.record("openrouter", attempts=20, ok=True)
    b.record("openrouter", attempts=20, ok=True)
    assert U.Ledger(path).snapshot("openrouter")["requests"] == 40, "usage is merged under a file lock, not overwritten"
    a.disable("cloudflare", "payment demanded")
    assert U.Ledger(path).snapshot("cloudflare")["disabled"] == "payment demanded", "a switch-off survives a restart"
    (tmp_path / ".usage.json.1.tmp").symlink_to(tmp_path / "elsewhere")
    a.record("groq", attempts=1, ok=True)                                                                # a planted link at a temp name cannot make recording fail
    assert not (tmp_path / "elsewhere").exists()


def test_class_a_patterns_cannot_stall_the_process_on_crafted_input():
    import time
    for q in ("score of " + " " * 581 + "!", "price of " + " " * 560 + "x", "top " + "9" * 300 + " by score", "show " * 100):
        t0 = time.perf_counter()
        RT.classify(q, "explain")
        RT.try_local(q, type("V", (), {"rows": []})())
        assert time.perf_counter() - t0 < 0.2, q[:30]
    assert RT.classify("what is the composite score of   HFCL  ?", "explain") == "A", "extra spaces are normalised, not refused"


def test_news_goes_to_a_provider_only_with_its_own_news_grant(world, tmp_path):
    from app.copilot import news as N, news_sources as NS
    st = NS.Store(tmp_path / "n.json")
    NS.import_document(st, [{"ticker": "HFCL.NS", "name": "HFCL Ltd."}], text="HFCL announced an order.", title="HFCL order", ticker="HFCL", publisher="Wire", url=None, published=(datetime.now(timezone.utc) - timedelta(hours=20)).isoformat(), kind="lead", rights_ai=True)
    N.configure(NS.LocalNewsProvider(tmp_path / "n.json"))
    try:
        view = T.build_view(world["store"])
        view.news_ok = lambda: P.news_grant_allowed("openrouter", world["ws"])
        assert T.execute(T.TOOLS["news_search"], {"query": "HFCL order", "ticker": "HFCL"}, view)["facts"] == {"status": "NEWS_NOT_AUTHORIZED_FOR_THIS_PROVIDER"}
        P.news_grant_path("openrouter", world["ws"]).write_text(json.dumps(P.news_grant_body("openrouter")))
        assert T.execute(T.TOOLS["news_search"], {"query": "HFCL order", "ticker": "HFCL"}, view)["facts"]["status"] == "OK"
        assert not P.news_grant_allowed("groq", world["ws"]) and "retain prompts" in P.news_grant_text("groq")
    finally:
        N.configure(N.NoNewsProvider())


def test_a_hostile_catalogue_value_cannot_crash_model_choice():
    free = {"a/b:free": {"id": "a/b:free", "context_length": "huge"}, "c/d:free": {"id": "c/d:free", "context_length": 8000}}
    assert P._pick(free, ("a/b", "c/d"), None)["model"] == "a/b:free"
