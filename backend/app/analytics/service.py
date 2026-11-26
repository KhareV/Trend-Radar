"""P07 reuses P03 integrity and P05 envelope/rights checks without new storage."""
from __future__ import annotations

from datetime import date
from collections import Counter
from hashlib import sha256
import json
from math import isfinite

from sqlalchemy import select

from app.analytics.benchmark import benchmark
from app.analytics.breadth import MIN_COVERAGE, MIN_SAMPLE, breadth, comparable_breadth
from app.analytics.contracts import Evidence
from app.analytics.sectors import classification, sectors
from app.scans.generations import GenerationPin, artifacts, manifests, members, runs
from app.serving.service import ServingError, envelope, verified


def artifact(store, pin, manifest, path):
    entry = next((entry for entry in manifest["artifacts"] if entry["path"] == path), None)
    if entry is None:
        return None
    with store.engine.connect() as conn:
        row = conn.execute(select(artifacts).where(artifacts.c.scan_run_id == pin.scan_run_id, artifacts.c.path == path)).mappings().one()
    content = row["content"]
    if (row["rights_class"] != "SYNTHETIC_ONLY" or entry["rights_class"] != "SYNTHETIC_ONLY"
            or sha256(content).hexdigest() != entry["sha256"] or len(content) != entry["size"]):
        raise ServingError("GENERATION_INTEGRITY_FAILED", 503)
    try:
        return json.loads(content)
    except (ValueError, UnicodeError) as exc:
        raise ServingError("INVALID_ANALYTICS_ARTIFACT", 503) from exc


def load(store, pin):
    manifest, items, published = verified(store, pin)
    raw = artifact(store, pin, manifest, "p07/evidence.json")
    evidence = None
    if raw is not None:
        try:
            evidence = Evidence.model_validate(raw)
        except ValueError as exc:
            raise ServingError("INVALID_ANALYTICS_EVIDENCE", 503) from exc
        session = date.fromisoformat(manifest["session_date"])
        if any(day > session for day in evidence.sessions + evidence.closed_dates):
            raise ServingError("FUTURE_CALENDAR_EVIDENCE", 503)
        known = {item["listing_id"] for item in items}
        if not evidence.classifications.keys() <= known:
            raise ServingError("CLASSIFICATION_LISTING_MISMATCH", 503)
    return manifest, items, published, evidence


def prior_pin(store, manifest):
    with store.engine.connect() as conn:
        row = conn.execute(select(runs.c.scan_run_id, manifests.c.sha256).join(
            manifests, manifests.c.scan_run_id == runs.c.scan_run_id).where(
            runs.c.state == "PUBLISHED", runs.c.session_date < date.fromisoformat(manifest["session_date"]),
            runs.c.method_version == manifest["method_version"]).order_by(
            runs.c.session_date.desc(), runs.c.finished_at.desc(), runs.c.scan_run_id).limit(1)).first()
    return GenerationPin(0, row[0], row[1]) if row else None


def expected_ids(store, manifest):
    with store.engine.connect() as conn:
        run = conn.execute(select(runs).where(runs.c.scan_run_id == manifest["scan_run_id"])).mappings().one()
        accounted = conn.execute(select(members.c.listing_id, members.c.disposition).where(
            members.c.scan_run_id == manifest["scan_run_id"])).all()
    try:
        values = json.loads(run["expected_json"])
        vintages = json.loads(run["provider_vintages_json"])
        if not isinstance(values, list) or any(not isinstance(value, str) or not value for value in values):
            raise ValueError("invalid expected IDs")
        session = run["session_date"].isoformat() if isinstance(run["session_date"], date) else run["session_date"]
        intent = json.dumps({"universe_revision_id": run["universe_revision_id"], "session_date": session,
            "expected": tuple(values), "provider_vintages": vintages, "method_version": run["method_version"],
            "parent_run_id": run["parent_run_id"]}, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (ValueError, TypeError) as exc:
        raise ServingError("INVALID_EXPECTED_UNIVERSE", 503) from exc
    counts = Counter(disposition for _, disposition in accounted)
    if (values != sorted(set(values))
            or sha256(intent.encode()).hexdigest() != run["intent_digest"]
            or run["data_digest"] != sha256(json.dumps(manifest, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
            or run["universe_revision_id"] != manifest["universe_revision_id"]
            or session != manifest["session_date"] or run["method_version"] != manifest["method_version"]
            or vintages != manifest["provider_vintages"] or len(values) != manifest["expected_count"]
            or len(accounted) != manifest["accounted_count"] or {key for key, _ in accounted} != set(values)
            or any(counts.get(key, 0) != count for key, count in manifest["dispositions"].items())):
        raise ServingError("INVALID_EXPECTED_UNIVERSE", 503)
    return set(values)


def comparison(store, current, current_items, evidence, pin):
    old, old_items, _, old_evidence = load(store, pin)
    if old["session_date"] >= current["session_date"]:
        raise ServingError("COMPARISON_REQUIRES_EARLIER_SESSION")
    if old["method_version"] != current["method_version"]:
        raise ServingError("COMPARISON_METHOD_MISMATCH")
    now_by_id = {item["listing_id"]: item for item in current_items}
    old_by_id = {item["listing_id"]: item for item in old_items}
    now_expected, old_expected = expected_ids(store, current), expected_ids(store, old)
    common = now_expected & old_expected
    available_common = now_by_id.keys() & old_by_id.keys() & common
    stable = []
    comparable = evidence is not None and old_evidence is not None and evidence.classification_version == old_evidence.classification_version
    revisions = []
    if evidence is not None and old_evidence is not None and not comparable:
        current_classes = {item.sector_id: item.name for item in evidence.classifications.values()}
        previous_classes = {item.sector_id: item.name for item in old_evidence.classifications.values()}
        for sector_id in sorted(current_classes.keys() & previous_classes.keys()):
            if current_classes[sector_id] != previous_classes[sector_id]:
                revisions.append({"sector_id": sector_id, "previous_name": previous_classes[sector_id],
                    "name": current_classes[sector_id], "previous_classification_version": old_evidence.classification_version,
                    "classification_version": evidence.classification_version, "status": "UNVERIFIED_ID_CONTINUITY"})
    if comparable:
        stable = [key for key in available_common if classification(now_by_id[key], evidence) is not None and
                  classification(old_by_id[key], old_evidence) is not None and
                  classification(now_by_id[key], evidence).sector_id == classification(old_by_id[key], old_evidence).sector_id]
    session, previous = date.fromisoformat(current["session_date"]), date.fromisoformat(old["session_date"])
    changes = []
    if stable:
        # Score changes and leadership must also use jointly observed scores,
        # never different valid subsets inside the same nominal common cohort.
        score_members = {key for key in stable if now_by_id[key]["composite_score"] is not None
                         and old_by_id[key]["composite_score"] is not None}
        current_cohort = [{**now_by_id[key], "composite_score": now_by_id[key]["composite_score"] if key in score_members else None} for key in stable]
        previous_cohort = [{**old_by_id[key], "composite_score": old_by_id[key]["composite_score"] if key in score_members else None} for key in stable]
        new_sectors = sectors(current_cohort, evidence, session)
        old_sectors = {row["sector_id"]: row for row in sectors(previous_cohort, old_evidence, previous)}
        for row in new_sectors:
            then = old_sectors[row["sector_id"]]
            a, b = row["median_composite_score"], then["median_composite_score"]
            changes.append({"sector_id": row["sector_id"], "name": row["name"], "previous_name": then["name"],
                "common_count": row["member_count"], "median_score_change": a - b if a is not None and b is not None and isfinite(a - b) else None,
                "leadership_rank_change": then["leadership_rank"] - row["leadership_rank"] if then["leadership_rank"] is not None and row["leadership_rank"] is not None else None})
    return {"scan_run_id": pin.scan_run_id, "manifest_sha256": pin.manifest_digest,
            "session_date": previous, "common_count": len(common), "added_count": len(now_expected - old_expected),
            "removed_count": len(old_expected - now_expected), "classification_comparable": comparable,
            "comparable_classified_count": len(stable), "classification_changed_count": len(common) - len(stable),
            "breadth": comparable_breadth(now_by_id, old_by_id, evidence, old_evidence, session, previous, len(common)),
            "sector_changes": changes, "classification_revisions": revisions}


def intelligence(store, scan_run_id, manifest_sha256, compare_run_id=None, compare_manifest_sha256=None):
    if not scan_run_id or not manifest_sha256:
        raise ServingError("PIN_REQUIRED")
    if bool(compare_run_id) != bool(compare_manifest_sha256):
        raise ServingError("COMPARISON_PIN_REQUIRED")
    pin = GenerationPin(0, scan_run_id, manifest_sha256)
    manifest, items, published, evidence = load(store, pin)
    session = date.fromisoformat(manifest["session_date"])
    status = "UNVERIFIED" if evidence is None else ("TRADING" if session in evidence.sessions else ("CLOSED" if session in evidence.closed_dates else "UNVERIFIED"))
    base = {f"SCAN_{key}": count for key, count in manifest["dispositions"].items() if key != "VALID" and count}
    observations = breadth(items, evidence, session, manifest["expected_count"], base_exclusions=base)
    previous = GenerationPin(0, compare_run_id, compare_manifest_sha256) if compare_run_id else prior_pin(store, manifest)
    compared = comparison(store, manifest, items, evidence, previous) if previous else None
    ma50 = next(row for row in observations if row["metric"] == "ABOVE_MA50")
    fraction = ma50["value"]
    regime = {"label": "UNAVAILABLE", "rule_version": "P07_DESCRIPTIVE_V1", "state": "UNAVAILABLE", "reason": "MA50_BREADTH_SUPPRESSED_OR_MISSING"}
    if fraction is not None:
        regime.update(label="BROAD_PARTICIPATION" if fraction >= 0.6 else ("NARROW_PARTICIPATION" if fraction <= 0.4 else "MIXED_PARTICIPATION"),
                      state="AVAILABLE", reason="Descriptive MA50 breadth: broad >=60%, narrow <=40%, mixed otherwise; no forecasting claim.")
    warnings = ["SYNTHETIC_FIXTURE_ONLY", "COHORT_RATES_ARE_NOT_INDEX_WIDE_CLAIMS"]
    if evidence is None:
        warnings.append("PINNED_CALENDAR_AND_CLASSIFICATION_UNAVAILABLE")
    if manifest["expected_count"] != len(items):
        warnings.append("SCAN_EXCLUSIONS_INCLUDED_IN_COVERAGE_DENOMINATOR")
    if compared and not compared["classification_comparable"]:
        warnings.append("SECTOR_CHANGES_SUPPRESSED_CLASSIFICATION_VINTAGE_MISMATCH")
    data = {"analytics_version": "P07_V1", "market": "NSE", "currency": "INR", "scope": "PINNED_SYNTHETIC_UNIVERSE",
        "session_status": status, "calendar_version": evidence.calendar_version if evidence else None,
        "classification_version": evidence.classification_version if evidence else None,
        "cohort_id": "p07:" + sha256((scan_run_id + ":" + manifest_sha256).encode()).hexdigest(),
        "minimum_sample": MIN_SAMPLE, "minimum_coverage": MIN_COVERAGE, "breadth": observations,
        "sectors": sectors(items, evidence, session), "comparison": compared,
        "benchmark": benchmark(artifact(store, pin, manifest, "p07/benchmark.json"), evidence, session),
        "regime": regime, "macro_context": {"state": "NOT_YET_CONNECTED"},
        "export": {"allowed": False, "reason": "SOURCE_RIGHTS_EXPORT_NOT_AUTHORIZED"}, "warnings": warnings}
    # Recheck all P03 hashes and P05 rights before releasing a response.
    verified(store, pin)
    if previous:
        verified(store, previous)
    return envelope(pin, manifest, published, data)
