"""DIST_RISK_v1 confirmation endpoint (preregistration-confirm-dist-v1.json): weekly selection from issuance metadata only, matched four-model support,
clean-primary scoring from a captured scoring vintage, the 26-week / 2027-06-14 gate, one immutable decision, the registered criteria, the separate drift
monitor, and the seal (no realised price is opened before the gate). Synthetic journals only; the live journal is never touched."""
from __future__ import annotations

import datetime as dt
import json
import math
import sys
from pathlib import Path
from statistics import NormalDist
from types import SimpleNamespace

import numpy as np
import pytest

from app.forecast import distconfirm as DC
from app.forecast import distmetrics as M
from app.forecast import distshadow as DS
from app.forecast import tradingcal as TC
from app.forecast.hindcast import Ledger

Z = np.array([NormalDist().inv_cdf(q) for q in DS.QS])
AFTER = dt.datetime(2027, 7, 15, 12, tzinfo=dt.timezone.utc)


@pytest.fixture(autouse=True)
def weekday_calendar(monkeypatch):
    """synthetic sessions are every weekday: keep the machine's NSE holiday file out of these fixtures (a holiday is tested explicitly below)."""
    monkeypatch.setattr(DC, "exchange_calendar", lambda: TC.WEEKDAY_ONLY)


def bdays(start: str, n: int) -> list[str]:
    d, out = dt.date.fromisoformat(start), []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += dt.timedelta(days=1)
    return out


DATES = bdays("2026-09-01", 300)
FRIDAYS = [d for d in DATES if dt.date.fromisoformat(d).weekday() == 4 and d >= "2026-11-27"]


def world(N=120, sd=0.01, seed=0):
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(sd * rng.standard_normal((N, len(DATES))), axis=1))
    return SimpleNamespace(dates=tuple(DATES), tickers=tuple(f"S{i}.NS" for i in range(N)), close=close, open=close.copy())


def cut(p, last: str):
    n = p.dates.index(last) + 1
    return SimpleNamespace(dates=p.dates[:n], tickers=p.tickers, close=p.close[:, :n], open=p.open[:, :n])


def issue(led, journal, day, quant: dict, tickers: dict, fit: dict, written=None, grade="PROSPECTIVE_SHADOW", eligible=None, art=None):
    written = written or f"{day}T12:30:00+00:00"                                               # 18:00 IST: after the close, before the next open
    if art is None:
        art = DS.save_artifact(journal, fit["fit_origin_session"], {"last_train_origin": 0}, {"r": list(Z), "e": list(Z), "pool": list(Z), "n_rows": 1}, fit_origin=fit["fit_origin_session"])
    for m in DS.MODELS:
        led.append({"kind": "DIST_PREDICTION", "evidence_grade": grade, "candidate_version": DS.CANDIDATE, "model": m, "horizon": DS.H, "origin_session": day, "information_cutoff_session": day,
                    "written_utc": written, "planned_entry_not_before_utc": DS.entry_open_utc(day).isoformat(timespec="minutes"), "prereg_sha256": DC.V13_SHA256, "data_sha256": "d" * 64,
                    "weights_sha256": art[1], "weights_file": art[0].name, **fit, "target_version": DS.TARGET_VERSION, "quantile_levels": list(DS.QS),
                    "eligible_count": eligible or len(tickers[m]), "forecasted_count": len(tickers[m]), "tickers": list(tickers[m]), "quantiles": [list(map(float, q)) for q in quant[m]]})
    return art


def build(journal: Path, p, weeks=26, risk_scale=1.0, hist_scale=1.3, months_bad=(), extra_midweek=True, drop_hist=1, scales=None, skip=()):
    """26 weekly Friday origins after the registration with the 63-session cadence in the fit fields; D_RISK = the true 20-session quantiles (x risk_scale), B_HIST wider."""
    led = Ledger(journal / DS.LEDGER)
    s20 = 0.01 * math.sqrt(20)
    names = list(p.tickers)
    anchor, art = None, None
    for k, day in enumerate(FRIDAYS[:weeks]):
        if day in skip:
            continue
        i = DATES.index(day)
        if anchor is None or i - DATES.index(anchor) >= DS.REFIT_SESSIONS:
            since = None if anchor is None else i - DATES.index(anchor)
            anchor, art = day, None
        else:
            since = None
        fit = {"fit_origin_session": anchor, "fit_age_sessions": i - DATES.index(anchor), "refit_cadence_sessions": DS.REFIT_SESSIONS, "sessions_since_prior_fit": since}
        scale = (scales or {}).get(day, 0.3 if day[:7] in months_bad else risk_scale)
        q_r = np.tile(scale * s20 * Z, (len(names), 1))
        q_h = np.tile(hist_scale * s20 * Z, (len(names), 1))
        hist_names = names[drop_hist:]                                                      # B_HIST cannot forecast a short-history stock: outside common support
        tick = {"D_RISK": names, "D_EWMA": names, "B_POOL": names, "B_HIST": hist_names}
        quant = {"D_RISK": q_r, "D_EWMA": q_r, "B_POOL": q_r, "B_HIST": q_h[drop_hist:]}
        art = issue(led, journal, day, quant, tick, fit, eligible=len(names), art=art)
        if extra_midweek and k == 0:                                                         # a manual Wednesday issue after the first Friday: a MIDWEEK record of the next ISO week, kept but never counted
            mid = DATES[i + 3]
            issue(led, journal, mid, quant, tick, {**fit, "fit_age_sessions": fit["fit_age_sessions"] + 3, "sessions_since_prior_fit": None}, eligible=len(names), art=art)
    return led


def test_the_audit_fixture_gives_minus_100_zero_and_plus_100_on_its_three_supports(tmp_path):
    """the readiness audit's four stocks: per-model own support -100%, matched all windows 0%, matched clean windows +100% (hand arithmetic below)."""
    names = ("EASY.NS", "HARD.NS", "NOEXIT.NS", "JUMP.NS")
    t = DATES.index(FRIDAYS[0])
    o = np.full((4, len(DATES)), 100.0)
    c = o.copy()
    c[1, t + 20] = 100 * math.exp(0.2)
    c[2, t + 20] = math.nan
    c[3, t + 3], c[3, t + 20] = 100 * math.exp(0.45), 100 * math.exp(0.1)                   # a 0.45 daily move inside the window: unclean
    p = SimpleNamespace(dates=tuple(DATES), tickers=names, close=c, open=o)
    led = Ledger(tmp_path / DS.LEDGER)
    fit = {"fit_origin_session": FRIDAYS[0], "fit_age_sessions": 0, "refit_cadence_sessions": 63, "sessions_since_prior_fit": None}
    tick = {"D_RISK": list(names), "D_EWMA": list(names), "B_POOL": list(names), "B_HIST": ["JUMP.NS", "NOEXIT.NS", "EASY.NS"]}
    quant = {m: [[0.0] * 5] * 4 for m in ("D_RISK", "D_EWMA", "B_POOL")} | {"B_HIST": [[0.02] * 5] * 3}
    issue(led, tmp_path, FRIDAYS[0], quant, tick, fit, eligible=4)
    DC.capture_vintages(cut(p, DATES[t + 21]), tmp_path)
    item = DC.selection(tmp_path, limit=None)[0]
    head = DC.maturity_header(tmp_path, FRIDAYS[0])
    out = DC.read_outcomes(tmp_path, head, names)
    assert out["NOEXIT.NS"] == {"y": None, "reason": "NO_EXIT_CLOSE", "clean": True} and out["JUMP.NS"]["clean"] is False and out["EASY.NS"]["clean"] is True
    row = M.origin_metrics(item["records"], out, 4, FRIDAYS[0])
    # own-support arithmetic of the old generic summary: D_RISK (0 + 0.10 + 0.05)/3 = 0.05, B_HIST (0.01 + 0.04)/2 = 0.025 -> r = -100%
    own = {m: [s for s in item["records"][m]["tickers"] if out[s]["y"] is not None] for m in ("D_RISK", "B_HIST")}
    loss = {m: float(np.mean([abs(out[s]["y"] - item["records"][m]["quantiles"][item["records"][m]["tickers"].index(s)][0]) / 2 for s in own[m]])) for m in own}
    assert math.isclose((loss["B_HIST"] - loss["D_RISK"]) / loss["B_HIST"], -1.0)
    assert row["common"] == 3 and row["unresolved"] == {"NOEXIT.NS": "NO_EXIT_CLOSE"} and row["unclean"] == ["JUMP.NS"]
    a, k = row["all"]["models"], row["clean"]["models"]
    assert row["all"]["n"] == 2 and math.isclose(a["D_RISK"]["loss"], 0.025) and math.isclose(a["B_HIST"]["loss"], 0.025)           # 0%
    assert row["clean"]["n"] == 1 and math.isclose(k["D_RISK"]["loss"], 0.0, abs_tol=1e-15) and math.isclose(k["B_HIST"]["loss"], 0.01)   # +100%
    assert math.isclose((k["B_HIST"]["loss"] - k["D_RISK"]["loss"]) / k["B_HIST"]["loss"], 1.0)


def test_twenty_six_dates_but_twenty_five_matured_weeks_waits_then_decides_once(tmp_path):
    p = world()
    build(tmp_path, p)
    items = DC.selection(tmp_path)
    days = [it["day"] for it in items]
    wed = DATES[DATES.index(FRIDAYS[0]) + 3]
    assert len(items) == 26 and days == FRIDAYS[:26] and all(it["invalid"] is None for it in items)
    assert wed not in days                                                                          # 27 issued dates, 26 counted weeks: the midweek issue never displaces its week's scheduled origin
    last = DATES.index(FRIDAYS[25])
    DC.capture_vintages(cut(p, DATES[last + 19]), tmp_path)
    w = DC.confirm(tmp_path, now=AFTER)
    assert w["status"] == "WAITING" and w["counted_weeks"] == 26 and w["matured_weeks"] == 25            # 27 issued dates, 26 counted weeks, 25 matured
    assert w["midweek_not_counted"] == [{"origin": wed, "scheduled_origin": FRIDAYS[1], "source": "WEEKDAY_RULE"}] and w["data_gaps"] == []
    DC.capture_vintages(cut(p, DATES[last + 20]), tmp_path)                                          # exit known, but the clean window needs t+21
    assert DC.confirm(tmp_path, now=AFTER)["matured_weeks"] == 25
    DC.capture_vintages(cut(p, DATES[last + 21]), tmp_path)
    before = dt.datetime.combine(dt.date.fromisoformat(DATES[last + 20]), dt.time(12), dt.timezone.utc)   # after 14 Jun, but before the 26th window's clean end (t+21)
    assert DC.confirm(tmp_path, now=before)["matured_weeks"] == 25 and not (tmp_path / DC.RECEIPT).exists()
    d1 = DC.confirm(tmp_path, now=AFTER)
    assert d1["status"] == "DECIDED" and len(d1["counted_origins"]) == 26 and d1["verdict"] in ("CALIBRATED", "INCONCLUSIVE", "UNCALIBRATED")
    led = Ledger(tmp_path / "predictions.ndjson")
    led.append({"kind": "NOTE", "about_origin_session": FRIDAYS[3], "text": "late note", "written_utc": "2027-07-16T00:00:00+00:00"})
    d2 = DC.confirm(tmp_path, now=AFTER + dt.timedelta(days=30))
    assert d2 == d1                                                                                   # ONE decision: the receipt is returned unchanged


def test_nothing_realised_is_opened_before_the_gate(tmp_path, monkeypatch):
    p = world()
    build(tmp_path, p)
    DC.capture_vintages(p, tmp_path)                                                               # every window matured
    (tmp_path / DS.OUTCOMES).mkdir()                                                               # any attempt to read the per-record outcome ledger fails loudly
    calls = []

    def trap(*a, **k):
        calls.append(1)
        raise AssertionError("a realised price was opened before the registered gate")
    real = DC.read_outcomes
    monkeypatch.setattr(DC, "read_outcomes", trap)
    monkeypatch.setattr(DC, "EARLIEST", dt.date(2027, 7, 1))                                     # every window has matured by then in this fixture; the date gate alone decides
    early = dt.datetime(2027, 6, 30, 18, 0, tzinfo=dt.timezone.utc)                                # 30 Jun 23:30 IST: the day before the earliest decision date
    assert DC.confirm(tmp_path, now=early)["status"] == "WAITING" and not calls
    assert not (tmp_path / DC.RECEIPT).exists()
    with pytest.raises(AssertionError):                                                            # 1 Jul 00:30 IST: the gate opens, so the trap fires on the first price read
        DC.confirm(tmp_path, now=dt.datetime(2027, 6, 30, 19, 0, tzinfo=dt.timezone.utc))
    assert len(calls) == 1 and not (tmp_path / DC.RECEIPT).exists()

def test_after_the_gate_each_counted_origin_is_read_once(tmp_path, monkeypatch):
    p = world()
    build(tmp_path, p)
    DC.capture_vintages(p, tmp_path)
    calls = []
    real = DC.read_outcomes
    monkeypatch.setattr(DC, "read_outcomes", lambda *a, **k: (calls.append(a[1]["origin"]), real(*a, **k))[1])
    monkeypatch.setattr(DC, "EARLIEST", dt.date(2027, 7, 1))
    done = DC.confirm(tmp_path, now=dt.datetime(2027, 6, 30, 19, 0, tzinfo=dt.timezone.utc))
    assert done["status"] == "DECIDED" and len(calls) == 26 and len(set(calls)) == 26


def test_only_post_registration_prospective_non_excluded_issues_count(tmp_path):
    p = world()
    led = build(tmp_path, p, weeks=3, extra_midweek=False)
    first = FRIDAYS[0]
    assert [it["day"] for it in DC.selection(tmp_path, limit=None)] == FRIDAYS[:3]
    Ledger(tmp_path / "predictions.ndjson").append({"kind": "NOTE", "about_origin_session": first, "about_candidate_version": DS.CANDIDATE, "text": "x", "written_utc": "2026-11-28T00:00:00+00:00"})
    Ledger(tmp_path / "predictions.ndjson").append({"kind": "NOTE", "about_origin_session": FRIDAYS[1], "exclude": False, "text": "informational", "written_utc": "2026-11-28T00:00:00+00:00"})
    assert [it["day"] for it in DC.selection(tmp_path, limit=None)] == FRIDAYS[1:3]                   # excluded week drops; an informational note excludes nothing
    early = tmp_path / "pre"
    early.mkdir()
    q = {m: [list(0.04 * Z)] for m in DS.MODELS}
    t1 = {m: ["S0.NS"] for m in DS.MODELS}
    fit = {"fit_origin_session": "2026-11-20", "fit_age_sessions": 0, "refit_cadence_sessions": 63, "sessions_since_prior_fit": None}
    issue(Ledger(early / DS.LEDGER), early, "2026-11-20", q, t1, fit, written="2026-11-21T14:00:00+00:00")       # written before the registration (14:45 UTC)
    assert DC.selection(early, limit=None) == []
    late = tmp_path / "late"
    late.mkdir()
    issue(Ledger(late / DS.LEDGER), late, FRIDAYS[0], q, t1, {**fit, "fit_origin_session": FRIDAYS[0]}, written=DS.entry_open_utc(FRIDAYS[0]).isoformat())   # written at the entry open
    assert DC.selection(late, limit=None)[0]["invalid"] is not None or DC.selection(late, limit=None) == []


def test_an_invalid_counted_week_stays_counted_and_fails_the_operational_criterion(tmp_path):
    p = world()
    led = build(tmp_path, p)
    rec = json.loads((tmp_path / DS.LEDGER).read_text().splitlines()[0])["body"]
    led.append({k: v for k, v in rec.items() if k != "prev"})                                       # a duplicate D_RISK record at the first counted origin
    items = DC.selection(tmp_path)
    assert items[0]["day"] == FRIDAYS[0] and "duplicate" in items[0]["invalid"]
    DC.capture_vintages(p, tmp_path)
    d = DC.confirm(tmp_path, now=AFTER)
    assert d["criteria"]["5_operational"] is False and d["verdict"] != "CALIBRATED" and d["origins"][0]["invalid"]


def test_cadence_violations_are_detected_from_the_records(tmp_path):
    p = world()
    led = Ledger(tmp_path / DS.LEDGER)
    names = list(p.tickers)[:50]
    q = {m: np.tile(0.04 * Z, (50, 1)) for m in DS.MODELS}
    t = {m: names for m in DS.MODELS}
    a0 = issue(led, tmp_path, FRIDAYS[0], q, t, {"fit_origin_session": FRIDAYS[0], "fit_age_sessions": 0, "refit_cadence_sessions": 63, "sessions_since_prior_fit": None})
    issue(led, tmp_path, FRIDAYS[1], q, t, {"fit_origin_session": FRIDAYS[1], "fit_age_sessions": 0, "refit_cadence_sessions": 63, "sessions_since_prior_fit": 5})   # refit after 5 sessions
    issue(led, tmp_path, FRIDAYS[2], q, t, {"fit_origin_session": FRIDAYS[0], "fit_age_sessions": 70, "refit_cadence_sessions": 63, "sessions_since_prior_fit": None}, art=a0)  # fit too old
    issue(led, tmp_path, FRIDAYS[3], q, t, {"fit_origin_session": FRIDAYS[0], "fit_age_sessions": 15, "refit_cadence_sessions": 63, "sessions_since_prior_fit": None}, art=a0)
    probs = [it["invalid"] for it in DC.selection(tmp_path, limit=None)]
    assert probs[0] is None and "before the 63-session cadence" in probs[1] and "outside the 63-session cadence" in probs[2] and probs[3] is None


def _row(origin, n=100, l_risk=0.03, l_hist=0.031, h90=90, h50=50, h90_hist=None, common=100, eligible=100, unresolved=0):
    mk = lambda loss, a, b: {"loss": loss, "hit50": b, "hit90": a}                               # noqa: E731
    models = {"D_RISK": mk(l_risk, h90, h50), "D_EWMA": mk(l_risk, h90, h50), "B_POOL": mk(l_risk, h90, h50), "B_HIST": mk(l_hist, h90 if h90_hist is None else h90_hist, h50)}
    return {"origin": origin, "eligible": eligible, "forecasted": {}, "common": common, "unresolved": {f"U{i}": "NO_EXIT_CLOSE" for i in range(unresolved)}, "unclean": [],
            "all": {"n": n, "models": models}, "clean": {"n": n, "models": models}}


def test_the_registered_ratio_is_a_ratio_of_means_not_a_mean_of_ratios():
    rows = [_row("2027-01-01", l_risk=0.01, l_hist=0.02), _row("2027-01-08", l_risk=0.09, l_hist=0.10)]
    agg = M.aggregate(rows, "clean")
    assert math.isclose(agg["r"], ((0.02 - 0.01) + (0.10 - 0.09)) / (0.02 + 0.10))                   # 1/6, not the mean of 50% and 10%
    assert not math.isclose(agg["r"], (0.5 + 0.1) / 2)


def test_operational_and_calibration_boundaries():
    days = [f"2027-0{1 + k // 9}-{1 + k % 9:02d}" for k in range(26)]
    good = [_row(d) for d in days]
    assert M.decide(good)["criteria"]["5_operational"] is True
    assert M.decide([_row(d, unresolved=2) for d in days])["criteria"]["5_operational"] is False            # exactly 2% unresolved is not below 2%
    assert M.decide([_row(d, unresolved=1) for d in days])["criteria"]["5_operational"] is True
    low = [_row(d) for d in days]
    low[5] = _row(days[5], common=94, n=94, h90=85, h50=47)
    assert M.decide(low)["criteria"]["5_operational"] is False                                         # 94 of 100 eligible below 0.95 at one origin
    assert M.decide([_row(d, h90=95) for d in days])["verdict"] == "UNCALIBRATED"                        # pooled 90% coverage 0.95 outside [0.86, 0.94]
    worse = M.decide([_row(d, h90=87, h90_hist=89) for d in days])
    assert worse["criteria"]["1_pooled_coverage"] and not worse["criteria"]["4_calibration_vs_baseline"] and worse["verdict"] == "UNCALIBRATED"


def test_noninferiority_superiority_and_power_follow_the_registered_rules():
    days = [f"2027-0{1 + k // 9}-{1 + k % 9:02d}" for k in range(26)]
    rng = np.random.default_rng(1)
    better = [_row(d, l_risk=0.030, l_hist=0.0315 + 0.0002 * rng.standard_normal()) for d in days]            # D_RISK about 5% better, steadily
    res = M.decide(better)
    assert res["criteria"]["3_noninferiority"] and res["verdict"] == "CALIBRATED"
    b95, b975 = res["inference"]["bounds"]["95"], res["inference"]["bounds"]["97.5"]
    assert b975["lower_relative_gain"] <= b95["lower_relative_gain"] and res["superiority"] in ("SUPERIOR", "UNDERPOWERED")
    noisy = [_row(d, l_risk=0.030, l_hist=0.030 + 0.006 * rng.standard_normal()) for d in days]                 # no edge, large noise
    r2 = M.decide(noisy)
    assert r2["inference"]["relative_mde_80_one_sided_05"] > 0.01 and r2["superiority"] in ("UNDERPOWERED", "NOT_EVALUATED")
    worse = [_row(d, l_risk=0.033, l_hist=0.030 + 0.0002 * rng.standard_normal()) for d in days]            # 10% worse
    r3 = M.decide(worse)
    assert not r3["criteria"]["3_noninferiority"] and r3["verdict"] == "INCONCLUSIVE"


def test_a_calibrated_journal_is_decided_calibrated_end_to_end(tmp_path):
    p = world(N=200, seed=4)
    build(tmp_path, p)
    DC.capture_vintages(p, tmp_path)
    d = DC.confirm(tmp_path, now=AFTER)
    assert d["status"] == "DECIDED" and d["criteria"]["1_pooled_coverage"] and d["criteria"]["4_calibration_vs_baseline"] and d["criteria"]["5_operational"]
    assert d["operational"]["min_forecasted_share"] == 199 / 200 and d["clean_primary"]["models"]["D_RISK"]["mean_origin_loss"] < d["clean_primary"]["models"]["B_HIST"]["mean_origin_loss"]
    assert json.loads((tmp_path / DC.RECEIPT).read_text())["contract_sha256"] == DC.CONTRACT_SHA256


def test_two_consecutive_bad_months_withdraw_the_range_and_it_stays_withdrawn(tmp_path):
    p = world(N=150, seed=2)
    build(tmp_path, p, months_bad=("2027-01", "2027-02"))
    DC.capture_vintages(p, tmp_path)
    st = DC.write_drift_state(tmp_path, now=AFTER)
    assert st["state"] == "WITHDRAWN" and st["withdrawn_after_month"] == "2027-02" and "coverage" not in json.dumps(st).replace("90% coverage", "")
    one = tmp_path / "one"
    one.mkdir()
    build(one, p, months_bad=("2027-01",))
    DC.capture_vintages(p, one)
    assert DC.drift_state(one, now=AFTER)["state"] == "AVAILABLE"
    from app.forecast import publicview as PV
    assert PV.range_state(one)["state"] == "UNKNOWN"                          # no state written yet: verification unavailable, never a silent AVAILABLE
    DC.write_drift_state(one, now=AFTER)
    assert PV.range_state(tmp_path, AFTER)["state"] == "WITHDRAWN" and PV.range_state(one, AFTER) == {"state": "AVAILABLE", "reason": None}


def test_status_honours_the_journal_argument(tmp_path):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/personal"))
    import shadow_run as SR
    p = world()
    build(tmp_path, p, weeks=2, extra_midweek=False)
    out = SR.status_payload(tmp_path)
    assert out["distribution_candidate"]["predictions"] == 8 and out["distribution_candidate"]["latest_origin"] == FRIDAYS[1]
    assert out["distribution_candidate"]["performance"].startswith("SEALED")


def test_the_contract_hash_is_checked(monkeypatch, tmp_path):
    bad = tmp_path / "c.json"
    raw = json.loads(DC.CONTRACT.read_text())
    raw["claim_tested"] += " (edited)"
    bad.write_text(json.dumps(raw))
    monkeypatch.setattr(DC, "CONTRACT", bad)
    with pytest.raises(ValueError):
        DC.confirm(tmp_path, now=AFTER)


JAN = [d for d in FRIDAYS if d.startswith("2027-01")]
FEB = [d for d in FRIDAYS if d.startswith("2027-02")]
MAR = [d for d in FRIDAYS if d.startswith("2027-03")]


def _month_cov(journal, days):
    items = {it["day"]: it for it in DC.selection(journal, limit=None)}
    n = hits = 0
    for d in days:
        row = DC._origin_row(journal, items[d], DC.maturity_header(journal, d))
        n += row["clean"]["n"]
        hits += row["clean"]["models"]["D_RISK"]["hit90"]
    return hits / n


def at(day: str) -> dt.datetime:
    return dt.datetime.combine(dt.date.fromisoformat(day), dt.time(12), dt.timezone.utc)


def test_a_month_that_looks_like_a_breach_after_three_weeks_but_completes_inside_the_band_does_not_withdraw(tmp_path):
    p = world(N=400, seed=11)
    assert len(JAN) == 5 and len(FEB) == 4
    scales = {**{d: 0.3 for d in JAN}, **{d: 0.70 for d in FEB[:3]}, FEB[3]: 3.0}               # January a clear breach; February's last week brings the month back
    build(tmp_path, p, weeks=FRIDAYS.index(FEB[3]) + 1, scales=scales, extra_midweek=False)
    t1 = "2027-03-25"                                                                               # February has closed; its first three weeks have matured, the fourth (exit 26 Mar, clean through 29 Mar) has not
    DC.capture_vintages(cut(p, t1), tmp_path)
    assert DC.maturity_header(tmp_path, FEB[2]) is not None and DC.maturity_header(tmp_path, FEB[3]) is None
    assert _month_cov(tmp_path, JAN) < 0.80 and _month_cov(tmp_path, FEB[:3]) < 0.80                 # read early, January + February's three weeks WOULD withdraw the range
    st1 = DC.write_drift_state(tmp_path, now=at(t1))
    assert st1["state"] == "AVAILABLE" and "2027-02" in st1["months_waiting"]                     # February does not qualify while one counted origin is still pending
    t2 = "2027-04-05"
    DC.capture_vintages(cut(p, t2), tmp_path)
    assert 0.80 <= _month_cov(tmp_path, FEB) <= 0.97                                                 # the completed month is inside the band
    st2 = DC.write_drift_state(tmp_path, now=at(t2))
    assert st2["state"] == "AVAILABLE" and st2["withdrawn_after_month"] is None and "2027-02" not in st2["months_waiting"]


def test_a_missing_or_non_qualifying_month_cannot_bridge_two_breaches(tmp_path):
    p = world(N=200, seed=5)
    upto = FRIDAYS.index(MAR[-1]) + 1
    gap = tmp_path / "gap"
    gap.mkdir()
    build(gap, p, weeks=upto, months_bad=("2027-01", "2027-03"), skip=set(FEB), extra_midweek=False)      # no counted origin in February at all
    DC.capture_vintages(p, gap)
    st = DC.drift_state(gap, now=AFTER)
    assert st["state"] == "AVAILABLE" and _month_cov(gap, JAN) < 0.80 and _month_cov(gap, MAR) < 0.80
    thin = tmp_path / "thin"
    thin.mkdir()
    build(thin, p, weeks=upto, months_bad=("2027-01", "2027-02", "2027-03"), skip=set(FEB[:2]), extra_midweek=False)   # February has only 2 counted origins
    DC.capture_vintages(p, thin)
    assert _month_cov(thin, FEB[2:]) < 0.80 and DC.drift_state(thin, now=AFTER)["state"] == "AVAILABLE"
    full = tmp_path / "full"
    full.mkdir()
    build(full, p, weeks=upto, months_bad=("2027-01", "2027-02"), extra_midweek=False)               # control: two adjacent qualifying breaches
    DC.capture_vintages(p, full)
    assert DC.drift_state(full, now=AFTER)["withdrawn_after_month"] == "2027-02"


def test_a_documented_terminal_week_does_not_block_its_month(tmp_path):
    p = world(N=200, seed=6)
    led = build(tmp_path, p, weeks=FRIDAYS.index(FEB[-1]) + 1, months_bad=("2027-01", "2027-02"), extra_midweek=False)
    rec = next(json.loads(l)["body"] for l in (tmp_path / DS.LEDGER).read_text().splitlines() if json.loads(l)["body"]["origin_session"] == FEB[1])
    led.append({k: v for k, v in rec.items() if k != "prev"})                                       # FEB[1] becomes an invalid (terminal) counted week
    DC.capture_vintages(p, tmp_path)
    assert next(it for it in DC.selection(tmp_path, limit=None) if it["day"] == FEB[1])["invalid"]
    assert DC.drift_state(tmp_path, now=AFTER)["withdrawn_after_month"] == "2027-02"                  # three evaluable weeks plus one terminal: February qualifies


def _thursday_issue(journal, p, thu):
    names = list(p.tickers)
    q = {m: np.tile(0.045 * Z, (len(names), 1)) for m in DS.MODELS}
    issue(Ledger(journal / DS.LEDGER), journal, thu, q, {m: names for m in DS.MODELS},
          {"fit_origin_session": thu, "fit_age_sessions": 0, "refit_cadence_sessions": 63, "sessions_since_prior_fit": None})


def _store_without(p, day):
    k = DATES.index(day)
    return SimpleNamespace(dates=tuple(d for d in DATES if d != day), tickers=p.tickers, close=np.delete(p.close, k, axis=1), open=np.delete(p.open, k, axis=1))


@pytest.mark.parametrize("case", ["official_holiday", "missing_local_file", "missing_file_uncovered_year"])
def test_holiday_friday_versus_missing_friday_file(tmp_path, monkeypatch, case):
    """side by side: (a) Friday 15 Jan 2027 is an OFFICIAL exchange holiday -> Thursday is the scheduled weekly origin and counts, no gap;
    (b) Friday is a trading day under the calendar but its local price file is missing -> the gap is recorded, Friday stays the scheduled origin and the
    Thursday issue is midweek: it can never count because Friday's file is absent; (c) the same with no stored calendar for the year (weekday rule)."""
    fri, thu = "2027-01-15", "2027-01-14"
    p = world(N=60)
    cal = {"official_holiday": TC.Calendar(frozenset({dt.date.fromisoformat(fri)}), frozenset({2027})),
           "missing_local_file": TC.Calendar(frozenset(), frozenset({2027})), "missing_file_uncovered_year": TC.WEEKDAY_ONLY}[case]
    monkeypatch.setattr(DC, "exchange_calendar", lambda: cal)
    _thursday_issue(tmp_path, p, thu)
    DC.capture_vintages(_store_without(p, fri), tmp_path)                                            # the price store has no Friday bar in every case
    rep: dict = {}
    days = [it["day"] for it in DC.selection(tmp_path, limit=None, report=rep)]
    w = DC.confirm(tmp_path, now=AFTER)
    if case == "official_holiday":
        assert days == [thu] and rep["data_gaps"] == [] and rep["midweek_not_counted"] == [] and w["counted_weeks"] == 1
    else:
        src = "EXCHANGE_CALENDAR" if case == "missing_local_file" else "WEEKDAY_RULE"
        assert days == [] and w["counted_weeks"] == 0
        assert rep["midweek_not_counted"] == [{"origin": thu, "scheduled_origin": fri, "source": src}]
        assert len(rep["data_gaps"]) == 1 and rep["data_gaps"][0]["scheduled_origin"] == fri and "absent from the price store" in rep["data_gaps"][0]["gap"]
        assert w["data_gaps"] == rep["data_gaps"]                                                  # the endpoint reports the gap with its counts


def test_a_complete_store_reports_no_gap_and_the_friday_counts(tmp_path, monkeypatch):
    monkeypatch.setattr(DC, "exchange_calendar", lambda: TC.Calendar(frozenset(), frozenset({2027})))
    p = world(N=60)
    _thursday_issue(tmp_path, p, "2027-01-14")
    names = list(p.tickers)
    q = {m: np.tile(0.045 * Z, (60, 1)) for m in DS.MODELS}
    issue(Ledger(tmp_path / DS.LEDGER), tmp_path, "2027-01-15", q, {m: names for m in DS.MODELS},
          {"fit_origin_session": "2027-01-14", "fit_age_sessions": 1, "refit_cadence_sessions": 63, "sessions_since_prior_fit": None})
    DC.capture_vintages(p, tmp_path)
    rep: dict = {}
    assert [it["day"] for it in DC.selection(tmp_path, limit=None, report=rep)] == ["2027-01-15"] and rep["data_gaps"] == []
    assert rep["midweek_not_counted"][0]["origin"] == "2027-01-14"


def test_the_month_rule_needs_a_closed_complete_month_and_calendar_adjacency():
    bad = lambda **k: {"evaluable": 4, "pending": 0, "terminal": 0, "n": 400, "hits": 200, **k}      # noqa: E731  coverage 0.50
    ok = lambda **k: {"evaluable": 4, "pending": 0, "terminal": 0, "n": 400, "hits": 360, **k}       # noqa: E731  coverage 0.90
    two = {"2027-01": bad(), "2027-02": bad()}
    assert DC.drift_decision(two, dt.date(2027, 3, 1))[1] == "2027-02"
    assert DC.drift_decision(two, dt.date(2027, 2, 28))[1] is None                                  # February has not closed
    assert DC.drift_decision({"2027-01": bad(), "2027-02": bad(pending=1)}, dt.date(2027, 4, 1))[1] is None
    assert DC.drift_decision({"2027-01": bad(), "2027-02": bad(evaluable=2)}, dt.date(2027, 4, 1))[1] is None
    assert DC.drift_decision({"2027-01": bad(), "2027-02": bad(evaluable=3, terminal=1)}, dt.date(2027, 4, 1))[1] == "2027-02"
    assert DC.drift_decision({"2027-01": bad(), "2027-03": bad()}, dt.date(2027, 5, 1))[1] is None    # a missing month never bridges
    assert DC.drift_decision({"2027-01": bad(), "2027-02": ok(), "2027-03": bad()}, dt.date(2027, 5, 1))[1] is None
    assert DC.drift_decision({"2026-12": bad(), "2027-01": bad()}, dt.date(2027, 2, 1))[1] == "2027-01"     # adjacency across the year boundary
    assert DC.drift_decision({"2027-01": bad(hits=392), "2027-02": bad(hits=392)}, dt.date(2027, 3, 1))[1] == "2027-02"   # 0.98: above the band is a breach too


def test_a_withdrawal_stays_written_even_if_the_record_later_stops_supporting_it(tmp_path):
    p = world(N=150, seed=2)
    build(tmp_path, p, months_bad=("2027-01", "2027-02"))
    DC.capture_vintages(p, tmp_path)
    assert DC.write_drift_state(tmp_path, now=AFTER)["state"] == "WITHDRAWN"
    led = Ledger(tmp_path / "predictions.ndjson")
    for d in FEB:                                                                                    # a later exclusion removes February's counted weeks
        led.append({"kind": "NOTE", "about_origin_session": d, "text": "late exclusion", "written_utc": "2027-07-20T00:00:00+00:00"})
    assert DC.drift_state(tmp_path, now=AFTER)["state"] == "AVAILABLE"                              # a fresh computation no longer withdraws
    assert DC.write_drift_state(tmp_path, now=AFTER)["state"] == "WITHDRAWN"                        # the written state does not revert
