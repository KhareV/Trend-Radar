"""tools/personal/nse_pit_gg.py: XBRL parsing of the exchange's current insider-trading filings (synthetic fixture only; no exchange content)."""
from __future__ import annotations

import gzip
import importlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

FIXTURE = b"""<?xml version="1.0" encoding="UTF-8"?>
<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:xbrldi="http://xbrl.org/2006/xbrldi"
 xmlns:in-bse-co="http://www.bseindia.com/xbrl/co/2017-09-15/in-bse-co">
 <xbrli:context id="MainI"><xbrli:entity><xbrli:identifier scheme="x">1</xbrli:identifier></xbrli:entity><xbrli:period><xbrli:instant>2026-11-25</xbrli:instant></xbrli:period></xbrli:context>
 <xbrli:context id="Disclosure1"><xbrli:entity><xbrli:identifier scheme="x">1</xbrli:identifier></xbrli:entity><xbrli:period><xbrli:instant>2026-11-25</xbrli:instant></xbrli:period>
  <xbrli:scenario><xbrldi:typedMember dimension="in-bse-co:ChangeInHoldingOfSecuritiesOfPromotersAxis"><in-bse-co:D>Disclosure1</in-bse-co:D></xbrldi:typedMember></xbrli:scenario></xbrli:context>
 <xbrli:context id="Disclosure2"><xbrli:entity><xbrli:identifier scheme="x">1</xbrli:identifier></xbrli:entity><xbrli:period><xbrli:instant>2026-11-25</xbrli:instant></xbrli:period>
  <xbrli:scenario><xbrldi:typedMember dimension="in-bse-co:ChangeInHoldingOfSecuritiesOfPromotersAxis"><in-bse-co:D>Disclosure2</in-bse-co:D></xbrldi:typedMember></xbrli:scenario></xbrli:context>
 <in-bse-co:Symbol contextRef="MainI">TESTCO</in-bse-co:Symbol>
 <in-bse-co:DisclosureUnderRegulation contextRef="MainI">Regulation 7 (2)</in-bse-co:DisclosureUnderRegulation>
 <in-bse-co:CategoryOfPerson contextRef="Disclosure1">Promoters</in-bse-co:CategoryOfPerson>
 <in-bse-co:ModeOfAcquisitionOrDisposal contextRef="Disclosure1">Market Sale</in-bse-co:ModeOfAcquisitionOrDisposal>
 <in-bse-co:SecuritiesAcquiredOrDisposedTransactionType contextRef="Disclosure1">Sell</in-bse-co:SecuritiesAcquiredOrDisposedTransactionType>
 <in-bse-co:SecuritiesHeldPriorToAcquisitionOrDisposalPercentageOfShareholding contextRef="Disclosure1">0.5512</in-bse-co:SecuritiesHeldPriorToAcquisitionOrDisposalPercentageOfShareholding>
 <in-bse-co:SecuritiesHeldPostAcquistionOrDisposalPercentageOfShareholding contextRef="Disclosure1">0.5405</in-bse-co:SecuritiesHeldPostAcquistionOrDisposalPercentageOfShareholding>
 <in-bse-co:CategoryOfPerson contextRef="Disclosure2">Promoter Group</in-bse-co:CategoryOfPerson>
 <in-bse-co:ModeOfAcquisitionOrDisposal contextRef="Disclosure2">Pledge Creation</in-bse-co:ModeOfAcquisitionOrDisposal>
 <in-bse-co:SecuritiesAcquiredOrDisposedTransactionType contextRef="Disclosure2">Pledge Creation</in-bse-co:SecuritiesAcquiredOrDisposedTransactionType>
 <in-bse-co:SecuritiesHeldPriorToAcquisitionOrDisposalPercentageOfShareholding contextRef="Disclosure2">0.10</in-bse-co:SecuritiesHeldPriorToAcquisitionOrDisposalPercentageOfShareholding>
 <in-bse-co:SecuritiesHeldPostAcquistionOrDisposalPercentageOfShareholding contextRef="Disclosure2"></in-bse-co:SecuritiesHeldPostAcquistionOrDisposalPercentageOfShareholding>
</xbrli:xbrl>"""


def _mod(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("TRENDRADAR_HOME", raising=False)
    sys.path.insert(0, str(ROOT / "tools/personal"))
    for m in ("trhome", "nse_pit_gg"):
        sys.modules.pop(m, None)
    return importlib.import_module("nse_pit_gg")


def test_one_row_per_disclosure_context_with_percent_conversion(tmp_path, monkeypatch):
    G = _mod(tmp_path, monkeypatch)
    rows = G.parse_xbrl(FIXTURE)
    assert [r["context"] for r in rows] == ["Disclosure1", "Disclosure2"]
    a, b = rows
    assert (a["symbol"], a["personCategory"], a["acqMode"], a["tdpTransactionType"]) == ("TESTCO", "Promoters", "Market Sale", "Sell")
    assert (a["befAcqSharesPer_raw"], a["afterAcqSharesPer_raw"]) == ("0.5512", "0.5405")
    assert a["befAcqSharesPer"] is None and a["pct_scale"] is None                     # scale unresolved until resolve_pct
    assert b["afterAcqSharesPer_raw"] == ""


def test_percent_scale_is_resolved_per_filing_and_never_guessed(tmp_path, monkeypatch):
    G = _mod(tmp_path, monkeypatch)
    pct = {"befAcqSharesPer_raw": "10.67", "afterAcqSharesPer_raw": "10.71", "befAcqSharesNo": "1", "afterAcqSharesNo": "1"}
    assert G.resolve_pct(pct, None)["afterAcqSharesPer"] == "10.71"                    # > 1 can only be a percent
    frac = {"befAcqSharesPer_raw": "0.0016", "afterAcqSharesPer_raw": "0.0016", "befAcqSharesNo": "3812814", "afterAcqSharesNo": "3812703"}
    r = G.resolve_pct(frac, 2_445_000_000)                                               # 3.81 M / 2.445 B = 0.156% -> fraction x 100
    assert (r["pct_scale"], r["afterAcqSharesPer"]) == (100.0, "0.16")
    small_pct = {"befAcqSharesPer_raw": "0.16", "afterAcqSharesPer_raw": "0.16", "befAcqSharesNo": "3812814", "afterAcqSharesNo": "3812703"}
    assert G.resolve_pct(small_pct, 2_445_000_000)["pct_scale"] == 1.0                    # same holding entered as a percent
    assert G.resolve_pct(frac, None)["afterAcqSharesPer"] is None                         # no issue size: missing, never guessed
    assert G.resolve_pct(frac, 10_000)["afterAcqSharesPer"] is None                       # implied holding inconsistent with both scales


def test_unknown_structure_gives_no_rows(tmp_path, monkeypatch):
    G = _mod(tmp_path, monkeypatch)
    assert G.parse_xbrl(b"<root><a>1</a></root>") == []
    other = FIXTURE.replace(b"http://www.bseindia.com/xbrl/co/2017-09-15/in-bse-co", b"http://example.org/other")
    assert G.parse_xbrl(other) == []


def test_new_store_is_invisible_to_every_reader_of_the_old_store(tmp_path, monkeypatch):
    G = _mod(tmp_path, monkeypatch)
    assert G.OUT.parent == G.OLD.parent and G.OUT != G.OLD
    G.OLD.mkdir(parents=True)
    G.OUT.mkdir(parents=True)
    (G.OUT / "TESTCO.json.gz").write_bytes(gzip.compress(json.dumps([{"symbol": "TESTCO"}]).encode()))
    assert list(G.OLD.glob("*.json.gz")) == []      # the readers (A1, STACK_FWD v1/v2, stock context) glob news/nse-pit/*.json.gz


def test_equivalence_normaliser():
    sys.path.insert(0, str(ROOT / "tools/personal"))
    import nse_pit_gg as G
    assert G._norm("befAcqSharesPer", "0.120") == G._norm("befAcqSharesPer", "0.12")
    assert G._norm("acqMode", " Market  Sale ") == G._norm("acqMode", "market sale")
    assert G._pct("0.0016") == "0.16" and G._pct("") is None and G._pct("n/a") is None
