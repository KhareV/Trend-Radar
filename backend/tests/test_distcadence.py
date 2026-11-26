"""DIST_RISK_v1 issuance follows the registered 63-session refit cadence (preregistration-confirm-dist-v1.json, candidate.code_and_weights; the v13 study's
refit loop): a fit is reused, with features, eligibility and own-history quantiles updated, until 63 sessions after its own origin; a retry reuses its own
origin's fit; a missing, tampered or inconsistent fit is an explicit abstention, never a silent off-cadence refit; the pre-cadence first live issue is
admitted only by its exact entry hashes."""
from __future__ import annotations

import datetime as dt
import json

import numpy as np
import pytest

from app.forecast import distshadow as DS
from app.forecast import longrun as LR
from app.forecast.hindcast import Ledger, verify_ledger
from tests.test_riskshadow import cut, make_panel, origins_for

D = 720
T0 = 560                                                     # first issue: enough matured training origins (origins_for starts at 260, every 5 sessions)


@pytest.fixture
def world(monkeypatch):
    monkeypatch.setattr(LR, "MIN_COHORT", 40)
    full = make_panel(D=D, N=40, seed=7)
    return full, np.ones(full.close.shape, dtype=bool), origins_for(D)


def at(full, el, origins, journal, i, **kw):
    p = cut(full, i + 1)
    d = dt.date.fromisoformat(p.dates[i])
    now = dt.datetime(d.year, d.month, d.day, 14, 0, tzinfo=dt.timezone.utc)
    return DS.emit(p, el[:, : i + 1], [o for o in origins if o <= i], journal, i, "p" * 64, now=now, **kw)


def recs(journal):
    return [json.loads(l)["body"] for l in (journal / DS.LEDGER).read_text().splitlines()]


def test_two_issues_five_sessions_apart_reuse_the_saved_fit_and_update_the_inputs(world, tmp_path):
    full, el, origins = world
    a = at(full, el, origins, tmp_path, T0)
    b = at(full, el, origins, tmp_path, T0 + 5)
    assert a["fit_mode"] == "ANCHOR" and b["fit_mode"] == "REUSE" and b["fit_origin_session"] == full.dates[T0] and b["fit_age_sessions"] == 5
    r = recs(tmp_path)
    first, second = [x for x in r if x["origin_session"] == full.dates[T0]], [x for x in r if x["origin_session"] == full.dates[T0 + 5]]
    assert {x["weights_sha256"] for x in first} == {x["weights_sha256"] for x in second} and len(list((tmp_path / "artifacts").glob("dist-*.json"))) == 1
    assert all(x["fit_origin_session"] == full.dates[T0] and x["refit_cadence_sessions"] == 63 for x in r)
    art = DS.load_artifact(tmp_path / "artifacts" / second[0]["weights_file"], second[0]["weights_sha256"])
    assert art["refit_cadence"] == {"sessions": 63, "fit_origin_session": full.dates[T0]}
    p = cut(full, T0 + 6)                                                           # the second issue = saved parameters applied to the new origin's inputs
    from app.forecast import riskshadow as RS
    b_ = RS.Built(p)
    q = DS.quantiles_from(art["risk_params"], art["standardised_quantiles"], b_, el[:, : T0 + 6], DS.exec_log_returns(p.close, p.open), T0 + 5)
    d_risk = next(x for x in second if x["model"] == "D_RISK")
    keep = [p.tickers.index(t) for t in d_risk["tickers"]]
    assert np.allclose(np.array(d_risk["quantiles"]), q["D_RISK"][keep], rtol=1e-5)
    fresh = RS.fit_risk(b_, el[:, : T0 + 6], T0 + 5, [o for o in origins if o <= T0 + 5])
    assert fresh != art["risk_params"]                                               # a fresh fit WOULD differ: the reuse is real, not a coincidence


def test_the_refit_comes_exactly_sixty_three_sessions_after_the_fit(world, tmp_path):
    full, el, origins = world
    at(full, el, origins, tmp_path, T0)
    r62 = at(full, el, origins, tmp_path, T0 + 62)
    r63 = at(full, el, origins, tmp_path, T0 + 63)
    assert r62["fit_mode"] == "REUSE" and r62["fit_age_sessions"] == 62
    assert r63["fit_mode"] == "REFIT" and r63["fit_origin_session"] == full.dates[T0 + 63] and r63["fit_age_sessions"] == 0
    last = [x for x in recs(tmp_path) if x["origin_session"] == full.dates[T0 + 63]]
    assert all(x["sessions_since_prior_fit"] == 63 for x in last) and len({x["weights_sha256"] for x in recs(tmp_path)}) == 2
    r68 = at(full, el, origins, tmp_path, T0 + 68)
    assert r68["fit_mode"] == "REUSE" and r68["fit_origin_session"] == full.dates[T0 + 63]


def test_a_retry_after_a_partial_write_reuses_the_identical_fit(world, tmp_path):
    full, el, origins = world
    at(full, el, origins, tmp_path / "a", T0)
    at(full, el, origins, tmp_path / "a", T0 + 63)                                  # the refit issue
    src = (tmp_path / "a" / DS.LEDGER).read_text().splitlines()
    part = tmp_path / "b"
    (part / "artifacts").mkdir(parents=True)
    for f in (tmp_path / "a" / "artifacts").iterdir():
        (part / "artifacts" / f.name).write_bytes(f.read_bytes())
    (part / DS.LEDGER).write_text("\n".join(src[:6]) + "\n")                       # the refit issue wrote only two of its four records (deadline, crash)
    assert verify_ledger(part / DS.LEDGER)[0]
    again = at(full, el, origins, part, T0 + 63)
    assert again["fit_mode"] == "RETRY" and again["records_written"] == 2 and again["skipped_duplicates"] == 2
    assert {x["weights_sha256"] for x in recs(part) if x["origin_session"] == full.dates[T0 + 63]} == {json.loads(src[5])["body"]["weights_sha256"]}
    assert recs(part)[-1]["quantiles"] == json.loads(src[-1])["body"]["quantiles"]       # restart-safe: the completed quartet equals the uninterrupted one


def test_a_missing_tampered_or_inconsistent_fit_is_an_explicit_abstention(world, tmp_path):
    full, el, origins = world
    at(full, el, origins, tmp_path, T0)
    art = next((tmp_path / "artifacts").glob("dist-*.json"))
    raw = art.read_bytes()
    art.write_text(raw.decode().replace('"alpha":10.0', '"alpha":11.0'))
    r = at(full, el, origins, tmp_path, T0 + 5)
    assert r["records_written"] == 0 and r["abstained"] == DS.FIT_UNVERIFIED and "verified" in r["reason"]
    art.unlink()
    r = at(full, el, origins, tmp_path, T0 + 5)
    assert r["records_written"] == 0 and r["abstained"] == DS.FIT_UNVERIFIED
    art.write_bytes(raw)
    assert at(full, el, origins, tmp_path, T0 + 5)["fit_mode"] == "REUSE"           # restored: issuance resumes on cadence
    led = Ledger(tmp_path / DS.LEDGER)
    bad = {k: v for k, v in recs(tmp_path)[-1].items() if k != "prev"}
    led.append({**bad, "origin_session": full.dates[T0 + 10], "model": "D_RISK", "fit_origin_session": full.dates[T0 - 70]})   # a hand-made record claiming a fit 80 sessions old
    r = at(full, el, origins, tmp_path, T0 + 15)
    assert r["records_written"] == 0 and r["abstained"] == DS.FIT_UNVERIFIED


def test_a_pre_cadence_issue_is_admitted_only_by_its_exact_entry_hashes(world, tmp_path, monkeypatch):
    full, el, origins = world
    at(full, el, origins, tmp_path / "src", T0)
    led = Ledger(tmp_path / "j" / DS.LEDGER)
    (tmp_path / "j" / "artifacts").mkdir(parents=True)
    body = recs(tmp_path / "src")
    params, zq = (lambda a: (a["risk_params"], a["standardised_quantiles"]))(DS.load_artifact(tmp_path / "src" / "artifacts" / body[0]["weights_file"], body[0]["weights_sha256"]))
    path, sha = DS.save_artifact(tmp_path / "j", full.dates[T0], params, zq)          # the legacy artifact form: no cadence record
    hashes = {}
    for b in body:
        legacy = {k: v for k, v in b.items() if k not in ("prev", "fit_origin_session", "fit_age_sessions", "refit_cadence_sessions", "sessions_since_prior_fit")}
        hashes[b["model"]] = led.append({**legacy, "weights_sha256": sha, "weights_file": path.name})
    r = at(full, el, origins, tmp_path / "j", T0 + 5)
    assert r["records_written"] == 0 and r["abstained"] == DS.FIT_UNVERIFIED          # not the registered first live issue
    monkeypatch.setattr(DS, "LEGACY_SEED", {"origin_session": full.dates[T0], "entry_sha256": hashes, "weights_sha256": sha, "data_sha256": body[0]["data_sha256"]})
    r = at(full, el, origins, tmp_path / "j", T0 + 5)
    assert r["fit_mode"] == "REUSE" and r["fit_origin_session"] == full.dates[T0] and r["records_written"] == 4
    assert {x["weights_sha256"] for x in recs(tmp_path / "j")} == {sha}
