"""Provider capability declarations are separate from transport implementations."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from app.data.membership import UniverseImport, import_legacy_csv


@dataclass(frozen=True)
class ProviderCapability:
    provider: str
    datasets: tuple[str, ...]
    transport: str
    synthetic: bool
    credentials_required: bool
    rights_status: str


SYNTHETIC = ProviderCapability("trendradar_fixture", ("universe",), "in_memory", True,
                               False, "SYNTHETIC_ONLY")
LEGACY_YFINANCE = ProviderCapability("yfinance", ("legacy_quotes",), "existing_fetcher",
                                     False, False, "UNREVIEWED_FOR_NEW_USES")


def fixture_universe(*, count: int, effective_session_date: date,
                     available_at: datetime) -> UniverseImport:
    """Deterministic, generated symbols. Never includes a real issuer or vendor data."""
    if count < 0 or count > 20_000:
        raise ValueError("fixture count out of range")
    lines = ["Company Name,Symbol,Series,ISIN Code"]
    lines.extend(f"Synthetic Issuer {n},SYN{n:05d},EQ," for n in range(count))
    return import_legacy_csv("\n".join(lines), source_id=SYNTHETIC.provider,
                             universe_id="SYNTHETIC_TEST_UNIVERSE",
                             effective_session_date=effective_session_date,
                             available_at=available_at, rights_id="fixture_public")
