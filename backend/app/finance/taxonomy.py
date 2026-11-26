"""Versioned financial concept taxonomy and the deterministic label map.

Concepts are defined once with their statement, kind, sign convention, definition and the sector classes they apply to. A bank and an
industrial company do not share every concept: asking for an industrial-only concept of a bank is an explicit "not applicable", never a number.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import re

TAXONOMY_VERSION = "FIN_TAXONOMY_V1"
LABEL_MAP_VERSION = "LABEL_MAP_V1"


class SectorClass(str, Enum):
    INDUSTRIAL = "INDUSTRIAL"
    BANK = "BANK"
    UNKNOWN = "UNKNOWN"          # not yet classified: concepts that depend on the class are withheld, not guessed


class Statement(str, Enum):
    INCOME = "INCOME"
    BALANCE = "BALANCE"
    CASH_FLOW = "CASH_FLOW"
    RATIO = "RATIO"


class Kind(str, Enum):
    FLOW = "FLOW"                # accrues over a period (revenue, profit, cash flow)
    STOCK = "STOCK"              # a balance at a period end (assets, borrowings)
    RATIO = "RATIO"              # dimensionless


@dataclass(frozen=True)
class Concept:
    concept_id: str
    label: str
    statement: Statement
    kind: Kind
    applies_to: frozenset[SectorClass]
    definition: str
    positive_only: bool = False   # a magnitude that cannot be negative as reported (capex outflow, borrowings, assets)
    max_value: int | None = None  # a ratio quoted in percent points cannot exceed 100

    def applicable(self, sector: SectorClass) -> bool:
        return sector in self.applies_to


_IND = frozenset({SectorClass.INDUSTRIAL})
_BANK = frozenset({SectorClass.BANK})
_BOTH = frozenset({SectorClass.INDUSTRIAL, SectorClass.BANK})

CONCEPTS: dict[str, Concept] = {c.concept_id: c for c in (
    Concept("revenue", "Revenue from operations", Statement.INCOME, Kind.FLOW, _IND, "Total revenue from operations as reported, before other income."),
    Concept("ebitda", "EBITDA", Statement.INCOME, Kind.FLOW, _IND, "Earnings before interest, tax, depreciation and amortisation, ONLY when the filing states it."),
    Concept("ebit", "EBIT", Statement.INCOME, Kind.FLOW, _IND, "Earnings before interest and tax, ONLY when the filing states it."),
    Concept("depreciation_amortisation", "Depreciation and amortisation", Statement.INCOME, Kind.FLOW, _IND, "Depreciation and amortisation expense as reported (a magnitude).", positive_only=True),
    Concept("net_profit_attributable", "Net profit attributable to owners", Statement.INCOME, Kind.FLOW, _BOTH, "Profit after tax attributable to owners of the parent; may be negative."),
    Concept("operating_cash_flow", "Net cash from operating activities", Statement.CASH_FLOW, Kind.FLOW, _IND, "Net cash generated from operating activities; may be negative."),
    Concept("capex", "Capital expenditure", Statement.CASH_FLOW, Kind.FLOW, _IND, "Cash outflow on property, plant, equipment and intangibles, stored as a positive magnitude.", positive_only=True),
    Concept("free_cash_flow", "Free cash flow", Statement.CASH_FLOW, Kind.FLOW, _IND, "Operating cash flow minus capex. Derived only when both inputs are reported for the same period and scope."),
    Concept("total_assets", "Total assets", Statement.BALANCE, Kind.STOCK, _BOTH, "Total assets at the period end.", positive_only=True),
    Concept("total_liabilities", "Total liabilities", Statement.BALANCE, Kind.STOCK, _BOTH, "Total liabilities at the period end.", positive_only=True),
    Concept("current_liabilities", "Current liabilities", Statement.BALANCE, Kind.STOCK, _IND, "Current liabilities at the period end.", positive_only=True),
    Concept("borrowings", "Borrowings", Statement.BALANCE, Kind.STOCK, _BOTH, "Total borrowings (current and non-current) at the period end.", positive_only=True),
    Concept("total_equity", "Total equity attributable to owners", Statement.BALANCE, Kind.STOCK, _BOTH, "Equity attributable to owners at the period end; may be negative."),
    # bank-only concepts: they have no industrial counterpart and are never compared with one
    Concept("net_interest_income", "Net interest income", Statement.INCOME, Kind.FLOW, _BANK, "Interest earned minus interest expended."),
    Concept("deposits", "Deposits", Statement.BALANCE, Kind.STOCK, _BANK, "Total deposits at the period end.", positive_only=True),
    Concept("advances", "Advances", Statement.BALANCE, Kind.STOCK, _BANK, "Total advances (loans) at the period end.", positive_only=True),
    Concept("gross_npa_ratio", "Gross NPA ratio", Statement.RATIO, Kind.RATIO, _BANK, "Gross non-performing advances over gross advances, as reported, in percent points (1.8 means 1.8 %). A pure number: never scaled by the statement's money unit.", positive_only=True, max_value=100),
    # derived ratios (never extracted; computed by finance.ratios from reported facts)
    Concept("debt_to_equity", "Debt to equity", Statement.RATIO, Kind.RATIO, _IND, "Borrowings divided by total equity (closing balances, same scope). Undefined for non-positive equity."),
    Concept("roe", "Return on equity", Statement.RATIO, Kind.RATIO, _BOTH, "Net profit attributable divided by closing total equity for the same period and scope. Undefined for non-positive equity. Annual periods only."),
    Concept("roce", "Return on capital employed", Statement.RATIO, Kind.RATIO, _IND, "EBIT divided by (total assets minus current liabilities), closing balances, same scope. Annual periods only."),
)}

DERIVED_RATIOS = frozenset({"debt_to_equity", "roe", "roce", "free_cash_flow"})


def concept(concept_id: str) -> Concept:
    try:
        return CONCEPTS[concept_id]
    except KeyError:
        raise ValueError(f"unknown concept {concept_id!r}") from None


def normalise_label(raw: str) -> str:
    """Case, punctuation and whitespace are not part of a label's meaning; words are."""
    text = re.sub(r"\([^)]*\)", " ", raw.lower())                      # drop parenthetical notes such as "(net)"
    return " ".join(re.sub(r"[^a-z0-9& ]+", " ", text).split())


_COMMON = {
    "net profit attributable to owners": "net_profit_attributable", "profit attributable to owners of the parent": "net_profit_attributable",
    "profit after tax attributable to owners": "net_profit_attributable", "net profit attributable to equity holders": "net_profit_attributable",
    "total assets": "total_assets", "total liabilities": "total_liabilities", "borrowings": "borrowings", "total borrowings": "borrowings",
    "total equity attributable to owners": "total_equity", "equity attributable to owners of the parent": "total_equity",     # plain "total equity" includes non-controlling interests, a different concept: not mapped
}
_INDUSTRIAL = {
    "revenue from operations": "revenue", "total revenue from operations": "revenue", "net sales": "revenue",
    "ebitda": "ebitda", "earnings before interest tax depreciation and amortisation": "ebitda", "operating ebitda": "ebitda",
    "ebit": "ebit", "earnings before interest and tax": "ebit",
    "depreciation and amortisation": "depreciation_amortisation", "depreciation and amortisation expense": "depreciation_amortisation",
    "net cash from operating activities": "operating_cash_flow", "net cash generated from operating activities": "operating_cash_flow",
    "purchase of property plant and equipment": "capex", "capital expenditure": "capex", "capex": "capex",
    "current liabilities": "current_liabilities", "total current liabilities": "current_liabilities",
}
_BANK_LABELS = {
    "net interest income": "net_interest_income", "deposits": "deposits", "total deposits": "deposits", "advances": "advances", "total advances": "advances",
    "gross npa ratio": "gross_npa_ratio", "gross npa": "gross_npa_ratio",
}
LABEL_MAP: dict[SectorClass, dict[str, str]] = {
    SectorClass.INDUSTRIAL: {**_COMMON, **_INDUSTRIAL},
    SectorClass.BANK: {**_COMMON, **_BANK_LABELS},
}


def map_label(raw_label: str, sector: SectorClass) -> str | None:
    """The concept a raw label denotes for this sector class, or None. Unknown sector class maps nothing: a bank's "advances" is not guessed."""
    table = LABEL_MAP.get(sector)
    return None if table is None else table.get(normalise_label(raw_label))
