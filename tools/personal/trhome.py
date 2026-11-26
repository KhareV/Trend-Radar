"""ONE state root for the issuing path (refresh_all, shadow_run, scheduled_refresh, stock_context), fail-closed (2026-11-24 mandate: every rehearsal is
bound to an explicit disposable root before any import, subprocess or default path can reach a live store).

The root is TRENDRADAR_HOME when set, else ~/Library/Application Support/TrendRadar. About thirty other personal tools (history, delivery, announcement
and filing synchronisers) still derive their default from HOME, so a TRENDRADAR_HOME that does not equal HOME's default would send those child
processes to a different (possibly live) store: that combination is refused before anything runs. A disposable rehearsal therefore sets HOME=<tmp>
(and optionally TRENDRADAR_HOME=<tmp>/Library/Application Support/TrendRadar); every child then resolves the same root."""
from __future__ import annotations

import os
from pathlib import Path

DEFAULT_REL = Path("Library/Application Support/TrendRadar")


def root() -> Path:
    default = (Path.home() / DEFAULT_REL).expanduser()
    env = os.environ.get("TRENDRADAR_HOME")
    if not env:
        return default
    chosen = Path(env).expanduser()
    if chosen.resolve() != default.resolve():
        raise SystemExit(f"refusing to run: TRENDRADAR_HOME={chosen} but HOME resolves the state root to {default}; child tools would use a different store. "
                         f"For a disposable rehearsal set HOME so that HOME/{DEFAULT_REL} is the rehearsal root (TRENDRADAR_HOME may then be omitted).")
    return chosen


def research() -> Path:
    return root() / "private-data/research"
