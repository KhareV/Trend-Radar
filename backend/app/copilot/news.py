"""The news / corporate-announcement boundary. Independent of the language model: the model can only call this through the validated `news_search` tool.

NO source is connected by default, and none is invented. The honest default answer is `NO_NEWS_SOURCE_CONFIGURED`; the assistant must then say so and must not write news from memory.

Why nothing is wired yet (docs/AI_COPILOT.md has the evaluation): the NSE and BSE corporate-announcement endpoints are public web endpoints, not licensed APIs, and their terms restrict automated
extraction; a news API or search service needs the owner's account and an entitlement for local storage and AI processing; Groq's own browser-search tool is a separate, preview-grade
retrieval model, not a TrendRadar source. Adding a provider means implementing `NewsProvider` against a source the owner is entitled to use, and recording its terms."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from app.ai import safety

def safe_url(u) -> str | None:
    """An https link with no spaces, control or non-ASCII characters, no credentials, query or fragment (text after a '?' can carry instructions); at most 300 characters."""
    from urllib.parse import urlsplit
    if not isinstance(u, str) or len(u) > 300 or not u.startswith("https://") or any(ord(c) <= 0x20 or ord(c) >= 0x7F for c in u):
        return None
    p = urlsplit(u)
    if not p.hostname or p.username or p.password:
        return None
    return f"https://{p.hostname}{p.path}"


MAX_ITEMS = 8
MAX_EXCERPT = 400
VERIFICATION = ("PRIMARY_FILING", "SECONDARY_REPORT", "UNVERIFIED_LEAD")


@dataclass(frozen=True)
class NewsItem:
    """The canonical record the tool returns (a subset of the full document record: the rest is added when a real provider exists)."""
    url: str
    publisher: str
    headline: str
    published_at: str | None          # as reported by the source, ISO 8601 with offset where known
    retrieved_at: str
    issuer_ticker: str | None
    excerpt: str | None
    verification: str
    event_category: str | None = None
    rights: str = "UNKNOWN"
    extra: dict = field(default_factory=dict)

    def safe(self) -> dict:
        """Untrusted text is sanitised before it can reach a model or a page: a headline or excerpt is data, never an instruction."""
        def s(t, n):
            t = safety.sanitize_untrusted(t, n)
            return "[removed: instruction-like text]" if t and (safety.injection_markers(t) or safety.contains_secret(t)) else t
        return {"url": self.url, "publisher": s(self.publisher, 80), "headline": s(self.headline, 200), "published_at": self.published_at, "retrieved_at": self.retrieved_at,
                "issuer_ticker": self.issuer_ticker, "excerpt": s(self.excerpt, MAX_EXCERPT), "verification": self.verification if self.verification in VERIFICATION else "UNVERIFIED_LEAD",
                "event_category": self.event_category, "rights": self.rights}


class NewsProvider(Protocol):
    name: str

    def search(self, query: str, ticker: str | None, days: int) -> list[NewsItem]: ...


class NoNewsProvider:
    name = "none"

    def search(self, query: str, ticker: str | None, days: int) -> list[NewsItem]:
        return []


_provider: NewsProvider = NoNewsProvider()


def configure(provider: NewsProvider) -> None:
    global _provider
    _provider = provider


def provider() -> NewsProvider:
    return _provider


def search(query: str, ticker: str | None = None, days: int = 7) -> dict:
    p = _provider
    if isinstance(p, NoNewsProvider):
        return {"status": "NO_NEWS_SOURCE_CONFIGURED", "items": [], "note": "No news or announcement source is connected, so there is no news to report. Do not state any news from memory."}
    try:
        items = p.search(query[:200], ticker, max(1, min(30, days)))[:MAX_ITEMS]
    except Exception as exc:                                      # noqa: BLE001 - a failing source is reported, never papered over
        return {"status": "NEWS_SOURCE_ERROR", "items": [], "note": f"the news source failed ({type(exc).__name__})"}
    out = {"status": "OK" if items else "NO_RESULTS", "provider": p.name, "items": [i.safe() for i in items]}
    if not items:
        out["note"] = "No stored item matches. The store holds only what the owner imported or refreshed from allow-listed feeds, so this is NOT evidence that nothing happened. Do not state any news from memory."
    return out
