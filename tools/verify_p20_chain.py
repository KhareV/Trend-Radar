#!/usr/bin/env python3
"""Actual accepted P01→P02→P03/P04→P05/P08/P09/P12/P14 fixture journey.

No new registry implementation: all state uses accepted service classes. The
listing's colon spelling is an explicitly registered synthetic identity, never
an inferred ticker-to-issuer join. No external transport or real notification.
"""
from pathlib import Path
from dataclasses import replace
from datetime import datetime, timezone, timedelta, date
import json
import math
from hashlib import sha256
import socket
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT / "backend"))
def blocked(*args,**kwargs): raise RuntimeError("CHAIN_NETWORK_DISABLED")
socket.create_connection = blocked
socket.socket.connect = blocked

def main():
    from pytest import MonkeyPatch
    from sqlalchemy import create_engine
    from tests.p20_world import make_world
    from tests.p14_fixture import KEY
    from tests.test_market_p02 import bar
    from app.data.identity import IdentityRegistry, SymbolAlias
    from app.data.market_store import upgrade_market_schema, insert_bar, read_as_known
    from app.serving.snapshot import build_snapshot, read_snapshot
    from app.quant.methods import legacy_reproduce, FACTOR_IDS
    import pandas as pd
    from app.signals.relative_strength import compute_rs_raw, rank_universe, rs_score_to_0_100
    from app.signals.momentum import compute_momentum
    from app.signals.trend_template import compute_trend_template
    from app.signals.vcp import compute_vcp
    from app.signals.mansfield import compute_mansfield
    from app.signals.frog_in_pan import compute_fip
    from app.signals.volume import compute_volume
    from app.signals.adx_signal import compute_adx
    from app.signals.composite import compute_composite
    from tests.p09_fixture import SESSIONS
    with tempfile.TemporaryDirectory(prefix="tr-p20-chain-") as raw, MonkeyPatch.context() as mp:
        root = Path(raw).resolve()
        world = make_world(root,mp)
        env, client = world.world.env, world.client
        accepted_identity = env.ctx.base.runner.identity
        identity = IdentityRegistry()
        identity.add_issuer(accepted_identity.issuers["iss_a"])
        identity.add_instrument(accepted_identity.instruments["ins_iss_a"])
        identity.add_listing(replace(accepted_identity.listings["lst_iss_a"],listing_id="NSE:AAA"))
        identity.add_alias(SymbolAlias("yfinance","SYNTHETIC-ALPHA.NS","NSE:AAA",date(2000,1,1),None,datetime(2020,1,1,tzinfo=timezone.utc),"fixture"))
        identity.add_alias(SymbolAlias("NSE","AAA","NSE:AAA",date(2000,1,1),None,datetime(2020,1,1,tzinfo=timezone.utc),"fixture"))
        cutoff = datetime.now(timezone.utc)
        listing = identity.resolve_legacy_ticker("SYNTHETIC-ALPHA.NS",date(2024,1,2),cutoff)
        assert listing == "NSE:AAA"
        # Independent synthetic upstream observations, never copied from P03.
        source = []
        for index, session in enumerate(SESSIONS[:292]):
            close = 100 * math.exp(index * .002 + .008 * math.sin(index * .8))
            source.append({"session_date":session.isoformat(),"open":close*.999,"high":close*1.005,
                           "low":close*.995,"close":close,"volume":1000+(index%7)*100})
        engine = create_engine("sqlite:///"+str(root/"p02.sqlite"))
        upgrade_market_schema(engine)
        instant = cutoff-timedelta(days=1)
        for row in source:
            value = replace(bar(date.fromisoformat(row["session_date"])),listing_id=listing,
                            open=row["open"],high=row["high"],low=row["low"],close=row["close"],volume=row["volume"],
                            observed_at=instant,source_published_at=instant,retrieved_at=instant,first_seen_at=instant,available_at=instant)
            insert_bar(engine,value)
        stored = read_as_known(engine,listing,cutoff)
        chart = [{"session_date":b.session_date.isoformat(),"open":b.open,"high":b.high,"low":b.low,"close":b.close,"volume":b.volume} for b in stored]
        assert chart == source
        frame = pd.DataFrame(chart).rename(columns={"open":"Open","high":"High","low":"Low","close":"Close","volume":"Volume"})
        frame.index = pd.to_datetime(frame.pop("session_date"))
        benchmark = frame.copy()
        benchmark["Close"] = [1000*math.exp(i*.001) for i in range(len(frame))]
        rank = rank_universe({listing:compute_rs_raw(frame)})[listing]
        momentum = compute_momentum(frame)
        trend, vcp = compute_trend_template(frame,rank), compute_vcp(frame)
        mansfield, fip, volume, adx = compute_mansfield(frame,benchmark), compute_fip(frame), compute_volume(frame), compute_adx(frame)
        # Frozen scanner cohort rule: the sole finite 12-1 input ranks 100.
        assert math.isfinite(momentum.momentum_12_1)
        factor_scores = {"rs_rank":rs_score_to_0_100(rank),"momentum_12_1":100.0,"trend_template":trend.score,
                         "vcp":vcp.score,"mansfield_stage2":mansfield.score,"high_proximity":momentum.high_proximity_score,
                         "frog_in_pan":fip.fip_score,"risk_adjusted_momentum":momentum.risk_adj_score,
                         "volume_surge":volume.score,"adx":adx.score}
        composite = compute_composite(factor_scores["rs_rank"],100.0,trend.score,vcp.score,mansfield.score,
                                      momentum.high_proximity_score,fip.fip_score,momentum.risk_adj_score,volume.score,adx.score)
        assert composite.composite_score == legacy_reproduce(factor_scores).composite_score
        issuer_id = identity.instruments[identity.listings[listing].instrument_id].issuer_id
        instrument_id = identity.listings[listing].instrument_id
        store, owner = world.generations, "p20-fixture-chain"
        run = store.create_run(idempotency_key="p20-upstream-chain",owner_id=owner,universe_revision_id="explicit-p01-fixture",
                               session_date=stored[-1].session_date,expected_listings=(listing,),provider_vintages={"synthetic":"independent-p02-v1"})
        store.transition(run,owner,"INGESTING");store.transition(run,owner,"CALCULATING")
        store.record_member(run,owner,listing,"VALID","SYNTHETIC_P02_INPUTS")
        for factor in factor_scores: store.record_factor(run,owner,listing,factor,"VALID")
        store.transition(run,owner,"STAGING")
        store.stage_payload(run,owner,listing,{"listing_id":listing,"ticker":"AAA","name":identity.issuers[issuer_id].legal_name,
                            "sector":"Synthetic Technology","composite_score":composite.composite_score,"rs_rank":rank,
                            "last_price":stored[-1].close,"trend_template_pass":trend.passes,"vcp_detected":vcp.detected,
                            "rights_mode":"SYNTHETIC_ONLY","chart":chart})
        p09 = {"schema_version":"P09_EVIDENCE_V1","rights_mode":"SYNTHETIC_ONLY","chart_price_basis":"RAW",
               "adjustment_vintage":"raw-v1","volume_unit":"SHARES","corporate_actions_known_through":chart[-1]["session_date"],
               "corporate_actions":{},"legacy":{listing:{f:{"score":float(score),"state":"VALID"} for f,score in factor_scores.items()}},
               "candidate":{listing:[]},"identity":{listing:{"issuer_id":issuer_id,"instrument_id":instrument_id}}}
        calendar={"schema_version":"P07_EVIDENCE_V1","rights_mode":"SYNTHETIC_ONLY","market":"NSE","currency":"INR",
                  "calendar_version":"p20-independent-fixture-v1","sessions":[r["session_date"] for r in chart],
                  "classification_version":"p20-fixture-v1","classifications":{listing:{"sector_id":"TECH","name":"Synthetic Technology"}}}
        lineage={"schema_version":"P20_INPUT_LINEAGE_V1","listing_id":listing,"issuer_id":issuer_id,"instrument_id":instrument_id,
                 "p02_bars":len(stored),"p02_chart_sha256":sha256(json.dumps(chart,sort_keys=True).encode()).hexdigest(),
                 "factor_scores":factor_scores,"method_version":"legacy_v1","scope":"SYNTHETIC_ONLY"}
        for path,value in (("p09/evidence.json",p09),("p07/evidence.json",calendar),("p20/input-lineage.json",lineage)):
            store.stage_artifact(run,owner,path,json.dumps(value,sort_keys=True).encode())
        store.validate(run,owner)
        pin=store.publish(run,owner,expected_pointer_version=store.pin().pointer_version)
        params={"scan_run_id":pin.scan_run_id,"manifest_sha256":pin.manifest_digest}
        def get(path,**kwargs):
            response=client.get(path,**kwargs)
            assert response.status_code==200,response.text
            return response.json()
        live=get("/api/v2/serving/leaderboard")
        evidence=get("/api/v2/stocks/"+listing+"/evidence",params=params)
        ident=evidence["data"]["identity"]
        assert ident["issuer_id"]==identity.instruments[identity.listings[listing].instrument_id].issuer_id=="iss_a"
        assert ident["instrument_id"]==identity.listings[listing].instrument_id
        assert live["scan_run_id"]==evidence["scan_run_id"]==pin.scan_run_id
        raw_item=world.generations.read_pinned(pin)["items"][0]
        assert raw_item["chart"]==chart
        assert raw_item["composite_score"]==legacy_reproduce(factor_scores).composite_score
        screen=client.post("/api/v2/screening/evaluate",json={**params,"screen":{"version":"P08_AST_V1","root":{"kind":"predicate","field":"composite_score","op":"gte","value":0}}})
        assert screen.status_code==200 and screen.json()["scan_run_id"]==pin.scan_run_id
        context=get("/api/v2/issuers/iss_a/research",params={**params,"listing_id":listing})
        assert context["technical"]["scan_run_id"]==pin.scan_run_id and context["facts"]
        rule=env.rule("canonical_chain",first_crossing=False,condition={"kind":"LEVEL","metric":"composite_score","op":"GTE","level":0})
        response=client.put("/api/v2/monitor/rules",headers={"X-TR-Workspace":KEY},json={"rules":[rule]})
        assert response.status_code==200,response.text
        response=client.post("/api/v2/monitor/evaluate",headers={"X-TR-Workspace":KEY},json={"watchlists":[{"watchlist_id":"w1","listing_ids":[listing]}],"include_context":True})
        assert response.status_code==200,response.text
        alerts=get("/api/v2/monitor/alerts",headers={"X-TR-Workspace":KEY})
        assert alerts["alerts"]
        build_snapshot(world.generations,world.snapshot,pin)
        manifest,rows=read_snapshot(world.snapshot)
        assert manifest["scan_run_id"]==pin.scan_run_id and rows[0]["listing_id"]==listing
        engine.dispose()
        print(json.dumps({"schema":"P20_CANONICAL_CHAIN_V1","status":"PASS","scope":"SYNTHETIC_ONLY",
                          "listing_id":listing,"issuer_id":ident["issuer_id"],"instrument_id":ident["instrument_id"],
                          "p02_bars":len(stored),"scan_run_id":pin.scan_run_id,"manifest_sha256":pin.manifest_digest,
                          "identity_display_state":ident["identity_state"],"context_facts":len(context["facts"]),
                          "monitor_alerts":len(alerts["alerts"]),"snapshot_pin_match":True,"legacy_math_match":True,
                          "external_requests":0,"real_notifications":0},indent=2))

if __name__=="__main__":main()
