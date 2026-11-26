"""Real trading sessions from candle data. On exchange holidays the provider can write flat, zero-volume bars (open = high = low = close = the previous close) for most securities; such a date is
not a session and must neither count as one nor become the label of a generation. Detection needs no external calendar: it is a property of the candles themselves."""
from __future__ import annotations

from typing import Iterable, Mapping

PHANTOM_SHARE = 0.5        # a date is a phantom when at least this share of the securities that have a bar on it are flat and traded nothing


def is_flat_bar(c: Mapping) -> bool:
    o, h, lo, cl = (c.get(k) for k in ("open", "high", "low", "close"))
    return o is not None and o == h == lo == cl and not c.get("volume")


def phantom_dates(candle_lists: Iterable[Iterable[Mapping]]) -> set[str]:
    seen: dict[str, int] = {}
    flat: dict[str, int] = {}
    for candles in candle_lists:
        for c in candles:
            t = c.get("time")
            if not isinstance(t, str):
                continue
            seen[t] = seen.get(t, 0) + 1
            if is_flat_bar(c):
                flat[t] = flat.get(t, 0) + 1
    return {t for t, n in seen.items() if flat.get(t, 0) >= PHANTOM_SHARE * n and n >= 2}
