"""P15 point-in-time research archive: record vocabulary, time semantics and canonical bytes.

Five clocks are kept apart on purpose:

* valid / effective time  - ``valid_from``, ``valid_to``, ``session_date``, ``ex_date``, ``effective_date`` (exchange-local dates)
* publication time        - ``published_at`` (what the source said, UTC)
* first-known / available - ``available_at``, ``known_at`` (UTC: when the information could first have been used)
* archive / transaction   - the dataset's ``created_at`` (UTC: when WE stored it; never earlier than the data it holds could be known)
* research cutoff         - the ``as_of_utc`` of a replay request

An input to a decision made at ``t`` must satisfy ``available_at <= t``. Realized outcomes after ``t`` are a different, separately labelled
object and never feed a factor input.
"""
from __future__ import annotations

import gzip
import io
import json
import math
import re
import unicodedata
import zlib
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo
from hashlib import sha256
from typing import Any

SCHEMA_VERSION = "P15_ARCHIVE_V1"
REPLAY_VERSION = "P15_REPLAY_V1"
FACTOR_SET = "pit_core_v1"            # the only factors a replay recomputes; legacy_v1 observations are replayed as SAVED, never recomputed

KINDS = ("UNIVERSE_MEMBERSHIP", "SECURITY_MASTER", "PRICE_BARS", "BENCHMARK_BARS", "CORPORATE_ACTIONS", "SESSIONS", "SAVED_OBSERVATIONS", "FINANCIAL_VINTAGES", "EVENT_EVIDENCE", "PIT_SECTOR_MEMBERSHIP")
RIGHTS_MODES = ("SYNTHETIC_ONLY", "LICENSED")
CALENDAR_BASES = ("REAL_EXCHANGE_CALENDAR", "SYNTHETIC_EXPLICIT_HOLIDAYS", "SYNTHETIC_WEEKDAY_ONLY")      # only a LICENSED dataset may claim the first
MAX_RECORDS = 400_000
MAX_PARTITION_BYTES = 64 * 1024 * 1024

INSTANT_FIELDS = frozenset({"observed_at", "source_published_at", "retrieved_at", "first_seen_at", "available_at", "declared_at", "provider_observed_at", "known_at", "published_at",
                            "open_at_utc", "close_at_utc"})
DATE_FIELDS = frozenset({"session_date", "ex_date", "effective_date", "valid_from", "valid_to", "period_end"})
NULLABLE = frozenset({"source_published_at", "available_at", "declared_at", "valid_to", "open_at_utc", "close_at_utc", "volume", "supersedes", "rights_id", "revision_of", "provider_observed_at"})

REQUIRED: dict[str, tuple[str, ...]] = {
    "UNIVERSE_MEMBERSHIP": ("record_key", "universe_id", "revision_id", "listing_id", "issuer_id", "instrument_id", "valid_from", "valid_to", "known_at", "identity_state", "supersedes"),
    "SECURITY_MASTER": ("record_key", "record_type", "known_at"),
    "PRICE_BARS": ("record_key", "listing_id", "exchange", "session_date", "open", "high", "low", "close", "volume", "currency", "basis", "adjustment_vintage", "provider", "source_id",
                   "rights_id", "observed_at", "retrieved_at", "first_seen_at", "available_at", "ingestion_run", "revision_id", "quality_state", "quality_reasons"),
    "CORPORATE_ACTIONS": ("record_key", "instrument_id", "action_type", "declared_at", "ex_date", "effective_date", "provider_observed_at", "available_at", "terms", "revision_id", "source_id"),
    "SESSIONS": ("record_key", "exchange", "session_date", "kind", "open_at_utc", "close_at_utc", "calendar_version", "calendar_basis", "available_at"),
    "SAVED_OBSERVATIONS": ("record_key", "record_type", "scan_run_id"),
    "FINANCIAL_VINTAGES": ("record_key", "issuer_id", "concept", "period_end", "value", "unit", "revision_no", "published_at", "available_at", "source_id"),
}
REQUIRED["EVENT_EVIDENCE"] = ("record_key", "event_id", "cluster_id", "event_type", "issuer_id", "source_id", "document_id", "document_hash", "published_at", "disseminated_at", "retrieved_at", "first_seen_at", "available_at", "known_at", "time_state", "pit_eligible", "verification_state", "status", "status_at", "supersedes_event_id", "revision_no", "claims", "source_history_hash", "history_known_at", "withheld", "identity_resolved")
REQUIRED["PIT_SECTOR_MEMBERSHIP"] = ("record_key", "issuer_id", "sector_id", "benchmark_id", "valid_from", "valid_to", "known_at", "source_id")
REQUIRED["BENCHMARK_BARS"] = REQUIRED["PRICE_BARS"]
QUALITY_FIELD = {"PRICE_BARS": "quality_state", "BENCHMARK_BARS": "quality_state", "UNIVERSE_MEMBERSHIP": "identity_state"}
SECURITY_TYPES = {"ISSUER": ("issuer_id", "legal_name", "identity_state"), "INSTRUMENT": ("instrument_id", "issuer_id", "class_name", "currency", "valid_from"),
                  "LISTING": ("listing_id", "instrument_id", "exchange", "series", "market_status", "valid_from"), "ALIAS": ("provider", "code", "listing_id", "valid_from", "source_id"),
                  "SUCCESSION": ("predecessor_id", "successor_id", "effective_from", "source_id")}


class ArchiveError(ValueError):
    def __init__(self, code: str, status: int = 422, detail: str | None = None):
        super().__init__(code if detail is None else f"{code}: {detail}")
        self.code, self.status, self.detail = code, status, detail


def parse_instant(value: Any, field: str = "instant") -> datetime:
    """Strict aware-UTC instant; a naive or non-UTC offset is refused, never guessed."""
    if not isinstance(value, str):
        raise ArchiveError("INVALID_INSTANT", detail=field)
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ArchiveError("INVALID_INSTANT", detail=field) from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ArchiveError("NAIVE_INSTANT", detail=field)
    return parsed.astimezone(timezone.utc)


def iso_instant(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ArchiveError("NAIVE_INSTANT")
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def parse_day(value: Any, field: str = "date") -> date:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ArchiveError("INVALID_DATE", detail=field)
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ArchiveError("INVALID_DATE", detail=field) from exc


def normalise_record(kind: str, record: dict) -> dict:
    """Validate one record and return its canonical form (instants rewritten as UTC ``Z`` strings). Unknown extra fields are refused."""
    if kind not in KINDS or not isinstance(record, dict):
        raise ArchiveError("INVALID_RECORD")
    if kind in ("EVENT_EVIDENCE", "PIT_SECTOR_MEMBERSHIP"):
        return _normalise_event(record, kind)
    required = REQUIRED[kind]
    missing = [f for f in required if f not in record]
    if missing:
        raise ArchiveError("INVALID_RECORD", detail=f"missing {missing[0]}")
    out: dict[str, Any] = {}
    for key, value in record.items():
        if not isinstance(key, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,40}", key):
            raise ArchiveError("INVALID_RECORD", detail="field name")
        if key in INSTANT_FIELDS:
            out[key] = None if value is None and key in NULLABLE else iso_instant(parse_instant(value, key))
        elif key in DATE_FIELDS:
            out[key] = None if value is None and key in NULLABLE else parse_day(value, key).isoformat()
        elif isinstance(value, float):
            if not math.isfinite(value):
                raise ArchiveError("NONFINITE_VALUE", detail=key)
            out[key] = value
        elif isinstance(value, (str, int, bool, list, dict)) or value is None:
            out[key] = value
        else:
            raise ArchiveError("INVALID_RECORD", detail=key)
    if not isinstance(out["record_key"], str) or not out["record_key"] or len(out["record_key"]) > 300:
        raise ArchiveError("INVALID_RECORD", detail="record_key")
    if kind == "SECURITY_MASTER":
        needed = SECURITY_TYPES.get(out["record_type"])
        if needed is None or any(f not in out for f in needed):
            raise ArchiveError("INVALID_RECORD", detail="security master record")
    if kind == "SAVED_OBSERVATIONS":
        if out["record_type"] == "GENERATION":
            if any(f not in out for f in ("method_id", "session_date", "published_at", "manifest_sha256", "item_count")):
                raise ArchiveError("INVALID_RECORD", detail="generation header")
        elif out["record_type"] != "OBSERVATION" or not isinstance(out.get("payload"), dict) or not isinstance(out.get("listing_id"), str):
            raise ArchiveError("INVALID_RECORD", detail="saved observation")
    if kind == "SECURITY_MASTER":
        for name_field in ("legal_name", "class_name", "series", "market_status", "provider", "code", "source_id", "exchange", "currency"):
            if name_field in out and (not isinstance(out[name_field], str) or not out[name_field].strip()):
                raise ArchiveError("INVALID_RECORD", detail=name_field)
        if out.get("isin") is not None and not isinstance(out["isin"], str):
            raise ArchiveError("INVALID_RECORD", detail="isin")
    if kind == "CORPORATE_ACTIONS" and (not isinstance(out["revision_id"], str) or not out["revision_id"].strip() or not isinstance(out["source_id"], str) or not out["source_id"].strip() or not isinstance(out["terms"], (str, int, float))):
        raise ArchiveError("INVALID_RECORD", detail="action identity")
    if kind == "SECURITY_MASTER" and "source_refs" in out and not (isinstance(out["source_refs"], list) and all(isinstance(s, str) for s in out["source_refs"])):
        raise ArchiveError("INVALID_RECORD", detail="source_refs")
    for link_field in ("supersedes", "correction_of"):
        if link_field in out and out[link_field] is not None and not isinstance(out[link_field], str):
            raise ArchiveError("INVALID_RECORD", detail=link_field)
    if kind == "SESSIONS" and out["available_at"] is None:
        raise ArchiveError("INVALID_RECORD", detail="a calendar record needs an availability instant")
    for key_field in ("listing_id", "instrument_id", "issuer_id", "revision_id", "universe_id", "scan_run_id", "record_type", "concept", "currency", "exchange", "unit"):
        if key_field in out and not isinstance(out[key_field], str):
            raise ArchiveError("INVALID_RECORD", detail=key_field)                                           # join keys are strings: anything else breaks reads
    if kind == "FINANCIAL_VINTAGES" and (not isinstance(out["revision_no"], int) or isinstance(out["revision_no"], bool) or not isinstance(out["value"], (int, float)) or isinstance(out["value"], bool)):
        raise ArchiveError("INVALID_RECORD", detail="financial types")
    if kind == "SAVED_OBSERVATIONS" and out["record_type"] == "OBSERVATION" and not isinstance(out["payload"].get("listing_id"), str):
        raise ArchiveError("INVALID_RECORD", detail="observation payload")
    if kind in ("PRICE_BARS", "BENCHMARK_BARS"):
        if out["available_at"] is None:
            raise ArchiveError("INVALID_RECORD", detail="a bar without availability can never be used as-known")
        prices = [out[k] for k in ("open", "high", "low", "close")]
        if any(isinstance(p, (int, float)) and abs(p) >= 1e15 for p in prices) or (out["volume"] is not None and (not isinstance(out["volume"], (int, float)) or out["volume"] < 0)) \
                or (all(isinstance(p, (int, float)) for p in prices) and (out["high"] < max(out["open"], out["close"], out["low"]) or out["low"] > min(out["open"], out["close"], out["high"]))):
            raise ArchiveError("INVALID_RECORD", detail="bar prices or volume")
        if parse_instant(out["available_at"]) < parse_instant(out["first_seen_at"]) or (out["quality_state"] == "VALID" and out["quality_reasons"]) or (out["quality_state"] == "QUARANTINED" and not out["quality_reasons"]) \
                or not isinstance(out["quality_reasons"], list) or not all(isinstance(out[k], (int, float)) and not isinstance(out[k], bool) for k in ("open", "high", "low", "close")):
            raise ArchiveError("INVALID_RECORD", detail="bar invariants")                                             # the same invariants the P02 PriceBar enforces, checked at write rather than discovered at read
        if out["basis"] not in ("RAW", "VENDOR_ADJUSTED", "RECONSTRUCTED_AS_KNOWN") or out["quality_state"] not in ("VALID", "QUARANTINED"):
            raise ArchiveError("INVALID_RECORD", detail="bar basis or quality")
    if kind == "SESSIONS":
        if out["calendar_basis"] not in CALENDAR_BASES or out["kind"] not in ("REGULAR", "SPECIAL", "CLOSED"):
            raise ArchiveError("INVALID_RECORD", detail="session kind or calendar basis")
        if out["kind"] == "CLOSED":
            if out["open_at_utc"] is not None or out["close_at_utc"] is not None:
                raise ArchiveError("INVALID_RECORD", detail="a closed day has no trading hours")
        else:
            if out["open_at_utc"] is None or out["close_at_utc"] is None or out["open_at_utc"] >= out["close_at_utc"] \
                    or parse_instant(out["close_at_utc"]).astimezone(ZoneInfo("Asia/Kolkata")).date().isoformat() != out["session_date"]:
                raise ArchiveError("INVALID_RECORD", detail="trading hours must close on the session's exchange-local date")
    if kind == "UNIVERSE_MEMBERSHIP":
        if out["valid_to"] is not None and out["valid_to"] <= out["valid_from"]:
            raise ArchiveError("INVALID_RECORD", detail="valid_to must follow valid_from")
        if out["identity_state"] not in ("VERIFIED", "PROVISIONAL"):
            raise ArchiveError("INVALID_RECORD", detail="identity_state")
    if kind == "CORPORATE_ACTIONS":
        if out["available_at"] is not None and out["available_at"] < out["provider_observed_at"]:
            raise ArchiveError("INVALID_RECORD", detail="action availability predates provider observation")
        if out["action_type"] not in ("SPLIT", "BONUS", "DIVIDEND", "RIGHTS", "MERGER", "SYMBOL"):
            raise ArchiveError("INVALID_RECORD", detail="action type")
        if out["action_type"] in ("SPLIT", "BONUS", "DIVIDEND"):
            try:
                value = Decimal(str(out["terms"]))
            except (InvalidOperation, ValueError) as exc:
                raise ArchiveError("INVALID_RECORD", detail="action terms") from exc
            if not value.is_finite() or value <= 0 or (out["action_type"] != "DIVIDEND" and not (Decimal("0.000001") <= value <= Decimal("1000000"))):
                raise ArchiveError("INVALID_RECORD", detail="action terms")
    if kind == "FINANCIAL_VINTAGES" and (out["available_at"] < out["published_at"] or out["period_end"] > out["published_at"][:10]):
        raise ArchiveError("INVALID_RECORD", detail="a fact cannot be available before it was published, nor describe a period that has not ended")
    return out


def _normalise_event(record: dict, kind: str) -> dict:
    """Typed evidence projection: original metadata, clocks, hashes and bounded primary excerpts."""
    from app.research.event_study.data import EventEvidenceRecord, SectorMembershipRecord
    try:
        model = EventEvidenceRecord if kind == "EVENT_EVIDENCE" else SectorMembershipRecord
        value = model.model_validate(record).model_dump(mode="json")
        for k in ("published_at", "disseminated_at", "retrieved_at", "first_seen_at", "available_at", "known_at", "status_at", "history_known_at"):
            if value.get(k) is not None:
                value[k] = iso_instant(parse_instant(value[k]))
        return value
    except (ValueError, TypeError) as exc:
        raise ArchiveError("INVALID_RECORD", detail="event evidence") from exc


def canonical_line(record: dict) -> bytes:
    return json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii") + b"\n"


def sha(data: bytes | str) -> str:
    return sha256(data.encode() if isinstance(data, str) else data).hexdigest()


def digest_json(value: Any) -> str:
    return sha(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False, default=str))


def compress(payload: bytes) -> bytes:
    """Deterministic gzip: fixed mtime and no filename, so equal content gives equal bytes on one zlib; the HASH is over the uncompressed canonical bytes anyway."""
    buffer = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=buffer, mtime=0, compresslevel=6) as handle:
        handle.write(payload)
    return buffer.getvalue()


def decompress(blob: bytes, limit: int = MAX_PARTITION_BYTES) -> bytes:
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(blob), mode="rb") as handle:
            data = handle.read(limit + 1)
    except (OSError, EOFError, zlib.error, ValueError) as exc:                          # a damaged stream is corruption, never an internal error
        raise ArchiveError("ARCHIVE_CORRUPT", 503, "unreadable partition") from exc
    if len(data) > limit:
        raise ArchiveError("ARCHIVE_PARTITION_TOO_LARGE", 503)
    return data


def safe_name(key: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", key)[:80] or "all"
    return cleaned + "-" + sha(key)[:20]


MAX_RECORD_BYTES = 1_048_576
SYNTHETIC_SOURCE = re.compile(r"^synthetic_[a-z0-9_]{1,60}$")


def _synthetic_like(value) -> bool:
    """A marker in any case or width, anywhere in the string, ignoring whitespace and format characters (zero-width etc.)."""
    if not isinstance(value, str):
        return False
    cleaned = "".join(c for c in unicodedata.normalize("NFKC", value) if not c.isspace() and unicodedata.category(c) != "Cf")
    return "synthetic" in cleaned.casefold()


LICENSED_SOURCE = re.compile(r"^[A-Za-z0-9_.:-]{1,80}$")


def check_licensed(kind: str, rec: dict) -> None:
    """A LICENSED dataset cannot carry any synthetic marker (case, width and Unicode forms ignored): fixture data must not acquire an empirical-looking label by being filed under a grant."""
    if isinstance(rec.get("source_id"), str) and not LICENSED_SOURCE.fullmatch(rec["source_id"]):
        raise ArchiveError("INVALID_RECORD", detail="source_id must be plain ASCII under a grant")               # look-alike letters cannot disguise a marker
    if _synthetic_like(rec.get("source_id")) or _synthetic_like(rec.get("rights_mode")) or _synthetic_like(rec.get("rights_id")) \
            or any(_synthetic_like(s) for s in (rec.get("source_refs") or [])) \
            or (kind == "SAVED_OBSERVATIONS" and isinstance(rec.get("payload"), dict) and _synthetic_like(rec["payload"].get("rights_mode"))):
        raise ArchiveError("SYNTHETIC_RECORD_IN_LICENSED_DATASET", detail=rec.get("record_key", "?"))


def check_synthetic(kind: str, rec: dict) -> None:
    """SYNTHETIC_ONLY is a claim about EVERY record, checked on every kind: provider, source and rights markers must all be the synthetic ones."""
    if kind == "SESSIONS" and rec.get("calendar_basis") == "REAL_EXCHANGE_CALENDAR":
        raise ArchiveError("REAL_RECORD_IN_SYNTHETIC_DATASET", detail="calendar_basis")          # a synthetic calendar cannot be labelled as the real exchange calendar
    # (in the security master 'provider' is an alias namespace such as "nse", not a data source)
    checks = (("provider", lambda v: v == "SYNTHETIC" or kind == "SECURITY_MASTER"), ("source_id", lambda v: isinstance(v, str) and bool(SYNTHETIC_SOURCE.fullmatch(v))),
              ("rights_id", lambda v: v in (None, "SYNTHETIC_ONLY")), ("rights_mode", lambda v: v == "SYNTHETIC_ONLY"))
    for field, ok in checks:
        if field in rec and not ok(rec[field]):
            raise ArchiveError("REAL_RECORD_IN_SYNTHETIC_DATASET", detail=field)
    if kind == "SAVED_OBSERVATIONS" and rec["record_type"] == "GENERATION" and rec.get("rights_mode") != "SYNTHETIC_ONLY":
        raise ArchiveError("REAL_RECORD_IN_SYNTHETIC_DATASET", detail="rights_mode")
    if kind == "SAVED_OBSERVATIONS" and rec["record_type"] == "OBSERVATION" and rec["payload"].get("rights_mode") not in (None, "SYNTHETIC_ONLY"):
        raise ArchiveError("REAL_RECORD_IN_SYNTHETIC_DATASET", detail="payload")
    if kind == "SECURITY_MASTER" and any(not (isinstance(s, str) and (SYNTHETIC_SOURCE.fullmatch(s) or s == "synthetic_fixture")) for s in (rec.get("source_refs") or [])):
        raise ArchiveError("REAL_RECORD_IN_SYNTHETIC_DATASET", detail="source_refs")
