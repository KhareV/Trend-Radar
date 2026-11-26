"""ZERO_COST_POLICY: nothing that can cost money is ever called. Enforced in code, per provider and per model, BEFORE a request is built; a provider's marketing text is not evidence.

Fail closed: a model is usable only when this module can positively establish it is free for the owner's account (provider-reported zero pricing, or an owner attestation that the account has no billing
PLUS a model that is not on the provider's published paid-only list). A 402 / billing demand switches the provider off for the day; nothing is retried, upgraded or routed around."""
from __future__ import annotations

import re
from datetime import date
from typing import Iterable

from app.copilot.groq_client import ZeroCostBlocked

# Published by Cloudflare (developers.cloudflare.com/workers-ai/platform/pricing, checked 10 Nov 2026): these need Workers Paid or prepaid credits, so they are never used.
CLOUDFLARE_PAID_ONLY = ("@cf/moonshotai/kimi-k2.6", "@cf/moonshotai/kimi-k2.7-code", "@cf/zai-org/glm-5.2", "@cf/zai-org/glm-5.3", "@cf/zai-org/glm-5.3-flash",
                        "@cf/deepseek-ai/deepseek-v4-flash-0731", "@cf/deepseek-ai/deepseek-v4.1-flash-1017", "@cf/deepseek-ai/deepseek-v4-pro-0813")
CLOUDFLARE_DEPRECATIONS = {"@cf/nvidia/nemotron-3-120b-a12b": date(2026, 11, 20)}               # planned deprecation announced by Cloudflare; never built on
OPENROUTER_FORBIDDEN_ROUTERS = ("openrouter/auto", "openrouter/free", "openrouter/bodybuilder")  # routers can choose a paid model
FORBIDDEN_BODY_KEYS = ("models", "provider", "route", "transforms", "plugins", "fallbacks")      # routing / fallback / plugin options that could change which (priced) model answers


def today() -> date:
    return date.today()


_OR_ID = re.compile(r"[a-z0-9][a-z0-9._\-]*/[a-z0-9][a-z0-9._\-]*:free")                  # exactly one ':free' suffix: no ':online', ':nitro' or other variants that add fees or change routing
_CF_ID = re.compile(r"@cf/[a-z0-9][a-z0-9_.\-]*/[a-z0-9][a-z0-9_.\-]*")                    # lower-case, two path segments, no ':' '@' suffix, no '.' segments, no trailing slash
CLOUDFLARE_ALLOWED = ("@cf/openai/gpt-oss-120b", "@cf/openai/gpt-oss-20b", "@cf/zai-org/glm-4.7-flash")   # an allow-list: a model outside it is never used, whatever the owner configured


def _zero(v) -> bool:
    if isinstance(v, bool):
        return False
    if isinstance(v, (int, float)):
        return v == 0
    return isinstance(v, str) and v.strip() in ("0", "0.0", "0.00", "0.000000", "0.0000000000")


def openrouter_free(meta: dict | None) -> tuple[bool, str]:
    """A model qualifies only if the provider's own catalogue says prompt AND completion are priced zero and it supports tools; the id must also be a :free variant."""
    if not isinstance(meta, dict):
        return False, "not in the provider's catalogue"
    mid = meta.get("id", "")
    if not isinstance(mid, str) or not _OR_ID.fullmatch(mid) or mid in OPENROUTER_FORBIDDEN_ROUTERS or mid.startswith("openrouter/"):
        return False, "not a plain :free model variant"
    pricing = meta.get("pricing")
    if not isinstance(pricing, dict) or not _zero(pricing.get("prompt")) or not _zero(pricing.get("completion")):
        return False, "the catalogue does not show zero prompt and completion pricing"
    if not all(_zero(v) for v in pricing.values()):                                    # EVERY priced component must be zero (cache reads, audio, images, requests, web search, reasoning...)
        return False, "the catalogue shows a non-zero price for another billable component"
    params = meta.get("supported_parameters")
    if not isinstance(params, list) or "tools" not in params:
        return False, "the model does not support tool calling"
    return True, "free variant with zero pricing and tool support"


def cloudflare_ok(model: str, attested: bool) -> tuple[bool, str]:
    if not attested:
        return False, "the owner has not attested that the Cloudflare account has no billing"
    if not isinstance(model, str) or model != model.lower() or not _CF_ID.fullmatch(model):
        return False, "not a canonical Workers AI model id"
    if model not in CLOUDFLARE_ALLOWED:
        return False, "not on the verified free-model allow-list"
    if model in CLOUDFLARE_PAID_ONLY:
        return False, "listed by Cloudflare as requiring paid billing"
    dep = CLOUDFLARE_DEPRECATIONS.get(model)
    if dep is not None and today() >= dep:
        return False, f"deprecated by Cloudflare on {dep.isoformat()}"
    return True, "not on Cloudflare's paid-only list; free quota is 10,000 Neurons a day and requests fail (are not billed) beyond it"


def guard_for(provider: str, *, free_models: Iterable[str] = (), attested: bool = False):
    """The model_guard installed on a client: raises ZeroCostBlocked before any request for a model that is not positively free."""
    free = free_models if hasattr(free_models, "__contains__") else set(free_models)           # a LIVE view when one is given: the set fills in once the catalogue is read

    def guard(model: str) -> None:
        if provider == "openrouter":
            if model not in free:
                raise ZeroCostBlocked(f"{model} was not verified as a free OpenRouter model")
        elif provider == "cloudflare":
            ok, why = cloudflare_ok(model, attested)
            if not ok:
                raise ZeroCostBlocked(f"{model}: {why}")
        elif provider == "groq":
            from app.copilot.groq_client import DEPRECATED
            if model in DEPRECATED:
                raise ZeroCostBlocked(f"{model} was shut down by Groq")
        else:
            raise ZeroCostBlocked(f"{provider} is not an approved automatic provider")
    return guard


def check_body(body: dict) -> None:
    bad = [k for k in FORBIDDEN_BODY_KEYS if k in body]
    if bad:
        raise ZeroCostBlocked(f"request options that could route to a priced model are not allowed: {bad}")
