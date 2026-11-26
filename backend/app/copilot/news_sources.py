"""Zero-cost, owner-controlled news and corporate-document store, and the NewsProvider that serves it to the assistant.

NOTHING is fetched automatically and NO source is enabled by default. Items come from two places the OWNER controls:
  * documents they import (`./trendradar news import ...`: a text file they are entitled to use, with its issuer, publisher and kind), and
  * RSS/Atom feeds they allow-list (`./trendradar news feeds add ...`) and explicitly refresh (`./trendradar news refresh --yes-contact-feeds`).
Each source carries the owner's RIGHTS flags (store / display / ai). Only items with ai=true are ever given to a model. Search results are leads until the owner marks a document as a PRIMARY filing.
Feeds are fetched with a bounded client: https only, the feed's own host only, no redirects, identity encoding, size and time limits, and XML with DOCTYPE/ENTITY declarations is refused.
Duplicates (one filing syndicated many times) collapse into one cluster; an item is matched to a listed company only when the match is unambiguous."""
from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
import secrets
import socket
import threading
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from app.ai import safety
from app.copilot.news import MAX_EXCERPT, NewsItem
from app.copilot.news import safe_url as news_safe_url

MAX_FEED_BYTES = 2_000_000
MAX_ITEMS_STORED = 2000
MAX_DOC_CHARS = 200_000
KINDS = {"filing": "PRIMARY_FILING", "article": "SECONDARY_REPORT", "lead": "UNVERIFIED_LEAD"}
_STOP = {"ltd", "limited", "the", "of", "and", "india", "indian", "industries", "company", "corporation", "corp", "co"}
_lock = threading.Lock()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def norm_title(t: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w ]|_", " ", (t or "").lower())).strip()           # Unicode-aware: a Hindi or Tamil headline keeps its own content


def tokens(t: str) -> set[str]:
    return {w for w in norm_title(t).split() if len(w) > 2 and w not in _STOP}


def content_hash(text: str) -> str:
    return hashlib.sha256((norm_title(text) or text).encode()).hexdigest()


def _parse_date(raw: str | None) -> str | None:
    if not raw:
        return None
    raw = raw.strip()
    try:
        try:
            dt = parsedate_to_datetime(raw)
        except (TypeError, ValueError):
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)                               # the source gave no offset: UTC is stated, not guessed as local time
        out = dt.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None                                                            # an unparseable or absurd date is "unknown", never a crash
    if out > _now() + timedelta(days=1):
        return None                                                            # a far-future date would pin an item at the top of every search: treated as unknown
    return out.isoformat()


# ---------------------------------------------------------------- issuer matching
def map_issuer(text: str, rows: list[dict]) -> tuple[str | None, list[str]]:
    """(ticker, candidates). A ticker only when exactly ONE listed company matches: its symbol as a whole upper-case word (4+ letters: shorter symbols collide with ordinary words, so they need the company name or the owner's explicit ticker) or its full normalised name. Otherwise None and the candidates."""
    hay = " " + norm_title(text) + " "
    letters = [c for c in text if c.isalpha()]
    shouty = bool(letters) and sum(c.isupper() for c in letters) / len(letters) > 0.6       # an ALL-CAPS headline cannot tell a ticker from an ordinary word: names only
    cand = []
    for r in rows:
        sym = r["ticker"].removesuffix(".NS")
        name = norm_title(re.sub(r"(?i)\b(ltd|limited)\b\.?", "", r.get("name") or ""))
        by_sym = not shouty and len(sym) >= 4 and re.search(rf"(?<![A-Za-z0-9&]){re.escape(sym)}(?![A-Za-z0-9&])", text) is not None
        by_name = len(name) >= 5 and f" {name} " in hay
        if by_sym or by_name:
            cand.append(r["ticker"])
    return (cand[0] if len(cand) == 1 else None), cand[:5]


# ---------------------------------------------------------------- the store
class Store:
    def __init__(self, path: Path):
        self.path = Path(path)

    def _read(self) -> dict:
        try:
            raw = self.path.read_text()
        except FileNotFoundError:
            return {}
        except OSError:
            return {}
        try:
            d = json.loads(raw)
            if isinstance(d, dict):
                return d
        except ValueError:
            pass
        self.path.rename(self.path.with_name(self.path.name + f".corrupt-{int(time.time())}"))     # never silently wipe a damaged store: keep it aside, then start empty
        return {}

    def _write(self, d: dict) -> None:
        tmp = self.path.with_name(f".{self.path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(d, f)
        os.replace(tmp, self.path)

    def sources(self) -> dict:
        return self._read().get("sources", {})

    def items(self) -> list[dict]:
        return self._read().get("items", [])

    def set_source(self, sid: str, spec: dict) -> None:
        with _lock:
            d = self._read()
            d.setdefault("sources", {})[sid] = spec
            self._write(d)

    def remove_source(self, sid: str) -> None:
        with _lock:
            d = self._read()
            d.get("sources", {}).pop(sid, None)
            d["items"] = [i for i in d.get("items", []) if i.get("source") != sid]
            self._write(d)

    def add_items(self, new: list[dict]) -> tuple[int, int]:
        """(added, duplicates). Duplicates by content hash are never stored twice; a near-identical title within 3 days joins the existing cluster."""
        added = dup = 0
        with _lock:
            d = self._read()
            items = d.setdefault("items", [])
            by_hash = {i["content_hash"]: i for i in items}
            for it in new:
                if it["content_hash"] in by_hash:
                    old = by_hash[it["content_hash"]]
                    if "rights_ai" in it and old.get("rights_ai") != it["rights_ai"]:
                        old["rights_ai"] = it["rights_ai"]                          # a re-import states the owner's CURRENT decision: a downgrade must take effect
                    dup += 1
                    continue
                it["cluster"] = self._cluster(items, it)
                items.append(it)
                by_hash[it["content_hash"]] = it
                added += 1
            d["items"] = items[-MAX_ITEMS_STORED:]
            self._write(d)
        return added, dup

    @staticmethod
    def _cluster(items: list[dict], it: dict) -> str:
        t = tokens(it["title"])
        when = it.get("published_at") or it["retrieved_at"]
        for o in reversed(items):
            ot = tokens(o["title"])
            if (t and ot and o.get("issuer") == it.get("issuer") and len(t & ot) / len(t | ot) >= 0.8 and not ((t ^ ot) & OPPOSITES)
                    and _within(o.get("published_at") or o["retrieved_at"], when, 3)):                  # same company, near-identical wording, and no reversal of meaning between them
                return o["cluster"]
        return it["content_hash"][:16]


OPPOSITES = {"approves", "approved", "rejects", "rejected", "denies", "denied", "cancels", "cancelled", "canceled", "withdraws", "withdrawn", "upgrades", "upgraded", "downgrades", "downgraded",
             "raises", "raised", "cuts", "cut", "wins", "loses", "lost", "gains", "falls", "rises", "buys", "sells", "acquires", "divests", "resigns", "appoints", "extends", "terminates"}


def _within(a: str, b: str, days: int) -> bool:
    try:
        return abs(datetime.fromisoformat(a) - datetime.fromisoformat(b)) <= timedelta(days=days)
    except ValueError:
        return False


def import_document(store: Store, rows: list[dict], *, text: str, title: str, ticker: str | None, publisher: str, url: str | None, published: str | None, kind: str,
                    rights_ai: bool = False) -> dict:
    """The owner's own document. `kind`: filing (they assert it is the issuer's/exchange's original) | article | lead. The ticker must exist in the scan (or be left empty)."""
    if kind not in KINDS:
        raise ValueError("kind must be filing, article or lead")
    if ticker:
        ticker = ticker if ticker.endswith(".NS") else ticker + ".NS"
        if ticker not in {r["ticker"] for r in rows}:
            raise ValueError(f"{ticker} is not in the saved scan")
    else:
        ticker, cand = map_issuer(title + " " + text[:2000], rows)
    if url and news_safe_url(url) is None:
        raise ValueError("a source link must be a plain https URL (no spaces, query or credentials)")
    url = news_safe_url(url) if url else None
    sid = "imported"
    store.set_source(sid, {"type": "imported", "rights": {"store": True, "display": True, "ai": bool(rights_ai)}})
    it = {"id": hashlib.sha256((title + text[:500]).encode()).hexdigest()[:16], "source": sid, "title": safety.sanitize_untrusted(title, 200), "url": url, "publisher": safety.sanitize_untrusted(publisher, 80),
          "published_at": _parse_date(published), "retrieved_at": _now().isoformat(), "issuer": ticker, "excerpt": safety.sanitize_untrusted(text[:MAX_DOC_CHARS], MAX_EXCERPT), "verification": KINDS[kind],
          "content_hash": content_hash(title + " " + text[:2000]), "rights_ai": bool(rights_ai)}
    added, dup = store.add_items([it])
    return {"added": added, "duplicate": dup, "issuer": ticker, "verification": KINDS[kind]}


# ---------------------------------------------------------------- feeds
def parse_feed(data: bytes) -> list[dict]:
    """RSS/Atom. Only UTF-8 (or ASCII) is accepted, so the DOCTYPE/ENTITY refusal below sees the real text (a UTF-16 document would hide its declarations from a byte search)."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff") or b"\x00" in data[:200]:
        raise ValueError("only UTF-8 feeds are accepted")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("only UTF-8 feeds are accepted") from exc
    enc = re.match(r"\s*<\?xml[^>]*encoding=[\"']([^\"']+)", text)
    if enc and enc.group(1).lower() not in ("utf-8", "utf8", "us-ascii", "ascii"):
        raise ValueError("only UTF-8 feeds are accepted")
    low = text.lower()
    if "<!doctype" in low or "<!entity" in low:
        raise ValueError("feed XML with DOCTYPE or ENTITY declarations is refused")
    root = ET.fromstring(text.encode("utf-8"))
    out = []
    local = lambda e: e.tag.rsplit("}", 1)[-1]                                  # noqa: E731
    for el in root.iter():
        if local(el) not in ("item", "entry"):
            continue
        g = lambda *names: next((c for c in el if local(c) in names), None)      # noqa: E731
        title = (g("title").text or "").strip()[:300] if g("title") is not None else ""
        link_el = g("link")
        link = (link_el.get("href") or (link_el.text or "")).strip()[:400] if link_el is not None else ""
        date_el = g("pubDate", "updated", "published")
        summ_el = g("description", "summary", "content")
        summary = re.sub(r"<[^<>]{0,500}>", " ", ((summ_el.text or "") if summ_el is not None else "")[:4000])      # bounded input and a linear pattern: no quadratic backtracking
        if title:
            out.append({"title": title, "url": link, "published": date_el.text if date_el is not None else None, "summary": summary})
    return out[:200]


def _assert_public_host(host: str, resolver=None) -> None:
    """Refuse a feed host that is, or resolves to, a loopback / private / link-local / reserved address. (A DNS answer can still change between this check and the connection: the owner chose the feed.)"""
    try:
        addrs = [host] if _is_ip(host) else (resolver or _resolve)(host)
    except OSError as exc:
        raise ValueError("the feed host could not be resolved, so it cannot be checked") from exc
    for a in addrs:
        ip = ipaddress.ip_address(a.split("%")[0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            raise ValueError("the feed host is a private or local address")


def _is_ip(h: str) -> bool:
    try:
        ipaddress.ip_address(h.strip("[]").split("%")[0])
        return True
    except ValueError:
        return False


def _resolve(host: str) -> list[str]:
    return sorted({ai[4][0] for ai in socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)})


def fetch_feed(url: str, *, transport: httpx.BaseTransport | None = None, timeout: float = 15.0) -> bytes:
    """One bounded GET of an owner-allow-listed feed: https, its own host, no redirects, identity encoding, size and time limits."""
    u = urlsplit(url)
    if u.scheme != "https" or not u.hostname or u.username or u.password:
        raise ValueError("a feed must be an https URL without credentials")
    _assert_public_host(u.hostname.strip("[]"))
    deadline = time.monotonic() + 30.0
    with httpx.Client(transport=transport, timeout=timeout, follow_redirects=False, trust_env=False) as c:
        with c.stream("GET", url, headers={"Accept-Encoding": "identity", "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml", "User-Agent": "TrendRadar-personal/1.0"}) as r:
            if r.status_code != 200:
                raise ValueError(f"the feed answered {r.status_code}")
            if (r.headers.get("content-encoding") or "identity").lower() != "identity":
                raise ValueError("the feed used a content encoding")
            buf, total = [], 0
            for chunk in r.iter_raw():
                total += len(chunk)
                if total > MAX_FEED_BYTES:
                    raise ValueError("the feed is larger than the 2 MB limit")
                if time.monotonic() > deadline:
                    raise ValueError("the feed was too slow (30 second limit)")
                buf.append(chunk)
            return b"".join(buf)


def refresh(store: Store, rows: list[dict], *, transport=None, only: str | None = None) -> dict:
    """Fetch every enabled allow-listed feed ONCE (the owner ran the command), store new items. Per-feed errors are reported, never hidden."""
    report = {}
    for sid, spec in store.sources().items():
        if spec.get("type") != "feed" or not spec.get("enabled", True) or (only and sid != only):
            continue
        try:
            entries = parse_feed(fetch_feed(spec["url"], transport=transport))
        except Exception as exc:                                                 # noqa: BLE001 - one bad feed is reported, never allowed to abort the rest
            report[sid] = {"error": f"{type(exc).__name__}: {str(exc)[:100]}"}
            continue
        new = []
        for e in entries:
            host_ok = not e["url"] or urlsplit(e["url"]).hostname == urlsplit(spec["url"]).hostname or spec.get("allow_other_link_hosts", False)
            ticker, _ = map_issuer(e["title"] + " " + e["summary"][:500], rows)
            new.append({"id": hashlib.sha256((sid + e["title"] + (e["url"] or "")).encode()).hexdigest()[:16], "source": sid, "title": safety.sanitize_untrusted(e["title"], 200),
                        "url": e["url"] if e["url"].startswith("https://") and host_ok else None, "publisher": spec.get("publisher", urlsplit(spec["url"]).hostname),
                        "published_at": _parse_date(e["published"]), "retrieved_at": _now().isoformat(), "issuer": ticker, "excerpt": safety.sanitize_untrusted(e["summary"], MAX_EXCERPT),
                        "verification": KINDS.get(spec.get("kind", "lead"), "UNVERIFIED_LEAD"), "content_hash": content_hash(e["title"] + " " + (e["url"] or "")),
                        "rights_ai": bool(spec.get("rights", {}).get("ai", False))})
        a, d = store.add_items(new)
        report[sid] = {"fetched": len(entries), "added": a, "duplicates": d}
    return report


# ---------------------------------------------------------------- the provider the assistant uses
class LocalNewsProvider:
    name = "local-store"

    def __init__(self, path: Path):
        self.store = Store(path)

    def search(self, query: str, ticker: str | None, days: int) -> list[NewsItem]:
        items = self.store.items()
        if not items:
            return []
        t = (ticker or "").upper().removesuffix(".NS")
        want = tokens(query) - {"news", "latest", "recent", "announcement", "announcements", "about"}
        cutoff = _now() - timedelta(days=days)
        picked: dict[str, dict] = {}
        sources = self.store.sources()
        for it in items:
            src = sources.get(it["source"])
            if src is None or not src.get("rights", {}).get("store", True):
                continue
            # rights are decided NOW from the owner's current record: a feed's flag lives on the source (an old item cannot keep an allowance the owner withdrew); a document carries its own flag
            allowed = bool(src.get("rights", {}).get("ai")) if src.get("type") == "feed" else bool(it.get("rights_ai"))
            if not allowed:
                continue
            when = it.get("published_at") or it["retrieved_at"]
            try:
                if datetime.fromisoformat(when) < cutoff:
                    continue
            except ValueError:
                continue
            issuer = (it.get("issuer") or "").removesuffix(".NS")
            hit = (t and issuer == t) or (not t and (want & tokens(it["title"] + " " + (it.get("excerpt") or ""))))
            if hit:
                cl = picked.setdefault(it["cluster"], {**it, "syndicated": 0})
                cl["syndicated"] += 1
                if KINDS_ORDER[it["verification"]] > KINDS_ORDER[cl["verification"]]:
                    cl.update({k: it[k] for k in ("verification", "url", "publisher", "title")})      # a primary version of the same story represents the cluster
        out = sorted(picked.values(), key=lambda i: i.get("published_at") or i["retrieved_at"], reverse=True)
        return [NewsItem(url=i["url"] or "", publisher=i["publisher"], headline=i["title"], published_at=i.get("published_at"), retrieved_at=i["retrieved_at"], issuer_ticker=i.get("issuer"),
                         excerpt=i.get("excerpt"), verification=i["verification"], rights="OWNER_ALLOWED_AI", extra={"syndicated_copies": i["syndicated"]}) for i in out]


KINDS_ORDER = {"UNVERIFIED_LEAD": 0, "SECONDARY_REPORT": 1, "PRIMARY_FILING": 2}
