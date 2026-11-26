"""Fixture rights for P11 derived data. The P10 registry deliberately leaves ``derived_data`` UNKNOWN (denied); deriving events, claims and facts needs
its own explicit grant, so the P11 fixture adds exactly that on top of the P10 fixture records and nothing else (no AI, redistribution, public
snapshot or historical-research grant). Real sources have no records at all."""
from __future__ import annotations

from datetime import datetime, timezone

from app.context.sources import DATASET, SYNTHETIC_SOURCES, TEXT, fixture_registry
from app.data.rights import Operation, RightsRecord, RightsRegistry

_REVIEWED = datetime(2000, 1, 1, tzinfo=timezone.utc)


def fixture_registry_with_derived(*, revoke_derived_at: datetime | None = None) -> RightsRegistry:
    base = fixture_registry()
    extra = tuple(RightsRecord(rights_id=f"fx_{source.source_id}_derived_data_{TEXT}", provider=source.provider, dataset=DATASET, jurisdiction=source.jurisdiction,
                               operation=Operation.DERIVED_DATA, asset_field=TEXT, agreement_ref="SYNTHETIC_FIXTURE_ONLY", agreement_version="1", permitted=True,
                               reviewed_at=_REVIEWED, revoked_at=revoke_derived_at) for source in SYNTHETIC_SOURCES)
    return RightsRegistry(base.records + extra)
