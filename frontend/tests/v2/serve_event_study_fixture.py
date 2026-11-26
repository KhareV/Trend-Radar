"""Disposable loopback P17 full-stack server. No provider, scan or scheduler."""
import os
import sys
import tempfile
from pathlib import Path
from pytest import MonkeyPatch
root = Path(tempfile.mkdtemp(prefix="tr-p17-live-"))
os.environ.update(AUTO_SCAN_ON_STARTUP="false", DISABLE_SCHEDULER="1", SQLITE_DB_PATH=str(root / "legacy.sqlite"))
from tests import p17_world as P
w = P.study_world(root)
# Explicit disposable synthetic-only TEXT/META redistribution grants for local export tests.
from dataclasses import replace
from app.data.rights import RightsRegistry, Operation
from app.context.sources import source_by_id, TEXT, META
records = list(w.sourceenv.registry.records)
for source_id in {r['source_id'] for r in w.current_evidence()}:
    source = source_by_id(source_id)
    assert source is not None and source_id.startswith('synthetic_')
    for field in (TEXT, META):
        records = [r for r in records if not (r.provider == source.provider and r.operation is Operation.REDISTRIBUTE and r.asset_field == field)]
        template = next(r for r in records if r.provider == source.provider and r.operation is Operation.RETAIN and r.asset_field == field and r.permitted)
        records.append(replace(template, rights_id=f'p17_browser_export_{source_id}_{field}', operation=Operation.REDISTRIBUTE))
w.sourceenv.set_rights(RightsRegistry(tuple(records)))
mp = MonkeyPatch()
from tests import p16_world as L
os.environ.update(TR_REPLAY_FIXTURE_MODE="1", TR_ARCHIVE_DB_PATH=str(w.root.parent / "archive.sqlite"), TR_ARCHIVE_ROOT=str(w.root), TR_LAB_FIXTURE_MODE="1", TR_LAB_DB_PATH=str(root / "p17-lab" / "lab.sqlite"), TR_EVENT_STUDIES_FIXTURE_MODE="1")
import app.research.archive as archive_module
from app.research.lab import registry as lab_registry
original = archive_module.ArchiveStore.__init__
mp.setattr(archive_module.ArchiveStore, "__init__", lambda self, e, r, clock=None, fault=None: original(self, e, r, clock or (lambda: w.clock.now), fault))
from app.research.event_study import service as event_service
mp.setattr(event_service, "current_evidence_provider", lambda archive: w.current_evidence())
from app.finance.service import EvidenceAccess
mp.setattr(event_service, "source_export_provider", lambda archive, expected_digest: event_service.evidence_export_allowed(EvidenceAccess(w.sourceenv.store, w.sourceenv.blobs, w.sourceenv.registry, w.clock()), w.current_evidence(), expected_digest))
lab_original = lab_registry.LabStore.__init__
mp.setattr(lab_registry.LabStore, "__init__", lambda self, e, clock=None: lab_original(self, e, clock or (lambda: w.clock.now)))
import uvicorn
from tests.ops_fixture import activate_fixture
activate_fixture(root)
from app.main import app
uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]), log_level="warning")
