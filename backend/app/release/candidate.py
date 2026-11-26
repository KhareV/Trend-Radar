"""Release-candidate identity from the ACTUAL working tree (tracked + untracked, non-ignored), independent of the Git base SHA.

The digest is NOT a Git commit and must never be presented as one. Hygiene rules (each has a test): denial is case-insensitive and applies to a symlink's TARGET;
every regular file is scanned for credentials (no suffix list, no size cutoff); nested repositories and unreadable entries are blockers, not silent omissions;
ignore rules come only from tracked .gitignore files, never from per-user or .git/info settings; assembly and verification refuse hostile paths."""
import fnmatch
import hashlib
import os
import re
import shutil
import subprocess
from pathlib import Path
from app.release.canonical import sha256_file

# Records that CITE the candidate digest or results and are therefore written after the freeze. EXACT files and directory prefixes (trailing slash) only.
# Phase rows inside IMPLEMENTATION_PROGRESS.md are pinned separately by row hash in the sealed manifest, so the exemption cannot hide an altered acceptance row.
POST_FREEZE_FILES = frozenset({"docs/phase-reports/P21.md", "release/manifest.json", "release/evaluation.json", "docs/IMPLEMENTATION_PROGRESS.md", "CLAUDE.md", "AGENTS.md",
                               "docs/CODEX_PHASE_CONTROLLER.md"})
POST_FREEZE_DIRS = ("docs/phase-reports/P21-evidence/", "release/approvals/")
POST_FREEZE_DATA_SUFFIXES = (".json", ".md", ".txt", ".csv", ".xml", ".log", ".pdf")      # a post-freeze directory may hold records, never code (not .html: it can carry script)
REAL_DATA_SUFFIXES = (".json", ".csv", ".txt", ".md")                                         # anything else under the real-data directory is hashed and scanned like code
# Real market data committed to the repository: not licensed (see docs/RISK_REGISTER.md), so it is never part of a release candidate. It is REPORTED, not hidden.
REAL_DATA_DIRS = ("frontend/public/data/",)
REPORTED_DATA_FILES = ("backend/data/nifty500.csv",)
# Never part of a candidate: credentials, private databases, caches, build output, local tooling state. Matching is on lower-cased names.
DENY_DIRS = {".git", "node_modules", ".next", "__pycache__", ".pytest_cache", ".venv", ".venv312", "venv", "env", "test-results", ".claude", ".zcode", "playwright-report", ".turbo", "out", "dist"}
SECRET_GLOBS = ["*.env.local", "*.db", "*.db-shm", "*.db-wal", "*.sqlite", "*.sqlite3", "*.pem", "*.key", "*.p12", "*.pfx", "*.jks", "*.keystore", "id_rsa*", "id_ed25519*", "id_ecdsa*",
                ".npmrc", ".pypirc", ".netrc", "credentials*", ".htpasswd", "*.env", "secrets.*", "service-account*.json", "kubeconfig*", "*.kdbx", "*.ovpn"]
GENERATED_GLOBS = ["*.log", "*.pyc", "*.pkl", "*.tsbuildinfo", ".ds_store"]
CODE_CAPABLE_GENERATED = ("*.pyc", "*.pkl")                 # executable or unpicklable: never silently omitted from a candidate
ENV_TEMPLATES = {".env.example", ".env.sample", ".env.template"}
SECRET_PATTERNS = [re.compile(p) for p in (
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----", r"\bAKIA[0-9A-Z]{16}\b", r"\bgh[pousr]_[A-Za-z0-9]{30,}\b", r"\bsk-[A-Za-z0-9_-]{32,}\b", r"\bsk_live_[A-Za-z0-9]{20,}\b", r"\bxox[abpr]-[A-Za-z0-9-]{20,}\b",
    r"\bnpm_[A-Za-z0-9]{36}\b", r"\bAIza[0-9A-Za-z_-]{35}\b", r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}",
    r"-----BEGIN PGP PRIVATE KEY BLOCK-----", r"hooks\.slack\.com/services/T[A-Z0-9]+/B[A-Z0-9]+/[A-Za-z0-9]{20,}", r"\b[rs]k_live_[A-Za-z0-9]{20,}\b", r"\bSG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}\b",
    r"\bSK[0-9a-f]{32}\b")]
SOFT_PATTERNS = [re.compile(p, re.I) for p in (
    r"://[^/\s:@\"']{2,}:([^/\s@\"']{6,})@[A-Za-z0-9.-]+",
    r"(?:password|passwd|secret|token|api[_-]?key|private[_-]?key)[A-Za-z0-9_]{0,40}[\"']?[ \t]{0,8}[:=][ \t]{0,8}[\"']?([A-Za-z0-9/+_=.\-]{8,200})(?![\w.]*[(\[])",
    r"\bBearer\s+([A-Za-z0-9._~+/=-]{20,})")]
PLACEHOLDER = re.compile(r"^(?:\$|<|\{|%|x{4,}|\*{4,}|changeme|example|your|test|dummy|fake|placeholder|secret|password|process\.env|os\.environ|none$)", re.I)
FIXTURE_WORDS = re.compile(r"secret|fixture|test|fake|dummy|sample|example|abcd|1234|note|canary|placeholder|hunter2|correct|horse|zebra|mock|redact", re.I)
CANARY_ZONES = ("backend/tests/", "docs/phase-reports/", "frontend/tests/")
PEM_BODY = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----\s*[A-Za-z0-9+/=]{40,}")          # a body is a long CONTIGUOUS base64 run; prose is made of short words
PEM_GAP = re.compile(r"\\[nr]|(?:Proc-Type|DEK-Info|Version|Comment|Charset|Hash):[^\n\r\\]*|[\s\"',#+]")          # what may sit between a header and its body: escaped newlines, legacy headers, JSON/env quoting
MACHINE_PATH = re.compile(r"/Users/[A-Za-z0-9._-]+/|/home/[A-Za-z0-9._-]+/|C:\\\\Users\\\\")
CHUNK, OVERLAP = 1 << 20, 4096


class CandidateError(RuntimeError):
    pass


def _env():
    """No GIT_* variable from the caller, no global or system configuration: the result must not depend on the operator's machine."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update({"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0", "GIT_ATTR_NOSYSTEM": "1"})
    return env


def _git(root, *args):
    """Command-line config beats the repository's own .git/config for the settings it overrides; configuration that can still run a program is REFUSED
    (_refuse_hostile_config). No command used here applies a clean/smudge filter: modification is decided by hashing, not by `--modified` or `status`."""
    return subprocess.run(["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-c", "core.untrackedCache=false", *args], cwd=root, capture_output=True, check=True, env=_env()).stdout


HOSTILE_CONFIG = ("filter.", "include.", "includeif.", "credential.", "core.attributesfile", "core.pager", "core.sshcommand", "core.askpass", "core.editor", "core.gitproxy", "protocol.ext", "core.worktree", "extensions.worktreeconfig")       # core.bare is ordinary config; bareness is checked directly with rev-parse


def _refuse_hostile_config(root):
    """A repository whose own configuration can execute a program (filter drivers, external diff/textconv, includes of other files) or redirect git to another
    tree (core.worktree, a gitfile) is not inspected at all."""
    raw = subprocess.run(["git", "config", "--local", "-z", "--list"], cwd=root, capture_output=True, env=_env()).stdout.decode("utf-8", "replace")
    for entry in raw.split("\0"):
        key = entry.split("\n", 1)[0].lower()
        if key.startswith(HOSTILE_CONFIG) or (key.startswith("diff.") and key.endswith((".command", ".textconv"))):
            raise CandidateError(f"the repository configuration can execute a program or redirect git ({key}); refusing to inspect it")
    top = _git(root, "rev-parse", "--show-toplevel").decode("utf-8", "surrogateescape").strip()
    gitdir = _git(root, "rev-parse", "--git-dir").decode("utf-8", "surrogateescape").strip()
    if Path(top).resolve() != Path(root).resolve() or _git(root, "rev-parse", "--is-bare-repository").strip() != b"false" or not (Path(root) / gitdir).resolve().is_relative_to(Path(root).resolve()):
        raise CandidateError("git does not see this directory as the top of its own non-bare repository (worktree redirection?); refusing to inspect it")


def safe_rel(path: str) -> str:
    if not path or path.startswith("/") or "\0" in path or "\\" in path or any(p in ("..", "") for p in path.split("/")):
        raise CandidateError(f"unsafe candidate path: {path!r}")
    return path


def classify_name(rel: str) -> str | None:
    """-> 'SECRET' | 'GENERATED' | 'DIR' | 'POST_FREEZE' | None. Case-insensitive; the .env family is denied except explicit templates."""
    if rel.startswith(REAL_DATA_DIRS) and rel.lower().endswith(REAL_DATA_SUFFIXES):          # a script or other code there is hashed and scanned, never excluded as "data"
        return "REAL_DATA"
    if rel in POST_FREEZE_FILES or (rel.startswith(POST_FREEZE_DIRS) and rel.lower().endswith(POST_FREEZE_DATA_SUFFIXES)):
        return "POST_FREEZE"
    parts = rel.split("/")
    if any(p.lower() in DENY_DIRS for p in parts[:-1]):
        return "DIR"
    name = parts[-1].lower()
    if (name == ".env" or name.startswith(".env")) and name not in ENV_TEMPLATES:
        return "SECRET"
    if any(fnmatch.fnmatchcase(name, g) for g in SECRET_GLOBS):
        return "SECRET"
    if any(fnmatch.fnmatchcase(name, g) for g in GENERATED_GLOBS):
        return "GENERATED"
    return None


REASONS = {"SECRET": "DENIED_PATTERN", "GENERATED": "DENIED_PATTERN", "DIR": "DENIED_DIRECTORY", "POST_FREEZE": "POST_FREEZE_RECORD", "REAL_DATA": "UNLICENSED_REAL_DATA_EXCLUDED"}


def excluded_reason(rel: str) -> str | None:
    c = classify_name(rel)
    return REASONS.get(c) if c else None


CACHE_DIRS = {"__pycache__", ".pytest_cache", ".mypy_cache"}                       # created by running code: tolerated at any depth (verify-tree still reports FILES inside __pycache__)
DEPENDENCY_DIRS = {"node_modules", ".venv", ".venv312", "venv", ".next", "test-results", "playwright-report", ".turbo"}      # tolerated only at the top level or one level down
LOCAL_STATE_DIRS = {".claude", ".zcode"}                                           # tool state: top level only


def _tolerated(dir_parts) -> bool:
    """Is a path under one of the directories a source tree legitimately accumulates? `out`, `dist`, `env`, `build` and friends are NOT in this list: below the top
    they can hold importable source, so their files are judged like everything else."""
    evidence = tuple(dir_parts[:2]) == ("docs", "phase-reports")      # installed probe dependencies left inside review evidence; the product never imports from docs/
    for i, name in enumerate(dir_parts):
        low = name.lower()
        if low in CACHE_DIRS or (low in DEPENDENCY_DIRS and (i <= 1 or evidence)) or (low in LOCAL_STATE_DIRS and i == 0) or (low == ".git" and i == 0):
            return True
    return False


def _code_capable_generated(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1].lower()
    return classify_name(rel) == "GENERATED" and any(fnmatch.fnmatchcase(name, g) for g in CODE_CAPABLE_GENERATED)


def _acceptable_ignored_file(rel: str) -> bool:
    return classify_name(rel) in ("SECRET", "GENERATED", "POST_FREEZE", "REAL_DATA") and not _code_capable_generated(rel)


def _ignored_judgement(root: Path):
    """Everything git IGNORES must be a tolerated dependency/cache directory or a known local-state or generated FILE class; a directory is judged by what is inside it.
    Anything else (a directory that carries its own `.gitignore` of `*`, source under `out/`, `dist/`, `env/`) could hide code from the digest: a blocker.
    -> (blockers, ignored paths judged acceptable)"""
    out = _git(root, "-c", "core.excludesFile=", "ls-files", "-z", "--others", "--ignored", "--exclude-per-directory=.gitignore", "--directory").decode("utf-8", "surrogateescape").split("\0")
    blockers, ok = [], set()
    for rel in sorted(set(out) - {""}):
        parts = rel.rstrip("/").split("/")
        if _tolerated(parts if rel.endswith("/") else parts[:-1]):
            continue
        if not rel.endswith("/"):
            (ok.add(rel) if _acceptable_ignored_file(rel) else blockers.append(f"IGNORED_ENTRY_NOT_DENIED:{rel}"))
            continue
        for dirpath, dirs, names in os.walk(root / rel, onerror=lambda e: blockers.append(f"IGNORED_ENTRY_UNREADABLE:{rel}")):
            here = Path(dirpath).relative_to(root).parts
            dirs[:] = [d for d in dirs if not _tolerated([*here, d])]
            for n in names + [d for d in dirs if (Path(dirpath) / d).is_symlink()]:
                f = "/".join([*here, n])
                if (Path(dirpath) / n).is_symlink() or not _acceptable_ignored_file(f):
                    blockers.append(f"IGNORED_ENTRY_NOT_DENIED:{f}")
                else:
                    ok.add(f)
    return blockers, ok


def _unaccounted(root: Path, accounted: set[str]) -> list[str]:
    """The last line of defence: walk the directory itself (without following links) and require that every file, link and directory on disk is either one the
    candidate accounts for or a tolerated dependency/cache directory. This does not rely on what git reports, so a redirected or lying git cannot hide an entry."""
    found = []
    for dirpath, dirs, names in os.walk(root, followlinks=False, onerror=lambda e: found.append(f"UNREADABLE_DIRECTORY:{e.filename}")):
        here = Path(dirpath).relative_to(root).parts
        keep = []
        for d in dirs:
            rel = "/".join([*here, d])
            if d.lower() == ".git":
                if here:
                    found.append(f"NESTED_GIT_DIRECTORY:{rel}")
                continue
            if _tolerated([*here, d]) or rel in accounted:
                continue
            if (Path(dirpath) / d).is_symlink():
                found.append(f"UNACCOUNTED_ENTRY:{rel}")
                continue
            keep.append(d)
        dirs[:] = keep
        for n in names:
            rel = "/".join([*here, n])
            if n.lower() == ".git" and here:
                found.append(f"NESTED_GIT_DIRECTORY:{rel}")
            elif rel not in accounted and not (n.lower() == ".git" and not here):
                found.append(f"UNACCOUNTED_ENTRY:{rel}")
    return found


def enumerate_files(root: Path):
    root = Path(root).resolve()
    _refuse_hostile_config(root)
    dec = lambda b: b.decode("utf-8", "surrogateescape")
    # Ignore rules come ONLY from tracked .gitignore files: not .git/info/exclude, not core.excludesFile, so the digest cannot differ between operators.
    listing = dec(_git(root, "-c", "core.excludesFile=", "ls-files", "-z", "--cached", "--others", "--exclude-per-directory=.gitignore")).split("\0")
    both = set(listing) - {""}
    index = {}
    for rec in dec(_git(root, "ls-files", "-s", "-z")).split("\0"):
        if rec:
            meta, _, path = rec.partition("\t")
            index[path] = meta.split()[1]                     # blob id as recorded in the index; no filter is applied to read it
    tracked = set(index)
    deleted = set(dec(_git(root, "ls-files", "-z", "--deleted")).split("\0")) - {""}
    ignored_blockers, ignored_ok = _ignored_judgement(root)
    included, excluded, blockers, real_data = [], [], list(ignored_blockers), []
    for rel in sorted(both - tracked):
        if rel.endswith(".gitignore"):
            blockers.append(f"UNTRACKED_GITIGNORE:{rel}")        # an untracked ignore file can hide code from the digest
    for rel in sorted(both - deleted):
        try:
            rel.encode("utf-8"); safe_rel(rel.rstrip("/"))
        except (UnicodeEncodeError, CandidateError):
            excluded.append({"path": rel, "reason": "UNSAFE_PATH"}); blockers.append(f"UNSAFE_PATH:{rel!r}")
            continue
        p = root / rel.rstrip("/")
        if rel.endswith("/") or (p.is_dir() and not p.is_symlink()):
            excluded.append({"path": rel, "reason": "NESTED_REPOSITORY_OR_DIRECTORY"})
            blockers.append(f"NESTED_REPOSITORY:{rel}")          # code that is not in this repository's file list would be invisible to the digest
            continue
        reason = excluded_reason(rel)
        cls = classify_name(rel)
        if cls == "DIR":
            blockers.append(f"LISTED_FILE_IN_DENIED_DIRECTORY:{rel}")     # git lists it (not ignored): dropping it silently would hide possible code
        if cls == "REAL_DATA":
            real_data.append(rel)
        if reason in ("POST_FREEZE_RECORD", "UNLICENSED_REAL_DATA_EXCLUDED") and p.is_symlink():
            blockers.append(f"SYMLINK_NOT_FOLLOWED:{rel}")           # a record path that is a link is not a record
        if reason is None and p.is_symlink():
            target = Path(os.path.realpath(p))
            if not target.is_relative_to(root):
                reason = "SYMLINK_OUTSIDE_TREE"
            else:
                t_rel = str(target.relative_to(root))
                reason = "SYMLINK_TO_DENIED_TARGET" if excluded_reason(t_rel) and classify_name(t_rel) != "POST_FREEZE" else None
            if reason:
                blockers.append(f"SYMLINK_NOT_FOLLOWED:{rel}")      # a link the digest cannot see through is a way to ship code or data it does not cover
        if reason is None and not p.is_file():
            reason = "NOT_A_REGULAR_FILE"
            blockers.append(f"UNREADABLE_ENTRY:{rel}")
        if reason:
            excluded.append({"path": rel, "reason": reason})
            name = rel.rsplit("/", 1)[-1].lower()
            if cls == "SECRET":
                blockers.append(f"{'TRACKED' if rel in tracked else 'UNTRACKED'}_SECRET_CLASS_FILE:{rel}")     # a credential/database file that git would add is a finding, not an exclusion to hide
            elif cls == "GENERATED" and any(fnmatch.fnmatchcase(name, g) for g in CODE_CAPABLE_GENERATED):
                blockers.append(f"{'TRACKED' if rel in tracked else 'UNTRACKED'}_CODE_CAPABLE_GENERATED_FILE:{rel}")
            continue
        included.append({"path": rel, "origin": "tracked" if rel in tracked else "untracked"})
    accounted = {e["path"] for e in included} | {e["path"].rstrip("/") for e in excluded} | ignored_ok
    blockers += _unaccounted(root, accounted)
    return included, excluded, deleted, sorted(set(blockers)), real_data, index


def _chunks(path: Path):
    with open(path, "rb") as fh:
        tail = b""
        while True:
            block = fh.read(CHUNK)
            if not block:
                return
            data = tail + block
            yield data
            tail = data[-OVERLAP:]


def _texts(data: bytes):
    yield data.decode("latin-1")                    # 1:1 byte mapping: ASCII credentials are found in any file, binary or not
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        yield data.decode("utf-16", "ignore")


def _is_real(token: str, text: str, start: int, rel: str, soft: bool) -> bool:
    in_zone = rel.startswith(CANARY_ZONES)
    if token.startswith("-----BEGIN"):
        if PEM_BODY.match(text, start):
            return True
        if in_zone:
            return False                                  # in a test zone a bare header or a quoted fragment is a redaction-test canary
        after = text[start + len(token):start + len(token) + 1500]
        mixed = lambda x: bool(len(x) >= 40 and re.fullmatch(r"[A-Za-z0-9+/=]+", x) and re.search(r"\d", x) and re.search(r"[A-Z]", x) and re.search(r"[a-z]", x))
        if mixed(PEM_GAP.sub("", after)[:40]):
            return True                                   # outside a test zone a header followed by a base64 body is a key, however it is quoted or escaped
        return any(mixed(m.group(0)[:64]) for m in re.finditer(r"[A-Za-z0-9+/=]{40,}", after))      # ...or by any long mixed-case base64 run soon after, whatever separates them
    if soft:
        value = token.strip("\"' ")
        if PLACEHOLDER.match(value) or not (re.search(r"\d", value) and re.search(r"[A-Za-z]", value)):
            return False                                                       # a literal secret has digits and letters; placeholders are not secrets
        low = value.lower()
        steps = sum(ord(b) - ord(a) == 1 for a, b in zip(low, low[1:]))
        filler = len(set(low)) <= 6 or steps >= 0.6 * max(1, len(low) - 1)
        return not (in_zone and (filler or len(set(low)) < 10 or FIXTURE_WORDS.search(low)))     # in a test zone only fixture-looking values are fixtures; a random-looking one is real
    body = token[4:] if not token.startswith("eyJ") else token.rsplit(".", 1)[-1]      # a JWT is judged by its signature segment
    steps = sum(ord(b) - ord(a) == 1 for a, b in zip(body, body[1:]))
    low_entropy = len(set(body)) <= 6 or steps >= 0.6 * max(1, len(body) - 1)    # repeated-character or alphabet-run filler, never random text
    return not (in_zone and low_entropy)


def _scan_text(data: bytes, rel: str):
    real = canary = machine = False
    for text in _texts(data):
        for r in SECRET_PATTERNS:
            for m in r.finditer(text):
                if _is_real(m.group(0), text, m.start(), rel, False):
                    real = True
                else:
                    canary = True
        for r in SOFT_PATTERNS:
            for m in r.finditer(text):
                value = m.group(1) if m.groups() else m.group(0)
                if _is_real(value, text, m.start(), rel, True):
                    real = True
                else:
                    canary = True
        if MACHINE_PATH.search(text):
            machine = True
    return real, canary, machine


def scan_file(path: Path, rel: str):
    """-> (real, canary, machine_specific) for ONE file, whole file, any type."""
    real = canary = machine = False
    for data in _chunks(path):
        r, c, m = _scan_text(data, rel)
        real, canary, machine = real or r, canary or c, machine or m
    return real, canary, machine


def inspect_file(path: Path, rel: str) -> dict:
    """ONE read of the file feeds the digest hash, the git blob id and the secret scan, so a concurrent writer cannot show the scanner different bytes than were hashed."""
    st = path.stat()
    h256, h1 = hashlib.sha256(), hashlib.sha1()
    h1.update(b"blob %d\0" % st.st_size)
    real = canary = machine = False
    tail, total = b"", 0
    with open(path, "rb") as fh:
        while True:
            block = fh.read(CHUNK)
            if not block:
                break
            total += len(block)
            h256.update(block)
            h1.update(block)
            data = tail + block
            r, c, m = _scan_text(data, rel)
            real, canary, machine = real or r, canary or c, machine or m
            tail = data[-OVERLAP:]
    if total != st.st_size:
        raise CandidateError(f"the tree changed while it was being read: {rel}")
    return {"sha256": h256.hexdigest(), "blob": h1.hexdigest(), "size": total, "mode": "x" if st.st_mode & 0o111 else "-", "real": real, "canary": canary, "machine": machine}


def build_candidate(root: Path) -> dict:
    root = Path(root).resolve()
    included, excluded, deleted, blockers, real_data, index = enumerate_files(root)
    entries, secrets, canaries, machine, modified = [], [], [], [], set()
    try:
        for f in included:
            info = inspect_file(root / f["path"], f["path"])
            if f["origin"] == "tracked" and info["blob"] != index[f["path"]]:
                modified.add(f["path"])
            entries.append({"path": f["path"], "origin": "tracked_modified" if f["path"] in modified else f["origin"], "sha256": info["sha256"], "size": info["size"], "mode": info["mode"]})
            if info["real"]:
                secrets.append(f["path"])
            elif info["canary"]:
                canaries.append(f["path"])
            if info["machine"]:
                machine.append(f["path"])
    except FileNotFoundError as exc:
        raise CandidateError(f"the tree changed while it was being read: {exc.filename}") from None
    for e in excluded:                                                      # excluded from the digest is not excluded from the secret scan
        if e["reason"] in ("POST_FREEZE_RECORD", "UNLICENSED_REAL_DATA_EXCLUDED") and (root / e["path"]).is_file() and not (root / e["path"]).is_symlink():
            real, canary, _ = scan_file(root / e["path"], e["path"])
            (secrets if real else canaries if canary else []).append(e["path"]) if (real or canary) else None
    untracked = sum(e["origin"] == "untracked" for e in entries)
    staged = [x for x in _git(root, "diff", "--cached", "--name-only", "-z", "--no-ext-diff", "--no-textconv").decode().split("\0") if x]
    residue = sorted({e["path"].split("/")[1] for e in entries if re.match(r"^backend/tmp[A-Za-z0-9_]{8}/", e["path"])})
    status_entries = len(modified) + len(deleted) + len(staged) + untracked + sum(1 for e in excluded if e["reason"] in ("POST_FREEZE_RECORD", "UNLICENSED_REAL_DATA_EXCLUDED") and e["path"] not in index)
    return {
        "base_commit_sha": _git(root, "rev-parse", "HEAD").decode().strip(),
        "branch": _git(root, "branch", "--show-current").decode().strip(),
        "dirty": bool(status_entries), "status_entries": status_entries,
        "tracked_modified": len(modified), "untracked": untracked, "deleted": len(deleted),
        "source_tree_digest": digest_of(entries), "file_count": len(entries),
        "files": entries, "excluded": excluded, "deleted_paths": sorted(deleted),
        "secret_findings": secrets, "redaction_canaries": canaries, "machine_specific_paths": machine,
        "blockers": blockers + [f"SECRET_LIKE_CONTENT:{s}" for s in secrets],
        "warnings": ([f"TEST_RESIDUE_DIRECTORIES_PRESENT:{len(residue)} (hashed into the digest; owner to review and remove)"] if residue else []),
        "findings": ([f"UNLICENSED_REAL_DATA_TRACKED_IN_REPOSITORY:{REAL_DATA_DIRS[0]} ({len(real_data)} files; excluded from this candidate, still in git history and any remote)"] if real_data else [])
                    + [f"LICENSING_INPUT_FILE_INCLUDED:{f}" for f in REPORTED_DATA_FILES if any(e['path'] == f for e in entries)],
    }


def digest_of(entries) -> str:
    return hashlib.sha256("\n".join(f"{e['path']}\0{e['sha256']}\0{e['mode']}" for e in entries).encode()).hexdigest()


def _inside(base: Path, path: Path) -> Path:
    resolved = path.resolve()
    if not resolved.is_relative_to(base):
        raise CandidateError(f"path escapes {base}: {path}")
    return resolved


def require_sealed(candidate: dict) -> None:
    """A candidate JSON is only as good as its link to the digest it claims. Entries must be well formed AND hash to `source_tree_digest`: a file list edited to
    match a tampered tree, with the original digest left in place, is refused here instead of being "verified"."""
    files = candidate.get("files")
    if not isinstance(files, list) or not isinstance(candidate.get("blockers"), list):
        raise CandidateError("candidate JSON must carry a 'blockers' list and a 'files' list")
    for e in files:
        if not isinstance(e, dict) or not isinstance(e.get("path"), str) or not re.fullmatch(r"[0-9a-f]{64}", str(e.get("sha256", ""))) or e.get("mode") not in ("x", "-"):
            raise CandidateError(f"malformed candidate entry: {str(e)[:80]}")
    if digest_of(files) != candidate.get("source_tree_digest"):
        raise CandidateError("candidate JSON is not internally consistent: its file list does not hash to its source_tree_digest")


def assemble(root: Path, candidate: dict, dest: Path) -> None:
    """Copy exactly the candidate files into an EMPTY directory; never touches the source tree. Refuses blockers, an inconsistent file list, hostile paths, a
    changed exec bit and any byte that differs from the recorded hash."""
    root, dest = Path(root).resolve(), Path(dest).resolve()
    require_sealed(candidate)
    if candidate["blockers"]:
        raise CandidateError("candidate has blockers: " + ", ".join(candidate["blockers"][:5]))
    seen = set()
    for e in candidate["files"]:
        rel = safe_rel(e["path"])
        if rel in seen:
            raise CandidateError(f"duplicate candidate path: {rel}")
        seen.add(rel)
        if excluded_reason(rel) is not None:
            raise CandidateError(f"candidate lists a path that is never part of a candidate: {rel}")
    if dest.is_relative_to(root) or root.is_relative_to(dest):
        raise ValueError("destination must be outside the source tree")
    if dest.exists() and any(dest.iterdir()):
        raise FileExistsError("destination must be empty")
    dest.mkdir(parents=True, exist_ok=True)
    for e in candidate["files"]:
        rel = safe_rel(e["path"])
        src = _inside(root, root / rel)
        out = dest / rel
        _inside(dest, out.parent if out.parent.exists() else dest)
        out.parent.mkdir(parents=True, exist_ok=True)
        _inside(dest, out.parent)
        data = src.read_bytes()
        if hashlib.sha256(data).hexdigest() != e["sha256"]:
            raise CandidateError(f"file changed since the manifest was built: {rel}")
        if ("x" if src.stat().st_mode & 0o111 else "-") != e["mode"]:
            raise CandidateError(f"exec bit changed since the manifest was built: {rel}")
        out.write_bytes(data)
        os.chmod(out, 0o755 if e["mode"] == "x" else 0o644)          # never copy setuid/setgid/world-writable bits from the source


def _unreadable(exc):
    raise CandidateError(f"a directory could not be read, so the tree cannot be verified: {exc.filename}")


def verify_tree(candidate: dict, tree: Path) -> dict:
    """Compare a directory with the candidate manifest: missing, modified (content OR exec bit), extra. The candidate JSON must hash to its own digest. Extras are
    reported unconditionally except cache directories anywhere and dependency directories at the top level or directly under it; an unreadable directory is an error."""
    tree = Path(tree).resolve()
    require_sealed(candidate)
    want, modes, bad = {}, {}, []
    for e in candidate["files"]:
        try:
            rel = safe_rel(e["path"])
            want[rel], modes[rel] = e["sha256"], e["mode"]
        except CandidateError:
            bad.append(e["path"])
    missing, modified = [], []
    for rel, h in want.items():
        p = tree / rel
        if p.is_symlink() or not p.is_file():
            missing.append(rel)
        elif sha256_file(p) != h or ("x" if p.stat().st_mode & 0o111 else "-") != modes[rel]:
            modified.append(rel)
    extra = []
    for dirpath, dirs, names in os.walk(tree, onerror=_unreadable):
        depth = 0 if Path(dirpath) == tree else len(Path(dirpath).relative_to(tree).parts)
        dirs[:] = [d for d in dirs if not ((d.lower() in CACHE_DIRS and d.lower() != "__pycache__") or (d.lower() in DEPENDENCY_DIRS and depth <= 1))]      # __pycache__ is walked: bytecode is executable
        for n in names + [d for d in dirs if (Path(dirpath) / d).is_symlink()]:
            rel = str((Path(dirpath) / n).relative_to(tree))
            if rel not in want:
                extra.append(rel)
    ok = not (missing or modified or extra or bad)
    return {"ok": ok, "missing": sorted(missing), "modified": sorted(modified), "extra": sorted(extra), "unsafe_manifest_paths": sorted(bad)}
