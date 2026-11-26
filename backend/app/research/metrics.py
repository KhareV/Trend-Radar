"""Exact, conservative P12 metric definitions. Closing balances are explicitly labelled.

No annualisation, currency conversion, quarter/FY substitution, inferred shares,
issuer-price aliasing, or missing-to-zero substitution is permitted.
"""
from datetime import date
from decimal import Decimal, localcontext
from app.finance.taxonomy import CONCEPTS, Kind
from app.finance import ratios as ratio_math
from app.finance.periods import Period, PeriodType, prior_year
from app.finance.units import MULTIPLIER, Scale

DEFINITIONS = {
    "pe": "Market capitalisation / annual profit attributable; requires evidenced compatible share count and raw price.",
    "pb": "Market capitalisation / closing equity attributable; requires evidenced compatible share count and raw price.",
    "ev_ebitda": "(Market capitalisation + borrowings - cash) / annual EBITDA; requires evidenced shares, cash and raw price.",
    "roe": "Annual profit attributable / closing equity attributable, same scope and fiscal year end.",
    "roce": "Annual EBIT / (closing total assets - closing current liabilities), same scope and fiscal year end.",
    "operating_margin": "Reported operating profit / revenue from operations for the exact same period (fraction); EBIT is not assumed to be operating profit.",
    "revenue_growth": "(Revenue - prior comparable fiscal-year revenue) / prior revenue; same duration, currency and scope.",
    "profit_growth": "(Profit attributable - prior comparable fiscal-year profit) / prior profit; positive prior profit required.",
    "debt_to_equity": "Closing borrowings / closing equity attributable, same scope and date.",
    "debt_to_assets": "Closing borrowings / closing total assets, same scope and date.",
}


def quotient(numerator: Decimal | None, denominator: Decimal | None):
    """A pure numeric kernel. Callers enforce financial comparability before arithmetic."""
    if numerator is None or denominator is None:
        return "UNAVAILABLE", None, "MISSING_INPUT"
    if not numerator.is_finite() or not denominator.is_finite():
        return "UNAVAILABLE", None, "NON_FINITE_INPUT"
    if denominator <= 0:
        return "NOT_MEANINGFUL", None, "NON_POSITIVE_DENOMINATOR"
    with localcontext() as ctx:
        ctx.prec = 40
        return "AVAILABLE", format(numerator / denominator, "f"), None


def valuation(price: Decimal | None, shares: Decimal | None, denominator: Decimal | None, *,
              debt: Decimal | None = None, cash: Decimal | None = None, enterprise: bool = False) -> tuple[str, str | None, str | None]:
    """Source-agnostic numeric oracle; shares must be provided, never inferred from face value."""
    if price is None or shares is None or (enterprise and (debt is None or cash is None)):
        return "UNAVAILABLE", None, "MISSING_INPUT"
    values = [price, shares] + ([debt, cash] if enterprise else [])
    if any(not x.is_finite() for x in values):
        return "UNAVAILABLE", None, "NON_FINITE_INPUT"
    if price <= 0 or shares <= 0 or (enterprise and (debt < 0 or cash < 0)):
        return "UNAVAILABLE", None, "INVALID_VALUATION_INPUT"
    with localcontext() as ctx:
        ctx.prec = 40
        numerator = price * shares + (debt - cash if enterprise else 0)
        if numerator < 0:
            return "NOT_MEANINGFUL", None, "NEGATIVE_ENTERPRISE_VALUE"
        return quotient(numerator, denominator)


def derive(facts: list[dict], calculation_docs: set[str]) -> list[dict]:
    """One full metric set per observed income period. Facts remain source-backed P11 revisions."""
    periods = sorted({(f["period_start"], f["period_end"], f["period_type"], f["consolidation"]) for f in facts }, reverse=True)
    out = []
    for start, end, ptype, scope in periods:
        base = {"period_start": start, "period_end": end, "period_type": ptype, "consolidation": scope}
        sector = {f["sector_class"] for f in facts if f["consolidation"] == scope and f["period_end"] == end}
        def pick(concept, prior=False):
            point = CONCEPTS[concept].kind == Kind.STOCK
            candidates = [f for f in facts if f["concept"] == concept and f["consolidation"] == scope and
                          (f["period_type"] == "POINT" if point else f["period_type"] == ptype) and
                          ((date.fromisoformat(str(f["period_end"])).year == date.fromisoformat(str(end)).year - 1) if prior else f["period_end"] == end) and
                          (point or prior or f["period_start"] == start)]
            if prior:
                previous = prior_year(Period(date.fromisoformat(str(start)), date.fromisoformat(str(end)), PeriodType(ptype)))
                candidates = [f for f in candidates if str(f["period_start"]) == previous.start.isoformat()
                              and str(f["period_end"]) == previous.end.isoformat()]
            return candidates
        balance = [pick(concept) for concept in ("total_assets", "total_liabilities", "total_equity")]
        balance_invalid = False
        if scope == "STANDALONE" and all(len(group) == 1 for group in balance):
            parts = [group[0] for group in balance]
            if (all(f["value_state"] in ("REPORTED", "DERIVED") and f["value_base"] is not None
                    and f["pit_eligible"] and f["evidence"]["document_id"] in calculation_docs for f in parts)
                    and len({f["currency"] for f in parts}) == 1):
                scale = Scale(next((f["scale"] for f in parts if f["scale"]), "UNITS"))
                balance_invalid = ratio_math.balance_identity(*(Decimal(f["value_base"]) for f in parts),
                    tolerance=Decimal("0.5") * MULTIPLIER[scale]) == "VIOLATED"
        for mid, definition in DEFINITIONS.items():
            used = []
            state, value, reason = "UNAVAILABLE", None, "MISSING_INPUT"
            required = {"roe": ["net_profit_attributable", "total_equity"], "roce": ["ebit", "total_assets", "current_liabilities"],
                        "operating_margin": ["ebit", "revenue"], "debt_to_equity": ["borrowings", "total_equity"],
                        "debt_to_assets": ["borrowings", "total_assets"], "revenue_growth": ["revenue"], "profit_growth": ["net_profit_attributable"]}.get(mid)
            valuation_denominators = pick("net_profit_attributable" if mid == "pe" else "ebitda") if mid in ("pe", "ev_ebitda") and ptype == "ANNUAL" else []
            negative_multiple = (len(valuation_denominators) == 1 and
                                 valuation_denominators[0]["value_state"] in ("REPORTED", "DERIVED") and
                                 valuation_denominators[0]["value_base"] is not None and
                                 valuation_denominators[0]["pit_eligible"] and
                                 Decimal(valuation_denominators[0]["value_base"]) <= 0)
            if sector == {"BANK"} and mid in ("operating_margin", "ev_ebitda"):
                state, reason = "NOT_APPLICABLE", "SECTOR_METHODOLOGY_NOT_APPLICABLE"
            elif mid == "operating_margin":
                reason = "REPORTED_OPERATING_PROFIT_DEFINITION_UNAVAILABLE"
            elif negative_multiple:
                used = valuation_denominators
                state, reason = (("NOT_MEANINGFUL", "NON_POSITIVE_DENOMINATOR")
                                 if used[0]["evidence"]["document_id"] in calculation_docs
                                 else ("UNAVAILABLE", "CALCULATION_RIGHTS_BLOCKED"))
            elif required is None:
                reason = "MISSING_EVIDENCED_SHARES_AND_RAW_PRICE" if mid != "ev_ebitda" else "MISSING_EVIDENCED_SHARES_CASH_AND_RAW_PRICE"
            elif sector != {"INDUSTRIAL"} and mid not in ("roe", "profit_growth"):
                state, reason = ("NOT_APPLICABLE", "SECTOR_METHODOLOGY_NOT_APPLICABLE") if sector == {"BANK"} else ("UNAVAILABLE", "SECTOR_UNRESOLVED")
            elif sector not in ({"INDUSTRIAL"}, {"BANK"}):
                reason = "SECTOR_UNRESOLVED"
            elif mid in ("roe", "roce") and ptype != "ANNUAL":
                reason = "ANNUAL_PERIOD_REQUIRED"
            else:
                groups = [pick(c) for c in required]
                if mid.endswith("growth"):
                    groups.append(pick(required[0], prior=True))
                used = [f for group in groups for f in group]
                if any(len(group) > 1 for group in groups):
                    reason = "CONFLICTING_INPUTS"
                elif any(not group for group in groups):
                    reason = "MISSING_COMPARABLE_INPUT"
                elif any(f["evidence"]["document_id"] not in calculation_docs for f in used):
                    reason = "CALCULATION_RIGHTS_BLOCKED"
                elif any(f["value_state"] not in ("REPORTED", "DERIVED") or f["value_base"] is None for f in used):
                    reason = "INPUT_NOT_REPORTED"
                elif len({f["currency"] for f in used}) != 1 or any(f["currency"] is None for f in used):
                    reason = "CURRENCY_MISMATCH"
                elif any(not f["pit_eligible"] for f in used):
                    reason = "AMBIGUOUS_AVAILABILITY"
                elif balance_invalid and mid in ("roe", "roce", "debt_to_equity"):
                    reason = "BALANCE_IDENTITY_VIOLATED"
                else:
                    nums = [Decimal(f["value_base"]) for f in used]
                    numerator, denominator = nums[0], nums[1]
                    if mid == "roce":
                        denominator = nums[1] - nums[2]
                    if mid.endswith("growth"):
                        with localcontext() as ctx:
                            ctx.prec = 40
                            numerator = nums[0] - nums[1]
                    state, value, reason = quotient(numerator, denominator)
            out.append({**base, "metric_id": mid, "state": state, "value": value, "reason": reason,
                        "unit": "multiple" if mid in ("pe", "pb", "ev_ebitda", "debt_to_equity") else "fraction", "definition": definition,
                        "input_revision_ids": [f["revision_id"] for f in used]})
    return out
