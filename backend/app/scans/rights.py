"""Rights modes a serving generation may carry, and the recorded decision that permits each non-default one.

SYNTHETIC_ONLY is the accepted default: invented fixture data only.

OWNER_PERSONAL_LOCAL is NOT a licence and NOT a provider approval. It is the owner's own recorded decision about THEIR saved data on THEIR machine: ingest, retain and display it locally for
personal viewing, nothing else (no redistribution, publication, third-party AI, backtesting claims or commercial use), and it does not resolve the data provider's own terms. It is honoured
only while a verified grant record has been registered in this process (an explicit call by the personal workstation after it checks the grant file's content hash). There is no environment
switch: a variable can be set by anything, a registration needs the grant file to exist and match its recorded hash. Data from a provider the owner is actually licensed to use needs its own
entitlement record, which this module does not create or imply.

Who may read which mode is decided per caller (SYNTHETIC_ONLY_MODES by default); only the serving read surface and the integrity checks of snapshot/backup opt in to SERVING_MODES."""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path

SYNTHETIC = "SYNTHETIC_ONLY"
PERSONAL = "OWNER_PERSONAL_LOCAL"
MODES = (SYNTHETIC, PERSONAL)
SYNTHETIC_ONLY_MODES = (SYNTHETIC,)
SERVING_MODES = (SYNTHETIC, PERSONAL)

GRANT_SCHEMA = "TR_OWNER_HELD_SAVED_DATA_GRANT_V1"
GRANT_FILE = "owner-grant.json"
REQUIRED_SCOPES = ("INGEST", "RETAIN", "LOCAL_DISPLAY")
DENIED_SCOPES = ("REDISTRIBUTE", "PUBLISH", "THIRD_PARTY_AI", "COMMERCIAL_USE", "PROVIDER_TERMS_RESOLVED")


class GrantError(ValueError):
    pass


@dataclass(frozen=True)
class OwnerGrant:
    text_sha256: str
    scopes: tuple[str, ...]
    path: str


_registered: OwnerGrant | None = None
_signature: tuple | None = None


def _file_signature(path: str) -> tuple | None:
    try:
        st = os.stat(path)
        return (st.st_ino, st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def grant_body(text: str) -> dict:
    """The canonical grant record for a given statement (what the workspace writes next to the data)."""
    return {"schema": GRANT_SCHEMA, "text": text, "text_sha256": hashlib.sha256(text.encode()).hexdigest(), "scopes": list(REQUIRED_SCOPES), "denied": list(DENIED_SCOPES)}


def load_grant(path: Path) -> OwnerGrant:
    """Read and verify a grant file: right schema, text hash matches, the three local scopes granted and none of the denied scopes."""
    try:
        record = json.loads(Path(path).read_text())
    except (OSError, ValueError) as exc:
        raise GrantError(f"grant file unreadable: {path}") from exc
    if not isinstance(record, dict) or record.get("schema") != GRANT_SCHEMA:
        raise GrantError("grant schema not recognised")
    text = record.get("text")
    if not isinstance(text, str) or hashlib.sha256(text.encode()).hexdigest() != record.get("text_sha256"):
        raise GrantError("grant text does not match its recorded hash")
    scopes = tuple(record.get("scopes") or ())
    if set(scopes) != set(REQUIRED_SCOPES) or set(record.get("denied") or ()) != set(DENIED_SCOPES) or set(scopes) & set(DENIED_SCOPES):
        raise GrantError("grant scopes are not the permitted local-viewing scopes")
    return OwnerGrant(record["text_sha256"], scopes, str(path))


def register_owner_grant(path: Path) -> OwnerGrant:
    """Called by the personal workstation after it locates the workspace's grant. Raises GrantError (and registers nothing) if the record is missing or altered."""
    global _registered
    global _signature
    grant = load_grant(path)
    _registered, _signature = grant, _file_signature(grant.path)
    return grant


def revoke_owner_grant() -> None:
    global _registered, _signature
    _registered, _signature = None, None


def _still_granted() -> bool:
    """The grant file is re-checked on every decision (one stat): deleting or altering it revokes access in a running process, not only after a restart."""
    global _registered, _signature
    grant = _registered
    if grant is None:
        return False
    sig = _file_signature(grant.path)
    if sig == _signature:
        return True
    try:
        again = load_grant(Path(grant.path))
    except GrantError:
        again = None
    if again is None or again.text_sha256 != grant.text_sha256 or again.scopes != grant.scopes:
        _registered, _signature = None, None
        return False
    _signature = sig
    return True


def registered_grant() -> OwnerGrant | None:
    return _registered


def rights_allowed(mode) -> bool:
    return mode == SYNTHETIC or (mode == PERSONAL and _still_granted() and set(REQUIRED_SCOPES) <= set(_registered.scopes))
