"""Child-process scenarios for test_stack_fwd_v2.py (derived from the v1 suite; amendment checks replaced by registration-lineage checks) (STACK_FWD_v1 pre-issue checks, closure audit 25 Nov 2026).

Run ONLY by test_stack_fwd.py with HOME set to a temporary directory and TR_NSE_CALENDAR pointing at a synthetic calendar, so every default path of
stack_fwd (journal, models, exchange files, registration copies) resolves inside the disposable root. The data context, roster, feature build and
model fit are fakes; the registration and amendment are written fresh into the temporary root. Prints one JSON object: scenario -> [ok, detail]."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import pickle
import sys
import types
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(sys.argv[1])
T = Path(sys.argv[2])
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "tools/personal"))

import trhome  # noqa: E402

assert str(trhome.research()).startswith(str(T)), "state root is not disposable"

import agg_all_signals_a1 as A  # noqa: E402
import liquid250_benchmark_20261125 as L  # noqa: E402
import range_iv_shadow as RV  # noqa: E402
import stack_fwd_v2 as SF  # noqa: E402
import app.forecast.hindcast as H  # noqa: E402
from app.forecast import pitroster as PR  # noqa: E402

for p in (SF.OUT, SF.EXCH):
    assert str(p).startswith(str(T)), p
SF.REG = T / "prereg.json"
SF.EXCH.mkdir(parents=True, exist_ok=True)
results: dict = {}


def check(name, ok, detail=""):
    results[name] = [bool(ok), str(detail)]


class FakeGBT:
    def predict(self, Z):
        return Z[:, 0] * 0.5


N = 5
state = {"dates": None, "members": np.arange(N)}
INFO = [{"ident": 100 + a, "symbols": [f"S{a}"]} for a in range(N)]


def fake_ctx():
    D = len(state["dates"])
    bp = types.SimpleNamespace(dates=tuple(state["dates"]), close=np.ones((N, D)))
    return {"bp": bp, "V": np.ones((N, D)), "row_of": np.arange(N), "info": INFO}


L.ctx = fake_ctx
PR.roster_at = lambda V, i, liquid_top=250, min_observed=120: {"members": state["members"]}


def fake_build(origin, members):
    w = SF.OUT / "work"
    w.mkdir(parents=True, exist_ok=True)
    X = np.arange(len(members), dtype=float)[:, None]
    np.savez_compressed(w / "features.npz", X=X, names=np.array(["mom12_1"]))
    pd.DataFrame({"origin": origin, "i": len(state["dates"]) - 1, "a": members, "y": np.nan}).to_csv(w / "rows.csv.gz", index=False)
    (w / "families.json").write_text(json.dumps({"PRICE": ["mom12_1"]}))
    return w


fits = []


def fake_fit(work, s):
    meta = pd.read_csv(work / "rows.csv.gz")
    Z = np.load(work / "features.npz")["X"]
    fits.append(s)
    blob = pickle.dumps({"ridge": (np.array([1.0]), np.array([0.0]), 0.0), "gbt": FakeGBT(), "alpha": 1, "train_rows": 10, "last_train_origin_i": s})
    return blob, Z, meta


real_build = SF.build_features
SF.build_features, SF.fit_models = fake_build, fake_fit
A.design = lambda X, meta, fam, names, use: (np.asarray(X, float), 1)


class FakeDT(dt.datetime):
    NOW = None

    @classmethod
    def now(cls, tz=None):
        return cls.NOW


SF.dt = types.SimpleNamespace(datetime=FakeDT, date=dt.date, timezone=dt.timezone, timedelta=dt.timedelta)
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def emit_for(origin, now_ist, file=True):
    state["dates"] = [d.isoformat() for d in pd.bdate_range("2026-11-02", origin).date]
    if file:
        (SF.EXCH / f"{origin}.zip").write_bytes(f"exchange file {origin}".encode())
    FakeDT.NOW = dt.datetime.fromisoformat(now_ist).replace(tzinfo=IST).astimezone(dt.timezone.utc)
    return SF.emit()


def bodies(name="predictions.ndjson"):
    p = SF.OUT / name
    return [json.loads(x)["body"] for x in p.read_text().splitlines() if x.strip()] if p.exists() else []


FakeDT.NOW = dt.datetime(2026, 11, 25, 12, 0, tzinfo=dt.timezone.utc)
SF.register()
reg = SF.registration()
am = {"sha256": reg["sha256"]}
v1 = json.loads((ROOT / "docs/forecasting/preregistration-stack-fwd-v1.json").read_text())["sha256"]
a1 = json.loads((ROOT / "docs/forecasting/preregistration-stack-fwd-v1-amendment-1.json").read_text())["sha256"]
check("v2 registration hash verifies and links to v1 and its amendment 1", reg["parent"] == {"version": "STACK_FWD_v1", "registration_sha256": v1, "amendment_1_sha256": a1})

# a legacy record without issue_id, like the live 2026-11-20 pipeline test: kept, never counted, never scored
SF.OUT.mkdir(parents=True, exist_ok=True)
H.Ledger(SF.OUT / "predictions.ndjson").append({"kind": "FORECAST", "candidate_version": "STACK_FWD_v1", "origin": "2026-11-13", "a": 0, "symbol": "S0",
                                                 "grade": "LATE", "entry_session": "2026-11-16", "exit_session": "2026-12-11"})

r = emit_for("2026-11-20", "2026-11-23T10:00:00")   # after Monday's open while the panel is current -> LATE
check("pilot-time fit on a LATE origin (as in the live journal)", r.get("grade") == "LATE" and len(fits) == 1, r)
r = emit_for("2026-11-27", "2026-11-28T10:00:00")
check("first eligible Friday before the next open -> PROSPECTIVE, REUSING the pilot-time model (v1 + amendment 1)",
      r.get("grade") == "PROSPECTIVE" and len(fits) == 1, f"{r.get('grade')}, fits={len(fits)}")
r = emit_for("2026-11-27", "2026-11-29T10:00:00")
check("same origin again -> refused, nothing written", r.get("records_written") == 0, r.get("reason"))
r = emit_for("2026-12-03", "2026-12-03T20:00:00")
check("midweek session -> PILOT", r.get("grade") == "PILOT", r.get("grade"))
r = emit_for("2026-12-04", "2026-12-07T10:00:00")
check("Friday written after Monday 09:15 -> LATE", r.get("grade") == "LATE", r.get("grade"))

comp = [b for b in bodies() if b.get("kind") == "ISSUE_COMPLETE" and b["origin"] == "2026-11-27"][0]
fc = [b for b in bodies() if b.get("kind") == "FORECAST" and b.get("issue_id") == comp["issue_id"]]
check("keyed identity: each record's ident and symbol come from its issuer id; one record per member; no duplicates",
      sorted(b["a"] for b in fc) == list(range(N)) and all(b["ident"] == INFO[b["a"]]["ident"] and b["symbol"] == INFO[b["a"]]["symbols"][-1] for b in fc), len(fc))
check("input provenance: ISSUE_COMPLETE records the origin's exchange file hash and the panel's last session",
      comp["inputs"]["exchange_sha256"] == hashlib.sha256((SF.EXCH / "2026-11-27.zip").read_bytes()).hexdigest() and comp["inputs"]["panel_last_session"] == "2026-11-27",
      comp.get("inputs"))

check("insider-feed provenance recorded (absent store -> 0 files, no date)", comp["inputs"]["insider_feed"] == {"files": 0, "newest_broadcast": None}, comp["inputs"].get("insider_feed"))
st_sha = hashlib.sha256(SF.SECTOR_TABLE.read_bytes()).hexdigest()
check("sector-table provenance: hash recorded and a content-addressed copy kept in the journal's inputs",
      comp["inputs"]["sector_table"]["sha256"] == st_sha and (SF.OUT / "inputs" / f"sector-table-{st_sha}.csv").read_bytes() == SF.SECTOR_TABLE.read_bytes())

for f in [d.isoformat() for d in pd.date_range("2026-12-11", periods=14, freq="7D").date]:   # 2026-12-25 is a holiday in the fixture calendar
    emit_for(f, (dt.date.fromisoformat(f) + dt.timedelta(days=1)).isoformat() + "T10:00:00")
idx = json.loads((SF.OUT / "models" / "index.json").read_text())
st = SF.status()
check("refit only after 13 counted origins since the last fit; holiday Friday not counted",
      len(fits) == 2 and [x["counted_at_fit"] for x in idx] == [0, 13] and st["counted_origins"] == 14, f"fits={len(fits)} idx={[x['counted_at_fit'] for x in idx]} counted={st['counted_origins']}")

orig, calls = H.Ledger.append, {"n": 0}


def boom(self, rec):
    calls["n"] += 1
    if calls["n"] == 3:
        raise OSError("simulated crash mid-issue")
    return orig(self, rec)


H.Ledger.append = boom
try:
    emit_for("2027-03-19", "2027-03-20T10:00:00")
    crashed = False
except OSError:
    crashed = True
H.Ledger.append = orig
retry = emit_for("2027-03-19", "2027-03-20T11:00:00")
aband = [b for b in bodies() if b.get("kind") == "ISSUE_ABANDONED" and b["origin"] == "2027-03-19"]
comp = [b for b in bodies() if b.get("kind") == "ISSUE_COMPLETE" and b["origin"] == "2027-03-19"]
check("crash mid-issue: partial issue abandoned, retry completes once, only the complete issue counts",
      crashed and len(aband) == 1 and len(comp) == 1 and comp[0]["records"] == N and SF.status()["counted_origins"] == 15, f"{len(aband)} {len(comp)} {retry.get('grade')}")
r = emit_for("2027-03-19", "2027-03-20T12:00:00")
check("after a complete issue the same origin is refused", r.get("records_written") == 0, r.get("reason"))

n0 = len(bodies())
r = emit_for("2027-03-26", "2027-04-03T10:00:00")
check("stale panel (behind the last final session) -> refused", "STALE" in r.get("reason", ""), r.get("reason"))
r = emit_for("2027-04-02", "2027-04-03T10:00:00", file=False)
check("origin exchange file missing -> refused", "not held" in r.get("reason", ""), r.get("reason"))
state["members"] = np.array([], dtype=int)
r = emit_for("2027-04-02", "2027-04-03T10:00:00")
check("empty roster -> refused (no zero-record issue)", "EMPTY" in r.get("reason", ""), r.get("reason"))
state["members"] = np.arange(N)
with SF.run_lock() as got:
    r_e = emit_for("2027-04-02", "2027-04-03T10:00:00")
    r_s = SF.score()
check("concurrent run: a second emit and a score are refused while the lock is held", got and "LOCKED" in r_e.get("reason", "") and "LOCKED" in r_s.get("reason", ""),
      f"{r_e.get('reason')} | {r_s.get('reason')}")
check("refusals wrote nothing", len(bodies()) == n0)
r = emit_for("2027-04-02", "2027-04-03T10:00:00")
check("the refused origin issues normally once inputs are complete and the lock is free", r.get("grade") == "PROSPECTIVE", r.get("grade"))

# synthetic matured scoring (fake exchange frames; nothing live is opened)
def cm_frame(session):
    k = (dt.date.fromisoformat(session) - dt.date(2026, 1, 1)).days
    return pd.DataFrame({"open": [100.0 + a for a in range(N)], "close": [100.0 + a + k * 0.01 * (a + 1) for a in range(N)]}, index=[f"S{a}" for a in range(N)])


RV.cm_frame = cm_frame
RV.share_effect = lambda sym, e, x: (2.0, False) if sym == "S1" else ((1.0, True) if sym == "S2" else (1.0, False))
target = [b for b in bodies() if b.get("kind") == "FORECAST" and b.get("origin") == "2026-11-27" and b.get("issue_id")]
ent, ext = target[0]["entry_session"], target[0]["exit_session"]
s0 = SF.score()
check("scorer before maturity: nothing scored (exit file not held)", not any(b["origin"] == "2026-11-27" for b in bodies("outcomes.ndjson")), s0)
(SF.EXCH / f"{ent}.zip").write_bytes(b"x")
(SF.EXCH / f"{ext}.zip").write_bytes(b"x")
s1 = SF.score()
outs = {b["symbol"]: b for b in bodies("outcomes.ndjson") if b["origin"] == "2026-11-27"}
e, x = cm_frame(ent), cm_frame(ext)
exp0 = math.log(x.loc["S0", "close"] / e.loc["S0", "open"])
exp1 = math.log(x.loc["S1", "close"] * 2.0 / e.loc["S1", "open"])
check("matured scoring: log(exit close x share multiplier / entry open); entitlement case unresolved",
      len(outs) == N and abs(outs["S0"]["y"] - exp0) < 1e-12 and abs(outs["S1"]["y"] - exp1) < 1e-12 and outs["S2"]["state"] == "UNRESOLVED_ENTITLEMENT" and outs["S2"]["y"] is None,
      s1)
check("scorer ignores the legacy record and abandoned partial records", not any(b["origin"] in ("2026-11-13",) for b in bodies("outcomes.ndjson"))
      and sum(1 for b in bodies("outcomes.ndjson") if b["origin"] == "2027-03-19") == 0, "")
check("re-score is idempotent", SF.score().get("scored") == 0)
st = SF.status()
check("status shows counts only (no outcome value)", "y" not in json.dumps(st).replace('"y', '').lower() or all(k in ("origins", "complete_issues", "abandoned_issues", "counted_origins", "needed", "outcomes_recorded", "evaluation") for k in st), list(st))
ok1, _, n1 = H.verify_ledger(SF.OUT / "predictions.ndjson")
ok2, _, n2 = H.verify_ledger(SF.OUT / "outcomes.ndjson")
check("both hash chains verify", ok1 and ok2, f"{n1} predictions, {n2} outcomes")
try:
    SF.register()
    check("registration cannot be rewritten", False)
except SystemExit:
    check("registration cannot be rewritten", True)
SF.REG.write_text(SF.REG.read_text().replace("Spearman", "SPEARMAN"))
try:
    emit_for("2027-04-09", "2027-04-10T10:00:00")
    check("tampered registration stops emit", False)
except AssertionError as exc:
    check("tampered registration stops emit", True, exc)

# frozen issuer ids vs a renumbered identity table (a new listing shifts later ids; a reused symbol is resolved by "trading at the origin")
old = [{"symbols": ["AAA"]}, {"symbols": ["BBB"]}, {"symbols": ["CCC"]}]
cl_old = np.ones((3, 2))
fr, m, same = SF.map_frozen_ids(old, np.arange(3), cl_old, {"o1": 0, "o2": 1}, {"o1": np.array([0, 1, 2])}, {"o1": ["AAA#1", "BBB#2", "CCC#3"]})
check("id map: unchanged table -> identity", same and list(fr["o1"]) == [0, 1, 2], m.to_dict("list"))
new = [{"symbols": ["AAA"]}, {"symbols": ["ABC"]}, {"symbols": ["BBB"]}, {"symbols": ["CCC"]}, {"symbols": ["CCC"]}]   # ABC listed; CCC reused later
cl = np.array([[1.0, 1.0], [np.nan, 1.0], [1.0, 1.0], [1.0, np.nan], [np.nan, 1.0]])                                   # old CCC trades at o1, new CCC at o2 only
fr, m, same = SF.map_frozen_ids(new, np.arange(5), cl, {"o1": 0, "o2": 1}, {"o1": np.array([0, 1, 2])}, {"o1": ["AAA#1", "BBB#2", "CCC#3"]})
check("id map: new listing shifts later ids; reused symbol resolved by trading at the origin", (not same) and list(fr["o1"]) == [0, 2, 3], list(fr["o1"]))
meta = pd.DataFrame({"origin": ["o1"] * 3 + ["live"], "a": [0, 2, 3, 1], "v2": np.nan})
lab = pd.DataFrame({"origin": ["o1"] * 3, "a": [0, 1, 2], "v2": [0.01, 0.02, 0.03], "cls": ["x"] * 3})
rk = SF.rekey_labels(meta, m, lab).set_index(["origin", "a"])
check("labels re-keyed through the map (frozen BBB label lands on current id 2); live rows unlabelled",
      abs(rk.loc[("o1", 2), "v2"] - 0.02) < 1e-12 and abs(rk.loc[("o1", 3), "v2"] - 0.03) < 1e-12 and np.isnan(rk.loc[("live", 1), "v2"]), rk.v2.to_dict())
cl_amb = np.array([[1.0, 1.0], [1.0, 1.0], [1.0, 1.0], [1.0, 1.0], [1.0, 1.0]])
try:
    SF.map_frozen_ids(new, np.arange(5), cl_amb, {"o1": 0}, {"o1": np.array([2])}, {"o1": ["CCC#3"]})
    check("id map: ambiguous symbol fails closed", False)
except SystemExit as exc:
    check("id map: ambiguous symbol fails closed", "IDENTITY_UNRESOLVED" in str(exc), exc)

def fails(fn, token):
    try:
        fn()
        return False
    except SystemExit as exc:
        return token in str(exc)


cl3 = np.ones((3, 2))
check("id map: tag/id count mismatch fails closed",
      fails(lambda: SF.map_frozen_ids(old, np.arange(3), cl3, {"o1": 0}, {"o1": np.array([0, 1, 2])}, {"o1": ["AAA#1", "BBB#2"]}), "IDENTITY_UNRESOLVED"))
check("id map: duplicate frozen ids fail closed",
      fails(lambda: SF.map_frozen_ids(old, np.arange(3), cl3, {"o1": 0}, {"o1": np.array([0, 0])}, {"o1": ["AAA#1", "AAA#1"]}), "IDENTITY_UNRESOLVED"))
check("id map: origins without tags fail closed",
      fails(lambda: SF.map_frozen_ids(old, np.arange(3), cl3, {"o1": 0, "o2": 1}, {"o1": np.array([0]), "o2": np.array([1])}, {"o1": ["AAA#1"]}), "IDENTITY_UNRESOLVED"))
two = [{"symbols": ["XYZ"]}, {"symbols": ["XYZ"]}, {"symbols": ["QQQ"]}]                    # two frozen issuers would collapse onto one current id
check("id map: two frozen issuers onto one current id fail closed",
      fails(lambda: SF.map_frozen_ids(two, np.arange(3), np.array([[1.0], [np.nan], [1.0]]), {"o1": 0}, {"o1": np.array([0, 1])}, {"o1": ["XYZ#1", "XYZ#2"]}), "IDENTITY_UNRESOLVED"))
gap = [{"symbols": ["FRC"]}, {"symbols": ["FRC"]}]                                           # same symbol, two streams split by a trading gap
fr, m, _ = SF.map_frozen_ids(gap, np.arange(2), np.array([[1.0, np.nan], [np.nan, 1.0]]), {"o1": 0, "o2": 1}, {"o1": np.array([0]), "o2": np.array([1])},
                             {"o1": ["FRC#1"], "o2": ["FRC#2"]})
check("id map: gap-split streams with one symbol resolve by the stream trading at each origin", list(fr["o1"]) == [0] and list(fr["o2"]) == [1], fr)
ren = [{"symbols": ["OLDNM", "NEWNM"]}, {"symbols": ["OTHER"]}]                              # renamed after the freeze: the tag symbol stays in the list
fr, m, same = SF.map_frozen_ids(ren, np.arange(2), np.ones((2, 1)), {"o1": 0}, {"o1": np.array([0])}, {"o1": ["OLDNM#1"]})
check("id map: issuer renamed after the freeze still resolves by its frozen symbol", same and list(fr["o1"]) == [0])
mm = pd.DataFrame({"origin": ["o1", "o1"], "a": [5, 6], "a_frozen": [1, 1]})
check("label re-key: many-to-one map refused", fails(lambda: SF.rekey_labels(pd.DataFrame({"origin": ["o1", "o1"], "a": [5, 6]}), mm, lab), "LABEL_REKEY_FAILED"))
m1 = pd.DataFrame({"origin": ["o1"], "a": [5], "a_frozen": [0]})
check("label re-key: frozen-origin row without a frozen id refused",
      fails(lambda: SF.rekey_labels(pd.DataFrame({"origin": ["o1", "o1"], "a": [5, 7]}), m1, lab), "LABEL_REKEY_FAILED"))
badlab = pd.concat([lab, pd.DataFrame({"origin": ["live"], "a": [1], "v2": [0.5], "cls": ["x"]})])
rk = SF.rekey_labels(pd.DataFrame({"origin": ["o1", "live"], "a": [5, 1]}), m1, badlab)
check("label re-key: a label keyed to the live origin is never attached (live rows are not in the map)", np.isnan(rk.loc[rk.origin == "live", "v2"]).all() and len(rk) == 2)

import os
_cwd = os.getcwd()
decoy = T / "decoy"
(decoy / "data").mkdir(parents=True, exist_ok=True)
(decoy / "data" / "nifty500.csv").write_text("Company Name,Industry,Symbol,Series,ISIN Code\n")
os.chdir(decoy)
SF.REG.write_text(SF.REG.read_text().replace("SPEARMAN", "Spearman"))               # undo the earlier tamper scenario so emit reaches the check
n_before = len(bodies())
r = emit_for("2027-04-16", "2027-04-17T10:00:00")
os.chdir(_cwd)
check("sector table: a different file in the working directory is refused, nothing written",
      "SECTOR_TABLE_MISMATCH" in r.get("reason", "") and len(bodies()) == n_before, r.get("reason"))
check("sector table: from a neutral working directory the build reads exactly the recorded file", SF.sector_table_in_use().resolve() == SF.SECTOR_TABLE.resolve())

# v2-specific: the real build_features drops the INSIDER family from the design (fake A1 stage, synthetic frozen issuance)
os.chdir(_cwd)
lo = T / "l250"; lo.mkdir(exist_ok=True)
(lo / "issuance.json").write_text(json.dumps({"issued": {"2027-05-03": [f"S{a}#{100 + a}" for a in range(N)]}}))
L.OUT = lo
L.load_issued = lambda: {"2027-05-03": np.arange(N)}
state["dates"] = [d.isoformat() for d in pd.bdate_range("2027-04-01", "2027-05-07").date]
def fake_stage():
    w = A.OUT
    np.savez_compressed(w / "features.npz", X=np.zeros((N, 2)), names=np.array(["mom12_1", "ins_net_trades63"]))
    pd.DataFrame({"origin": "2027-05-07", "i": len(state["dates"]) - 1, "a": np.arange(N), "k": np.arange(N), "v2": np.nan}).to_csv(w / "rows.csv.gz", index=False)
    (w / "families.json").write_text(json.dumps({"PRICE": ["mom12_1"], "INSIDER": ["ins_net_trades63"]}))
A.stage_features = fake_stage
(SF.A1DIR).mkdir(parents=True, exist_ok=True); (SF.A1DIR / "protocol.json").write_text("{}")
w = real_build("2027-05-07", list(range(N)))
fam = json.loads((w / "families.json").read_text())
check("v2 build drops the INSIDER family from the design (PRICE kept)", "INSIDER" not in fam and fam.get("PRICE") == ["mom12_1"], fam)
check("v2 build writes the frozen-id map", json.loads((w / "identity_map.json").read_text())["pairs"] == N)

print(json.dumps(results))
