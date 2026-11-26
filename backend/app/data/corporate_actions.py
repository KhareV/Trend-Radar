"""Conservative as-known split reconstruction and separately labelled outcomes."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
from zoneinfo import ZoneInfo

from app.data.identity import require_utc
from app.data.market_contract import PriceBar, PriceBasis, QualityState


@dataclass(frozen=True)
class CorporateAction:
    instrument_id: str
    action_type: str  # SPLIT, BONUS, DIVIDEND, RIGHTS, MERGER, SYMBOL
    declared_at: datetime | None
    ex_date: date
    effective_date: date
    provider_observed_at: datetime
    available_at: datetime | None
    terms: str  # exact decimal ratio or cash per pre-action share; other types opaque
    revision_id: str
    source_id: str
    correction_of: str | None = None

    def __post_init__(self) -> None:
        if not self.instrument_id or not self.revision_id or not self.source_id:
            raise ValueError("action identity, revision and source required")
        if self.action_type not in {"SPLIT", "BONUS", "DIVIDEND", "RIGHTS", "MERGER", "SYMBOL"}:
            raise ValueError("unknown action type")
        for value in (self.declared_at, self.provider_observed_at, self.available_at):
            if value is not None:
                require_utc(value)
        if self.available_at is not None and self.available_at < self.provider_observed_at:
            raise ValueError("action availability predates provider observation")
        if self.available_at is not None and self.declared_at is not None and self.available_at < self.declared_at:
            raise ValueError("action availability predates declaration")
        if self.action_type in {"SPLIT", "BONUS", "DIVIDEND"}:
            if Decimal(self.terms) <= 0:
                raise ValueError("positive action terms required")


@dataclass(frozen=True)
class Transformation:
    method_id: str
    as_known_at: datetime
    action_set_digest: str
    price_basis: PriceBasis
    output_digest: str
    bars: tuple[PriceBar, ...]


def reconstruct_as_known(bars: tuple[PriceBar, ...], actions: tuple[CorporateAction, ...],
                         *, instrument_id: str, listing_ids: tuple[str, ...], cutoff: datetime,
                         method_id: str = "split_only_v1") -> Transformation:
    """Adjust earlier RAW prices for known effective splits/bonuses only.

    A vendor-adjusted vintage is deliberately rejected: its back-adjustment
    history may include actions unavailable at the requested cutoff.
    """
    require_utc(cutoff)
    if method_id != "split_only_v1":
        raise ValueError("unsupported transformation")
    if not listing_ids or any(bar.listing_id not in listing_ids for bar in bars):
        raise ValueError("listing-to-instrument mapping required")
    local_day = cutoff.astimezone(ZoneInfo("Asia/Kolkata")).date()
    unknown = [a for a in actions if a.instrument_id == instrument_id and a.action_type in {"RIGHTS", "MERGER"}
               and a.available_at is not None and a.available_at <= cutoff and a.effective_date <= local_day]
    if unknown:
        raise ValueError("unsupported action terms require isolation")
    selected = [a for a in actions if a.instrument_id == instrument_id and a.action_type in {"SPLIT", "BONUS"}
                and a.available_at is not None and a.available_at <= cutoff
                and a.declared_at is not None and a.declared_at <= cutoff and a.effective_date <= local_day]
    selected.sort(key=lambda a: (a.effective_date, a.revision_id))
    if len({(a.action_type, a.effective_date) for a in selected}) != len(selected):
        raise ValueError("ambiguous action revisions; resolve corrections first")
    output = []
    for bar in sorted(bars, key=lambda b: b.session_date):
        if bar.basis != PriceBasis.RAW or bar.quality_state != QualityState.VALID:
            raise ValueError("as-known reconstruction requires valid RAW bars")
        if bar.available_at is None or bar.available_at > cutoff:
            continue
        factor = Decimal(1)
        for action in selected:
            if bar.session_date < action.effective_date:
                factor *= Decimal(action.terms)
        def q(value: float) -> float:
            adjusted = float((Decimal(str(value)) / factor).quantize(Decimal("0.000000001"), rounding=ROUND_HALF_UP))
            if adjusted <= 0:
                raise ValueError("adjustment underflow")
            return adjusted
        output.append(PriceBar(**{**bar.__dict__, "open": q(bar.open), "high": q(bar.high),
                                  "low": q(bar.low), "close": q(bar.close),
                                  "volume": None if bar.volume is None else float(Decimal(str(bar.volume)) * factor),
                                  "basis": PriceBasis.RECONSTRUCTED_AS_KNOWN,
                                  "adjustment_vintage": method_id + ":" + cutoff.isoformat(),
                                  "revision_id": bar.revision_id + ":" + method_id}))
    action_digest = sha256("|".join(a.revision_id for a in selected).encode()).hexdigest()
    output_digest = sha256("|".join(repr(b) for b in output).encode()).hexdigest()
    return Transformation(method_id, cutoff, action_digest, PriceBasis.RECONSTRUCTED_AS_KNOWN,
                          output_digest, tuple(output))


@dataclass(frozen=True)
class RealizedReturn:
    value: float
    label: str
    action_revisions: tuple[str, ...]


def ex_post_total_return(pre: PriceBar, post: PriceBar, dividend: CorporateAction,
                         *, outcome_cutoff: datetime) -> RealizedReturn:
    """One-share cash-dividend outcome. Later-known information is an outcome label only."""
    require_utc(outcome_cutoff)
    if dividend.action_type != "DIVIDEND" or dividend.available_at is None or dividend.available_at > outcome_cutoff or dividend.declared_at is None or dividend.declared_at > outcome_cutoff:
        raise ValueError("dividend unavailable for realized outcome")
    if (pre.listing_id != post.listing_id or pre.basis != PriceBasis.RAW or post.basis != PriceBasis.RAW
            or pre.quality_state != QualityState.VALID or post.quality_state != QualityState.VALID
            or not pre.session_date < dividend.ex_date <= post.session_date
            or post.available_at is None or post.available_at > outcome_cutoff):
        raise ValueError("dated, matching RAW closes must bracket dividend ex-date and be available")
    value = (Decimal(str(post.close)) + Decimal(dividend.terms)) / Decimal(str(pre.close)) - 1
    return RealizedReturn(float(value), "EX_POST_TOTAL_RETURN_WITH_LATER_ACTION", (dividend.revision_id,))
