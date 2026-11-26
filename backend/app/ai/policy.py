"""Trusted P19 policy: the feature gate, accepted-phase registry, optional-capability gates, tool policies and the (closed) activation contract.

Nothing here reads a provider credential. A provider key being present in the environment is never consulted, so it cannot authorise
anything; an unknown/external ``TR_ASSISTANT_PROVIDER`` value degrades to NO_AI.
"""
from __future__ import annotations

import os
import re
from datetime import datetime, timezone

from app.ai.contracts import (BASE_TOOLS, OPTIONAL_TOOLS, POLICY_VERSION, ActivationStatus, ToolBudget, ToolPolicy)

# Accepted prerequisite phases (owner-accepted for technical/synthetic-fixture scope). Tests replace entries to prove each gate.
MANDATORY_PHASES: tuple[str, ...] = ("P08", "P09", "P11", "P12")
ACCEPTED_PHASES: dict[str, str] = {
    "P08": "docs/phase-reports/P08.md", "P09": "docs/phase-reports/P09.md", "P11": "docs/phase-reports/P11.md", "P12": "docs/phase-reports/P12.md",
    "P13": "docs/phase-reports/P13.md", "P14": "docs/phase-reports/P14.md", "P16": "docs/phase-reports/P16.md", "P17": "docs/phase-reports/P17.md",
}
OPTIONAL_PHASES = ("P13", "P14", "P16", "P17")

REQUIRED_FOR_ACTIVATION = (
    "signed owner deployment approval (verified signature, not a flag)",
    "per-source THIRD_PARTY_AI processing rights recorded in the P01 rights registry",
    "credentials reference resolved from a secret manager (never an environment key)",
    "privacy assessment and permitted jurisdiction",
    "approved spend budget with a visible off-switch",
    "provider API contract and privacy review",
)

_TRUE = {"1", "true", "yes"}


def now() -> datetime:
    """The trusted server clock. Budgets, TTLs and rate limits use this and never a request-supplied instant."""
    return datetime.now(timezone.utc)


def ai_enabled() -> bool:
    return os.getenv("AI_ENABLED", "false").strip().lower() in _TRUE


def fixture_mode() -> bool:
    return os.getenv("TR_ASSISTANT_FIXTURE_MODE") == "1"


def feature_enabled() -> bool:
    """Both the explicit AI switch and the explicit fixture mode are required; either alone is off."""
    return ai_enabled() and fixture_mode()


def requested_provider() -> str:
    return os.getenv("TR_ASSISTANT_PROVIDER", "MOCK").strip().upper() or "MOCK"


def provider_mode() -> str:
    """MOCK or NO_AI only. Anything else (including an external provider name) is NO_AI: external adapters are closed."""
    return "MOCK" if requested_provider() == "MOCK" else "NO_AI"


def requested_provider_ignored() -> bool:
    return requested_provider() not in ("MOCK", "NO_AI")


def optional_enabled() -> set[str]:
    raw = os.getenv("TR_ASSISTANT_OPTIONAL", "")
    return {p for p in (x.strip().upper() for x in raw.split(",")) if p in OPTIONAL_PHASES}


_KEY = re.compile(r"^[A-Za-z0-9_-]{32,128}$")


def fixture_workspace() -> str | None:
    """The server-bound disposable single-user workspace (P14 capability key). NOT authentication; the client can never supply it."""
    raw = os.getenv("TR_ASSISTANT_FIXTURE_WORKSPACE")
    return raw if raw and _KEY.fullmatch(raw) and len(set(raw)) >= 12 else None


def prerequisites_accepted() -> bool:
    return all(phase in ACCEPTED_PHASES for phase in MANDATORY_PHASES)


# Per-tool ceilings cover one planned retrieval and one mandatory fresh authorization pass.
# Both passes also share the tighter global twelve-call request ceiling.
_BUDGETS = {
    "search_screen_ast": ToolBudget(max_calls_per_request=2, max_results=10, timeout_ms=5000),
    "get_stock_evidence": ToolBudget(max_calls_per_request=2, max_results=5, timeout_ms=5000),
    "get_issuer_financials": ToolBudget(max_calls_per_request=6, max_results=25, timeout_ms=5000),
    "get_event_evidence": ToolBudget(max_calls_per_request=6, max_results=25, timeout_ms=5000),
    "get_public_sources": ToolBudget(max_calls_per_request=6, max_results=10, timeout_ms=5000),
    "get_coverage": ToolBudget(max_calls_per_request=2, max_results=20, timeout_ms=5000),
    "get_relationships": ToolBudget(max_calls_per_request=4, max_results=50, timeout_ms=5000),
    "get_watchlist_alerts": ToolBudget(max_calls_per_request=2, max_results=50, timeout_ms=5000),
    "run_existing_research": ToolBudget(max_calls_per_request=2, max_results=1, timeout_ms=30000),
    "read_event_studies": ToolBudget(max_calls_per_request=2, max_results=1, timeout_ms=45000),
}
_PHASE = {"search_screen_ast": "P08", "get_stock_evidence": "P09", "get_issuer_financials": "P12", "get_event_evidence": "P12", "get_public_sources": "P11", "get_coverage": "P09",
          **OPTIONAL_TOOLS}
_RIGHTS = {
    "search_screen_ast": ["internal_calculation", "display"], "get_stock_evidence": ["internal_calculation", "display"],
    "get_issuer_financials": ["retain", "display", "derived_data", "internal_calculation"], "get_event_evidence": ["retain", "display", "derived_data"],
    "get_public_sources": ["retain", "display"], "get_coverage": ["display"],
    "get_relationships": ["historical_research", "retain", "display"], "get_watchlist_alerts": ["retain", "display", "derived_data"],
    "run_existing_research": ["historical_research", "display"], "read_event_studies": ["historical_research", "display", "derived_data"],
}


def tool_policy(tool_id: str) -> ToolPolicy:
    return ToolPolicy(tool_id=tool_id, read_only=True, required_phase=_PHASE[tool_id], optional=tool_id in OPTIONAL_TOOLS, rights_scope=list(_RIGHTS[tool_id]),
                      tenant_scope="SERVER_BOUND_FIXTURE_WORKSPACE" if tool_id == "get_watchlist_alerts" else "GLOBAL_SYNTHETIC_FIXTURE", budget=_BUDGETS[tool_id])


ALL_TOOLS: tuple[str, ...] = BASE_TOOLS + tuple(OPTIONAL_TOOLS)


def tool_state(tool_id: str) -> tuple[bool, str]:
    """(available, state). Phase acceptance and the independent optional gate are both required; underlying store probes live in tools.py."""
    if tool_id not in ALL_TOOLS:
        return False, "CAPABILITY_DISABLED"
    phase = _PHASE[tool_id]
    if not prerequisites_accepted() or phase not in ACCEPTED_PHASES:
        return False, "PHASE_NOT_ACCEPTED"
    if tool_id in OPTIONAL_TOOLS and phase not in optional_enabled():
        return False, "CAPABILITY_DISABLED"
    if tool_id == "get_watchlist_alerts" and fixture_workspace() is None:
        return False, "FIXTURE_WORKSPACE_UNCONFIGURED"
    return True, "AVAILABLE"


def mode_state(mode: str) -> tuple[bool, str | None]:
    if not prerequisites_accepted():
        return False, "PREREQUISITES_NOT_ACCEPTED"
    if mode == "MONITOR":
        ok, state = tool_state("get_watchlist_alerts")
        return (True, None) if ok else (False, state)         # Monitor without P14 is disabled; it is never silently downgraded to another mode
    return True, None


def evaluate_activation(approval: object | None = None) -> ActivationStatus:
    """The future external-provider activation contract. In P19 it is ALWAYS blocked: there is no signature verifier, no credential
    reference resolver and no adapter, so no environment variable, client flag or well-formed-looking approval object can open it."""
    return ActivationStatus(state="BLOCKED", reason_code="EXTERNAL_PROVIDERS_CLOSED_IN_P19", required_for_future_activation=list(REQUIRED_FOR_ACTIVATION),
                            bypassable_by_environment_or_client=False)


__all__ = ["POLICY_VERSION"]


def session_scope() -> dict:
    """Trusted fixture consent scope; never contains a raw workspace capability."""
    import hashlib
    return {"workspace_hash": hashlib.sha256((fixture_workspace() or "").encode()).hexdigest(), "optional": sorted(optional_enabled()), "accepted": sorted(ACCEPTED_PHASES)}
