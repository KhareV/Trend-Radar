"""Fixture-author assertions, not statistical evidence or real-data permission."""
import json
import re

from app.research.archive_contracts import digest_json

DOMAIN = "CONTROLLED_SYNTHETIC_STABLE_DIRECTION"


def attestation(data):
    """Read the assertion from the SAME checksummed PRICE_BARS manifests used
    by the panel. Dataset ids and hashes are already in the immutable lock.
    A fixture author can lie about its process: this proves binding, not truth.
    """
    refs = getattr(getattr(data, "view", None), "refs", {})
    prices = refs.get("PRICE_BARS", [])
    assertions = []
    try:
        if not prices:
            raise ValueError("missing")
        # P15 intentionally omits manifest_json from public replay refs. Read
        # the existing private catalogue, then bind it to the ref's LOCKED hash;
        # never widen the P15 response contract to carry private manifests.
        store = getattr(data, "store", None)
        catalogue = {r["dataset_id"]: r for r in store.datasets(kind="PRICE_BARS", archive_as_of=data.archive_at)} if store is not None else {}
        for ref in prices:
            row = catalogue.get(ref["dataset_id"], {}) if store is not None else ref
            manifest = json.loads(row["manifest_json"])
            if (ref.get("rights_mode") != "SYNTHETIC_ONLY" or row.get("rights_mode") != "SYNTHETIC_ONLY"
                    or row.get("manifest_hash") != ref["manifest_hash"] or digest_json(manifest) != ref["manifest_hash"]):
                raise ValueError("unbound")
            value = manifest.get("coverage", {}).get("p18_observation_domain", {})
            if value.get("process") != DOMAIN or not re.fullmatch(r"[0-9a-f]{64}", value.get("generator_hash", "")):
                raise ValueError("mismatch")
            assertions.append({"dataset_id": ref["dataset_id"], "manifest_hash": ref["manifest_hash"], **value})
    except (ValueError, KeyError, TypeError, AttributeError):
        return {"state": "BLOCKED", "reason": "DIRECTIONAL_DOMAIN_ATTESTATION_MISMATCH", "assertions": []}
    return {"state": "BOUND_FIXTURE_ASSERTION", "assertions": assertions,
            "limitation": "Fixture-author assertion; not verified by the data or a statistical test. False attestations can admit an unstable synthetic process."}
