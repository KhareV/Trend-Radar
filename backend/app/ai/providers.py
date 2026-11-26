"""Provider boundary: the deterministic mock, the no-AI mode and UNCONDITIONALLY DISABLED stubs for every external provider.

* No SDK, HTTP client, socket or credential lookup exists in this module (a source-level test enforces it).
* ``ModelProvider.complete`` receives a ``ModelInput`` (identifiers and kinds, never a tool, URL, key or free instruction) and returns a plain mapping that the
  service validates against ``ModelSelection`` (extra fields forbidden): a provider cannot return a sentence, a source, a right or a permission.
* A provider key in the environment is never read; selecting an external provider name only yields NO_AI.
"""
from __future__ import annotations

import json
from concurrent.futures import TimeoutError as FutureTimeout
from app.ai.workers import PROVIDER_WORKERS, WorkerCapacity
from dataclasses import dataclass
from typing import Any, Callable, Protocol

from app.ai import budget
from app.ai.contracts import ModelInput


class ProviderError(Exception):
    code = "PROVIDER_ERROR"


class ProviderRateLimited(ProviderError):
    code = "PROVIDER_RATE_LIMITED"


class ProviderTimeout(ProviderError):
    code = "PROVIDER_TIMEOUT"


class ProviderDisabled(ProviderError):
    code = "PROVIDER_DISABLED"


@dataclass(frozen=True)
class ProviderResult:
    output: Any
    input_tokens: int
    output_tokens: int


class ModelProvider(Protocol):
    provider_id: str
    locality: str                      # LOCAL_DETERMINISTIC | LOCAL_SIMULATED (in-process only in this phase)
    model_version: str
    price_in_per_1k: int               # SYNTHETIC micro-units; the deterministic mock is free

    price_out_per_1k: int

    def complete(self, model_input: ModelInput) -> ProviderResult: ...


class MockProvider:
    """A pure function of the offered evidence views: no randomness, no clock, no I/O. It "decides" like a conservative analyst would: list every offered item in the
    order given, add a contradiction note per subject that has both sides, a co-occurrence note per subject with an event and a quantitative observation, a coverage
    note, hypothesis channels and (Monitor) a draft note."""
    provider_id = "mock_deterministic"
    locality = "LOCAL_DETERMINISTIC"
    model_version = "mock-deterministic-1"
    price_in_per_1k = 0
    price_out_per_1k = 0

    def complete(self, model_input: ModelInput) -> ProviderResult:
        views = model_input.evidence
        templates: list[dict] = []
        by_subject: dict[str, list] = {}
        for view in views:
            by_subject.setdefault(view.subject or "", []).append(view)
        for subject in sorted(by_subject):
            group = by_subject[subject]
            contra = [v for v in group if v.side == "CONTRADICTING"][:2]
            other = [v for v in group if v.side != "CONTRADICTING"][:2]
            if contra and other:
                templates.append({"template_id": "CONTRADICTION_NOTE", "claim_type": "MODEL_INFERENCE", "evidence_ids": [v.evidence_id for v in contra + other]})
            events = [v for v in group if v.role == "EVENT"][:1]
            quant = [v for v in group if v.kind == "QUANT_METRIC"][:1]
            if events and quant:
                templates.append({"template_id": "COOCCURRENCE_NOTE", "claim_type": "MODEL_INFERENCE", "evidence_ids": [events[0].evidence_id, quant[0].evidence_id]})
        for view in [v for v in views if v.role == "SECTOR_HYPOTHESIS"][:2]:
            templates.append({"template_id": "HYPOTHESIS_CHANNEL", "claim_type": "RESEARCH_HYPOTHESIS", "evidence_ids": [view.evidence_id]})
        if model_input.mode == "MONITOR":
            for view in [v for v in views if v.role == "COMPOSITE"][:2]:
                templates.append({"template_id": "MONITOR_DRAFT", "claim_type": "RESEARCH_HYPOTHESIS", "evidence_ids": [view.evidence_id]})
        coverage = [v for v in views if v.role == "COVERAGE"]
        if coverage and model_input.coverage_incomplete:
            templates.append({"template_id": "COVERAGE_GAP_NOTE", "claim_type": "MODEL_INFERENCE", "evidence_ids": [coverage[0].evidence_id]})
        templates = templates[: max(0, model_input.max_claims // 3)]
        selections = [{"evidence_id": v.evidence_id, "claim_type": v.allowed_types[0]} for v in views[: max(0, model_input.max_claims - len(templates))]]
        output = {"selections": selections, "templates": templates}
        return ProviderResult(output, budget.estimate_tokens(model_input.model_dump_json()), budget.estimate_tokens(json.dumps(output)))


class DisabledExternalProvider:
    """Every external adapter is this class: it holds no configuration, reads no environment, imports no client and cannot be enabled by any flag."""
    locality = "NONE"
    model_version = None

    def __init__(self, name: str):
        self.provider_id = name

    def configured(self) -> bool:
        return False

    def complete(self, model_input: ModelInput) -> ProviderResult:
        raise ProviderDisabled()


EXTERNAL_ADAPTERS: dict[str, DisabledExternalProvider] = {name: DisabledExternalProvider(name) for name in ("openai", "anthropic", "azure_openai", "google", "generic_http")}


def default_factory(mode: str) -> ModelProvider | None:
    """The only provider ever constructed in production code is the deterministic mock; NO_AI has none. Tests may replace this module attribute."""
    return MockProvider() if mode == "MOCK" else None


factory: Callable[[str], ModelProvider | None] = default_factory


def call_with_timeout(provider: ModelProvider, model_input: ModelInput, timeout_ms: int) -> ProviderResult:
    """One attempt, no automatic retry. A call that outlives its timeout is abandoned; the caller charges its whole reservation."""
    try:
        future = PROVIDER_WORKERS.submit(provider.complete, model_input)
    except WorkerCapacity as exc:
        raise ProviderRateLimited() from exc
    try:
        return future.result(timeout=timeout_ms / 1000)
    except FutureTimeout as exc:
        future.cancel()
        raise ProviderTimeout() from exc
