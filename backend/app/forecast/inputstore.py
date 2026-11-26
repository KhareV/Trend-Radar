"""Content-addressed INPUT SNAPSHOTS for prospective journal origins (task of 23 Nov 2026).
A journal record carries hashes (`data_sha256`, `weights_sha256`, `input_manifest_sha256`); this module retains the DATA behind them so that a stored hash RESOLVES and an issued forecast can be rebuilt offline after the provider has revised its history.
Retained per origin (all in `<journal>/inputs/blobs/<sha256[:2]>/<sha256>.gz`, written once, shared by every later origin that has the same bytes):
  * the price panel visible at the origin: per security and calendar year one blob of the six arrays (open, high, low, close adjusted, raw close, volume) as little-endian float64, plus the session calendar and the benchmark series;
  * the corporate-action inputs of the provider (dividends and splits per security, sparse JSON) and the price-basis sidecar that was applied;
  * the as-of universe: the security list, the first-valid index and the eligibility mask at the origin;
  * the earnings candidate's inputs: filing versions published up to the origin (one blob per publication month), the delivery arrays (per security and year), the sector labels;
  * the feature configuration, the frozen choices, the registration documents' hashes and the CODE (every source file of the forecast package, content-addressed) with a code hash;
  * a MANIFEST that lists every blob hash. Model artifacts stay in `<journal>/artifacts` (their sha256 is in the records and is verified to resolve).
Nothing here reads the network or any path outside the given roots. `offline_guard` makes a process refuse every read under given roots (used to PROVE that a reproduction does not touch the provider files)."""
from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import json
import os
import sys
from pathlib import Path

import numpy as np

SCHEMA = "TR_INPUT_MANIFEST_V1"
ARRAYS = ("open", "high", "low", "close", "raw_close", "volume")


class InputStoreError(ValueError):
    pass


class Store:
    """write-once content-addressed blobs; counters report the incremental disk cost of one snapshot."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.reset()

    def reset(self) -> None:
        self.new_blobs = self.reused_blobs = self.new_stored_bytes = self.new_raw_bytes = 0

    def path(self, sha: str) -> Path:
        return self.root / "blobs" / sha[:2] / f"{sha}.gz"

    def put(self, raw: bytes) -> str:
        sha = hashlib.sha256(raw).hexdigest()
        fp = self.path(sha)
        if fp.exists():
            self.reused_blobs += 1
            return sha
        fp.parent.mkdir(parents=True, exist_ok=True)
        z = gzip.compress(raw, compresslevel=6, mtime=0)
        tmp = fp.with_suffix(".tmp")
        tmp.write_bytes(z)
        os.replace(tmp, fp)
        self.new_blobs += 1
        self.new_stored_bytes += len(z)
        self.new_raw_bytes += len(raw)
        return sha

    def get(self, sha: str) -> bytes:
        fp = self.path(sha)
        if not fp.is_file():
            raise InputStoreError(f"blob {sha[:12]} is not retained")
        raw = gzip.decompress(fp.read_bytes())
        if hashlib.sha256(raw).hexdigest() != sha:
            raise InputStoreError(f"blob {sha[:12]} does not match its hash")
        return raw

    def has(self, sha: str) -> bool:
        return self.path(sha).is_file()

    def put_json(self, obj) -> str:
        return self.put(json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False, default=_default).encode())

    def get_json(self, sha: str):
        return json.loads(self.get(sha))


def _default(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, (np.ndarray,)):
        return o.tolist()
    raise TypeError(type(o).__name__)


def array_bytes(a: np.ndarray) -> bytes:
    a = np.ascontiguousarray(a)
    head = json.dumps({"dtype": a.dtype.str, "shape": list(a.shape)}, sort_keys=True, separators=(",", ":")).encode()
    return len(head).to_bytes(8, "little") + head + a.tobytes()


def array_from_bytes(raw: bytes) -> np.ndarray:
    n = int.from_bytes(raw[:8], "little")
    h = json.loads(raw[8:8 + n])
    return np.frombuffer(raw[8 + n:], dtype=np.dtype(h["dtype"])).reshape(h["shape"]).copy()


def _year_slices(dates) -> list[tuple[str, int, int]]:
    out, start = [], 0
    for i in range(1, len(dates) + 1):
        if i == len(dates) or dates[i][:4] != dates[start][:4]:
            out.append((dates[start][:4], start, i))
            start = i
    return out


def snapshot_panel(store: Store, panel, origin: int) -> dict:
    """the data visible at `origin` (sessions 0..origin): per security and year, the six arrays in one blob."""
    D = origin + 1
    dates = list(panel.dates[:D])
    chunks = {"tickers": list(panel.tickers), "years": [], "blobs": {}}
    sl = _year_slices(dates)
    for y, a, b in sl:
        chunks["years"].append({"year": y, "start": a, "end": b})
        shas = []
        for k in range(len(panel.tickers)):
            block = np.stack([np.asarray(getattr(panel, nme)[k, a:b], dtype="<f8") for nme in ARRAYS])
            shas.append(store.put(array_bytes(block)))
        chunks["blobs"][y] = shas
    chunks["dates"] = store.put_json(dates)
    chunks["bench"] = [store.put(array_bytes(np.asarray(panel.bench[a:b], dtype="<f8"))) for _, a, b in sl]
    chunks["bench500"] = [store.put(array_bytes(np.asarray(panel.bench500[a:b], dtype="<f8"))) for _, a, b in sl]
    chunks["first_valid"] = store.put(array_bytes(np.asarray(panel.first_valid, dtype="<i8")))
    return chunks


def rebuild_panel(store: Store, chunks: dict):
    from .longhist import LongPanel
    dates = tuple(store.get_json(chunks["dates"]))
    N, D = len(chunks["tickers"]), len(dates)
    arr = {n: np.full((N, D), np.nan) for n in ARRAYS}
    for ym in chunks["years"]:
        a, b = ym["start"], ym["end"]
        for k, sha in enumerate(chunks["blobs"][ym["year"]]):
            block = array_from_bytes(store.get(sha))
            for j, n in enumerate(ARRAYS):
                arr[n][k, a:b] = block[j]
    bench = np.concatenate([array_from_bytes(store.get(s)) for s in chunks["bench"]])
    bench500 = np.concatenate([array_from_bytes(store.get(s)) for s in chunks["bench500"]])
    first = array_from_bytes(store.get(chunks["first_valid"]))
    return LongPanel(dates, tuple(chunks["tickers"]), arr["open"], arr["high"], arr["low"], arr["close"], arr["raw_close"], arr["volume"], bench, bench500, first)


def snapshot_matrix(store: Store, M: np.ndarray, dates, origin: int) -> dict:
    """an N x D matrix (for example delivery) by security and year, sessions 0..origin."""
    D = origin + 1
    sl = _year_slices(list(dates[:D]))
    return {"years": [{"year": y, "start": a, "end": b} for y, a, b in sl], "blobs": {y: [store.put(array_bytes(np.asarray(M[k, a:b], dtype="<f8"))) for k in range(M.shape[0])] for y, a, b in sl}}


def rebuild_matrix(store: Store, spec: dict, n_dates: int) -> np.ndarray:
    n = len(next(iter(spec["blobs"].values())))
    M = np.full((n, n_dates), np.nan)
    for ym in spec["years"]:
        for k, sha in enumerate(spec["blobs"][ym["year"]]):
            M[k, ym["start"]:ym["end"]] = array_from_bytes(store.get(sha))
    return M


def snapshot_records(store: Store, records: list[dict], until: str) -> dict:
    """filing versions published at or before `until` (an ISO date), one blob per publication month, ordered by (publish, seq)."""
    by: dict[str, list] = {}
    for r in records:
        if (r.get("publish") or "")[:10] <= until:
            by.setdefault((r.get("publish") or "0000-00")[:7], []).append(r)
    return {m: store.put_json(sorted(rs, key=lambda r: (r.get("publish") or "", str(r.get("seq"))))) for m, rs in sorted(by.items())}


def rebuild_records(store: Store, spec: dict) -> list[dict]:
    out = []
    for m in sorted(spec):
        out.extend(store.get_json(spec[m]))
    return out


def code_snapshot(store: Store, root: Path, patterns: tuple[str, ...]) -> dict:
    files = {}
    for pat in patterns:
        for fp in sorted(Path(root).glob(pat)):
            if fp.is_file() and "__pycache__" not in fp.parts:
                files[str(fp.relative_to(root))] = store.put(fp.read_bytes())
    code_sha = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
    return {"files": files, "code_sha256": code_sha}


def put_manifest(store: Store, manifest: dict) -> str:
    return store.put_json({**manifest, "schema": SCHEMA})


def verify_manifest(store: Store, sha: str) -> dict:
    """every blob the manifest lists must be retained and match its hash."""
    man = store.get_json(sha)
    missing = []

    def walk(o):
        if isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
        elif isinstance(o, str) and len(o) == 64 and all(c in "0123456789abcdef" for c in o):
            try:
                store.get(o)
            except InputStoreError:
                missing.append(o)
    walk(man.get("blobs", {}))
    if missing:
        raise InputStoreError(f"{len(missing)} blobs listed in the manifest are not retained or do not verify")
    return man


def restore_claim(checks: dict, code_equal: bool | None, environment_equal: bool | None, issued_basis=None, current_basis=None) -> dict:
    """what a restore may claim (audit 2026-11-24 fixture 'traceable restore'). BYTE_IDENTICAL_REPRODUCTION only when every check passed AND the code
    and the runtime environment equal the issuance AND the provider price basis is known to be unchanged; REPRODUCED_WITH_DRIFT when the records were
    reproduced but something around them differs or is unknown (each listed); NOT_REPRODUCED otherwise. A missing or altered blob never gets this far:
    verify_manifest refuses it."""
    drift = []
    if code_equal is not True:
        drift.append("CODE_CHANGED" if code_equal is False else "CODE_UNKNOWN")
    if environment_equal is not True:
        drift.append("RUNTIME_CHANGED" if environment_equal is False else "RUNTIME_UNKNOWN")
    if current_basis is None:
        drift.append("PROVIDER_BASIS_NOT_CHECKED")
    elif issued_basis != current_basis:
        drift.append("PROVIDER_BASIS_CHANGED")
    if not checks or not all(checks.values()):
        return {"claim": "NOT_REPRODUCED", "drift": drift, "failed_checks": sorted(k for k, v in (checks or {}).items() if not v)}
    return {"claim": "BYTE_IDENTICAL_REPRODUCTION" if not drift else "REPRODUCED_WITH_DRIFT", "drift": drift, "failed_checks": []}


def offline_guard(forbidden: list[Path], allowed: list[Path] | None = None) -> None:
    """refuse every file open under `forbidden` roots for the rest of this process (a Python audit hook cannot be removed): used to prove that a reproduction reads only the retained snapshot."""
    fb = [str(Path(p).resolve()) for p in forbidden]
    ok = [str(Path(p).resolve()) for p in (allowed or [])]

    def hook(event, args):
        if event != "open":
            return
        target = args[0]
        if isinstance(target, int) or target is None:
            return
        try:
            s = str(Path(os.fsdecode(target)).resolve())
        except (OSError, ValueError):
            return
        if any(s == f or s.startswith(f + os.sep) for f in fb) and not any(s == a or s.startswith(a + os.sep) for a in ok):
            raise PermissionError(f"offline reproduction may not read {s}")
    sys.addaudithook(hook)


def disk_cost(store: Store) -> dict:
    return {"new_blobs": store.new_blobs, "reused_blobs": store.reused_blobs, "new_stored_bytes": store.new_stored_bytes, "new_raw_bytes": store.new_raw_bytes}


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
