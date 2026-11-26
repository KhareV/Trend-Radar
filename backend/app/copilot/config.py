"""Local, backend-only configuration for the copilot: the Groq key and settings, and the owner's explicit grant to send derived summaries to a third-party AI.

* The key lives ONLY in `<TRENDRADAR_HOME>/secrets/groq.env` (directory 0700, file 0600, owned by you, no symlink, outside the repository). It is never read from the browser,
  never put in a NEXT_PUBLIC_ variable, never logged and never returned by an API (the config object redacts itself).
* The grant is separate from the saved-data grant: that one records the owner's decision to keep and view the data; this one records the decision to send DERIVED SUMMARIES (scores,
  prices, sector counts -- not raw price history) to Groq. It is hash-verified on every use and its removal revokes access immediately."""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from dataclasses import dataclass, field
from pathlib import Path

SECRET_DIR = "secrets"
SECRET_FILE = "groq.env"
AI_GRANT_FILE = "ai-data-grant.json"
AI_GRANT_SCHEMA = "TR_OWNER_THIRD_PARTY_AI_SUMMARY_GRANT_V1"
AI_GRANT_SCOPE = "SEND_DERIVED_SUMMARIES_TO_GROQ"
AI_GRANT_TEXT = ("I, the owner of this TrendRadar workspace, decide that these derived summaries of my own saved scan may be sent to Groq to answer my questions: stock ticker, company name, "
                 "sector, last price, price change, 52-week range, technical scores, ranks and flags, risk metrics, the data provider's summary ratios (P/E, P/B, growth, debt/equity, ROE, "
                 "market capitalisation), sector averages and counts, and the questions and context I type, and, if I later connect a news source, the search words the assistant uses. "
                 "Never raw price history. This is my personal decision for personal use. It does not grant anyone else any right, it does not resolve the original data provider's terms, "
                 "and I can revoke it by deleting this file.")
KNOWN_KEYS = ("GROQ_API_KEY", "GROQ_MODEL", "GROQ_ENABLED", "GROQ_MAX_TOOL_ROUNDS", "GROQ_MAX_TOOLS_PER_TURN")
_KEY_SHAPE = re.compile(r"gsk_[A-Za-z0-9]{20,}")
_MODEL_SHAPE = re.compile(r"[A-Za-z0-9._/\-]{3,80}")


class ConfigError(ValueError):
    pass


_home: Path | None = None


def register_home(home: Path) -> None:
    """Called once by the personal workstation. Without it the copilot is unconfigured (never reads a default location)."""
    global _home
    _home = Path(home)


def home() -> Path | None:
    return _home


@dataclass(frozen=True)
class GroqConfig:
    api_key: str = field(repr=False)
    model: str | None
    enabled: bool
    max_tool_rounds: int
    max_tools_per_turn: int

    def __repr__(self) -> str:                                  # the key can never reach a log through repr()
        return f"GroqConfig(model={self.model!r}, enabled={self.enabled}, key=<redacted>)"


def _check_private(path: Path, directory: bool) -> None:
    st = os.lstat(path)
    if stat.S_ISLNK(st.st_mode):
        raise ConfigError(f"{path.name} is a symlink")
    if st.st_uid != os.getuid():
        raise ConfigError(f"{path.name} is not owned by you")
    if directory and not stat.S_ISDIR(st.st_mode) or not directory and not stat.S_ISREG(st.st_mode):
        raise ConfigError(f"{path.name} has the wrong type")
    if st.st_mode & 0o077:
        raise ConfigError(f"{path.name} must not be readable by anyone else (chmod {'700' if directory else '600'})")


def secret_path(base: Path | None = None) -> Path:
    b = base or _home
    if b is None:
        raise ConfigError("no workspace registered")
    return b / SECRET_DIR / SECRET_FILE


def load_config(base: Path | None = None) -> GroqConfig | None:
    """The parsed settings, None if no key file exists, ConfigError if it exists but is unsafe or malformed. The key is never taken from the process environment."""
    path = secret_path(base)
    if not path.exists() and not path.is_symlink():
        return None
    _check_private(path.parent, True)
    _check_private(path, False)
    values: dict[str, str] = {}
    try:
        text = path.read_text()
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"{path.name} could not be read") from exc
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        name, sep, val = line.partition("=")
        name, val = name.strip(), val.strip().strip("\"'")
        if not sep or name not in KNOWN_KEYS:
            raise ConfigError(f"unrecognised line in {SECRET_FILE}")
        values[name] = val
    key = values.get("GROQ_API_KEY", "")
    if not _KEY_SHAPE.fullmatch(key):
        raise ConfigError("GROQ_API_KEY is missing or not in the expected gsk_... form")
    model = values.get("GROQ_MODEL") or None
    if model is not None and not _MODEL_SHAPE.fullmatch(model):
        raise ConfigError("GROQ_MODEL is not a valid model id")
    def bounded(name: str, default: int, lo: int, hi: int) -> int:
        try:
            v = int(values.get(name, default))
        except ValueError as exc:
            raise ConfigError(f"{name} must be a number") from exc
        return max(lo, min(hi, v))
    return GroqConfig(key, model, values.get("GROQ_ENABLED", "true").lower() == "true", bounded("GROQ_MAX_TOOL_ROUNDS", 5, 1, 8), bounded("GROQ_MAX_TOOLS_PER_TURN", 8, 1, 12))


def write_key_file(base: Path, key: str, model: str | None = None) -> Path:
    """Used by `./trendradar ai setup` (the key is typed into a hidden prompt, never passed on a command line)."""
    if not _KEY_SHAPE.fullmatch(key):
        raise ConfigError("that does not look like a Groq key (gsk_...)")
    if model is not None and not _MODEL_SHAPE.fullmatch(model):
        raise ConfigError("that is not a valid model id")
    d = base / SECRET_DIR
    if d.is_symlink() or (d.exists() and not d.is_dir()):
        raise ConfigError("the secrets folder is a symlink or not a folder")
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    _check_private(d, True) if d.stat().st_mode & 0o077 == 0 else os.chmod(d, 0o700)
    p = d / SECRET_FILE
    if p.is_symlink():
        raise ConfigError("the key file is a symlink")
    tmp = d / f".{SECRET_FILE}.{os.getpid()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)      # never follows a link, never exists with looser permissions
    try:
        with os.fdopen(fd, "w") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(f"GROQ_API_KEY={key}\nGROQ_ENABLED=true\n" + (f"GROQ_MODEL={model}\n" if model else ""))
        os.replace(tmp, p)
    finally:
        if tmp.exists():
            tmp.unlink()
    return p


# ---------------------------------------------------------------- the owner's third-party-AI grant
def ai_grant_body() -> dict:
    return {"schema": AI_GRANT_SCHEMA, "scope": AI_GRANT_SCOPE, "text": AI_GRANT_TEXT, "text_sha256": hashlib.sha256(AI_GRANT_TEXT.encode()).hexdigest()}


def ai_grant_path(workspace: Path) -> Path:
    return workspace / AI_GRANT_FILE


def ai_data_allowed(workspace: Path | None = None) -> bool:
    """True only while a valid grant file for the exact, current statement exists in the workspace. Re-read on every call."""
    ws = workspace or (None if _home is None else _home / "workspaces" / "stocks")
    if ws is None:
        return False
    gp = ai_grant_path(ws)
    try:
        if gp.is_symlink():
            return False                                          # the grant must be the owner's own file, not a link to something else
        rec = json.loads(gp.read_text())
    except (OSError, ValueError):
        return False
    return (isinstance(rec, dict) and rec.get("schema") == AI_GRANT_SCHEMA and rec.get("scope") == AI_GRANT_SCOPE and rec.get("text") == AI_GRANT_TEXT
            and rec.get("text_sha256") == hashlib.sha256(AI_GRANT_TEXT.encode()).hexdigest())
