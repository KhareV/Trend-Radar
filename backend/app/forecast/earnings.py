"""As-filed quarterly results -> point-in-time earnings features (docs/forecasting/final-plan/EARNINGS_PILOT.md).

Sources: the exchange's per-filing documents behind the quarterly filing list - XBRL (new format, 2018 onward) and the HTML detail page (old format) - stored immutably by tools/personal/nse_results_docs_sync.py.
Rules (all fixed before any result):
* a figure is taken ONLY from the filing's own QUARTER column (period equal to the listing's from/to dates); year-to-date figures are kept separately and used to reconcile quarters; nothing is derived or imputed;
* units are converted to rupees only when the unit is stated (XBRL: INR; HTML: 'Rs. in lakhs/crores/...'); an unstated unit leaves every value missing;
* an ambiguous or non-numeric cell ('-', blank, label not found, several different matches) stays MISSING; a record with an implausible magnitude carries a critical flag and is not usable;
* publication time = the later of the broadcast and dissemination stamps (`announce.known_time_quality`), assigned to the first session whose close is at or after it (`announce.assign_session`); a filing with no stamp is unusable;
* consolidated results are preferred; a year-on-year comparison always uses the SAME basis (consolidated vs consolidated, standalone vs standalone) and the SAME revenue definition for both quarters;
* later versions (resubmissions) of a period replace earlier ones only from their own publication session on.
Feature names: growth, acceleration, margin and loss indicators are ACTUAL reported quantities relative to the company's own history. `e_sue_proxy` is a seasonal-random-walk-with-drift PROXY built from the company's own
previous four year-on-year changes: it is NOT an earnings surprise against an analyst or market expectation (none is available before the release); the word 'surprise' is never used for it in output."""
from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

from . import announce as AN

PARSER_VERSION = "e2-2026-11-22"          # e2: banks of the integrated-filing lists are identified from the document itself (see parse_xbrl); every other behaviour is that of e1-2026-11-20
FEATURES = ("e_rev_yoy", "e_rev_accel", "e_np_yoy", "e_np_accel", "e_margin", "e_margin_chg", "e_loss", "e_sue_proxy")
ITEMS = ("sales", "total_income", "other_income", "expenses", "pbt", "tax", "net_profit", "net_profit_owners", "eps_basic", "eps_diluted")
CRITICAL = frozenset({"UNIT_UNKNOWN", "NO_QUARTER_COLUMN", "PERIOD_MISMATCH", "IMPLAUSIBLE", "DOCUMENT_UNPARSEABLE"})
EXPIRY_DAYS = 200                         # a quarter older than this at the origin is stale and is dropped
SCALE = {"lakh": 1e5, "lakhs": 1e5, "crore": 1e7, "crores": 1e7, "million": 1e6, "millions": 1e6, "thousand": 1e3, "thousands": 1e3}

XBRL_KEYS = {
    "sales": ("RevenueFromOperations",),
    "total_income": ("Income",),
    "other_income": ("OtherIncome",),
    "expenses": ("Expenses", "ExpenditureExcludingProvisionsAndContingencies"),
    "pbt": ("ProfitBeforeTax", "ProfitLossFromOrdinaryActivitiesBeforeTax"),
    "tax": ("TaxExpense",),
    "net_profit": ("ProfitLossForPeriod", "ProfitLossForThePeriod"),
    "net_profit_owners": ("ProfitOrLossAttributableToOwnersOfParent", "ProfitLossAfterTaxesMinorityInterestAndShareOfProfitLossOfAssociates"),
    "eps_basic": ("BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations", "BasicEarningsPerShareAfterExtraordinaryItems"),
    "eps_diluted": ("DilutedEarningsLossPerShareFromContinuingAndDiscontinuedOperations", "DilutedEarningsPerShareAfterExtraordinaryItems"),
}
MONEY_ITEMS = ("sales", "total_income", "other_income", "expenses", "pbt", "tax", "net_profit", "net_profit_owners")

# old-format HTML: ordered (item, pattern) rules; the FIRST rule of an item that matches any label wins, and a rule matching two different values is ambiguous (missing)
HTML_RULES = (
    ("sales", r"^total income from operations"), ("sales", r"^(\(a\)\s*)?net sales"), ("sales", r"^income from operations"),
    ("total_income", r"^total income(?!.*from operations)"),
    ("other_income", r"^other income$"),
    ("expenses", r"^total expenditure"), ("expenses", r"^total expenses"),
    ("pbt", r"^(net )?profit.*before tax"),
    ("tax", r"^tax expense"),
    ("net_profit", r"^net profit.*for the period"), ("net_profit", r"^net profit.*after tax(?!es)"),
    ("net_profit_owners", r"after taxes, minority interest"),
    ("eps_basic", r"^basic eps after extraordinary"), ("eps_diluted", r"^diluted eps after extraordinary"),
)
_TD = re.compile(r"<td[^>]*class=\"?t1\"?[^>]*>((?:(?!<td).)*?)</td>\s*<td[^>]*class=\"?t0\"?[^>]*>((?:(?!<td).)*?)</td>", re.I | re.S)       # a label cell directly followed by its value cell


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s).replace("&nbsp;", " ").replace("&amp;", "&")).strip()


def _num(s: str | None) -> float | None:
    if s is None:
        return None
    s = s.strip().replace(",", "")
    if s in ("", "-", "--", "NA", "N.A.", "nil", "Nil"):
        return None
    if re.fullmatch(r"\(\s*-?[0-9.]+\s*\)", s):                            # accounting negative
        s = "-" + s.strip("() ")
    try:
        v = float(s)
    except ValueError:
        return None
    return v if np.isfinite(v) else None


def _d(s: str) -> dt.date | None:
    for f in ("%d-%b-%Y", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(s.strip(), f).date()
        except ValueError:
            pass
    return None


def publish_time(meta: dict) -> tuple[dt.datetime | None, str]:
    """(time, quality) with the SAME rule as the announcement feed: later of broadcast and dissemination; BOTH / AN_ONLY / NONE."""
    return AN.known_time_quality({"an_dt": meta.get("broadCastDate"), "exchdisstime": meta.get("exchdisstime")})


def _base_record(meta: dict, fmt: str, raw: bytes) -> dict:
    t, q = publish_time(meta)
    return {"seq": meta["seqNumber"], "symbol": meta["symbol"], "basis": "CONSOLIDATED" if meta["consolidated"] == "Consolidated" else "STANDALONE", "period_start": meta["fromDate"], "period_end": meta["toDate"], "fmt": fmt,
            "publish": t.strftime("%Y-%m-%d %H:%M:%S") if t else None, "publish_quality": q, "audited": meta.get("audited"), "bank": meta.get("bank"), "parser": PARSER_VERSION, "doc_sha256": hashlib.sha256(raw).hexdigest(),
            "items": {k: None for k in ITEMS}, "ytd": {k: None for k in MONEY_ITEMS}, "sales_key": None, "flags": []}


def _finish(rec: dict) -> dict:
    it = rec["items"]
    if it["sales"] is not None:
        rec["sales_key"] = "revenue_ops"
    elif it["total_income"] is not None and rec.get("bank") in ("B", "A"):
        rec["sales_key"] = "total_income"                                  # banks: no revenue-from-operations line; total income is the comparable top line
    inc = it["total_income"] or it["sales"]
    if it["sales"] is not None and it["sales"] < 0:
        rec["flags"].append("IMPLAUSIBLE")
    if it["net_profit"] is not None and inc is not None and inc > 0 and abs(it["net_profit"]) > 3.0 * inc:
        rec["flags"].append("IMPLAUSIBLE")                                 # a profit or loss of more than three times the whole income: unit or parsing error
    if rec["publish"] is None:
        rec["flags"].append("NO_PUBLICATION_TIME")
    rec["flags"] = sorted(set(rec["flags"]))
    return rec


def parse_xbrl(raw: bytes, meta: dict) -> dict:
    """quarter column = the column whose OWN stated reporting period (facts DateOfStartOfReportingPeriod / DateOfEndOfReportingPeriod, falling back to the context definition) equals the listing's quarter. Context
    definitions alone are not trusted: some filings define the year-to-date column with the quarter's dates and some omit the main contexts altogether (the main column 'OneD' is then used only when its stated end
    date equals the listing's period end). The same document's other quarter columns (previous quarter, year-ago quarter) are kept as AS-FILED comparatives (`comp`), restated by the filer at that date."""
    rec = _base_record(meta, "XBRL", raw)
    head = raw[:4000].lower()
    if b"<!doctype" in head or b"<!entity" in raw[:20000].lower():
        rec["flags"].append("DOCUMENT_UNPARSEABLE")
        return _finish(rec)
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        rec["flags"].append("DOCUMENT_UNPARSEABLE")
        return _finish(rec)
    ns_x = "{http://www.xbrl.org/2003/instance}"
    ctx: dict[str, tuple[dt.date, dt.date] | None] = {}
    for c in root.iter(ns_x + "context"):
        if c.find(f".//{ns_x}segment") is not None or c.find(f".//{ns_x}scenario") is not None:
            ctx[c.get("id")] = None                                        # dimensional (segment) context: never used for a headline figure
            continue
        s_, e_ = c.find(f".//{ns_x}startDate"), c.find(f".//{ns_x}endDate")
        ctx[c.get("id")] = (_d(s_.text), _d(e_.text)) if s_ is not None and e_ is not None and s_.text and e_.text else None
    facts: dict[str, dict[str, str]] = {}
    clash: set[tuple[str, str]] = set()                                    # the same element twice in one column with different values: ambiguous
    for el in root:
        if isinstance(el.tag, str) and el.get("contextRef") is not None:
            name, cid, txt = el.tag.rsplit("}", 1)[-1], el.get("contextRef"), (el.text or "")
            if cid in facts.get(name, {}) and facts[name][cid].strip() != txt.strip():
                clash.add((name, cid))
            facts.setdefault(name, {})[cid] = txt
    if rec.get("bank") is None and ("InterestEarned" in facts or b"ifbanking" in head):
        rec["bank"] = "B"                  # parser e2: the integrated-filing list carries no bank flag; the document's own template (`IFBanking`) or its bank-only element `InterestEarned` identifies a bank, whose top line is total income
    p0, p1 = _d(meta["fromDate"]), _d(meta["toDate"])
    fy = _d(next(iter((facts.get("DateOfStartOfFinancialYear") or {"": ""}).values()), ""))

    def period(cid: str):
        if cid in ctx and ctx[cid] is None and cid not in (facts.get("DateOfEndOfReportingPeriod") or {}):
            return None                                                    # dimensional context
        st = _d((facts.get("DateOfStartOfReportingPeriod") or {}).get(cid, ""))
        en = _d((facts.get("DateOfEndOfReportingPeriod") or {}).get(cid, ""))
        if st and en:
            return (st, en)
        if ctx.get(cid):
            return ctx[cid]
        if cid == "OneD" and en == p1:                                     # main column with no definition: current quarter by the taxonomy's column convention
            rec["flags"].append("COLUMN_BY_CONVENTION")
            return (p0, p1)
        return None
    cols = {cid for fk in ("RevenueFromOperations", "Income", "ProfitLossForPeriod", "ProfitLossForThePeriod", "InterestEarned", "ProfitBeforeTax", "TaxExpense", "OtherIncome") for cid in (facts.get(fk) or {})}
    pr = {cid: period(cid) for cid in cols}
    qctx = [c for c, v in pr.items() if v == (p0, p1)]
    if not qctx:
        rec["flags"].append("NO_QUARTER_COLUMN")
        return _finish(rec)
    if fy is not None:
        rec["fy_start"] = fy.strftime("%d-%b-%Y")
    ycx = [c for c, v in pr.items() if v and fy and v[1] == p1 and v[0] == fy and c not in qctx]

    def items_of(cids: list[str], money_only: bool = False) -> dict:
        out: dict = {}
        for item, keys in XBRL_KEYS.items():
            if money_only and item not in MONEY_ITEMS:
                continue
            out[item] = None
            for key in keys:
                if key not in facts:
                    continue
                if any((key, c) in clash for c in cids):
                    out[item] = "AMBIGUOUS"
                    break
                vals = {v for v in (_num(facts[key][c]) for c in cids if c in facts[key]) if v is not None}
                if len(vals) == 1:
                    out[item] = vals.pop()
                elif len(vals) > 1:
                    out[item] = "AMBIGUOUS"
                break
        return out

    cur = items_of(qctx)
    for k, v in cur.items():
        if v == "AMBIGUOUS":
            rec["flags"].append("AMBIGUOUS_" + k.upper())
            cur[k] = None
    rec["items"] = {**rec["items"], **cur}
    if ycx:
        y = items_of(ycx, True)
        rec["ytd"] = {k: (None if y.get(k) == "AMBIGUOUS" else y.get(k)) for k in MONEY_ITEMS}
    elif fy == p0:                                                         # first quarter: the year to date is the quarter
        rec["ytd"] = {k: rec["items"][k] for k in MONEY_ITEMS}
    comp: dict[str, dict] = {}
    for label, back in (("yago", 12), ("pq", 3)):
        want_end = (p1.year * 12 + p1.month) - back
        cc = [c for c, v in pr.items() if v and 80 <= (v[1] - v[0]).days <= 100 and v[1].year * 12 + v[1].month == want_end and v[1].day >= 28]
        if cc:
            it = items_of(cc, True)
            comp[label] = {k: (None if it.get(k) == "AMBIGUOUS" else it.get(k)) for k in MONEY_ITEMS}
    rec["comp"] = comp
    cur_txt = (facts.get("DescriptionOfPresentationCurrency") or {}).values()
    if cur_txt and not any(c.strip().upper() == "INR" for c in cur_txt):
        rec["items"] = {k: (None if k in MONEY_ITEMS else v) for k, v in rec["items"].items()}
        rec["comp"], rec["ytd"] = {}, {k: None for k in MONEY_ITEMS}
        rec["flags"].append("UNIT_UNKNOWN")
    return _finish(rec)


def parse_html(raw: bytes, meta: dict) -> dict:
    rec = _base_record(meta, "HTML", raw)
    txt = raw.decode("latin-1", errors="replace")
    pairs = [(_clean(a).lower(), _clean(b)) for a, b in _TD.findall(txt)]
    if not pairs:
        rec["flags"].append("DOCUMENT_UNPARSEABLE")
        return _finish(rec)
    unit = re.search(r"Rs\.?\s*in\s*(lakhs?|crores?|millions?|thousands?)", txt, re.I)
    scale = SCALE.get(unit.group(1).lower()) if unit else None
    pe = re.search(r"Period Ended\s*</?[^>]*>\s*(?:<[^>]*>\s*)*([0-9]{1,2}-[A-Za-z]{3}-[0-9]{4})", txt, re.I | re.S)
    if pe and _d(pe.group(1)) != _d(meta["toDate"]):
        rec["flags"].append("PERIOD_MISMATCH")
    for item, pat in HTML_RULES:
        if rec["items"][item] is not None or f"AMBIGUOUS_{item.upper()}" in rec["flags"]:
            continue
        hits = [(lab, val) for lab, val in pairs if re.search(pat, lab)]
        if not hits:
            continue
        vals = {_num(v) for _, v in hits}
        vals.discard(None)
        if len(vals) == 1:
            rec["items"][item] = vals.pop()
        elif len(vals) > 1:
            rec["flags"].append("AMBIGUOUS_" + item.upper())
    if scale is None:
        if any(rec["items"][k] is not None for k in MONEY_ITEMS):
            rec["flags"].append("UNIT_UNKNOWN")
        rec["items"] = {k: (None if k in MONEY_ITEMS else v) for k, v in rec["items"].items()}
    else:
        rec["items"] = {k: (v * scale if (v is not None and k in MONEY_ITEMS) else v) for k, v in rec["items"].items()}
    if meta.get("cumulative") not in (None, "Non-cumulative"):
        rec["flags"].append("CUMULATIVE_FILING")
    return _finish(rec)


def parse_document(raw: bytes, meta: dict) -> dict:
    return parse_xbrl(raw, meta) if meta["format"] == "New" else parse_html(raw, meta)


# ---------------------------------------------------------------- tables and features
def month_index(period_end: str) -> int:
    d = _d(period_end)
    return d.year * 12 + d.month


def usable(rec: dict) -> bool:
    return not (CRITICAL & set(rec["flags"])) and rec["publish"] is not None


def _top(rec: dict) -> float | None:
    return rec["items"]["sales"] if rec["sales_key"] == "revenue_ops" else (rec["items"]["total_income"] if rec["sales_key"] == "total_income" else None)


def reconcile(by_period: dict[int, dict]) -> dict[int, str]:
    """quarter vs year-to-date reconciliation per period index: OK / MISMATCH / NA. For a Q2-Q4 record whose YTD net profit and the previous quarter's YTD are both known, YTD(q) - YTD(q-1) must equal the quarter's net
    profit within 1% of the larger absolute value plus 0.1% of the top line; a mismatch makes the quarter ambiguous."""
    out: dict[int, str] = {}
    for m, r in by_period.items():
        prev = by_period.get(m - 3)
        y, yp, q = r["ytd"]["net_profit"], (prev["ytd"]["net_profit"] if prev else None), r["items"]["net_profit"]
        if q is None or y is None:
            out[m] = "NA"
        elif r["period_start"] == r.get("fy_start"):                       # first quarter of the financial year: year-to-date is the quarter itself
            out[m] = "OK" if abs(y - q) <= 0.01 * max(abs(y), abs(q), 1.0) else "MISMATCH"
        elif yp is None:
            out[m] = "NA"
        else:
            tol = 0.01 * max(abs(q), abs(y - yp)) + 0.001 * abs(_top(r) or 0.0)
            out[m] = "OK" if abs((y - yp) - q) <= max(tol, 1.0) else "MISMATCH"
    return out


_KEYITEM = {"revenue_ops": "sales", "total_income": "total_income"}


def quarter_features(state: dict[tuple[str, int], dict]) -> dict[str, float]:
    """features from the CURRENT knowledge `state` {(basis, month index): record} of ONE security; NaN when a required quarter, basis match or revenue definition is missing/ambiguous. The year-ago base of a quarter is
    the filer's own as-filed comparative column in the SAME document when present (it carries any restatement known at that date), else the stored filing of the quarter twelve months earlier on the same basis."""
    nan = {k: np.nan for k in FEATURES}
    if not state:
        return nan
    latest = max(m for _, m in state)
    for basis in ("CONSOLIDATED", "STANDALONE"):
        by = {m: r for (b, m), r in state.items() if b == basis}
        rc = reconcile(by)
        cur = by.get(latest)
        if cur is None or rc.get(latest) == "MISMATCH":
            continue
        key = cur["sales_key"]
        kitem = _KEYITEM.get(key)

        def now(m, item):
            r = by.get(m)
            return r["items"][item] if r is not None and rc.get(m) != "MISMATCH" else None

        def ago(m, item):
            r = by.get(m)
            if r is not None and rc.get(m) != "MISMATCH":
                c = (r.get("comp") or {}).get("yago")
                if c is not None and c.get(item) is not None:
                    return c[item]
            o = by.get(m - 12)
            return o["items"][item] if (o is not None and rc.get(m - 12) != "MISMATCH") else None

        def top_now(m):
            r = by.get(m)
            return now(m, kitem) if (kitem and r is not None and r["sales_key"] == key) else None

        def top_ago(m):
            if not kitem:
                return None
            r, o = by.get(m), by.get(m - 12)
            if r is not None and (r.get("comp") or {}).get("yago") and (r["comp"]["yago"].get(kitem) is not None):
                return r["comp"]["yago"][kitem]
            return o["items"][kitem] if (o is not None and o["sales_key"] == key and rc.get(m - 12) != "MISMATCH") else None

        def rev_yoy(m):
            a, b = top_now(m), top_ago(m)
            return a / b - 1.0 if (a is not None and b is not None and b > 0) else None

        def np_yoy(m):
            a, b = now(m, "net_profit"), ago(m, "net_profit")
            return float(np.clip((a - b) / abs(b), -3.0, 3.0)) if (a is not None and b not in (None, 0.0)) else None

        out = dict(nan)
        ry, ry1 = rev_yoy(latest), rev_yoy(latest - 3)
        ny, ny1 = np_yoy(latest), np_yoy(latest - 3)
        if ry is not None:
            out["e_rev_yoy"] = float(np.clip(ry, -1.0, 5.0))
            if ry1 is not None:
                out["e_rev_accel"] = float(np.clip(ry - ry1, -3.0, 3.0))
        if ny is not None:
            out["e_np_yoy"] = ny
            if ny1 is not None:
                out["e_np_accel"] = float(np.clip(ny - ny1, -4.0, 4.0))
        npc, top = now(latest, "net_profit"), top_now(latest)
        if npc is not None:
            out["e_loss"] = 1.0 if npc < 0 else 0.0
        if npc is not None and top and top > 0:
            mg = float(np.clip(npc / top, -1.0, 1.0))
            out["e_margin"] = mg
            npl, topl = ago(latest, "net_profit"), top_ago(latest)
            if npl is not None and topl and topl > 0:
                out["e_margin_chg"] = float(np.clip(mg - float(np.clip(npl / topl, -1.0, 1.0)), -1.0, 1.0))
        # seasonal random walk with drift on net profit: the four previous year-on-year changes give the drift and the scale
        a0, b0 = now(latest, "net_profit"), ago(latest, "net_profit")
        prev = []
        for k in (3, 6, 9, 12):
            a, b = now(latest - k, "net_profit"), ago(latest - k, "net_profit")
            if a is not None and b is not None:
                prev.append(a - b)
        if a0 is not None and b0 is not None and len(prev) == 4:
            tops = [t for t in (top_now(latest - k) for k in (0, 3, 6, 9)) if t]
            floor = 0.02 * float(np.mean(tops)) if tops else 0.0
            sd = max(float(np.std(prev, ddof=1)), floor, 1.0)
            out["e_sue_proxy"] = float(np.clip(((a0 - b0) - float(np.mean(prev))) / sd, -6.0, 6.0))
        if any(np.isfinite(v) for v in out.values()):
            return out
    return nan


def load_records(docs: Path, listing: dict[str, dict]) -> list[dict]:
    """parse every stored document with its listing row (`listing[seqNumber]`); records are NOT cached here."""
    out = []
    man = docs / "manifest.ndjson"
    for line in man.read_text().splitlines():
        if not line.strip():
            continue
        m = json.loads(line)
        if m.get("status") != "ok" or m["seq"] not in listing:
            continue
        fn = docs / f"{m['seq']}.{'xml' if m['format'] == 'New' else 'html'}.gz"
        try:
            raw = gzip.decompress(fn.read_bytes())
        except (OSError, EOFError):
            continue
        out.append(parse_document(raw, listing[m["seq"]]))
    return out


def compute(records: list[dict], tickers: tuple[str, ...], dates: tuple[str, ...], single_stamp_delay: int = 0) -> tuple[dict[str, np.ndarray], np.ndarray]:
    """({feature: (N, D) array}, coverage (N, D) bool) as of each session's close. Records are versions: for each (security, basis, period) the latest published version known by a session is used."""
    N, D = len(tickers), len(dates)
    idx = {(t[:-3] if t.endswith(".NS") else t): k for k, t in enumerate(tickers)}
    out = {f: np.full((N, D), np.nan) for f in FEATURES}
    per: dict[int, list[tuple[int, str, dict]]] = {}
    for r in records:
        k = idx.get(r["symbol"])
        if k is None or not usable(r):
            continue
        ts = dt.datetime.strptime(r["publish"], "%Y-%m-%d %H:%M:%S")
        s = AN.assign_session(ts, dates)
        if s is not None and r["publish_quality"] != "BOTH":
            s += single_stamp_delay
        if s is None or s >= D:
            continue
        per.setdefault(k, []).append((s, r["publish"], r))
    ord_d = [dt.date.fromisoformat(d) for d in dates]
    for k, evs in per.items():
        evs.sort(key=lambda e: (e[0], e[1]))
        state: dict[tuple[str, int], dict] = {}
        pub_of: dict[tuple[str, int], str] = {}
        for j, (s, pub, r) in enumerate(evs):
            key = (r["basis"], month_index(r["period_end"]))
            if key not in pub_of or pub >= pub_of[key]:
                state[key], pub_of[key] = r, pub
            nxt = evs[j + 1][0] if j + 1 < len(evs) else D
            if nxt <= s:                                              # several filings from the same session: the last one defines the state for that session
                continue
            feats = quarter_features(state)
            pe = _d(state[max(state, key=lambda kk: kk[1])]["period_end"]) if state else None
            for f in FEATURES:
                v = feats[f]
                if np.isfinite(v):
                    for t in range(s, nxt):
                        if pe is not None and (ord_d[t] - pe).days <= EXPIRY_DAYS:
                            out[f][k, t] = v
    cov = np.stack([np.isfinite(out[f]) for f in FEATURES]).any(axis=0)
    return out, cov
