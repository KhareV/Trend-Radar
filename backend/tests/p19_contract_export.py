"""Writes docs/phase-reports/P19-evidence/frontend-contract.json from the live Pydantic models (the schema cannot drift from the code).

Run:  cd backend && .venv312/bin/python -I -m tests.p19_contract_export        (PYTHONPATH=.)
Every example below is validated against its model before it is written.
"""
from __future__ import annotations

import json
from pathlib import Path

from app.ai import contracts as C

OUT = Path(__file__).resolve().parents[2] / "docs/phase-reports/P19-evidence/frontend-contract.json"
T = "2026-11-01T12:30:00Z"
RUN = "run_example"
DIGEST = "a" * 64
RIGHTS = {"display": "ALLOWED", "basis": "SYNTHETIC_FIXTURE_ONLY", "checked_at": T, "processing": "LOCAL_DETERMINISTIC"}
PINS = {"state": "PINNED", "scan_run_id": RUN, "manifest_sha256": DIGEST, "published_at": T, "as_of_session_date": "2026-10-30", "method_version": "legacy_v1", "context_cutoff": T}
STEP_COMMON = {"eligibility": {"state": "ELIGIBLE", "reason_code": None}, "right_requirements": [{"operation": "display", "asset_field": "metadata", "applies": "EACH_USE"}],
               "limits": {"max_results": 10, "timeout_ms": 5000}}
SCREEN = {"version": "P08_AST_V1", "root": {"kind": "predicate", "field": "composite_score", "op": "gte", "value": 50, "unit": "legacy_v1 weighted score"},
          "sort": [{"field": "composite_score", "direction": "desc"}], "columns": ["ticker", "sector", "composite_score"], "limit": 10, "rank_scope": "UNIVERSE"}

examples = {
    "plan_request": {"question": "Which names have a strong legacy score and what do the filings say?", "mode": "DISCOVER", "as_of": T,
                      "additional_context": {"horizon": "MEDIUM", "sectors": ["Technology"], "excluded_industries": [], "source_priorities": ["CORPORATE_FILING"], "risk_emphasis": "BALANCED",
                                             "securities": [], "cutoff": None, "notes": None},
                      "selected_universe": None, "consent_flags": {"ai_processing": True, "workspace_alerts": False, "retain_session": True}},
    "plan_response": {"schema_version": "P19_V1", "session_id": "ses_" + "1" * 32, "plan_id": "pln_" + "2" * 32, "plan_hash": DIGEST, "created_at": T, "expires_at": "2026-11-01T13:00:00Z",
                       "retain_session": True, "ai_mode": "MOCK", "ai_consented": True,
                       "plan": {"plan_version": "P19_PLANNER_RULES_V1", "mode": "DISCOVER", "intent": "SCREEN_AND_EXAMINE",
                                "steps": [{"step_id": "s1", "tool": "search_screen_ast", "reason": "Screen the pinned generation with a typed P08 rule.", **STEP_COMMON,
                                           "args": {"scan_run_id": RUN, "manifest_sha256": DIGEST, "screen": SCREEN, "max_results": 10}}],
                                "available_capabilities": [{"tool_id": "search_screen_ast", "available": True, "reason_code": None}, {"tool_id": "get_watchlist_alerts", "available": False, "reason_code": "PHASE_NOT_ACCEPTED"}],
                                "assumptions": ["Read-only: no score, watchlist, rule or alert is changed and nothing is sent."],
                                "identities": [], "unresolved_references": [], "max_tool_calls": 12},
                       "pins": PINS, "notes_received": False, "versions": {"prompt": C.PROMPT_VERSION, "policy": C.POLICY_VERSION, "planner": C.PLANNER_VERSION, "renderer": C.RENDERER_VERSION, "budget": C.BUDGET_VERSION},
                       "disclosures": list(C.DISCLOSURES)},
    "answer_request": {"session_id": "ses_" + "1" * 32, "plan_id": "pln_" + "2" * 32},
    "answer_response": {"schema_version": "P19_V1", "session_id": "ses_" + "1" * 32, "plan_id": "pln_" + "2" * 32, "plan_hash": DIGEST, "state": "ANSWERED", "generated_at": T, "context_cutoff": T, "pins": PINS,
                         "ai": {"mode": "MOCK", "consented": True, "fallback": None, "provider_id": "mock_deterministic", "model_version": "mock-deterministic-1"},
                         "answer": {"claims": [{"claim_id": "clm_" + "3" * 16, "claim_type": "QUANT_MEASUREMENT", "side": "SUPPORTING",
                                                "text": "NSE:AAA: composite_score is 60 (legacy_v1 weighted score) in generation run_example, session 2026-10-30.",
                                                "source_refs": [{"evidence_id": "ev_" + "4" * 24, "tool": "search_screen_ast", "kind": "QUANT_METRIC", "record_id": "NSE:AAA", "source_id": None, "document_id": None,
                                                                 "document_revision": None, "document_hash": None, "span": None, "scan_run_id": RUN, "manifest_sha256": DIGEST, "quote": None, "quote_flags": [],
                                                                 "published_at": T, "available_at": T}],
                                                "known_at": T, "document_vintage": [{"kind": "GENERATION", "ref_id": RUN, "revision": None, "content_hash": DIGEST, "published_at": T, "available_at": T, "method_version": "legacy_v1"}],
                                                "identity": {"issuer_id": "iss_a", "instrument_id": "ins_iss_a", "listing_id": "NSE:AAA"}, "scope": {"kind": "LISTING", "consolidation": None, "basis": "legacy_v1", "note": None},
                                                "numeric": {"value": "60", "unit": "legacy_v1 weighted score", "period_start": None, "period_end": None, "period_type": None, "as_of_session_date": "2026-10-30"},
                                                "limitations": ["A measurement of a published synthetic fixture; not a forecast."], "rights": RIGHTS, "template_id": None}],
                                    "coverage": [{"tool": "search_screen_ast", "step_id": "s1", "state": "AVAILABLE", "reason_code": None, "visible": 1, "withheld": 0, "truncated": False, "stale": False}],
                                    "contradictions": [], "model_version": "mock-deterministic-1"},
                         "unavailable": [{"tool": "get_watchlist_alerts", "step_id": None, "reason_code": "PHASE_NOT_ACCEPTED", "message": "This optional capability is not enabled."}],
                         "disclosures": list(C.DISCLOSURES), "usage_id": "use_" + "5" * 24,
                         "versions": {"prompt": C.PROMPT_VERSION, "policy": C.POLICY_VERSION, "planner": C.PLANNER_VERSION, "renderer": C.RENDERER_VERSION, "budget": C.BUDGET_VERSION},
                         "cited_evidence": 1, "final_authorization": "PASSED"},
    "error_disabled": {"detail": {"schema_version": "P19_V1", "code": "ASSISTANT_DISABLED"}},
    "error_secret": {"detail": {"schema_version": "P19_V1", "code": "SECRET_DETECTED"}},
    "delete_response": {"schema_version": "P19_V1", "deleted": True, "spend_counters_reset": False},
}
MODELS = {"plan_request": C.ResearchRequest, "plan_response": C.PlanResponse, "answer_request": C.AnswerRequest, "answer_response": C.AnswerResponse, "error_disabled": C.AssistantError,
          "error_secret": C.AssistantError, "delete_response": C.DeleteResponse}


def build() -> dict:
    for name, model in MODELS.items():
        model.model_validate(examples[name])
    return {
        "schema_version": C.API,
        "phase": "P19", "status": "CONTRACT_HANDOFF_FOR_FRONTEND",
        "base_path": "/api/v2/assistant",
        "gate": {"default": "OFF", "enabled_only_when": ["AI_ENABLED=true", "TR_ASSISTANT_FIXTURE_MODE=1"],
                 "when_off": "EVERY route (including GET /capabilities) answers 403 {detail:{schema_version:'P19_V1',code:'ASSISTANT_DISABLED'}} with Cache-Control: no-store BEFORE the body is read or validated. Render the disabled/no-AI UI state; the deterministic workstation is unaffected.",
                 "provider_selection": "TR_ASSISTANT_PROVIDER=MOCK|NO_AI (default MOCK). Any other value, a provider key or a client flag never activates anything; external adapters are unconditionally DISABLED_UNCONFIGURED.",
                 "optional_capabilities": "TR_ASSISTANT_OPTIONAL=comma list of P13,P14,P16,P17 (default none). Missing optional tools are typed UNAVAILABLE, never errors; Monitor mode is unavailable without P14.",
                 "workspace_binding": "TR_ASSISTANT_FIXTURE_WORKSPACE (server side only; the client can never send a workspace id or key)."},
        "endpoints": [
            {"method": "GET", "path": "/capabilities", "response": "CapabilitiesResponse", "errors": [403]},
            {"method": "POST", "path": "/plan", "request": "ResearchRequest", "response": "PlanResponse", "content_type": "application/json", "errors": [403, 411, 413, 415, 422, 429, 503],
             "note": "Compiles and pins a read-only plan server side. The plan is inspectable; it cannot be edited. Notes are discarded; plaintext is never stored or echoed."},
            {"method": "POST", "path": "/answer", "request": "AnswerRequest", "response": "AnswerResponse", "content_type": "application/json", "errors": [403, 404, 409, 410, 411, 413, 415, 422, 429, 503],
             "note": "Executes ONLY the pinned plan referenced by the opaque ids. Budget/provider failures degrade to a deterministic evidence-only answer (ai.fallback) with HTTP 200."},
            {"method": "GET", "path": "/usage", "response": "UsageResponse", "errors": [403]},
            {"method": "DELETE", "path": "/sessions/{session_id}", "response": "DeleteResponse", "errors": [403, 422],
             "note": "Deletes the compiled plan. Spend and rate counters are NOT reset."},
            {"method": "GET", "path": "/sessions/{session_id}/citations/{evidence_id}", "response": "CitationResponse", "errors": [403, 404, 410, 422],
             "note": "Re-reads one cited item with a fresh rights check; 404 CITATION_NOT_FOUND also when it is no longer authorized."},
        ],
        "enums": {"mode": ["DISCOVER", "INVESTIGATE", "EXPLAIN", "MONITOR"], "claim_type": ["VERIFIED_SOURCE", "UNVERIFIED_REPORT", "MODEL_INFERENCE", "QUANT_MEASUREMENT", "RESEARCH_HYPOTHESIS"],
                  "side": ["SUPPORTING", "CONTRADICTING", "CONTEXT"], "coverage_state": list(C.CoverageState.__args__), "error_code": list(C.ErrorCode.__args__),
                  "answer_state": ["ANSWERED", "PARTIAL", "WITHHELD", "NO_EVIDENCE"], "final_authorization": ["PASSED", "REDUCED", "WITHHELD"],
                  "ai_fallback": list(C.AiStatus.model_fields["fallback"].annotation.__args__[0].__args__), "tools": list(C.ToolId.__args__)},
        "ui_rules": [
            "Render claim.text, source_refs[].quote and every string as PLAIN TEXT (never HTML/Markdown): quotes are untrusted source data and may contain instruction-like text (quote_flags).",
            "Show claim_type as a visible label; never merge facts (VERIFIED_SOURCE/UNVERIFIED_REPORT/QUANT_MEASUREMENT) with interpretation (MODEL_INFERENCE/RESEARCH_HYPOTHESIS).",
            "Show contradictions and coverage (including UNAVAILABLE/RIGHTS_WITHHELD/STALE) next to claims; an empty claims list with NO_EVIDENCE/WITHHELD is a valid state.",
            "Never ask for or send credentials, workspace keys, prompts or arbitrary steps; the request has no such field and unknown fields are rejected (422 INVALID_REQUEST).",
            "422 SECRET_DETECTED / PERSONAL_DATA_DETECTED: clear the offending field; the server never echoes it.",
            "Datetimes in requests MUST carry an explicit offset (Z or +hh:mm); naive strings and numeric timestamps are rejected.",
        ],
        "schemas": {name: getattr(C, name).model_json_schema(ref_template="#/schemas/{model}") for name in
                    ("ResearchRequest", "PlanResponse", "AnswerRequest", "AnswerResponse", "CapabilitiesResponse", "UsageResponse", "DeleteResponse", "CitationResponse", "AssistantError")},
        "examples": examples,
    }


if __name__ == "__main__":
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(build(), indent=1, sort_keys=True) + "\n")
    print("wrote", OUT, OUT.stat().st_size, "bytes")
