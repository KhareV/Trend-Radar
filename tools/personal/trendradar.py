#!/usr/bin/env python3
"""TrendRadar personal workstation launcher: ONE command to start, check, stop and back up a private, single-user, loopback-only installation.

    ./trendradar doctor                      read-only checks, actionable messages
    ./trendradar build                       build the production frontend for the workstation flags (explicit, a few minutes)
    ./trendradar start [--frontend auto|prod|dev] [--detach] [--open] [--profile lab|candidates] [--frontend auto|prod|dev] [--detach] [--open]
    ./trendradar status [--json]
    ./trendradar stop
    ./trendradar logs [backend|frontend|supervisor]
    ./trendradar backup create|list|verify|rehearse     (workstation must be stopped; see docs/PERSONAL_USE_GUIDE.md)
    ./trendradar data status|adopt-private|verify-private   (the legacy real-data snapshot; adopt-private COPIES it outside the repository)

What it does NOT do, by design: it never installs a login item or background service, never scans, schedules, notifies or trades, never contacts a market-data,
research or AI provider, never opens a public listener, never touches Git, and never deletes your data. The data shown by `start` is INVENTED fixture data unless
the banner says otherwise; see docs/PERSONAL_USE_ASSESSMENT.md for exactly what is real, synthetic, disabled or blocked."""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import ipaddress
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PERSONAL = Path(__file__).resolve().parent
BACKEND_PY = REPO / "backend" / ".venv312" / "bin" / "python"
FRONTEND = REPO / "frontend"
HOME = Path(os.environ.get("TRENDRADAR_HOME") or Path.home() / "Library" / "Application Support" / "TrendRadar").expanduser().resolve()
PROFILES = ("lab", "candidates")
UIS = ("unified", "demo", "legacy")             # `unified` is the product; `demo` and `legacy` remain only as internal regression modes ("stocks" is accepted as an alias of unified)
LOOPBACK = "127.0.0.1"
DEFAULT_BACKEND_PORT, DEFAULT_FRONTEND_PORT = 8000, 3000
CLEAN_ENV_KEYS = ("PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LC_ALL", "LC_CTYPE", "TERM", "TZ", "TMPDIR")   # nothing else is inherited: no tokens, no provider keys, no TR_ flags
# Build-time frontend switches for the personal workstation. EVENT_STUDIES is NOT included: the P17 world cannot be reopened from disk (see the assessment).
FRONTEND_FLAGS = {"NEXT_PUBLIC_TR_V2_ENABLED": "1", "NEXT_PUBLIC_TR_V2_FIXTURE_MODE": "1", "NEXT_PUBLIC_TR_V2_EVIDENCE": "1", "NEXT_PUBLIC_TR_V2_CONTEXT": "1", "NEXT_PUBLIC_TR_V2_KNOWLEDGE": "1",
                  "NEXT_PUBLIC_TR_V2_RESEARCH": "1", "NEXT_PUBLIC_TR_V2_RELATIONSHIPS": "1", "NEXT_PUBLIC_TR_V2_MONITOR": "1", "NEXT_PUBLIC_TR_V2_OPS": "1",
                  "NEXT_PUBLIC_TR_V2_REPLAY": "1", "NEXT_PUBLIC_TR_V2_LAB": "1", "NEXT_PUBLIC_TR_V2_CANDIDATES": "1", "NEXT_PUBLIC_TR_V2_ASSISTANT": "1"}


# ------------------------------------------------------------------ paths and small helpers
def run_dir() -> Path:
    return HOME / "run"


def logs_dir() -> Path:
    return HOME / "logs"


def state_file() -> Path:
    return run_dir() / "state.json"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def private_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    os.chmod(path, 0o700)
    return path


def clean_env(extra: dict | None = None) -> dict:
    env = {k: os.environ[k] for k in CLEAN_ENV_KEYS if k in os.environ}
    env.update(extra or {})
    return env


def backend_url(port: int) -> str:
    return f"http://{LOOPBACK}:{port}"


# The unified product: the ORIGINAL application pages (leaderboard, stock page, sectors, compare, watchlist) running on the v2 data source (pinned, verified generations), plus Forecasts and Research.
# The v2 research feature flags stay OFF: nothing is switched on without real data behind it.
UNIFIED_FLAGS = {"NEXT_PUBLIC_TR_UNIFIED": "1", "NEXT_PUBLIC_TR_DATA_SOURCE": "v2"}


def build_flags(port: int, ui: str = "demo") -> dict:
    """`demo` = the v2 interface over the synthetic demo world. `stocks` = the v2 interface over YOUR saved scan. `legacy` = the original dashboard (no v2 flags)."""
    base = {"demo": FRONTEND_FLAGS, "unified": UNIFIED_FLAGS}.get(ui, {})
    return {**base, "NEXT_PUBLIC_BACKEND_URL": backend_url(port), "TR_LEGACY_DATA_GUARD": "1", "NEXT_PUBLIC_TR_NO_TELEMETRY": "1", "NEXT_PUBLIC_TR_PERSONAL": "1"}


def flags_digest(flags: dict) -> str:
    return hashlib.sha256(json.dumps(flags, sort_keys=True).encode()).hexdigest()


def http_get(url: str, timeout: float = 3.0, headers: dict | None = None) -> tuple[int, bytes]:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))           # never through a proxy
    try:
        with opener.open(urllib.request.Request(url, headers=headers or {}), timeout=timeout) as r:
            return r.status, r.read(65536)
    except urllib.error.HTTPError as exc:
        return exc.code, b""
    except (OSError, ValueError):
        return 0, b""


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def command_of(pid: int) -> str:
    r = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True)
    return r.stdout.strip()


def proc_start(pid: int) -> str:
    """The process start time as `ps` prints it: with the pid it identifies one process even after the OS recycles the pid number."""
    return subprocess.run(["ps", "-p", str(pid), "-o", "lstart="], capture_output=True, text=True).stdout.strip()


def is_ours(pid: int, start: str | None = None) -> bool:
    """A recorded supervisor pid is only trusted if it is still THIS launcher script AND (when recorded) the same process instance."""
    if not pid_alive(pid):
        return False
    script = os.path.realpath(__file__)
    if not any(os.path.realpath(tok) == script for tok in command_of(pid).split() if tok.endswith(".py")):      # real files, not spellings: the launcher may be run through a symlinked path
        return False
    return start is None or proc_start(pid) == start


def child_ours(pid, start: str | None, *needles: str) -> bool:
    """A recorded backend/frontend pid is only trusted when its command line carries every needle (this home / this port) and, if a start time was recorded, the start time
    matches. A state written by an older launcher has no start time; the specific needles still identify our process."""
    if not pid or not needles or not pid_alive(pid) or (start is not None and proc_start(pid) != start):
        return False
    cmd = command_of(pid)
    return all(n in cmd for n in needles)


_LOCK_FD = None


def acquire_lock() -> bool:
    """One launcher operation at a time per state directory (start, backup). The kernel drops the lock if the process dies, however it dies."""
    global _LOCK_FD
    private_dir(HOME)
    fd = os.open(HOME / ".lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return False
    _LOCK_FD = fd
    return True


def recorded_children(state: dict) -> list[str]:
    out = []
    if child_ours(state.get("backend_pid"), state.get("backend_start"), "serve_workstation", f"--home {state.get('home', HOME)}"):
        out.append(f"backend (pid {state['backend_pid']})")
    if child_ours(state.get("frontend_pid"), state.get("frontend_start"), "local-server.mjs", f"--port {state.get('frontend_port')}"):
        out.append(f"frontend (pid {state['frontend_pid']})")
    return out


def descendants(root_pids) -> set[int]:
    out = subprocess.run(["ps", "-axo", "pid=,ppid="], capture_output=True, text=True).stdout
    children: dict[int, list[int]] = {}
    for line in out.splitlines():
        try:
            pid, ppid = (int(x) for x in line.split())
        except ValueError:
            continue
        children.setdefault(ppid, []).append(pid)
    seen, stack = set(), list(root_pids)
    while stack:
        pid = stack.pop()
        if pid in seen:
            continue
        seen.add(pid)
        stack.extend(children.get(pid, []))
    return seen


def listeners(pids) -> list[tuple[int, str, str]]:
    """(pid, command, address:port) for every TCP LISTEN socket owned by these pids (read-only `lsof`)."""
    pids = sorted(pids)
    if not pids:
        return []
    r = subprocess.run(["lsof", "-nP", "-iTCP", "-sTCP:LISTEN", "-a", "-p", ",".join(map(str, pids)), "-Fpcn"], capture_output=True, text=True)
    found, pid, cmd = [], 0, ""
    for line in r.stdout.splitlines():
        if line.startswith("p"):
            pid = int(line[1:])
        elif line.startswith("c"):
            cmd = line[1:]
        elif line.startswith("n"):
            found.append((pid, cmd, line[1:]))
    return found


def is_loopback_address(name: str) -> bool:
    """True only for a literal loopback IP (v4 127.0.0.0/8 or v6 ::1). A wildcard (`*`), a hostname, a LAN address or anything unparsable is NOT loopback."""
    host = name.rsplit(":", 1)[0].strip("[]")
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def non_loopback(found) -> list[tuple[int, str, str]]:
    return [x for x in found if not is_loopback_address(x[2])]


def port_owner(port: int) -> str:
    r = subprocess.run(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-Fpc"], capture_output=True, text=True)
    pid = next((l[1:] for l in r.stdout.splitlines() if l.startswith("p")), "?")
    cmd = next((l[1:] for l in r.stdout.splitlines() if l.startswith("c")), "unknown process")
    return f"{cmd} (pid {pid})"


def port_free(port: int) -> bool:
    if subprocess.run(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"], capture_output=True, text=True).stdout.strip():
        return False                                                       # ANY listener, including a wildcard one that a loopback bind would sit beside and shadow
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((LOOPBACK, port))
        except OSError:
            return False
    return True


FONT_NOTE = ("the app uses next/font/google (IBM Plex). The FIRST development compile with a cold cache, and `./trendradar build`, download those font files once from "
             "fonts.googleapis.com / fonts.gstatic.com (Google). Nothing else leaves this Mac, the browser never contacts a third party, and a production `start` after `build` fetches nothing.")


# ------------------------------------------------------------------ doctor
class Check:
    def __init__(self):
        self.rows: list[tuple[str, str, str]] = []

    def add(self, level: str, name: str, detail: str = ""):
        self.rows.append((level, name, detail))

    @property
    def failed(self) -> bool:
        return any(level == "FAIL" for level, _, _ in self.rows)

    def print(self):
        for level, name, detail in self.rows:
            print(f"  [{level:4}] {name}" + (f" — {detail}" if detail else ""))


def snapshot_info(base: Path | None = None) -> dict:
    status = (base or FRONTEND / "public" / "data") / "status.json"
    if not status.is_file():
        return {"present": False}
    try:
        s = json.loads(status.read_text())
        last = s.get("last_completed_at") or ""
        age = (datetime.now() - datetime.fromisoformat(last)).days if last else None
        return {"present": True, "last_completed_at": last, "age_days": age, "tickers": s.get("tickers_scanned")}
    except (ValueError, OSError):
        return {"present": True, "unreadable": True}


def fresh_scan_dir() -> Path:
    return HOME / "private-data" / "fresh-scan" / "export"


def import_source() -> Path:
    """Where the owner's saved scan is read from (read-only): the newest private refresh if there is one, else a private copy if one was adopted, else the repository's frontend/public/data."""
    if (fresh_scan_dir() / "leaderboard.json").is_file():
        return fresh_scan_dir()
    return private_legacy_dir() if private_legacy_dir().is_dir() else FRONTEND / "public" / "data"


def private_legacy_dir() -> Path:
    return HOME / "private-data" / "legacy-snapshot"


def legacy_source(choice: str, ui: str = "legacy") -> tuple[str, dict]:
    """-> (effective mode, environment for the frontend server). `public` is today's behaviour (frontend/public/data); `private` is a copy outside the repository; `off` hides
    the legacy market data completely. `auto`: the demo interface is purely synthetic, so legacy data is OFF there; the legacy interface prefers an adopted private copy."""
    mode = choice
    if choice == "auto":
        mode = "off" if ui in ("demo", "unified") else ("private" if private_legacy_dir().is_dir() else "public")
    if mode == "private":
        if not private_legacy_dir().is_dir():
            raise RuntimeError(f"no private copy at {private_legacy_dir()}: run ./trendradar data adopt-private first")
        return "private", {"TR_LEGACY_DATA": str(private_legacy_dir())}
    if mode == "off":
        return "off", {"TR_LEGACY_DATA": "off"}
    return "public", {}


def node_version() -> tuple[str | None, str]:
    exe = shutil.which("node")
    if not exe:
        return None, ""
    return subprocess.run([exe, "--version"], capture_output=True, text=True).stdout.strip().lstrip("v"), exe


def doctor(ports=(DEFAULT_BACKEND_PORT, DEFAULT_FRONTEND_PORT), profile: str = "lab") -> Check:
    c = Check()
    if BACKEND_PY.is_file():
        v = subprocess.run([str(BACKEND_PY), "--version"], capture_output=True, text=True).stdout.strip()
        c.add("OK" if v.startswith("Python 3.12") else "FAIL", "backend Python", f"{v} ({BACKEND_PY})" if v.startswith("Python 3.12") else f"{v}; the project is verified on Python 3.12: create backend/.venv312 (see the guide)")
        imp = subprocess.run([str(BACKEND_PY), "-c", "import fastapi, uvicorn, sqlalchemy, pydantic"], capture_output=True, text=True)
        c.add("OK" if imp.returncode == 0 else "FAIL", "backend dependencies", "" if imp.returncode == 0 else "install: backend/.venv312/bin/python -m pip install -r backend/requirements.txt")
    else:
        c.add("FAIL", "backend Python", f"{BACKEND_PY} not found; create it: python3.12 -m venv backend/.venv312 && backend/.venv312/bin/python -m pip install -r backend/requirements.txt")
    nv, _ = node_version()
    want = (REPO / ".node-version").read_text().strip() if (REPO / ".node-version").is_file() else ""
    if nv is None:
        c.add("FAIL", "Node.js", "not found on PATH; install the version in .node-version")
    else:
        c.add("OK" if not want or nv.split(".")[0] == want.split(".")[0] else "WARN", "Node.js", f"{nv}" + (f" (project pins {want})" if want and nv != want else ""))
    nx = FRONTEND / "node_modules" / "next" / "package.json"
    c.add("OK" if nx.is_file() else "FAIL", "frontend dependencies", "" if nx.is_file() else "run: cd frontend && npm ci")
    c.add("INFO", "network on first compile", FONT_NOTE)
    stamp = build_stamp()
    c.add("OK" if stamp else "INFO", "production frontend build", (f"present ({stamp['built_at']})" + ("; STALE: the sources changed since, so `start` uses the development server until you run ./trendradar build" if sources_newer_than_build() else "")) if stamp else "none: `start` will use the development server (slower first page loads); run ./trendradar build for the fast one")
    try:
        private_dir(HOME)
        probe = HOME / f".write-probe-{os.getpid()}"
        probe.write_text("ok")
        probe.unlink()
        c.add("OK", "state directory", f"{HOME} (private, 0700)")
    except OSError as exc:
        c.add("FAIL", "state directory", f"{HOME} is not writable: {exc}")
    if HOME.resolve().is_relative_to(REPO.resolve()):
        c.add("FAIL", "state directory location", "it must be OUTSIDE the repository (nothing personal may be committed or served by the frontend)")
    for port in ports:
        if port_free(port):
            c.add("OK", f"port {port}", "free on 127.0.0.1")
        else:
            running = read_state()
            mine = running and running.get("supervisor_pid") and is_ours(running["supervisor_pid"], running.get("supervisor_start")) and port in (running.get("backend_port"), running.get("frontend_port"))
            c.add("OK" if mine else "FAIL", f"port {port}", "in use by this workstation" if mine else f"in use by {port_owner(port)}; stop it or pass another port")
    if not shutil.which("lsof"):
        c.add("WARN", "lsof", "not found: the listener audit after start cannot run, so start will refuse")
    risky = sorted(k for k in os.environ if re.search(r"(API_KEY|TOKEN|SECRET)", k) and k.startswith(("OPENAI", "ANTHROPIC", "GOOGLE", "AWS", "AZURE", "GITHUB", "NPM")))
    c.add("INFO" if risky else "OK", "credentials in your shell", ("present but NOT passed to the workstation (it starts with a clean environment): " + ", ".join(risky)) if risky else "none seen")
    if os.environ.get("AUTO_SCAN_ON_STARTUP", "").lower() == "true":
        c.add("INFO", "AUTO_SCAN_ON_STARTUP=true in your shell", "ignored: the workstation always starts with scans and the scheduler off")
    snap = snapshot_info()
    if snap.get("present") and not snap.get("unreadable"):
        c.add("WARN", "legacy dashboard data", f"a real-data snapshot from {snap.get('last_completed_at', '?')[:10]} ({snap.get('age_days', '?')} days old, {snap.get('tickers')} tickers) is read from frontend/public/data; its redistribution rights are undocumented. Viewing it locally only; never publish it (docs/PERSONAL_USE_ASSESSMENT.md)")
    elif not snap.get("present"):
        c.add("INFO", "legacy dashboard data", "no snapshot present: the legacy dashboard will show its empty state")
    ws = HOME / "workspaces" / profile
    c.add("INFO", f"demo workspace ({profile})", "seeded" if (ws / ".trendradar-workspace.json").is_file() else "not yet seeded: the first start builds it (invented data)")
    return c


# ------------------------------------------------------------------ build stamp and state
def build_stamp() -> dict | None:
    f = FRONTEND / ".next" / "trendradar-build.json"
    try:
        s = json.loads(f.read_text())
    except (OSError, ValueError):
        return None
    try:
        current = (FRONTEND / ".next" / "BUILD_ID").read_text().strip()
    except OSError:
        return None
    return s if s.get("build_id") == current else None             # the stamp vouches only for the exact build it was written for (any other `next build` replaces .next)


SOURCE_DIRS = ("app", "components", "lib", "public", "shared")
SOURCE_FILES = ("proxy.ts", "next.config.js", "package.json", "package-lock.json", "tsconfig.json", "tailwind.config.js", "postcss.config.js")


def sources_newer_than_build() -> bool:
    """True when any frontend source changed after the production build was made (so `start` must not serve a stale UI). The refreshable data snapshot is not source."""
    marker = FRONTEND / ".next" / "BUILD_ID"
    try:
        built = marker.stat().st_mtime
    except OSError:
        return False
    candidates = [FRONTEND / n for n in SOURCE_FILES]
    for d in SOURCE_DIRS:
        for root, dirs, files in os.walk(FRONTEND / d):
            dirs[:] = [x for x in dirs if x not in ("node_modules", ".next") and not (d == "public" and x == "data" and Path(root) == FRONTEND / "public")]
            candidates += [Path(root) / f for f in files]
    for p in candidates:
        try:
            if p.stat().st_mtime > built:
                return True
        except OSError:
            continue
    return False


def stamp_matches(port: int, ui: str = "demo") -> bool:
    s = build_stamp()
    return bool(s and s.get("flags_sha256") == flags_digest(build_flags(port, ui)) and not sources_newer_than_build())


def read_state() -> dict | None:
    try:
        return json.loads(state_file().read_text())
    except (OSError, ValueError):
        return None


def write_state(state: dict) -> None:
    private_dir(run_dir())
    tmp = state_file().with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1, sort_keys=True))
    os.chmod(tmp, 0o600)
    os.replace(tmp, state_file())


def clear_state() -> None:
    state_file().unlink(missing_ok=True)


# ------------------------------------------------------------------ process control
def spawn(name: str, args: list[str], cwd: Path, env: dict) -> subprocess.Popen:
    private_dir(logs_dir())
    log = logs_dir() / f"{name}.log"
    if log.exists() and log.stat().st_size:
        os.replace(log, log.with_suffix(".log.prev"))
    handle = open(log, "wb")
    os.chmod(log, 0o600)
    return subprocess.Popen(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=handle, stderr=subprocess.STDOUT, start_new_session=True)


def _group_alive(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return False          # macOS answers EPERM for a group whose only members are exiting/zombie; for a group WE started that means "gone"
    return True


def terminate_group(target, timeout: float = 10.0) -> None:
    """SIGTERM then SIGKILL a process group we started. Never raises: one failed cleanup step must not stop the next."""
    pid = target.pid if hasattr(target, "pid") else int(target)
    try:
        pgid = os.getpgid(pid)
    except (ProcessLookupError, PermissionError):
        return
    leader = pgid == pid                                                   # a whole group is only ever signalled when this process leads it: otherwise the group is someone else's (e.g. the user's shell)
    send = (lambda sig: os.killpg(pgid, sig)) if leader else (lambda sig: os.kill(pid, sig))
    gone = (lambda: not _group_alive(pgid)) if leader else (lambda: not pid_alive(pid))
    for sig, wait in ((signal.SIGTERM, timeout), (signal.SIGKILL, 3.0)):
        try:
            send(sig)
        except (ProcessLookupError, PermissionError):
            return
        end = time.time() + wait
        while time.time() < end:
            if hasattr(target, "poll"):
                target.poll()                                          # reap the leader so it cannot linger as a zombie
            if gone():
                return
            time.sleep(0.1)


def reap_stale(state: dict) -> list[str]:
    """After an unclean exit (kill -9, crash) the supervisor is gone but its children may live on: stop only pids that still look like OUR processes."""
    reaped = []
    for key, start, needles in (("frontend_pid", "frontend_start", ("local-server.mjs", f"--port {state.get('frontend_port')}")),
                                ("backend_pid", "backend_start", ("serve_workstation", f"--home {state.get('home', HOME)}"))):
        pid = state.get(key)
        if child_ours(pid, state.get(start), *needles):                  # same pid, same start time, same home/port: a recycled pid or another home's backend is left alone
            terminate_group(pid)
            reaped.append(f"{key.split('_')[0]} (pid {pid})")
    return reaped


class StopRequested(Exception):
    """`./trendradar stop` (or Ctrl+C) arrived while the stack was still starting."""


def tail(name: str, lines: int = 15) -> str:
    f = logs_dir() / f"{name}.log"
    try:
        return "\n".join(f.read_text(errors="replace").splitlines()[-lines:])
    except OSError:
        return "(no log)"


def wait_ready(url: str, proc: subprocess.Popen, name: str, seconds: float, ok=(200,), stop=None) -> None:
    end = time.time() + seconds
    failing_since = None
    while time.time() < end:
        if stop is not None and stop():
            raise StopRequested()
        if proc.poll() is not None:
            raise RuntimeError(f"{name} exited early (code {proc.returncode}). Last log lines:\n{tail(name)}")
        status, _ = http_get(url, 2.0)
        if status in ok:
            return
        if status >= 500:
            failing_since = failing_since or time.time()
            if time.time() - failing_since > 60:
                raise RuntimeError(f"{name} keeps answering HTTP {status}. Last log lines:\n{tail(name)}")
        else:
            failing_since = None
        time.sleep(0.5)
    raise RuntimeError(f"{name} was not ready within {int(seconds)}s. Last log lines:\n{tail(name)}")


# ------------------------------------------------------------------ commands
def probe_copilot(port: int, capability: str) -> str:
    """The copilot's ACTUAL state as the running backend reports it (it degrades to OFF when its optional store is damaged)."""
    status, body = http_get(backend_url(port) + "/api/v2/assistant/capabilities", 3.0, {"x-tr-ops-fixture": capability})
    if status != 200:
        return "off"
    try:
        info = json.loads(body)
    except ValueError:
        return "off"
    return "mock" if info.get("state") == "ENABLED_FIXTURE" and info.get("ai_mode") == "MOCK" else "off"


def cmd_doctor(a) -> int:
    print("TrendRadar doctor (read-only)")
    c = doctor((a.backend_port, a.frontend_port), a.profile)
    c.print()
    print("\nResult:", "NOT READY — fix the FAIL lines" if c.failed else "ready to start")
    return 1 if c.failed else 0


def cmd_build(a) -> int:
    c = doctor((), a.profile)
    if c.failed:
        c.print()
        return 1
    flags = build_flags(a.backend_port, a.ui)
    env = clean_env({**flags, "NEXT_TELEMETRY_DISABLED": "1", "NODE_ENV": "production"})
    print("Network note: " + FONT_NOTE)
    print(f"Building the production frontend for the '{a.ui}' interface (backend {flags['NEXT_PUBLIC_BACKEND_URL']}). This takes a few minutes; nothing is started.\nThere is ONE production build slot: building replaces the previous one.")
    (FRONTEND / ".next" / "trendradar-build.json").unlink(missing_ok=True)       # the single slot is about to be replaced: a failed build must not leave a stamp that vouches for it
    r = subprocess.run([str(FRONTEND / "node_modules" / ".bin" / "next"), "build"], cwd=FRONTEND, env=env)
    if r.returncode != 0 or not (FRONTEND / ".next" / "BUILD_ID").is_file():
        print("build FAILED", file=sys.stderr)
        return 1
    (FRONTEND / ".next" / "trendradar-build.json").write_text(json.dumps({"built_at": now_iso(), "ui": a.ui, "flags_sha256": flags_digest(flags), "backend_url": flags["NEXT_PUBLIC_BACKEND_URL"],
                                                                      "build_id": (FRONTEND / ".next" / "BUILD_ID").read_text().strip()}, indent=1))
    print("build complete")
    return 0


def banner(state: dict) -> str:
    if state.get("ui") == "unified":
        try:
            ws_state = json.loads((HOME / "workspaces" / "stocks" / "world-state.json").read_text())
            bar = ws_state.get("session_date", "?")
            age = (datetime.now().date() - datetime.fromisoformat(bar).date()).days
            n = ws_state.get("stocks", "?")
        except (OSError, ValueError):
            bar, age, n = "?", "?", "?"
        return "\n".join([
            "", "TrendRadar — your NSE stock research workstation", "  " + "-" * 62,
            f"  data           : REAL NSE data from your own scan: {n} stocks, latest price bar {bar} ({age} days ago)",
            "  not live       : a saved scan, NOT current prices. Refresh from the terminal: ./trendradar refresh",
            "  forecasts      : none yet, and none invented (see the Forecasts page for exactly why)",
            "  rights         : personal local viewing only; the data source's terms are undocumented; never publish it",
            "  scans / scheduler / notifications / trades : OFF",
            f"  listeners      : {LOOPBACK} only (audited)", "  " + "-" * 62,
            f"  OPEN  {state['url']}", "  STOP  ./trendradar stop   (or Ctrl+C in this window)", ""])
    if state.get("ui") == "legacy":
        snap = snapshot_info()
        mode = state.get("legacy_data", "public")
        where = {"public": "frontend/public/data (inside the repository)", "private": "a private copy outside the repository"}.get(mode, "")
        return "\n".join([
            "", "TrendRadar personal workstation — LEGACY dashboard", "  " + "-" * 62,
            ("  data           : none (legacy data is OFF)" if mode == "off" else
             f"  data           : REAL-DATA SNAPSHOT of {snap.get('last_completed_at', '?')[:10]} ({snap.get('age_days', '?')} days old) from {where}" if snap.get("present") else "  data           : no snapshot present"),
            "  rights         : the snapshot's provider terms are UNDOCUMENTED — local viewing only, never publish it",
            "  not live       : this is a frozen scan, NOT current prices; no scan runs and none can be started from here",
            "  v2 features    : OFF in this mode (research lab, monitor server features, copilot, evidence) — use the default `--ui demo` for those",
            "  scans / scheduler / notifications / trades : OFF", f"  listeners      : {LOOPBACK} only (audited)", "  " + "-" * 62,
            f"  OPEN  {state['url']}", "  STOP  ./trendradar stop   (or Ctrl+C in this window)", ""])
    return "\n".join([
        "", "TrendRadar personal workstation", "  " + "-" * 62,
        f"  v2 data        : SYNTHETIC DEMO WORLD, profile '{state['profile']}' (invented data; not market data, not advice)",
        "  legacy data    : NOT shown in this interface (the original dashboard is `--ui legacy`)",
        f"  copilot        : {state['copilot'].upper()} (deterministic, no provider, no network)",
        "  scans / scheduler / notifications / trades : OFF",
        f"  frontend       : {state['frontend_mode']}",
        f"  listeners      : {LOOPBACK} only (audited)", "  " + "-" * 62,
        f"  OPEN  {state['url']}", "  STOP  ./trendradar stop   (or Ctrl+C in this window)", ""])


def _running(prior) -> bool:
    return bool(prior and prior.get("supervisor_pid") and is_ours(prior["supervisor_pid"], prior.get("supervisor_start")))


def cmd_start(a) -> int:
    prior = read_state()
    if _running(prior):
        print(f"TrendRadar is already running (pid {prior['supervisor_pid']}): {prior.get('url')}\nUse ./trendradar status or ./trendradar stop.", file=sys.stderr)
        return 1
    if a.detach and not a._detached:
        return detach(a)
    if not acquire_lock():
        print("Another TrendRadar start or backup is in progress for this state directory. Wait for it, or run ./trendradar status.", file=sys.stderr)
        return 1
    prior = read_state()                                              # re-read under the lock
    if _running(prior):
        print(f"TrendRadar is already running (pid {prior['supervisor_pid']}): {prior.get('url')}\nUse ./trendradar status or ./trendradar stop.", file=sys.stderr)
        return 1
    if prior:
        reaped = reap_stale(prior)                                    # an unclean exit may have left our own children running
        if reaped:
            print("Recovered from an unclean shutdown: stopped leftover " + ", ".join(reaped) + ".")
        clear_state()
    c = doctor((a.backend_port, a.frontend_port), a.profile)
    if c.failed:
        print("TrendRadar cannot start:")
        c.print()
        return 1
    if not shutil.which("lsof"):
        print("lsof is required for the listener audit", file=sys.stderr)
        return 1
    private_dir(HOME)
    try:
        legacy_mode, legacy_env = legacy_source(a.legacy_data, a.ui)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    demo = a.ui == "demo"
    v2 = a.ui in ("demo", "unified")
    profile = a.profile if demo else ("stocks" if a.ui == "unified" else a.ui)
    mode = a.frontend
    if mode == "auto":
        mode = "prod" if stamp_matches(a.backend_port, a.ui) else "dev"
    if mode == "prod" and not stamp_matches(a.backend_port, a.ui):
        print(f"No matching production build for the '{a.ui}' interface: run ./trendradar build --ui {a.ui} (or use --frontend dev).", file=sys.stderr)
        return 1
    if not demo:
        a.copilot = "off"
    if a.ui == "unified":
        first = not (HOME / "workspaces" / "stocks" / ".trendradar-workspace.json").is_file()
        print("First run: publishing your saved scan as a verified generation (about a minute) ..." if first else "Opening your saved scan ...")
    if demo:
        print(f"Preparing the {a.profile} demo workspace ({'first run builds it, ' + ('about a minute' if a.profile == 'candidates' else 'a few seconds') if not (HOME / 'workspaces' / a.profile / '.trendradar-workspace.json').is_file() else 'already seeded'})...")
    capability = ""
    if v2:
        if a.ui == "unified":
            seed_cmd = [str(BACKEND_PY), str(PERSONAL / "stocks_workspace.py"), "publish-export", "--home", str(HOME), "--source", str(import_source())]
            scan_db = HOME / "private-data" / "fresh-scan" / "ops-root" / "scan.sqlite"
            if scan_db.is_file():
                seed_cmd += ["--scan-db", str(scan_db)]
            ws_state_file = HOME / "workspaces" / "stocks" / "world-state.json"
            try:
                published = (HOME / "workspaces" / "stocks" / ".trendradar-workspace.json").is_file() and "scan_run_id" in json.loads(ws_state_file.read_text())
            except (OSError, ValueError):
                published = False
            if published:
                seed_cmd = None                                       # already published through the orchestrator: reopen, never re-publish on start
            # (a workspace from the earlier importer has no scan_run_id: it is migrated by publishing a NEW generation; the old one is kept)
        else:
            seed_cmd = [str(BACKEND_PY), str(PERSONAL / "serve_workstation.py"), "seed", "--home", str(HOME), "--profile", profile]
        if seed_cmd is not None:
            seed = subprocess.run(seed_cmd, env=clean_env({"AUTO_SCAN_ON_STARTUP": "false", "DISABLE_SCHEDULER": "1"}), capture_output=True, text=True)
            if seed.returncode != 0:
                print("workspace preparation failed:\n" + (seed.stdout + seed.stderr)[-1500:], file=sys.stderr)
                return 1
            for line in seed.stdout.splitlines():
                if "moved aside" in line or "published generation" in line:
                    print("NOTICE: " + line)                            # never displace a workspace silently
        capability = (HOME / "workspaces" / profile / "screen" / ".ops" / "fixture.cap").read_text().strip()
    backend = frontend = None
    state = {"supervisor_pid": os.getpid(), "profile": profile, "ui": a.ui, "copilot": a.copilot, "frontend_mode": mode, "backend_port": a.backend_port, "frontend_port": a.frontend_port,
             "url": f"http://{LOOPBACK}:{a.frontend_port}", "started_at": now_iso(), "ready": False, "home": str(HOME), "legacy_data": legacy_mode,
             "supervisor_start": proc_start(os.getpid())}
    stop_flag = {"stop": False}

    def on_signal(signum, _frame):
        stop_flag["stop"] = True
    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)
    try:
        write_state(state)
        print(f"Starting the backend on {backend_url(a.backend_port)} ...")
        backend = spawn("backend", [str(BACKEND_PY), str(PERSONAL / "serve_workstation.py"), "serve", "--home", str(HOME), "--profile", profile, "--port", str(a.backend_port), "--copilot", a.copilot],
                        REPO, clean_env({"AUTO_SCAN_ON_STARTUP": "false", "DISABLE_SCHEDULER": "1", "PYTHONUNBUFFERED": "1"}))
        state["backend_pid"], state["backend_start"] = backend.pid, proc_start(backend.pid)
        write_state(state)
        wait_ready(backend_url(a.backend_port) + "/api/v2/quant/methodologies", backend, "backend", 120, stop=lambda: stop_flag["stop"])       # open in both modes; the legacy /api/* routes are default-denied by P20
        if demo and a.copilot == "mock":
            state["copilot"] = probe_copilot(a.backend_port, capability)
            if state["copilot"] != "mock":
                print("note: the copilot is OFF this session (its optional store could not be opened); see ./trendradar logs backend")
        print(f"Starting the frontend ({mode}) on {state['url']} ..." + ("\n  (development mode: a cold first compile may download the IBM Plex fonts once from Google Fonts; see ./trendradar doctor)" if mode == "dev" else ""))
        fixture = {"TR_OPS_FIXTURE_MODE": "1", "TR_OPS_FIXTURE_CAPABILITY": capability} if v2 else {}
        fenv = clean_env({**build_flags(a.backend_port, a.ui), **legacy_env, **fixture, "NEXT_TELEMETRY_DISABLED": "1",
                          "PORT": str(a.frontend_port), "NODE_ENV": "production" if mode == "prod" else "development"})
        frontend = spawn("frontend", [shutil.which("node") or "node", "local-server.mjs", "start" if mode == "prod" else "dev", "--port", str(a.frontend_port)], FRONTEND, fenv)
        state["frontend_pid"], state["frontend_start"] = frontend.pid, proc_start(frontend.pid)
        write_state(state)
        wait_ready(state["url"] + "/", frontend, "frontend", 240 if mode == "dev" else 90, stop=lambda: stop_flag["stop"])
        pids = descendants([os.getpid(), backend.pid, frontend.pid]) - {os.getpid()}
        bad = non_loopback(listeners(pids))
        found = listeners(pids)
        if bad or not found:
            raise RuntimeError("listener audit FAILED (" + ("no listening sockets found" if not found else "non-loopback: " + ", ".join(f"{c} {n}" for _, c, n in bad)) + "); everything was stopped")
        state["listeners"] = sorted({n for _, _, n in found})
        state["ready"] = True
        write_state(state)
        print(banner(state))
        if a.open:
            subprocess.run(["open", state["url"]], check=False)
        while not stop_flag["stop"]:
            for proc, name in ((backend, "backend"), (frontend, "frontend")):
                if proc.poll() is not None:
                    raise RuntimeError(f"{name} stopped unexpectedly (code {proc.returncode}). Last log lines:\n{tail(name)}")
            time.sleep(0.5)
        print("Stopping TrendRadar ...")
        return 0
    except StopRequested:
        print("Stop requested while starting; nothing was left running.")
        return 0
    except RuntimeError as exc:
        print(f"\nTrendRadar stopped: {exc}", file=sys.stderr)
        return 1
    finally:
        for proc in (frontend, backend):
            if proc is not None:
                try:
                    terminate_group(proc)
                except Exception as exc:                              # noqa: BLE001 - cleanup must always reach the next step
                    print(f"warning: could not stop a child cleanly: {exc}", file=sys.stderr)
        clear_state()


def detach(a) -> int:
    private_dir(HOME)
    private_dir(logs_dir())
    args = [sys.executable, str(Path(__file__).resolve()), "start", "--_detached", "--profile", a.profile, "--frontend", a.frontend, "--copilot", a.copilot,
            "--backend-port", str(a.backend_port), "--frontend-port", str(a.frontend_port), "--legacy-data", a.legacy_data, "--ui", a.ui]
    log = open(logs_dir() / "supervisor.log", "wb")
    os.chmod(logs_dir() / "supervisor.log", 0o600)
    proc = subprocess.Popen(args, env=clean_env({"TRENDRADAR_HOME": str(HOME)}), stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    print("Starting in the background (log: ./trendradar logs supervisor) ...")
    end = time.time() + 400
    while time.time() < end:
        s = read_state()
        if s and s.get("ready"):
            print(banner(s))
            return 0
        if proc.poll() is not None:
            print("The background start failed:\n" + tail("supervisor", 25), file=sys.stderr)
            return 1
        time.sleep(1)
    print("Timed out waiting for readiness; see ./trendradar logs supervisor", file=sys.stderr)
    return 1


def cmd_status(a) -> int:
    s = read_state()
    alive = _running(s)
    out = {"running": alive, "state_directory": str(HOME)}
    if s and alive:
        pids = descendants([s["supervisor_pid"]])
        found = listeners(pids)
        b = http_get(backend_url(s["backend_port"]) + "/api/v2/quant/methodologies")[0]
        f = http_get(s["url"] + "/")[0]
        out.update({k: s.get(k) for k in ("ui", "profile", "legacy_data", "copilot", "frontend_mode", "url", "started_at", "ready", "backend_port", "frontend_port", "supervisor_pid")})
        out.update({"backend_http": b, "frontend_http": f, "listeners": sorted({n for _, _, n in found}), "all_loopback": not non_loopback(found), "healthy": b == 200 and f == 200})
    elif s:
        out["note"] = "a stale record exists (the recorded process is gone); `./trendradar start` will clear it"
    if a.json:
        print(json.dumps(out, indent=1))
    else:
        for k, v in out.items():
            print(f"{k:16}: {v}")
        if not alive:
            print("TrendRadar is not running.")
    return 0 if (alive and out.get("healthy") and out.get("all_loopback")) else (3 if not alive else 2)


def cmd_stop(a) -> int:
    s = read_state()
    if not s:
        print("TrendRadar is not running (no record).")
        return 0
    sup = s.get("supervisor_pid")
    if _running(s):
        os.kill(sup, signal.SIGTERM)
        end = time.time() + 30
        while time.time() < end and pid_alive(sup):
            time.sleep(0.2)
        if pid_alive(sup):
            print("The supervisor did not exit in time; stopping its processes directly.")
            for key in ("frontend_pid", "backend_pid"):
                if s.get(key):
                    terminate_group(s[key])
            terminate_group(sup)                                           # signals the whole group only if the supervisor leads it
    reap_stale(s)                                                          # whatever of OURS is left (same pid, start time, home and port); anything else is never touched
    left = recorded_children(s)
    if left:
        print("Could not stop " + " and ".join(left) + "; the state record was kept so a later `stop` can retry. Look at: ps -p <pid>", file=sys.stderr)
        return 1
    clear_state()
    for port in (s.get("backend_port"), s.get("frontend_port")):
        if port and not port_free(port):
            print(f"warning: port {port} is still in use by {port_owner(port)}", file=sys.stderr)
            return 1
    print("TrendRadar stopped. Your data is unchanged.")
    return 0


def cmd_refresh(a) -> int:
    s = read_state()
    if _running(s) or recorded_children(s or {}):
        print("Stop TrendRadar first (./trendradar stop): a refresh publishes a new generation into the workspace.", file=sys.stderr)
        return 1
    if not a.yes_contact_yahoo:
        print("""This is the ONE command that contacts a market-data provider. It runs the original scanner once: it downloads prices and fundamentals for ~500 NSE stocks from
Yahoo Finance (through yfinance), computes the scores, and publishes the result as a NEW generation in your stocks workspace (the old one is kept).
Everything it writes goes to a private folder outside the repository; the tracked frontend/public/data is not touched; nothing is scheduled, sent or traded.
Yahoo's terms for this use are undocumented: it is your decision for personal local viewing. It takes several minutes.
After the scan it also synchronises the research inputs (public NSE archive and announcements feed on nseindia.com, and Yahoo history if it is behind; the history step can take 40-60 minutes). Use --skip-research-sync to scan only.

To go ahead:   ./trendradar refresh --yes-contact-yahoo""")
        return 2
    if not acquire_lock():
        print("Another TrendRadar operation is in progress for this state directory.", file=sys.stderr)
        return 1
    r = subprocess.run([str(BACKEND_PY), str(PERSONAL / "refresh_scan.py"), "--home", str(HOME), "--yes-contact-yahoo"])
    if r.returncode != 0:
        subprocess.run([str(BACKEND_PY), str(PERSONAL / "refresh_all.py"), "--prices-failed"])     # record honestly that prices are NOT fresh (the rest is skipped)
        return r.returncode
    snap = snapshot_info(fresh_scan_dir())                      # refresh_scan.py has already published the new generation (atomically, last good kept on failure)
    print(f"Done. Your stocks now use the scan of {str(snap.get('last_completed_at', '?'))[:10]}.")
    if not a.skip_research_sync:
        print("Now synchronising the research inputs (history if behind, NSE delivery files, NSE announcements, prospective journal). A failure here never affects the scan above; see ./trendradar status.")
        rs = subprocess.run([str(BACKEND_PY), str(PERSONAL / "refresh_all.py")])
        if rs.returncode != 0:
            print("The research synchronisation reported a problem (details above). Your stocks are unaffected.", file=sys.stderr)
    print("Start with ./trendradar start")
    return 0


def cmd_logs(a) -> int:
    print(tail(a.which, a.lines))
    return 0


def file_hashes(root: Path) -> dict[str, str]:
    out = {}
    for f in sorted(root.rglob("*")):
        if f.is_file() and f.name != "MANIFEST.sha256":
            out[str(f.relative_to(root))] = hashlib.sha256(f.read_bytes()).hexdigest()
    return out


def cmd_news(a) -> int:
    argv = [str(BACKEND_PY), str(PERSONAL / "news_cli.py"), a.what] + ([a.sub] if a.sub else []) + ["--home", str(HOME)]
    for flag, val in (("--file", a.file), ("--publisher", a.publisher), ("--ticker", a.ticker), ("--url", a.url), ("--published", a.published), ("--title", a.title), ("--id", a.id), ("--kind", a.kind)):
        if val:
            argv += [flag, val]
    argv += (["--ai-ok"] if a.ai_ok else []) + (["--yes-contact-feeds"] if a.yes_contact_feeds else [])
    return subprocess.run(argv, env=clean_env({"AUTO_SCAN_ON_STARTUP": "false", "DISABLE_SCHEDULER": "1"})).returncode


def cmd_ai(a) -> int:
    """Owner-run helper for the optional Groq assistant. The key is typed into a hidden prompt inside ai_setup.py; it never appears on a command line or in this process's arguments."""
    if a.what == "eval":
        argv = [str(BACKEND_PY), str(PERSONAL / "ai_eval.py"), "--home", str(HOME)] + (["--yes-contact-groq"] if a.yes_contact_groq else [])
        return subprocess.run(argv, env=clean_env({"AUTO_SCAN_ON_STARTUP": "false", "DISABLE_SCHEDULER": "1"})).returncode
    argv = [str(BACKEND_PY), str(PERSONAL / "ai_setup.py"), a.what, "--home", str(HOME)]
    if a.provider:
        argv += ["--provider", a.provider]
    for flag, on in (("--confirm", a.confirm), ("--remove-key", a.remove_key), ("--yes-contact-groq", a.yes_contact_groq), ("--yes-contact", a.yes_contact)):
        if on:
            argv.append(flag)
    if a.model:
        argv += ["--model", a.model]
    return subprocess.run(argv, env=clean_env({"AUTO_SCAN_ON_STARTUP": "false", "DISABLE_SCHEDULER": "1"})).returncode


def cmd_data(a) -> int:
    src, dst = FRONTEND / "public" / "data", private_legacy_dir()
    if a.what == "status":
        snap = snapshot_info()
        tracked = subprocess.run(["git", "ls-files", "--", "frontend/public/data"], cwd=REPO, capture_output=True, text=True).stdout.split()
        print(f"repository copy : {src} — {len(tracked)} tracked files; last scan {snap.get('last_completed_at', 'n/a')}")
        print(f"private copy    : {dst} — {'present' if dst.is_dir() else 'not created (./trendradar data adopt-private)'}")
        print("provider/rights : yfinance (Yahoo) via the legacy scanner; every use is UNKNOWN in docs/DATA_SOURCES_AND_RIGHTS.md — local viewing only, never publish it")
        return 0
    if a.what == "adopt-private":
        if not src.is_dir():
            print("no repository snapshot to copy", file=sys.stderr)
            return 1
        if dst.exists():
            print(f"{dst} already exists; refusing to overwrite", file=sys.stderr)
            return 1
        for f in src.rglob("*"):
            if f.is_symlink():
                print(f"refusing: the snapshot contains a symlink ({f})", file=sys.stderr)
                return 1
        private_dir(dst.parent)
        shutil.copytree(src, dst)
        for d in [dst, *[p for p in dst.rglob("*") if p.is_dir()]]:
            os.chmod(d, 0o700)
        for f in dst.rglob("*"):
            if f.is_file():
                os.chmod(f, 0o600)
        hashes = file_hashes(dst)
        if hashes != file_hashes(src):
            print("the copy does not match the source; it was left in place for inspection", file=sys.stderr)
            return 1
        (dst / "MANIFEST.sha256").write_text("".join(f"{h}  {name}\n" for name, h in hashes.items()))
        os.chmod(dst / "MANIFEST.sha256", 0o600)
        print(f"Copied {len(hashes)} files to {dst} (verified identical). NOTHING in the repository was changed, moved or deleted.")
        print("""
The repository copy is still tracked by Git and still in origin/main. Whether to stop tracking it, purge history or change the remote is YOUR decision. Exact commands, NOT executed:
  git rm -r --cached frontend/public/data          # stop tracking (files stay on disk)
  printf '\\nfrontend/public/data/\\n' >> .gitignore      # keep it from being re-added
  git commit -m "Stop tracking the legacy scan snapshot" # a commit: your call
  # Removing it from existing history and the remote needs a history rewrite + force-push (git filter-repo): destructive and visible to anyone who cloned it.
  # Check first whether the GitHub repository is public and whether any hosted deployment serves /data/*.
Then use  ./trendradar start --legacy-data private""")
        return 0
    if not dst.is_dir():
        print("no private copy", file=sys.stderr)
        return 1
    manifest = dict(reversed(line.split("  ", 1)) for line in (dst / "MANIFEST.sha256").read_text().splitlines() if line)
    ok = file_hashes(dst) == manifest
    print("private copy verified: all files match the manifest" if ok else "private copy DIFFERS from its manifest")
    return 0 if ok else 1


def cmd_backup(a) -> int:
    s = read_state()
    left = recorded_children(s) if s else []
    if _running(s) or left or not acquire_lock():
        why = ("it is running" if _running(s) else ("its " + " and ".join(left) + " still run" + ("s" if len(left) == 1 else "") if left else "another launcher operation is in progress"))
        print(f"Stop TrendRadar first (./trendradar stop): a backup is only taken from a quiescent workspace, and {why}.", file=sys.stderr)
        return 1
    args = [str(BACKEND_PY), str(PERSONAL / "backup_workstation.py"), a.what, "--home", str(HOME), "--profile", a.profile]
    if a.backup_id:
        args += ["--backup-id", a.backup_id]
    return subprocess.run(args, env=clean_env({"AUTO_SCAN_ON_STARTUP": "false", "DISABLE_SCHEDULER": "1"})).returncode


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="trendradar", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--profile", default="lab", choices=PROFILES, help="research demo world: lab (default) or candidates")
        p.add_argument("--backend-port", type=int, default=DEFAULT_BACKEND_PORT)
        p.add_argument("--frontend-port", type=int, default=DEFAULT_FRONTEND_PORT)
    for name in ("doctor", "build"):
        p = sub.add_parser(name)
        common(p)
        p.add_argument("--ui", default="unified", choices=UIS + ("stocks",))
    st = sub.add_parser("start")
    common(st)
    st.add_argument("--ui", default="unified", choices=UIS + ("stocks",), help="unified (default) = the product: the original stock pages on verified v2 data, plus Forecasts and Research. demo and legacy are internal regression modes. stocks is an alias of unified.")
    st.add_argument("--frontend", default="auto", choices=("auto", "prod", "dev"))
    st.add_argument("--copilot", default="mock", choices=("mock", "off"))
    st.add_argument("--legacy-data", default="auto", choices=("auto", "public", "private", "off"), help="source of the legacy dashboard's real-data snapshot (see ./trendradar data)")
    st.add_argument("--detach", action="store_true", help="run in the background (stop with ./trendradar stop)")
    st.add_argument("--open", action="store_true", help="open the browser when ready")
    st.add_argument("--_detached", action="store_true", help=argparse.SUPPRESS)
    ss = sub.add_parser("status")
    ss.add_argument("--json", action="store_true")
    sub.add_parser("stop")
    rf = sub.add_parser("refresh", help="ONE-SHOT: scan Yahoo Finance once and publish fresh data (the only command that uses the network)")
    rf.add_argument("--yes-contact-yahoo", action="store_true", help="required: you accept that this contacts Yahoo Finance once")
    rf.add_argument("--skip-research-sync", action="store_true", help="only scan; do not synchronise research history, NSE delivery files, NSE announcements or the prospective journal")
    lg = sub.add_parser("logs")
    lg.add_argument("which", nargs="?", default="backend", choices=("backend", "frontend", "supervisor"))
    lg.add_argument("--lines", type=int, default=40)
    dt = sub.add_parser("data", help="inspect or copy the legacy real-data snapshot")
    dt.add_argument("what", choices=("status", "adopt-private", "verify-private"))
    ai = sub.add_parser("ai", help="set up the optional Groq research assistant (key typed into a hidden prompt; nothing is sent without your explicit grant)")
    ai.add_argument("what", choices=("status", "setup", "allow-data", "allow-news", "revoke", "test", "eval", "providers"))
    ai.add_argument("--provider", choices=("groq", "cloudflare", "openrouter", "all-free"), help="which free provider (default: groq)")
    ai.add_argument("--yes-contact", action="store_true", help="test: you accept that this contacts the provider's API")
    ai.add_argument("--model", help="a Groq model id to prefer (default: chosen from what your account offers)")
    ai.add_argument("--confirm", action="store_true", help="allow-data: record your decision")
    ai.add_argument("--remove-key", action="store_true", help="revoke: also delete the stored key")
    ai.add_argument("--yes-contact-groq", action="store_true", help="test: you accept that this contacts api.groq.com")
    nw = sub.add_parser("news", help="your own local news store: import documents, allow-list feeds, refresh (nothing is fetched automatically)")
    nw.add_argument("what", choices=("status", "import", "feeds", "refresh"))
    nw.add_argument("sub", nargs="?")
    nw.add_argument("--file"); nw.add_argument("--publisher"); nw.add_argument("--ticker"); nw.add_argument("--url"); nw.add_argument("--published"); nw.add_argument("--title")  # noqa: E702
    nw.add_argument("--id"); nw.add_argument("--kind", choices=("filing", "article", "lead"))  # noqa: E702
    nw.add_argument("--yes-contact-feeds", action="store_true", help="refresh: you accept that this contacts the allow-listed feeds once")
    nw.add_argument("--ai-ok", action="store_true", help="import / feeds add: you decide this content may be processed by an AI model (default: NOT)")
    bk = sub.add_parser("backup")
    bk.add_argument("what", choices=("create", "list", "verify", "rehearse"))
    bk.add_argument("--profile", default="stocks", choices=PROFILES + ("stocks",), help="workspace to back up (default: stocks, your real data)")
    bk.add_argument("--backup-id")
    return ap


def main(argv=None) -> int:
    a = build_parser().parse_args(argv)
    if getattr(a, "ui", None) == "stocks":
        a.ui = "unified"                                          # alias kept for earlier scripts
    for port_name in ("backend_port", "frontend_port"):
        port = getattr(a, port_name, None)
        if port is not None and not 1024 <= port <= 65535:
            print(f"--{port_name.replace('_', '-')} must be 1024-65535", file=sys.stderr)
            return 2
    if getattr(a, "backend_port", None) is not None and a.backend_port == getattr(a, "frontend_port", None):
        print("backend and frontend ports must differ", file=sys.stderr)
        return 2
    return {"doctor": cmd_doctor, "build": cmd_build, "start": cmd_start, "status": cmd_status, "stop": cmd_stop, "logs": cmd_logs, "backup": cmd_backup, "data": cmd_data, "refresh": cmd_refresh, "ai": cmd_ai, "news": cmd_news}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
