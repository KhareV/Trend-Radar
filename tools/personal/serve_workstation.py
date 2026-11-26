#!/usr/bin/env python3
"""TrendRadar personal-workstation backend: a PERSISTENT synthetic demo world on loopback.

    serve_workstation.py seed  --home DIR --profile lab|candidates
    serve_workstation.py serve --home DIR --profile lab|candidates --port N [--copilot mock|off]

The worlds are the accepted P01-P16 (+P18 for the `candidates` profile) test fixtures: INVENTED data, a fixed fixture clock, no provider, no scan, no
scheduler, no notification. `seed` builds a workspace once and records how to reopen it; `serve` ALWAYS reopens the workspace from disk (it never
re-seeds), so state a user creates (registered experiments, locked test windows, model kills, consent, monitor rules) survives restarts. The launcher runs
`seed` as its own process first, so the very first start exercises the same reopen path as every later one.

Nothing here is authentication: it is a local capability that stays inside the workspace and is handed only to the local Next server. The server binds
127.0.0.1 and nothing else; there is deliberately no --host option."""
import argparse
import json
import os
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
BACKEND = REPO / "backend"
sys.path.insert(0, str(BACKEND))                                   # `app` and the `tests` fixture packages live under backend/

SCHEMA = "TR_PERSONAL_WORKSPACE_V1"
MARKER = ".trendradar-workspace.json"
STATE = "world-state.json"
PROFILES = ("lab", "candidates")
LEGACY = "legacy"                                                  # the original v1 app on an empty local database: no demo world, no governed stores
STOCKS = "stocks"                                                  # the v2 serving layer over the OWNER'S OWN saved scan (real data, personal local use), not the invented demo
ALL_PROFILES = PROFILES + (LEGACY, STOCKS)


def workspace_path(home: Path, profile: str) -> Path:
    return home.resolve() / "workspaces" / profile                    # always the REAL path: the worlds report resolved paths (/var is a symlink to /private/var on macOS)


def _safe_environment() -> None:
    """A personal session never scans, schedules, notifies or trades, whatever the caller's shell says."""
    os.environ.update(AUTO_SCAN_ON_STARTUP="false", DISABLE_SCHEDULER="1", STATIC_EXPORT_DIR="")      # the exporter would otherwise write into the tracked repository snapshot
    for name in ("TR_LEGACY_SCAN_ENABLED", "TR_MONITOR_DELIVERY_ENABLED"):
        os.environ.pop(name, None)


def _check_profile_and_home(home: Path, profile: str) -> None:
    if profile not in ALL_PROFILES:
        raise SystemExit(f"unknown profile {profile!r}; choose one of {', '.join(ALL_PROFILES)}")
    if not home.is_absolute():
        raise SystemExit("--home must be an absolute path")
    if home.resolve().is_relative_to(REPO.resolve()):
        raise SystemExit("--home must be OUTSIDE the repository: workstation state must never be committed or served by the frontend")


def register_root(ws: Path) -> None:
    """Declare this workspace as a personal root to the P20 boundary (validated in application code: owned by this user, mode 0700, outside the repository, no symlink on the way)."""
    from app.ops.config import register_personal_root
    register_personal_root(ws)


def resolve_env(ws: Path, state: dict) -> dict:
    """The stored store paths, made absolute against THIS workspace; anything that would leave the workspace is refused."""
    out = {}
    for key, rel in state["env"].items():
        path = (ws / rel).resolve()
        if Path(rel).is_absolute() or not path.is_relative_to(ws.resolve()):
            raise SystemExit(f"world-state.json names a path outside the workspace ({key}); refusing to open it")
        out[key] = str(path)
    return out


def read_state(ws: Path) -> dict | None:
    try:
        marker = json.loads((ws / MARKER).read_text())
        state = json.loads((ws / STATE).read_text())
    except (OSError, ValueError):
        return None
    return state if marker.get("schema") == SCHEMA and marker.get("complete") is True else None


def _marked_complete(ws: Path) -> bool:
    try:
        return json.loads((ws / MARKER).read_text()).get("complete") is True
    except (OSError, ValueError):
        return False


def _store_files(ws: Path) -> list[str]:
    """Every database file of a workspace, relative to it (the -wal/-shm companions are not stores)."""
    return sorted(str(p.relative_to(ws)) for p in ws.rglob("*") if p.is_file() and p.suffix in (".sqlite", ".db"))


# The assistant's store is OPTIONAL: it may be missing or damaged and the copilot simply stays off; every other store holds user state and must never be re-created silently.
OPTIONAL_STORES = ("screen/assistant.sqlite",)


def seed(home: Path, profile: str, source: Path | None = None) -> Path:
    """Build the workspace if (and only if) no COMPLETE one exists. An incomplete directory is moved aside, never deleted."""
    if profile == STOCKS:
        raise SystemExit("the stocks workspace is created by publishing a scan: ./trendradar start (first run) or ./trendradar refresh")
    _check_profile_and_home(home, profile)
    ws = workspace_path(home, profile)
    if read_state(ws) is not None:
        print(f"workspace already seeded: {ws}")
        return ws
    if ws.exists() and _marked_complete(ws):
        raise SystemExit(f"{ws} is marked as a complete workspace but its state file is unreadable. Refusing to replace a workspace that may hold your data. Nothing was changed. "
                         f"Restore world-state.json from a backup (./trendradar backup list), or move the folder aside yourself to build a fresh demo workspace.")
    if ws.exists():
        aside = ws.with_name(f"{profile}.incomplete-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}")
        shutil.move(str(ws), str(aside))
        print(f"an incomplete workspace was moved aside (kept, not deleted): {aside}")
    ws.mkdir(parents=True, mode=0o700)
    started = time.time()
    _safe_environment()
    register_root(ws)
    for k in ("AI_ENABLED", "TR_ASSISTANT_FIXTURE_MODE"):
        os.environ.pop(k, None)
    from tests import p15_world as PW
    from tests import p16_world as L
    screen = ws / "screen"                                          # every store must live inside the fixture workspace or the boundary refuses it
    research = screen / "research"
    if profile == "lab":
        w = L.lab_world(research)
        lab = L.lab_store(research / "lab", w.clock)
        extra = {}
    else:
        from tests import p18_world as P18
        from sqlalchemy import create_engine
        from sqlalchemy.pool import NullPool
        from app.research.candidates import monitor as OPS
        w = P18.candidate_world(research / "w", sessions=720, signal=0.0, reversal=0.8, saved_every=5, saved_from=250)
        lab = L.lab_store(research / "lab", w.clock)
        ops_path = research / "ops.sqlite"
        OPS.OpsStore(create_engine(f"sqlite:///{ops_path}", poolclass=NullPool), w.clock, ops_path.with_suffix(".checkpoint.json")).upgrade()
        extra = {"candidate_ops_db": str(ops_path)}
    absolute = {"archive_db": str(w.root.parent / "archive.sqlite"), "archive_root": str(w.root), "lab_db": str(lab.database), **extra}
    env = {k: str(Path(v).relative_to(ws)) for k, v in absolute.items()}       # RELATIVE to the workspace: the folder can be moved, copied or restored
    os.environ.update({"TR_REPLAY_FIXTURE_MODE": "1", "TR_ARCHIVE_DB_PATH": absolute["archive_db"], "TR_ARCHIVE_ROOT": absolute["archive_root"], "TR_LAB_FIXTURE_MODE": "1", "TR_LAB_DB_PATH": absolute["lab_db"]})
    _patch_research_clocks(PW.Clock(w.clock.now))
    experiment_id = None
    if profile == "lab":
        from app.research.lab import service as S
        from app.research.lab.contracts import ExperimentSpec
        experiment_id = S.register(lab, w.store, ExperimentSpec(**L.lab_spec()))["experiment_id"]   # one experiment registered, locked, searched and evaluated once
        S.lock(lab, w.store, experiment_id)
        S.search(lab, w.store, experiment_id)
        S.run_test(lab, w.store, experiment_id)
    from tests.p20_world import build_live
    build_live(screen)                                              # the P01-P14 screen world, the mock assistant store and the P20 operations surface
    state = {"schema": SCHEMA, "profile": profile, "archive_clock": w.clock.now.isoformat(), "env": env, "experiment_id": experiment_id, "stores": _store_files(ws),
             "fixture": "p19-screen+p16-lab" if profile == "lab" else "p19-screen+p18-candidates", "seeded_at": datetime.now(timezone.utc).isoformat(),
             "seed_seconds": round(time.time() - started, 1), "data": "SYNTHETIC_INVENTED"}
    (ws / STATE).write_text(json.dumps(state, indent=1, sort_keys=True))
    (ws / MARKER).write_text(json.dumps({"schema": SCHEMA, "complete": True, "profile": profile}, indent=1))     # written LAST: no marker, no workspace
    os.chmod(ws / STATE, 0o600)
    print(f"seeded {profile} workspace in {state['seed_seconds']}s: {ws}")
    return ws


def _patch_research_clocks(clock) -> None:
    """The archive/lab fixtures were sealed with a fixed clock; reading them with the wall clock would put their publications 'in the future'."""
    import app.research.archive as archive_module
    from app.research.lab import registry as lab_registry
    original = archive_module.ArchiveStore.__init__
    archive_module.ArchiveStore.__init__ = lambda self, e, r, clock_=None, fault=None, _c=clock: original(self, e, r, clock_ or (lambda: _c.now), fault)
    lab_original = lab_registry.LabStore.__init__
    lab_registry.LabStore.__init__ = lambda self, e, clock_=None, _c=clock: lab_original(self, e, clock_ or (lambda: _c.now))


def open_world(home: Path, profile: str, copilot: str):
    """Reopen a seeded workspace WITHOUT touching its contents. Returns (app, workspace)."""
    _check_profile_and_home(home, profile)
    _summary = home.resolve() / "private-data/research/hindcast-latest/summary.json"
    if profile == "stocks" and _summary.is_file():
        os.environ["TR_HINDCAST_SUMMARY"] = str(_summary)      # aggregate hindcast results for the Forecasts page; read-only
    if profile == "stocks":
        research = home.resolve() / "private-data/research"
        for env, rel in (("TR_LONG_SUMMARY", "hindcast-latest/long-summary.json"), ("TR_FORECAST_CURRENT", "shadow/forecast-current.json"), ("TR_CONTEXT_STUDIES", "context-studies.json"), ("TR_FED_EVENTS", "news/fed-rate-events.json"), ("TR_REPLAY_SUMMARY", "replay-v18b/replay-summary.json"), ("TR_REPLAY_EXAMPLE", "replay-v18b/replay-example.json")):
            if (research / rel).is_file():
                os.environ[env] = str(research / rel)
        if (research / "shadow").is_dir():
            os.environ["TR_SHADOW_JOURNAL"] = str(research / "shadow")
        if (research / "stock-context.json").is_file():
            os.environ["TR_STOCK_CONTEXT"] = str(research / "stock-context.json")      # measured inputs per stock; read-only
        if (research / "history-max").is_dir():
            os.environ["TR_PRICE_STORE"] = str(research / "history-max")              # long price history for the chart; read-only
        os.environ["TR_SYNC_STATUS"] = str(research / "sync-status.json")      # read-only; a missing file reads as UNKNOWN for every input
        os.environ["TR_SCHEDULER_LOG"] = str(research / "scheduled-refresh-log.ndjson")      # read-only: decisions and times only (operations receipt)
    ws = workspace_path(home, profile)
    state = read_state(ws)
    if state is None:
        raise SystemExit(f"no complete {profile} workspace at {ws}; run `serve_workstation.py seed` first")
    _safe_environment()
    for k in ("AI_ENABLED", "TR_ASSISTANT_FIXTURE_MODE", "TR_ASSISTANT_PROVIDER"):
        os.environ.pop(k, None)
    from tests import p15_world as PW
    env = resolve_env(ws, state)
    missing = [rel for rel in state.get("stores", []) if rel not in OPTIONAL_STORES and not (ws / rel).is_file()]
    if missing:
        print(f"WORKSPACE INCOMPLETE: these recorded stores are missing: {', '.join(missing)}. Nothing was created or modified (a missing store is never silently re-seeded, "
              f"because that would reset your monitor rules, consents or rights ledger). Restore it from a backup (./trendradar backup list / rehearse) or move {ws} aside.", file=sys.stderr, flush=True)
        raise SystemExit(3)
    register_root(ws)
    if profile == STOCKS:
        import stocks_workspace as SWK
        SWK.open_store(ws)                                            # registers the root and the hash-verified owner grant, or refuses (exit 3); without a grant the data is RIGHTS_BLOCKED
        os.environ.pop("TR_ASSISTANT_DB_PATH", None)
        from tests import p19_world as W
        from tests.ops_fixture import activate_fixture
        screen = ws / "screen"
        W.build_context(screen)                                        # CREATE IF NOT EXISTS: opens the stores, never seeds
        os.environ["TR_OPS_SNAPSHOT_ROOT"] = str(screen / "snapshot")
        activate_fixture(screen)
        os.environ.pop("TR_OPS_ALLOW_TESTCLIENT", None)
        from app.copilot.config import register_home
        register_home(ws.parent.parent)                               # the AI key file and the owner's AI data grant are looked up here, and only here
        from app.copilot import news as _news, news_sources as _ns
        _news.configure(_ns.LocalNewsProvider(ws / "news-store.json"))  # the owner's own store: empty until they import documents or refresh feeds they allow-listed
        from app.main import app
        return app, screen
    os.environ.update({"TR_REPLAY_FIXTURE_MODE": "1", "TR_ARCHIVE_DB_PATH": env["archive_db"], "TR_ARCHIVE_ROOT": env["archive_root"], "TR_LAB_FIXTURE_MODE": "1", "TR_LAB_DB_PATH": env["lab_db"]})
    if profile == "candidates":
        os.environ.update(TR_CANDIDATE_MODELS_FIXTURE_MODE="1", TR_CANDIDATE_OPS_DB_PATH=env["candidate_ops_db"])
    _patch_research_clocks(PW.Clock(datetime.fromisoformat(state["archive_clock"])))
    from tests import p19_world as W
    from tests.ops_fixture import activate_fixture
    from app.serving.snapshot import build_snapshot
    register_root(ws)
    screen = ws / "screen"
    world = W.build_context(screen)                                 # CREATE IF NOT EXISTS: opens the stores, never seeds
    W.finance.registry_provider = lambda: world.ctx.base.registry
    W.context_service.registry_provider = lambda: world.ctx.base.registry
    if copilot == "mock":
        try:
            W.configure_assistant(screen)                           # AI_ENABLED + the deterministic MOCK provider; there is no other provider here
        except Exception as exc:                                    # noqa: BLE001 - the copilot is OPTIONAL: a damaged store must not take the workstation down
            for name in ("AI_ENABLED", "TR_ASSISTANT_FIXTURE_MODE", "TR_ASSISTANT_DB_PATH", "TR_ASSISTANT_OPTIONAL", "TR_ASSISTANT_FIXTURE_WORKSPACE", "TR_ASSISTANT_PROVIDER"):
                os.environ.pop(name, None)
            print(f"COPILOT UNAVAILABLE ({type(exc).__name__}): its store could not be opened, so the copilot is OFF for this session. Nothing was modified; "
                  f"move {screen / 'assistant.sqlite'} aside to let a new one be created.", file=sys.stderr, flush=True)
    snapshot = screen / "snapshot"
    if not snapshot.exists():
        build_snapshot(world.gens, snapshot)
    os.environ["TR_OPS_SNAPSHOT_ROOT"] = str(snapshot)
    activate_fixture(screen)
    os.environ.pop("TR_OPS_ALLOW_TESTCLIENT", None)                 # that switch exists for in-process test clients only
    from app.main import app
    return app, screen


def serve_legacy(home: Path, port: int):
    """The original app for the legacy dashboard. Its page data comes from the local snapshot; the backend is an EMPTY database and can never scan, schedule or export."""
    _check_profile_and_home(home, LEGACY)
    _safe_environment()
    for name in ("AI_ENABLED", "TR_ASSISTANT_FIXTURE_MODE", "TR_ASSISTANT_PROVIDER"):
        os.environ.pop(name, None)
    db_dir = home.resolve() / "legacy"
    db_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.environ["SQLITE_DB_PATH"] = str(db_dir / "legacy.sqlite")
    os.environ["STATIC_EXPORT_DIR"] = ""                            # the exporter would otherwise write real scan output into the tracked repository snapshot
    from app.main import app
    return app


def capability(home: Path, profile: str) -> str:
    """The workspace's local capability (kept 0600 inside the workspace); the launcher gives it to the local Next server only."""
    return (workspace_path(home, profile) / "screen" / ".ops" / "fixture.cap").read_text().strip()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=("seed", "serve"))
    ap.add_argument("--home", type=Path, required=True)
    ap.add_argument("--profile", default="lab", choices=ALL_PROFILES)
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--copilot", default="mock", choices=("mock", "off"))
    ap.add_argument("--source", type=Path, default=None, help="saved scan directory for the `stocks` profile (default: frontend/public/data)")
    a = ap.parse_args()
    if a.action == "seed":
        if a.profile == LEGACY:
            print("the legacy profile has nothing to seed")
            return
        seed(a.home, a.profile, a.source)
        return
    if not 1024 <= a.port <= 65535:
        raise SystemExit("--port must be 1024-65535")
    try:
        app = serve_legacy(a.home, a.port) if a.profile == LEGACY else open_world(a.home, a.profile, a.copilot)[0]
    except SystemExit:
        raise
    except Exception as exc:                                        # noqa: BLE001 - one actionable message instead of a stack trace into the terminal
        print(f"WORKSPACE DAMAGED OR INCOMPATIBLE ({type(exc).__name__}: {str(exc)[:200]}). Nothing was modified. Options: ./trendradar backup list / rehearse, or move "
              f"{workspace_path(a.home, a.profile)} aside to build a fresh demo workspace.", file=sys.stderr, flush=True)
        raise SystemExit(3)
    import uvicorn
    print(f"TrendRadar backend ({a.profile}, copilot {a.copilot}) listening on http://127.0.0.1:{a.port}", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=a.port, log_level="warning", access_log=False)


if __name__ == "__main__":
    main()
