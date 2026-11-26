"""Shared, versioned P05 leaderboard query semantics for verified fixture rows."""
from __future__ import annotations

import json
import math
import re
import sqlite3
from dataclasses import dataclass
from typing import Any

from app.scans.rights import SYNTHETIC_ONLY_MODES, rights_allowed

SCHEMA_VERSION = "P05_QUERY_V1"
SORT_FIELDS = {"composite_score", "last_price", "rs_rank", "ticker", "sector"}
NUMERIC = {"composite_score", "last_price", "rs_rank"}


@dataclass(frozen=True)
class Query:
    sector: str | None = None
    min_price: float | None = None
    min_rs: float | None = None
    trend_template: bool | None = None
    vcp: bool | None = None
    sort_by: str = "composite_score"
    order: str = "desc"

    def __post_init__(self) -> None:
        if self.sort_by not in SORT_FIELDS or self.order not in {"asc", "desc"}:
            raise ValueError("unsupported sort")
        for value in (self.min_price, self.min_rs):
            if value is not None and not math.isfinite(value):
                raise ValueError("nonfinite filter")

    def canonical(self) -> str:
        return json.dumps(self.__dict__, sort_keys=True, separators=(",", ":"))


DETAIL_SCHEMA = "LEGACY_V1_DETAIL_V1"
_DETAIL_KEY = re.compile(r"^[^\x00-\x1f\x7f]{1,80}$")           # the v1 record has human-readable nested keys (e.g. "Price > 50-day MA"); control characters are refused
MAX_DETAIL_BYTES = 600_000


def _json_safe(value: Any, depth: int = 0) -> Any:
    """Plain JSON values only (numbers must be finite): the frozen legacy_v1 record is passed through exactly, never reinterpreted."""
    if depth > 4:
        raise ValueError("detail nested too deeply")
    if value is None or isinstance(value, (str, bool)):
        if isinstance(value, str) and len(value) > 2000:
            raise ValueError("detail string too long")
        return value
    if isinstance(value, (int, float)):
        if not math.isfinite(value):
            raise ValueError("nonfinite detail number")
        return value
    if isinstance(value, list):
        if len(value) > 5000:
            raise ValueError("detail list too long")
        return [_json_safe(v, depth + 1) for v in value]
    if isinstance(value, dict):
        if len(value) > 200 or not all(isinstance(k, str) and _DETAIL_KEY.match(k) for k in value):
            raise ValueError("detail keys invalid")
        return {k: _json_safe(v, depth + 1) for k, v in value.items()}
    raise ValueError("detail value type")


def normalize_detail(raw: Any) -> dict[str, Any]:
    """The versioned legacy_v1 detail of one listing: {schema, row (the v1 leaderboard row), stock (the full v1 per-stock record), chart (the v1 chart payload)}."""
    if not isinstance(raw, dict) or raw.get("schema") != DETAIL_SCHEMA or set(raw) != {"schema", "row", "stock", "chart"}:
        raise ValueError("legacy detail schema")
    out = {"schema": DETAIL_SCHEMA, "row": _json_safe(raw["row"]), "stock": _json_safe(raw["stock"]), "chart": _json_safe(raw["chart"])}
    if not isinstance(out["row"], dict) or not isinstance(out["stock"], dict) or not (out["chart"] is None or isinstance(out["chart"], dict)):
        raise ValueError("legacy detail parts")
    if len(json.dumps(out, separators=(",", ":"))) > MAX_DETAIL_BYTES:
        raise ValueError("legacy detail too large")
    return out


def normalize(raw: dict[str, Any], modes: tuple[str, ...] = SYNTHETIC_ONLY_MODES, *, detail: bool = False) -> dict[str, Any]:
    if raw.get("rights_mode") not in modes or not rights_allowed(raw.get("rights_mode")) or not isinstance(raw.get("listing_id"), str) or not raw["listing_id"]:
        raise ValueError("unverified rights or listing identity")
    result: dict[str, Any] = {"listing_id": raw["listing_id"], "rights_mode": raw["rights_mode"]}
    for field in ("ticker", "name", "sector"):
        value = raw.get(field)
        if value is not None and not isinstance(value, str):
            raise ValueError(f"invalid {field}")
        result[field] = value if value is not None else (raw["listing_id"] if field == "ticker" else None)
    for field in NUMERIC:
        value = raw.get(field, raw.get("score") if field == "composite_score" else None)
        try:
            bad = value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value))
        except OverflowError:  # integers beyond binary64 range
            bad = True
        if bad:
            raise ValueError(f"invalid {field}")
        result[field] = value
    if detail:                                                      # only the legacy view asks for these; the accepted P05 surfaces keep their exact contract
        for field in ("isin", "legacy_ticker"):
            if raw.get(field) is not None and not isinstance(raw[field], str):
                raise ValueError(f"invalid {field}")
            result[field] = raw.get(field)
        result["legacy_v1"] = normalize_detail(raw["legacy_v1"]) if raw.get("legacy_v1") is not None else None
    for field in ("trend_template_pass", "vcp_detected"):
        value = raw.get(field)
        if value is not None and not isinstance(value, bool):
            raise ValueError(f"invalid {field}")
        result[field] = value
    chart = raw.get("chart")
    result["chart"] = None
    if chart is not None:
        if not isinstance(chart, list) or len(chart) > 5000:
            raise ValueError("invalid chart")
        # No arbitrary provider fields may enter a synthetic public contract.
        safe = []
        for bar in chart:
            if (not isinstance(bar, dict) or not isinstance(bar.get("session_date"), str)
                    or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", bar["session_date"])):
                raise ValueError("invalid chart bar")
            clean = {"session_date": bar["session_date"]}
            for field in ("open", "high", "low", "close", "volume"):
                value = bar.get(field)
                try:
                    bad = value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value))
                except OverflowError:
                    bad = True
                if bad:
                    raise ValueError("invalid chart value")
                clean[field] = value
            safe.append(clean)
        result["chart"] = safe
    return result


def _matches(item: dict[str, Any], q: Query) -> bool:
    if q.sector is not None and item["sector"] != q.sector:
        return False
    if q.min_price is not None and (item["last_price"] is None or item["last_price"] < q.min_price):
        return False
    if q.min_rs is not None and (item["rs_rank"] is None or item["rs_rank"] < q.min_rs):
        return False
    if q.trend_template is not None and item["trend_template_pass"] is not q.trend_template:
        return False
    if q.vcp is not None and item["vcp_detected"] is not q.vcp:
        return False
    return True


def select_array(items: list[dict[str, Any]], q: Query) -> list[dict[str, Any]]:
    selected = [item for item in items if _matches(item, q)]
    selected.sort(key=lambda item: item["listing_id"])
    selected.sort(key=lambda item: item[q.sort_by] if item[q.sort_by] is not None else (0 if q.sort_by in NUMERIC else ""), reverse=q.order == "desc")
    selected.sort(key=lambda item: item[q.sort_by] is None)
    return selected


def select_sql(items: list[dict[str, Any]], q: Query) -> list[dict[str, Any]]:
    """Independent SQLite oracle; values parameterized and columns allowlisted."""
    conn = sqlite3.connect(":memory:")
    try:
        conn.execute("CREATE TABLE rows (listing_id TEXT PRIMARY KEY, ticker TEXT, sector TEXT, composite_score REAL, last_price REAL, rs_rank REAL, trend_template_pass INTEGER, vcp_detected INTEGER, payload TEXT)")
        conn.executemany("INSERT INTO rows VALUES (?,?,?,?,?,?,?,?,?)", [
            (x["listing_id"], x["ticker"], x["sector"], x["composite_score"], x["last_price"], x["rs_rank"],
             None if x["trend_template_pass"] is None else int(x["trend_template_pass"]),
             None if x["vcp_detected"] is None else int(x["vcp_detected"]), json.dumps(x)) for x in items])
        clauses, params = [], []
        if q.sector is not None:
            clauses.append("sector = ?"); params.append(q.sector)
        if q.min_price is not None:
            clauses.append("last_price >= ?"); params.append(q.min_price)
        if q.min_rs is not None:
            clauses.append("rs_rank >= ?"); params.append(q.min_rs)
        if q.trend_template is not None:
            clauses.append("trend_template_pass = ?"); params.append(int(q.trend_template))
        if q.vcp is not None:
            clauses.append("vcp_detected = ?"); params.append(int(q.vcp))
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        rows = conn.execute(f"SELECT payload FROM rows{where} ORDER BY {q.sort_by} IS NULL ASC, {q.sort_by} {q.order.upper()}, listing_id ASC", params)
        return [json.loads(row[0]) for row in rows]
    finally:
        conn.close()
