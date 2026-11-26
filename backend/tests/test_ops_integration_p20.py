"""Actual-main P20 integration. AAA context links are fixture links, not P01 joins."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from threading import Barrier, Event
import socket

import pytest
from sqlalchemy import create_engine

from app.serving.snapshot import build_snapshot, read_snapshot
from app.serving.service import ServingError
from tests.p20_world import make_world
from tests.p14_fixture import KEY


@pytest.fixture
def world(tmp_path, monkeypatch):
    def denied(*args, **kwargs):
        raise AssertionError('EXTERNAL_NETWORK_FORBIDDEN')
    monkeypatch.setattr(socket, 'create_connection', denied)
    monkeypatch.setenv('AUTO_SCAN_ON_STARTUP', 'false')
    monkeypatch.setenv('DISABLE_SCHEDULER', '1')
    return make_world(tmp_path, monkeypatch)


def get(client, path, **kwargs):
    result = client.get(path, **kwargs)
    assert result.status_code == 200, result.text
    return result.json()


def pin_args(value):
    return {name: value[name] for name in ('scan_run_id', 'manifest_sha256')}


def test_actual_discovery_evidence_context_monitor_snapshot_journey(world):
    client = world.client
    live = get(client, '/api/v2/serving/leaderboard')
    assert live['rights_mode'] == 'SYNTHETIC_ONLY'
    assert live['data']['total_count'] == 3
    pinned = pin_args(live)
    screened = client.post('/api/v2/screening/evaluate', json={**pinned, 'screen': {'version':'P08_AST_V1', 'root': {'kind':'predicate','field':'composite_score','op':'gte','value':50}}})
    assert screened.status_code == 200, screened.text
    screen = screened.json()
    assert pin_args(screen) == pinned
    assert screen['data']['total'] == 3
    evidence = get(client, '/api/v2/stocks/NSE:AAA/evidence', params=pinned)
    assert evidence['scan_run_id'] == live['scan_run_id']
    context = get(client, '/api/v2/issuers/iss_a/research', params={**pinned, 'listing_id': 'NSE:AAA'})
    assert context['technical']['scan_run_id'] == live['scan_run_id']
    docs = get(client, '/api/v2/context/documents', params={'issuer_id': 'iss_a'})
    assert docs['total'] > 0
    alerts = get(client, '/api/v2/monitor/alerts', headers={'X-TR-Workspace': KEY})
    assert len(alerts['alerts']) > 0
    manifest, rows = read_snapshot(world.snapshot)
    assert manifest['scan_run_id'] == live['scan_run_id']
    assert {row['listing_id'] for row in rows} == {row['listing_id'] for row in live['data']['items']}
    assert get(client, '/health') == {'status': 'ok'}


def test_concurrent_publication_api_snapshot_reads_never_mix_generations(world):
    client, env = world.client, world.world.env
    initial = get(client, '/api/v2/serving/leaderboard')
    old_pin = pin_args(initial)
    old_items = initial['data']['items']
    gate = Barrier(3)
    publishing = Event()
    publishing.set()

    def publish():
        gate.wait(timeout=10)
        published = []
        for index in range(8):
            pin = env.publish(f'p20-race-{index}', 292+index, scores={'NSE:AAA': 65+index, 'NSE:BBB': 45, 'NSE:CCC': 30})
            build_snapshot(world.generations, world.snapshot, pin)
            published.append(pin.scan_run_id)
        publishing.clear()
        return published

    def read():
        gate.wait(timeout=10)
        successful = 0
        seen = set()
        for _ in range(80):
            response = client.get('/api/v2/serving/leaderboard')
            if response.status_code == 503:
                # P03 commits an intent before its post-commit availability
                # receipt. That interval fails closed; verified last-good
                # static bytes retain their own explicit pin throughout it.
                assert publishing.is_set()
                assert response.json()['detail']['code'] == 'GENERATION_INTEGRITY_FAILED'
                snapshot, rows = read_snapshot(world.snapshot)
                assert rows and snapshot['scan_run_id']
                continue
            assert response.status_code == 200, response.text
            current = response.json()
            pin = pin_args(current)
            expected = {row['listing_id']: row for row in current['data']['items']}
            assert len(expected) == current['quality']['eligible_count'] == 3
            for listing, row in expected.items():
                item = get(client, '/api/v2/serving/stocks/'+listing, params=pin)
                assert pin_args(item) == pin
                assert item['data']['composite_score'] == row['composite_score']
            old = get(client, '/api/v2/serving/stocks/NSE:AAA', params=old_pin)
            assert pin_args(old) == old_pin
            assert old['data']['composite_score'] == next(row['composite_score'] for row in old_items if row['listing_id']=='NSE:AAA')
            snapshot, rows = read_snapshot(world.snapshot)
            # Static may lag live, but identifies its own immutable generation.
            exact = get(client, '/api/v2/serving/stocks/NSE:AAA', params={'scan_run_id': snapshot['scan_run_id'], 'manifest_sha256': snapshot['manifest_sha256']})
            assert exact['data']['composite_score'] == next(row['composite_score'] for row in rows if row['listing_id']=='NSE:AAA')
            seen.add(current['scan_run_id']); successful += 1
            if successful == 20:
                break
        assert successful == 20
        return successful, seen

    with ThreadPoolExecutor(max_workers=3) as pool:
        publisher, reader1, reader2 = pool.submit(publish), pool.submit(read), pool.submit(read)
        runs = publisher.result(timeout=90)
        results = [reader1.result(timeout=90), reader2.result(timeout=90)]
    assert sum(count for count, _ in results) == 40
    final = get(client, '/api/v2/serving/leaderboard')
    assert final['scan_run_id'] == runs[-1] != initial['scan_run_id']
    assert read_snapshot(world.snapshot)[0]['scan_run_id'] == runs[-1]


def test_outage_corrupt_snapshot_and_rights_withdrawal_are_explicit(world, monkeypatch):
    old = get(world.client, '/api/v2/serving/leaderboard')
    old_manifest, old_rows = read_snapshot(world.snapshot)
    monkeypatch.setenv('TR_SERVING_DB_PATH', str(world.cfg.root/'missing.sqlite'))
    outage = world.client.get('/api/v2/serving/leaderboard')
    assert outage.status_code == 503
    # Last-good static remains labelled with its own old identity, never current.
    assert read_snapshot(world.snapshot) == (old_manifest, old_rows)
    monkeypatch.setenv('TR_SERVING_DB_PATH', str(world.world.env.gens.engine.url.database))
    newer = world.world.env.publish('p20-new-live', 292, scores={'NSE:AAA': 80})
    assert get(world.client, '/api/v2/serving/leaderboard')['scan_run_id'] == newer.scan_run_id
    assert read_snapshot(world.snapshot)[0]['scan_run_id'] == old['scan_run_id'] != newer.scan_run_id
    active = world.snapshot/'active.json'
    saved = active.read_bytes()
    active.write_text('{broken')
    with pytest.raises(ServingError, match='SNAPSHOT_INTEGRITY_FAILED'):
        read_snapshot(world.snapshot)
    active.write_bytes(saved)
    assert read_snapshot(world.snapshot)[0]['scan_run_id'] == old['scan_run_id']
    monkeypatch.setenv('TR_SERVING_FIXTURE_MODE', '0')
    for path in ('/api/v2/serving/leaderboard', '/api/v2/stocks/NSE:AAA/evidence'):
        denied = world.client.get(path, params=pin_args(old))
        assert denied.status_code == 403
        assert denied.json()['detail']['code'] == 'RIGHTS_BLOCKED'
    monkeypatch.setenv('TR_CONTEXT_FIXTURE_MODE', '0')
    assert world.client.get('/api/v2/issuers/iss_a/research', params={**pin_args(old), 'listing_id':'NSE:AAA'}).status_code == 403
    assert get(world.client, '/health') == {'status': 'ok'}


def test_p01_identity_to_p02_available_bars_and_actual_api_gates(world, monkeypatch, tmp_path):
    """Real accepted registry/storage join, independent of P14's invented AAA aliases."""
    from tests.p10_fixture import identity
    from tests.test_market_p02 import bar, T0
    from app.data.market_store import upgrade_market_schema, insert_bar, read_as_known
    registry = identity()
    cutoff = datetime(2024, 1, 2, 10, tzinfo=timezone.utc)
    from app.data.identity import SymbolAlias
    registry.add_alias(SymbolAlias('yfinance', 'SYNTHETIC-ALPHA.NS', 'lst_iss_a', date(2000,1,1), None, datetime(2020,1,1,tzinfo=timezone.utc), 'fixture'))
    listing = registry.resolve_legacy_ticker('SYNTHETIC-ALPHA.NS', date(2024,1,2), cutoff)
    assert listing == 'lst_iss_a'
    assert registry.instruments[registry.listings[listing].instrument_id].issuer_id == 'iss_a'
    engine = create_engine(f'sqlite:///{tmp_path / "p02-chain.sqlite"}')
    try:
        upgrade_market_schema(engine)
        accepted = insert_bar(engine, replace(bar(), listing_id=listing))
        future = replace(bar(date(2024,1,3), close=101), listing_id=listing, available_at=T0+timedelta(days=1), revision_id='v2')
        insert_bar(engine, future)
        assert read_as_known(engine, listing, cutoff) == (accepted,)
        assert read_as_known(engine, 'NSE:AAA', cutoff) == ()
        assert len(read_as_known(engine, listing, cutoff+timedelta(days=2))) == 2
    finally:
        engine.dispose()
    for key in ('TR_IDENTITY_FIXTURE_MODE', 'TR_MARKET_FIXTURE_MODE'):
        monkeypatch.setenv(key, '1')
    universe = get(world.client, '/api/v2/identity/universe', params={'session_date':'2024-01-02','as_known_at':cutoff.isoformat(),'fixture_count':3})
    assert universe['total'] == 3 and universe['rights_mode'] == 'SYNTHETIC_ONLY'
    quality = get(world.client, '/api/v2/market/session-quality', params={'as_known_at':cutoff.isoformat()})
    assert quality['quality_state'] == 'NO_BARS'  # Preview never pretends our private bars are published.
    monkeypatch.setenv('TR_MARKET_FIXTURE_MODE', '0')
    assert world.client.get('/api/v2/market/session-quality', params={'as_known_at':cutoff.isoformat()}).status_code == 503


def test_current_source_rights_revocation_withholds_context_without_disabling_core(world):
    from tests.p11_fixture import rights11
    from app.context.sources import EXCERPT
    from app.data.rights import Operation
    live = get(world.client, '/api/v2/serving/leaderboard')
    params = {**pin_args(live), 'listing_id':'NSE:AAA'}
    before = get(world.client, '/api/v2/issuers/iss_a/research', params=params)
    assert before['facts'], 'Must exercise actual authorized evidence before withdrawal'
    # Same canonical registry as ingestion/finance; no second authorization registry.
    world.world.env.ctx.base.set_rights(rights11(revoke=((Operation.DISPLAY, EXCERPT),)))
    after = get(world.client, '/api/v2/issuers/iss_a/research', params=params)
    assert after['facts'] == [] and after['derived_metrics'] == []
    assert after['technical']['scan_run_id'] == live['scan_run_id']
    assert get(world.client, '/api/v2/serving/leaderboard')['scan_run_id'] == live['scan_run_id']
