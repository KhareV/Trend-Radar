"""REV_FWD_v1 pre-issue checks in a child process with HOME in a temporary directory (fakes for roster, Yahoo snapshot and calendar); the live
REV_FWD journal (when present) is hashed before and after."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CHILD = Path(__file__).with_name("rev_fwd_child_scenarios.py")
LIVE = Path.home() / "Library/Application Support/TrendRadar/private-data/research/rev-fwd"
EXPECTED = ["registration hash verifies", "Friday before the next open -> PROSPECTIVE", "name without analysts recorded UNSCORED with no score (never zero)",
            "scores are within-origin percentile means in (0, 1]; higher revision -> higher score", "same origin refused", "midweek -> PILOT",
            "written after Monday 09:15 -> LATE", "stale panel refused", "missing exchange file refused", "concurrent run refused",
            "nothing scored before the exit file is held", "matured scoring covers SCORED names only (UNSCORED never scored)", "status counts only",
            "hash chains verify"]


@pytest.fixture(scope="module")
def scenarios(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("revfwd")
    home = tmp / "home"
    (home / "Library/Application Support/TrendRadar/private-data/research").mkdir(parents=True)
    cal = tmp / "calendar.json"
    cal.write_text(json.dumps({"schema": "TR_NSE_CALENDAR_V1", "cm_holidays": [{"date": "2026-12-25"}], "years_covered": [2026, 2027]}))
    dig = lambda p: hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None   # noqa: E731
    before = dig(LIVE / "predictions.ndjson")
    env = {k: os.environ[k] for k in ("PATH", "LANG", "TMPDIR") if k in os.environ}
    env.update({"HOME": str(home), "TR_NSE_CALENDAR": str(cal), "PYTHONDONTWRITEBYTECODE": "1"})
    r = subprocess.run([sys.executable, str(CHILD), str(ROOT), str(home)], env=env, capture_output=True, text=True, cwd=tmp, timeout=600)
    assert dig(LIVE / "predictions.ndjson") == before
    assert r.returncode == 0, r.stderr[-3000:]
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_every_scenario_ran(scenarios):
    assert sorted(scenarios) == sorted(EXPECTED)


@pytest.mark.parametrize("name", EXPECTED)
def test_scenario(scenarios, name):
    ok, detail = scenarios[name]
    assert ok, detail
