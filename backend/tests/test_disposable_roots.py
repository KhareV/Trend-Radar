"""Every rehearsal is bound to an explicit disposable root (2026-11-24 mandate). Child processes are run with HOME pointing at a tmp directory; the test
FAILS if any default path of the issuing path resolves outside it, or if a TRENDRADAR_HOME that disagrees with HOME (which would let the ~30 HOME-based
child tools reach another store) is accepted. REPAIRED: before 2026-11-24 refresh_all honoured TRENDRADAR_HOME for the scan export only and wrote its
status, journal and research inputs under the real HOME."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PY = sys.executable
REAL_HOME = Path.home()


def child_env(home: Path, **extra) -> dict:
    env = {k: os.environ[k] for k in ("PATH", "LANG", "TMPDIR") if k in os.environ}
    env.update({"HOME": str(home), "PYTHONDONTWRITEBYTECODE": "1", "DISABLE_SCHEDULER": "1", "AUTO_SCAN_ON_STARTUP": "false", "NEXT_TELEMETRY_DISABLED": "1"})
    env.update(extra)
    return env


PROBE = """
import json, sys
sys.path.insert(0, %r); sys.path.insert(0, %r)
import refresh_all, shadow_run, scheduled_refresh, stock_context
print(json.dumps({"refresh_research": str(refresh_all.RESEARCH), "refresh_status": str(refresh_all.STATUS), "scan_export": str(refresh_all.SCAN_EXPORT),
                  "journal": str(shadow_run.JOURNAL), "shadow_base": str(shadow_run.BASE), "scheduler_log": str(scheduled_refresh.LOG), "scheduler_lock": str(scheduled_refresh.LOCK),
                  "stock_context": str(stock_context.BASE)}))
""" % (str(ROOT / "backend"), str(ROOT / "tools/personal"))


def test_every_default_path_of_the_issuing_path_resolves_under_the_disposable_home(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    r = subprocess.run([PY, "-c", PROBE], env=child_env(home), capture_output=True, text=True, cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    paths = json.loads(r.stdout.strip().splitlines()[-1])
    for k, v in paths.items():
        assert Path(v).resolve().is_relative_to(home.resolve()), (k, v)
        assert not Path(v).resolve().is_relative_to((REAL_HOME / "Library").resolve()), (k, v)
    same = home / "Library/Application Support/TrendRadar"
    r2 = subprocess.run([PY, "-c", PROBE], env=child_env(home, TRENDRADAR_HOME=str(same)), capture_output=True, text=True, cwd=tmp_path)
    assert r2.returncode == 0 and json.loads(r2.stdout.strip().splitlines()[-1]) == paths


@pytest.mark.parametrize("tool,args", [("refresh_all.py", ["--skip", "history", "mto", "announcements", "earnings", "journal", "--no-prices-step"]), ("shadow_run.py", ["ops"]),
                                       ("scheduled_refresh.py", ["--dry-run"]), ("stock_context.py", [])])
def test_a_trendradar_home_that_disagrees_with_home_is_refused_before_anything_runs(tmp_path, tool, args):
    home, other = tmp_path / "home", tmp_path / "other-root"
    home.mkdir()
    other.mkdir()
    r = subprocess.run([PY, str(ROOT / "tools/personal" / tool), *args], env=child_env(home, TRENDRADAR_HOME=str(other)), capture_output=True, text=True, cwd=tmp_path, timeout=120)
    assert r.returncode != 0 and "refusing to run" in r.stderr
    assert list(other.iterdir()) == [] and not (home / "Library").exists()                    # nothing was created anywhere


def test_the_ops_command_on_an_empty_disposable_root_reads_only_that_root(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    r = subprocess.run([PY, str(ROOT / "tools/personal/shadow_run.py"), "ops"], env=child_env(home), capture_output=True, text=True, cwd=tmp_path, timeout=120)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["schema"] == "TR_OPERATIONS_RECEIPT_V1" and out["tally"]["ISSUED"] == 0 and out["last_refresh_steps"] is None      # an empty root: nothing issued, nothing read elsewhere
