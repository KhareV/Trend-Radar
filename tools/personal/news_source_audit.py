#!/usr/bin/env python3
"""Source and historical-coverage audit for the global / sector / company news amendment (docs/forecasting/final-plan/NEWS_SOURCE_AUDIT_20261120.md). One paced request per URL (>= 2.5 s apart), honest User-Agent, no cookies,
no bypass; records status, size, content type, first bytes and, for feeds, the item count and date range. Probing proves what a URL serves TODAY; it does not prove historical completeness. Output: private-data/research/news/source-audit.json."""
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

OUT = Path.home() / "Library/Application Support/TrendRadar/private-data/research/news"
OUT.mkdir(parents=True, exist_ok=True)
UA = "TrendRadar-personal-research/1.0 (local, single-user)"
PROBES = [
    ("RBI press releases RSS", "https://www.rbi.org.in/pressreleases_rss.xml"),
    ("RBI notifications RSS", "https://www.rbi.org.in/notifications_rss.xml"),
    ("RBI speeches RSS", "https://www.rbi.org.in/speeches_rss.xml"),
    ("RBI press release archive page", "https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx"),
    ("Fed monetary-policy press RSS", "https://www.federalreserve.gov/feeds/press_monetary.xml"),
    ("Fed FOMC calendars", "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"),
    ("Fed FOMC historical 2008", "https://www.federalreserve.gov/monetarypolicy/fomchistorical2008.htm"),
    ("Fed FOMC historical 2015", "https://www.federalreserve.gov/monetarypolicy/fomchistorical2015.htm"),
    ("Fed statement example 2023-11-01", "https://www.federalreserve.gov/newsevents/pressreleases/monetary20231101a.htm"),
    ("GDELT DOC artlist recent", "https://api.gdeltproject.org/api/v2/doc/doc?query=%22Reserve%20Bank%20of%20India%22&mode=artlist&format=json&maxrecords=250&timespan=7d"),
    ("GDELT DOC artlist 2019 window", "https://api.gdeltproject.org/api/v2/doc/doc?query=%22Reserve%20Bank%20of%20India%22&mode=artlist&format=json&maxrecords=250&startdatetime=20190304000000&enddatetime=20190305000000"),
    ("GDELT DOC artlist 2024 window", "https://api.gdeltproject.org/api/v2/doc/doc?query=%22Reserve%20Bank%20of%20India%22&mode=artlist&format=json&maxrecords=250&startdatetime=20240306000000&enddatetime=20240307000000"),
    ("GDELT lastupdate (event files index)", "http://data.gdeltproject.org/gdeltv2/lastupdate.txt"),
    ("GDELT masterfilelist head", "http://data.gdeltproject.org/gdeltv2/masterfilelist.txt"),
    ("NSE announcements (existing source)", "https://www.nseindia.com/api/corporate-announcements?index=equities&from_date=18-11-2026&to_date=19-11-2026"),
]
res = []
for name, url in PROBES:
    rec = {"name": name, "url": url, "probed": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read(3_000_000)
            rec.update(status=r.status, bytes=len(raw), content_type=r.headers.get("Content-Type"), final_url=r.geturl())
        txt = raw[:400000].decode("utf-8", "replace")
        rec["head"] = re.sub(r"\s+", " ", txt[:220])
        dates = re.findall(r"<pubDate>([^<]+)</pubDate>", txt)
        if dates:
            rec["feed_items"] = len(dates)
            rec["feed_first"], rec["feed_last"] = dates[0], dates[-1]
        if name.startswith("GDELT DOC"):
            try:
                j = json.loads(txt)
                arts = j.get("articles", [])
                rec["articles"] = len(arts)
                rec["article_dates"] = [arts[0].get("seendate"), arts[-1].get("seendate")] if arts else None
                rec["domains_sample"] = sorted({a.get("domain") for a in arts})[:8]
            except ValueError:
                rec["parse"] = "not JSON: " + rec["head"][:120]
        if name.startswith("GDELT masterfilelist"):
            lines = txt.splitlines()
            rec["first_lines"] = lines[:3]
        if name.startswith("Fed FOMC"):
            rec["mentions_statement_links"] = len(re.findall(r"monetary\d{8}a", txt))
    except urllib.error.HTTPError as e:
        rec.update(status=e.code, error=f"HTTP {e.code}")
        if e.code in (401, 403, 429):
            rec["stopped"] = True
    except Exception as e:                                  # noqa: BLE001
        rec.update(error=f"{type(e).__name__}: {e}")
    res.append(rec)
    print(rec["name"], "->", rec.get("status"), rec.get("bytes"), {k: rec[k] for k in ("feed_items", "feed_first", "feed_last", "articles", "article_dates", "mentions_statement_links", "error") if k in rec}, flush=True)
    if rec.get("stopped"):
        print("stopping: access refused", flush=True)
        break
    time.sleep(2.5)
(OUT / "source-audit.json").write_text(json.dumps(res, indent=1))
