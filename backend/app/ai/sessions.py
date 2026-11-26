"""Fixture-only operator retention cleanup, usable with AI_ENABLED=false.

python -m app.ai.sessions --wipe
python -m app.ai.sessions --purge-expired

TR_ASSISTANT_FIXTURE_MODE=1 and the existing private TR_ASSISTANT_DB_PATH
are required. No provider, source store or production migration is opened.
Usage/spend metadata is preserved, including on logical rollback.
"""
import argparse
import json

from app.ai import policy
from app.ai.store import configured_store, StoreError, SCHEMA, PREFIX, EXPECTED_TRIGGERS, iso


def clean(*, wipe=False):
    if not policy.fixture_mode():
        raise StoreError("ASSISTANT_DISABLED",403)
    store=configured_store()
    with store.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            if store.foreign_tables(conn):raise StoreError("FOREIGN_TABLES_PRESENT")
            state=conn.execute("SELECT version FROM tr_assistant_state ORDER BY seq DESC LIMIT 1").fetchone()
            if state is None or state[0]!=SCHEMA:raise StoreError("STORE_UNAVAILABLE")
            triggers={r[0]:" ".join((r[1] or "").split()) for r in conn.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger'")}
            if any(triggers.get(k)!=v for k,v in EXPECTED_TRIGGERS.items()):raise StoreError("STORE_TAMPERED")
            result=conn.execute("DELETE FROM tr_assistant_session" if wipe else "DELETE FROM tr_assistant_session WHERE expires_at <= ?",() if wipe else (iso(policy.now()),)).rowcount
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:conn.execute("ROLLBACK")
            raise
    return {"sessions_deleted":result,"usage_rows_preserved":True}


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--wipe",action="store_true")
    group.add_argument("--purge-expired",action="store_true")
    args=parser.parse_args(argv)
    print(json.dumps(clean(wipe=args.wipe),sort_keys=True))


if __name__=="__main__":main()
