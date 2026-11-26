"""No benchmark may be inferred from a stock cohort or an unpinned provider."""
from math import isfinite
from app.analytics.contracts import BenchmarkEvidence


def benchmark(raw, evidence, session):
    result = {"state": "UNAVAILABLE", "listing_or_index_id": None,
              "label": "No pinned benchmark evidence", "basis": "UNAVAILABLE", "session_date": None,
              "previous_session_date": None, "source": None, "quality": "MISSING", "return_fraction": None,
              "reason": "NO_PINNED_BENCHMARK_EVIDENCE"}
    if raw is None:
        return result
    if not isinstance(raw, dict) or raw.get("rights_mode") != "SYNTHETIC_ONLY":
        return {**result, "quality": "RIGHTS_BLOCKED", "reason": "BENCHMARK_RIGHTS_BLOCKED"}
    try:
        b = BenchmarkEvidence.model_validate(raw)
    except ValueError:
        return {**result, "quality": "INVALID_EVIDENCE", "reason": "INVALID_BENCHMARK_EVIDENCE"}
    proxy = b.listing_or_index_id == "^NSEI"
    result.update(listing_or_index_id=b.listing_or_index_id,
                  label="Nifty 50 index proxy — synthetic fixture" if proxy else "Nifty 500 index — synthetic fixture",
                  basis="INDEX_PROXY" if proxy else "EXACT_INDEX", source=b.source,
                  session_date=b.session_date, previous_session_date=b.previous_session_date)
    if evidence is None or session not in evidence.sessions:
        return {**result, "quality": "SESSION_GAP", "reason": "BENCHMARK_SESSION_UNVERIFIED"}
    index = evidence.sessions.index(session)
    if index == 0 or b.session_date != session or b.previous_session_date != evidence.sessions[index - 1]:
        return {**result, "quality": "SESSION_GAP", "reason": "BENCHMARK_SESSION_GAP"}
    change = b.close / b.previous_close - 1
    if not isfinite(change):
        return {**result, "quality": "INVALID_EVIDENCE", "reason": "NONFINITE_BENCHMARK_RETURN"}
    return {**result, "state": "AVAILABLE", "quality": "ALIGNED",
            "return_fraction": change, "reason": "ALIGNED_PINNED_SYNTHETIC_EVIDENCE"}
