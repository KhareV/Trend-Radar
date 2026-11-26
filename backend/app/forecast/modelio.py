"""Saved model artifacts for the RANKING learners (ridge, elastic net, boosted trees, small neural network): the trained parameters of a prospective prediction are written to a content-addressed file next to the
journal and their sha256 is recorded in the prediction record, so a record can be audited and reproduced without retraining.

Formats: linear and neural-network parameters are stored as a canonical byte layout (JSON header, then the raw little-endian float64 arrays in header order), deterministic and loadable without pickle. A boosted-tree
model is stored as a pickle of the fitted scikit-learn object; it is loaded ONLY after its sha256 matches the value the caller recorded, from the application's own journal directory (a file written by this process); it is
never loaded from any other location. Nothing here reads a network or a path outside the given directory."""
from __future__ import annotations

import hashlib
import json
import pickle
import re
from pathlib import Path

import numpy as np

_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")


class ArtifactError(ValueError):
    pass


def _linear_bytes(art: dict) -> bytes:
    names = list(art["arrays"])
    header = {"kind": art["kind"], "arrays": [{"name": n, "shape": list(np.asarray(art["arrays"][n]).shape)} for n in names]}
    body = b"".join(np.ascontiguousarray(np.asarray(art["arrays"][n], dtype="<f8")).tobytes() for n in names)
    h = json.dumps(header, sort_keys=True, separators=(",", ":")).encode()
    return len(h).to_bytes(8, "little") + h + body


def to_bytes(art: dict) -> bytes:
    if art["kind"] in ("LINEAR", "NN3"):
        return _linear_bytes(art)
    if art["kind"] == "GBT":
        return b"TRGBT1\n" + pickle.dumps(art["model"], protocol=4)
    raise ArtifactError(f"unknown artifact kind {art['kind']!r}")


def sha256_of(art: dict) -> str:
    return hashlib.sha256(to_bytes(art)).hexdigest()


def save(directory: Path, label: str, art: dict) -> tuple[Path, str]:
    """write the artifact once under `<label>-<sha12>.bin`; an identical refit writes nothing new. Returns (path, sha256)."""
    if not _NAME.match(label):
        raise ArtifactError("unsafe artifact label")
    raw = to_bytes(art)
    sha = hashlib.sha256(raw).hexdigest()
    path = directory / f"{label}-{sha[:12]}.bin"
    directory.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_bytes(raw)
    return path, sha


def load_predictor(path: Path, expected_sha256: str, directory: Path):
    """verify and rebuild f(X) -> scores. The file must lie directly inside `directory` and match `expected_sha256` byte for byte BEFORE anything is parsed."""
    path = Path(path)
    if path.resolve().parent != Path(directory).resolve():
        raise ArtifactError("artifact outside the journal directory")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise ArtifactError("artifact does not match the recorded sha256")
    if raw.startswith(b"TRGBT1\n"):
        mdl = pickle.loads(raw[7:])                     # noqa: S301 - hash-verified file written by this application
        return mdl.predict
    n = int.from_bytes(raw[:8], "little")
    header = json.loads(raw[8:8 + n])
    off, arrs = 8 + n, {}
    for a in header["arrays"]:
        size = int(np.prod(a["shape"])) * 8
        arrs[a["name"]] = np.frombuffer(raw[off:off + size], dtype="<f8").reshape(a["shape"]).copy()
        off += size
    if off != len(raw):
        raise ArtifactError("artifact length mismatch")
    if header["kind"] == "LINEAR":
        w = arrs["w"]
        return lambda Z: Z @ w
    if header["kind"] == "NN3":
        W0, W1, W2, b0, b1, b2 = (arrs[k] for k in ("W0", "W1", "W2", "b0", "b1", "b2"))

        def predict(Z):
            a1 = np.maximum(Z @ W0 + b0, 0)
            a2 = np.maximum(a1 @ W1 + b1, 0)
            return (a2 @ W2 + b2).ravel()
        return predict
    raise ArtifactError("unknown artifact kind")
