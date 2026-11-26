"""The free intelligence router: what kind of request is this, and which eligible zero-cost provider (if any) should serve it?

CLASS A  deterministic (a stored value, a top-N): answered locally with NO model at all (fastest, free, cannot hallucinate)
CLASS B  light semantic work (classify / extract on already-verified text): small free models first (used by the news pipeline, not by chat questions)
CLASS C  normal research: Groq first, then the free fallbacks
CLASS D  complex multi-document reasoning: the strongest verified-free model first
The policy is data (POLICY), not scattered if-statements. A provider is only ever planned if it is READY (key + its own grant + attestation + allowance); a failing provider is demoted by its recent
success rate. Nothing here can choose a paid model: eligibility is decided in zero_cost.py and enforced by every client."""
from __future__ import annotations

import re

from app.copilot import tools as T

POLICY = {"B": ("cloudflare", "groq", "openrouter"), "C": ("groq", "cloudflare", "openrouter"), "D": ("groq", "openrouter", "cloudflare")}
_D = re.compile(r"(?i)\b(contract|order win|award|conflict\w*|contradict\w*|bull(?:ish)?\b.*\bbear|macro|transmission|economic|thesis|invalidat\w*)\b")
_FIELD = {"composite score": "composite_score", "score": "composite_score", "rs rank": "rs_rank", "relative strength rank": "rs_rank", "last price": "last_price", "price": "last_price",
          "1-day change": "pct_change_1d", "1 day change": "pct_change_1d", "rsi": "rsi", "52-week high": "week52_high", "52 week high": "week52_high", "52-week low": "week52_low", "52 week low": "week52_low"}
_ONE = re.compile(r"(?i)^\s*(?:what(?:'s| is| was)|show|give me|tell me)?\s*(?:me\s+)?(?:the\s+)?(" + "|".join(sorted(map(re.escape, _FIELD), key=len, reverse=True)) + r")\s+(?:of|for)\s+([A-Za-z0-9&.\- ]{2,30}?)\s*\??\s*$")
_TOP = re.compile(r"(?i)^\s*(?:what are|show|list|give me|find)?\s*(?:me\s+)?(?:the\s+)?top\s+(\d{1,2})\s+(?:stocks?\s+)?by\s+(composite score|score|rs rank|relative strength rank)\s*\??\s*$")


def _simple(question: str) -> str | None:
    """Deterministic patterns are tried only on short, whitespace-normalised text (a long run of spaces made a regex backtrack for seconds)."""
    q = re.sub(r"\s+", " ", question.strip())
    return q if len(q) <= 120 else None


def classify(question: str, mode: str) -> str:
    q = _simple(question)
    if q is not None and (_ONE.match(q) or _TOP.match(q)):
        return "A"
    return "D" if _D.search(question) else "C"


def try_local(question: str, view) -> dict | None:
    """Class A: build the evidence with the same read-only tools the model would use and let the server render the findings. None if the question is not a supported deterministic one."""
    from app.copilot import answer as A
    question = _simple(question)
    if question is None:
        return None
    m = _ONE.match(question)
    if m:
        field, name = _FIELD[m.group(1).lower()], m.group(2).strip()
        try:
            hits = T._find(view.rows, name)
        except T.ToolError:
            return None
        if len(hits) != 1:
            return None
        res = T.execute(T.TOOLS["stock_snapshot"], {"ticker": hits[0]["ticker"]}, view)
        if "error" in res:
            return None
        ev = {"T1": {"tool": "stock_snapshot", "facts": res["facts"], "session": view.session, "generation": view.digest}}
        f, _ = A.render_finding(f"T1.{field}", ev)
        return None if f is None else _local_answer([f], view, "stock_snapshot")
    m = _TOP.match(question)
    if m:
        n, by = max(1, min(10, int(m.group(1)))), ("rs_rank" if "rs" in m.group(2).lower() or "relative" in m.group(2).lower() else "composite_score")
        res = T.execute(T.TOOLS["screen_stocks"], {"sort_by": by, "limit": n}, view)
        if "error" in res:
            return None
        ev = {"T1": {"tool": "screen_stocks", "facts": res["facts"], "session": view.session, "generation": view.digest}}
        findings = [f for i in range(1, n + 1) if (f := A.render_finding(f"T1.r{i}.{by}", ev)[0]) is not None]
        return _local_answer(findings, view, "screen_stocks") if findings else None
    return None


def _local_answer(findings: list[dict], view, tool: str) -> dict:
    from app.copilot import answer as A
    return {"status": "OK", "mode": "local", "provider": "local", "model": None, "model_note": "answered from your saved scan without any AI model", "llama": False, "summary": None,
            "findings": findings, "findings_not_shown": 0, "news": [], "interpretation": [], "gaps": [], "prose_removed": 0, "tools_used": [tool], "evidence_count": 1, "task_class": "A",
            "data_as_of": {"session": view.session, "scan_completed_at": view.completed_at, "age_days": A._age_days(view.session, view.completed_at), "generation": (view.digest or "")[:12]},
            "disclaimer": A.DISCLAIMER, "usage": {"requests": 0, "input_tokens": 0, "output_tokens": 0}}


def plan(task_class: str, ledger) -> list[str]:
    """Provider ids in the order to try. Class A needs none. Providers that recently failed more than half their requests (with enough history) are demoted, not removed."""
    order = list(POLICY.get(task_class, POLICY["C"]))
    def score(pid: str):
        rate = ledger.snapshot(pid).get("recent_success_rate")
        return 1 if rate is not None and rate < 0.5 else 0
    return sorted(order, key=lambda p: (score(p), order.index(p)))
