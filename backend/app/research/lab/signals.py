"""P16 allowlisted signal expressions. A signal is a JSON tree over a fixed vocabulary; it is validated, hashed and evaluated cross-sectionally. There is no eval, no attribute
access, no free function name and no I/O, so an expression cannot do anything but arithmetic on the leaves named below.

A listing whose referenced leaves are not all defined has NO signal (it is excluded and counted); a missing input is never replaced by zero or a neutral value.
Leaves come from exactly one source per expression:
  PIT_FACTORS       - ``factor:<name>`` / ``rank_pct:<name>`` from the P15 ``pit_core_v1`` recomputation (names: rs_raw, momentum_12_1, high_proximity, excess_return_63)
  SAVED_GENERATION  - ``saved:composite_score`` / ``saved:rs_rank`` of the generation whose trusted P03 publication time is <= the cutoff (rs_rank: lower is better, negate it)
This is a research hypothesis language, not a scoring method: it never feeds a published score and never alters ``legacy_v1``.
"""
from __future__ import annotations

import math
from typing import Any

from app.research.archive_contracts import digest_json
from app.research.cohorts import FACTORS
from app.research.lab.contracts import LabError
from app.research.lab.pit import SAVED_NUMERIC

MAX_DEPTH = 5
MAX_NODES = 24
OPS = {"factor", "rank_pct", "saved", "const", "param", "neg", "add", "mul", "zscore"}
KEYS = {"factor": {"op", "name"}, "rank_pct": {"op", "name"}, "saved": {"op", "field"}, "const": {"op", "value"}, "param": {"op", "name"}, "neg": {"op", "arg"}, "add": {"op", "args"}, "mul": {"op", "args"},
        "zscore": {"op", "arg"}}


def _bad(detail: str):
    raise LabError("INVALID_SIGNAL", 422, detail)


def validate(ast: Any, *, params: set[str]) -> tuple[str, dict, int]:
    """Returns (source, canonical tree, node count). Raises ``INVALID_SIGNAL`` with the first problem."""
    sources: set[str] = set()
    count = 0

    def walk(node: Any, depth: int) -> dict:
        nonlocal count
        count += 1
        if depth > MAX_DEPTH or count > MAX_NODES:
            _bad("expression too deep or too large")
        if not isinstance(node, dict) or not isinstance(node.get("op"), str) or node["op"] not in OPS or set(node) != KEYS[node["op"]]:
            _bad("unknown operator or unexpected field")
        op = node["op"]
        if op in ("factor", "rank_pct"):
            if not isinstance(node["name"], str) or node["name"] not in FACTORS:
                _bad(f"unknown factor {str(node['name'])[:40]}")
            sources.add("PIT_FACTORS")
            return {"op": op, "name": node["name"]}
        if op == "saved":
            if not isinstance(node["field"], str) or node["field"] not in SAVED_NUMERIC:
                _bad(f"unknown saved field {str(node['field'])[:40]}")
            sources.add("SAVED_GENERATION")
            return {"op": op, "field": node["field"]}
        if op == "const":
            v = node["value"]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or abs(v) > 1000 or not math.isfinite(v):
                _bad("constant must be a finite number within +-1000")
            return {"op": op, "value": v}
        if op == "param":
            if not isinstance(node["name"], str) or node["name"] not in params:
                _bad(f"parameter {str(node['name'])[:40]} is not in the parameter grid")
            return {"op": op, "name": node["name"]}
        if op in ("neg", "zscore"):
            return {"op": op, "arg": walk(node["arg"], depth + 1)}
        args = node["args"]
        if not isinstance(args, list) or not (2 <= len(args) <= (4 if op == "add" else 2)):
            _bad(f"{op} takes {'2 to 4' if op == 'add' else 'exactly 2'} arguments")
        return {"op": op, "args": [walk(a, depth + 1) for a in args]}

    tree = walk(ast, 1)
    if len(sources) != 1:
        _bad("an expression needs at least one factor or saved leaf, and may not mix the two sources" if not sources else "an expression may not mix PIT factors and saved generations")
    return next(iter(sources)), tree, count


def ast_hash(tree: dict) -> str:
    return digest_json(tree)


def referenced_params(tree: dict) -> set[str]:
    if tree["op"] == "param":
        return {tree["name"]}
    out: set[str] = set()
    for child in ([tree["arg"]] if "arg" in tree else tree.get("args", [])):
        out |= referenced_params(child)
    return out


def evaluate(tree: dict, leaves: dict[str, dict[str, float | None]], params: dict[str, float]) -> dict[str, float | None]:
    """Cross-sectional value per listing; ``None`` where any needed leaf is undefined (or a z-score has fewer than 3 defined names / zero spread)."""
    listings = sorted(leaves)

    def go(node: dict) -> dict[str, float | None]:
        op = node["op"]
        if op in ("factor", "rank_pct"):
            key = f"{op}:{node['name']}"
            return {l: leaves[l].get(key) for l in listings}
        if op == "saved":
            return {l: leaves[l].get(f"saved:{node['field']}") for l in listings}
        if op == "const":
            return {l: float(node["value"]) for l in listings}
        if op == "param":
            return {l: float(params[node["name"]]) for l in listings}
        if op == "neg":
            return {l: None if v is None else -v for l, v in go(node["arg"]).items()}
        if op in ("add", "mul"):
            parts = [go(a) for a in node["args"]]
            out: dict[str, float | None] = {}
            for l in listings:
                vals = [p[l] for p in parts]
                if any(v is None for v in vals):
                    out[l] = None
                else:
                    out[l] = math.fsum(vals) if op == "add" else vals[0] * vals[1]
            return out
        inner = go(node["arg"])
        defined = [v for v in inner.values() if v is not None]
        if len(defined) < 3:
            return {l: None for l in listings}
        m = math.fsum(defined) / len(defined)
        sd = math.sqrt(math.fsum((v - m) ** 2 for v in defined) / len(defined))
        if sd <= 1e-15:
            return {l: None for l in listings}
        return {l: None if v is None else (v - m) / sd for l, v in inner.items()}

    return {l: (v if v is not None and math.isfinite(v) else None) for l, v in go(tree).items()}
