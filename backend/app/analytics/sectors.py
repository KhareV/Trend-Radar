"""Stable classification IDs are supplied only by pinned fixture evidence."""
from collections import defaultdict

from app.analytics.breadth import aggregate, breadth, risk_liquidity


def classification(item, evidence):
    return evidence.classifications.get(item["listing_id"]) if evidence else None


def sectors(items, evidence, session):
    groups = defaultdict(list)
    for item in items:
        c = classification(item, evidence)
        groups[c.sector_id if c else "UNKNOWN"].append(item)
    result = []
    for key, group in sorted(groups.items()):
        c = classification(group[0], evidence)
        sample = len(group)
        score = aggregate([item["composite_score"] for item in group], sample, "legacy_v1_score")
        rs = aggregate([item["rs_rank"] for item in group], sample, "percentile_rank")
        risks = [risk_liquidity(item, evidence, session) for item in group]
        result.append({"sector_id": key, "name": c.name if c else "Unknown classification",
            "listing_ids": sorted(item["listing_id"] for item in group),
            "classification_version": evidence.classification_version if evidence else None,
            "member_count": sample, "eligible_count": score["sample_size"],
            "median_composite_score": score["value"], "median_rs_rank": rs["value"], "leadership_rank": None,
            "metrics": {"composite_score": score, "rs_rank": rs,
                        "volatility_20_sessions": aggregate([r[0] for r in risks], sample, "return_fraction"),
                        "turnover_20_sessions": aggregate([r[1] for r in risks], sample, "INR_per_session")},
            "breadth": breadth(group, evidence, session, sample)})
    # Competition ranks preserve ties; unknown classification has no leadership claim.
    ranked = [row for row in result if row["median_composite_score"] is not None and row["sector_id"] != "UNKNOWN"]
    for row in ranked:
        row["leadership_rank"] = 1 + sum(other["median_composite_score"] > row["median_composite_score"] for other in ranked)
    return result
