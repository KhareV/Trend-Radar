"""P20 disposable-fixture recovery wire contracts.

The authority directory and its externally retained head are operator trust
roots.  Backup media never supplies present-day permission authority.
"""

from __future__ import annotations

BACKUP_SCHEMA = "P20_BACKUP_V2"
AUTHORITY_SCHEMA = "P20_AUTHORITY_V2"
FIXTURE_SCHEMA = "P20_FIXTURE_V1"
MAX_MEMBERS = 4096
MAX_MEMBER_BYTES = 512 * 1024 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024 * 1024
MAX_MANIFEST_BYTES = 2 * 1024 * 1024


class RecoveryError(ValueError):
    """A recovery operation failed closed without activating restored data."""
