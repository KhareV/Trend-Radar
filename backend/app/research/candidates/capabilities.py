"""P18 feature-capability boundary. The CORE non-event pipeline needs P16 only and must run when P17, P19 and every contextual dataset are unavailable; it imports nothing from the event
study, AI or relationship packages. Optional capabilities hard-fail closed:

* EVENT_CONDITIONED         needs P17 OWNER_ACCEPTED (read from the repository's phase register, never assumed) AND an independent rights/data gate.
* RELATIONSHIP_CONDITIONED  needs P13 and P17 OWNER_ACCEPTED, the same independent gate AND a point-in-time relationship archive kind (none exists), so it is closed.

The independent gate is closed for every real or licensed dataset (no real-data authorisation exists). It opens only for a SYNTHETIC_ONLY archive and only when the operator sets
``TR_P18_OPTIONAL_FIXTURE_MODE=1``; results are then labelled SYNTHETIC_EXAMPLE. Nothing here calls an LLM, a news source or a third-party model API.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

ROW = re.compile(r"^\|\s*(P\d{2})\s*\|(.*)\|\s*$", re.M)
ACCEPTED = re.compile(r"^OWNER_ACCEPTED(?:\s*\([^)]*\))?(?:\s*[;,].*)?\s*$")
# Any retraction wording ANYWHERE in the status cell (parenthetical or trailing text) or the owner cell withdraws the acceptance; the owner cell may legitimately say "NO for public/production release".
STATUS_NEGATIVE = re.compile(r"\b(revoked|withdrawn|rescinded|suspended|pending|superseded|invalidated|reverted|retracted|not|no|never|later|re-?review)\b", re.I)
OWNER_NEGATIVE = re.compile(r"\b(revoked|withdrawn|rescinded|suspended|pending|superseded|invalidated|reverted|retracted|but)\b", re.I)
OWNER_YES = re.compile(r"^YES(?:[\s;,.]|$)")


def _register_path() -> Path:
    default = Path(__file__).resolve().parents[4] / "docs" / "IMPLEMENTATION_PROGRESS.md"
    override = os.getenv("TR_P18_PROGRESS_REGISTER")
    # a different register is honoured only in an explicit fixture/test mode; a deployment cannot be pointed at a forged file by environment alone
    return Path(override) if override and (os.getenv("TR_P18_OPTIONAL_FIXTURE_MODE") == "1" or os.getenv("TR_CANDIDATE_MODELS_FIXTURE_MODE") == "1" or os.getenv("PYTEST_CURRENT_TEST")) else default


def _strip_non_table_regions(text: str) -> str:
    """Remove HTML comments and fenced code (``` or ~~~, line-anchored state machine) so a quoted or commented row cannot grant acceptance; an unterminated fence swallows the rest."""
    text = re.sub(r"<!--.*?(?:-->|\Z)", "", text, flags=re.S)
    out, fence = [], None
    for line in text.splitlines():
        m = re.match(r"^\s{0,3}(`{3,}|~{3,})", line)
        if fence is None and m:
            fence = m.group(1)[0]
            continue
        if fence is not None:
            if m and m.group(1)[0] == fence:
                fence = None
            continue
        out.append(line)
    return "\n".join(out)


def all_synthetic(refs) -> bool:
    """True only for a NON-EMPTY archive view in which EVERY loaded dataset is SYNTHETIC_ONLY. The replay-level label is not trusted: one synthetic dataset among licensed ones must not open the gate."""
    rows = [r for rs in refs.values() for r in rs]
    return bool(rows) and all(r.get("rights_mode") == "SYNTHETIC_ONLY" for r in rows)


def phase_status(phase: str) -> dict:
    """Owner-acceptance state of ``phase`` from the phase-register TABLE (a markdown row outside code fences). Absent file, absent row, or anything but an exact OWNER_ACCEPTED status with a
    YES owner cell is NOT accepted; the first row for the phase decides."""
    path = _register_path()
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {"phase": phase, "accepted": False, "reason": "PHASE_REGISTER_UNAVAILABLE"}
    text = _strip_non_table_regions(text)
    for pid, rest in ROW.findall(text):
        if pid == phase:
            cells = [c.strip() for c in rest.split("|")]
            status = cells[3] if len(cells) > 3 else ""
            owner = cells[4] if len(cells) > 4 else ""
            accepted = bool(ACCEPTED.match(status)) and not STATUS_NEGATIVE.search(status) and bool(OWNER_YES.match(owner)) and not OWNER_NEGATIVE.search(owner)
            return {"phase": phase, "accepted": accepted, "reason": None if accepted else "PHASE_NOT_OWNER_ACCEPTED", "register_status": status[:80]}
    return {"phase": phase, "accepted": False, "reason": "PHASE_ROW_MISSING"}


def independent_rights_gate(synthetic_only: bool) -> dict:
    if not synthetic_only:
        return {"open": False, "reason": "REAL_OR_LICENSED_EVENT_RESEARCH_RIGHTS_NOT_AUTHORISED"}
    if os.getenv("TR_P18_OPTIONAL_FIXTURE_MODE") != "1":
        return {"open": False, "reason": "OPTIONAL_FIXTURE_MODE_OFF"}
    return {"open": True, "reason": None, "label": "SYNTHETIC_EXAMPLE"}


def capability(name: str, *, synthetic_only: bool, has_event_archive: bool = False, has_relationship_archive: bool = False) -> dict:
    needs = {"EVENT_CONDITIONED": ("P17",), "RELATIONSHIP_CONDITIONED": ("P13", "P17")}[name]
    reasons = []
    for phase in needs:
        s = phase_status(phase)
        if not s["accepted"]:
            reasons.append(f"{phase}_{s['reason']}")
    gate = independent_rights_gate(synthetic_only)
    if not gate["open"]:
        reasons.append(gate["reason"])
    if name == "EVENT_CONDITIONED" and not has_event_archive:
        reasons.append("EVENT_EVIDENCE_ARCHIVE_UNAVAILABLE")
    if name == "RELATIONSHIP_CONDITIONED" and not has_relationship_archive:
        reasons.append("POINT_IN_TIME_RELATIONSHIP_ARCHIVE_UNAVAILABLE")
    return {"capability": name, "state": "AVAILABLE_SYNTHETIC_ONLY" if not reasons else "BLOCKED", "reasons": reasons, "requires": list(needs)}


def report(*, synthetic_only: bool, has_event_archive: bool, has_relationship_archive: bool = False) -> dict:
    """Capability discovery for the API/UI: the core path is always listed first and never depends on the optional entries."""
    return {"CORE_NON_EVENT": {"capability": "CORE_NON_EVENT", "state": "AVAILABLE", "reasons": [], "requires": ["P16"], "depends_on_event_or_ai": False},
            "EVENT_CONDITIONED": capability("EVENT_CONDITIONED", synthetic_only=synthetic_only, has_event_archive=has_event_archive),
            "RELATIONSHIP_CONDITIONED": capability("RELATIONSHIP_CONDITIONED", synthetic_only=synthetic_only, has_relationship_archive=has_relationship_archive)}


def require(spec_capabilities: list[str], *, synthetic_only: bool, has_event_archive: bool) -> None:
    from app.research.candidates.contracts import CandidateError
    for name in spec_capabilities:
        c = capability(name, synthetic_only=synthetic_only, has_event_archive=has_event_archive)
        if c["state"] == "BLOCKED":
            raise CandidateError("OPTIONAL_CAPABILITY_BLOCKED", 403, f"{name}: {','.join(c['reasons'])}")
