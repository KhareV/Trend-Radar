"""Evidence-backed exchange sessions. Unknown dates are not inferred as holidays."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from app.data.identity import require_utc


@dataclass(frozen=True)
class MarketSession:
    exchange: str
    session_date: date
    open_at_utc: datetime | None
    close_at_utc: datetime | None
    kind: str  # REGULAR, SPECIAL, CLOSED
    calendar_version: str

    def __post_init__(self) -> None:
        if not self.exchange or not self.calendar_version or self.kind not in {"REGULAR", "SPECIAL", "CLOSED"}:
            raise ValueError("exchange, calendar version and known session kind required")
        if self.kind == "CLOSED":
            if self.open_at_utc is not None or self.close_at_utc is not None:
                raise ValueError("closed day cannot have trading hours")
        else:
            if self.open_at_utc is None or self.close_at_utc is None:
                raise ValueError("trading hours required")
            require_utc(self.open_at_utc)
            require_utc(self.close_at_utc)
            if self.open_at_utc >= self.close_at_utc:
                raise ValueError("open must precede close")
            zone = ZoneInfo("Asia/Kolkata") if self.exchange == "NSE" else None
            if zone is None or self.close_at_utc.astimezone(zone).date() != self.session_date:
                raise ValueError("unsupported exchange or inconsistent local session date")

    @property
    def is_trading(self) -> bool:
        return self.kind != "CLOSED"


class SessionCalendar:
    def __init__(self, sessions: tuple[MarketSession, ...]):
        keys = [(s.exchange, s.session_date) for s in sessions]
        if len(keys) != len(set(keys)):
            raise ValueError("duplicate exchange/session date")
        self.sessions = {key: session for key, session in zip(keys, sessions)}

    def get(self, exchange: str, session_date: date) -> MarketSession | None:
        return self.sessions.get((exchange, session_date))

    def latest_closed(self, exchange: str, now: datetime) -> MarketSession | None:
        require_utc(now)
        eligible = [s for s in self.sessions.values() if s.exchange == exchange and s.is_trading
                    and s.close_at_utc <= now]
        return max(eligible, key=lambda s: s.close_at_utc) if eligible else None

    def missing_bars(self, exchange: str, start: date, end: date, present: set[date]) -> tuple[date, ...]:
        return tuple(sorted(s.session_date for s in self.sessions.values() if s.exchange == exchange
                            and s.is_trading and start <= s.session_date <= end
                            and s.session_date not in present))


def parse_provider_instant(value: datetime) -> datetime:
    """Normalize an offset-bearing provider instant, never guess a naive clock's zone."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("naive provider timestamp")
    return value.astimezone(timezone.utc)
