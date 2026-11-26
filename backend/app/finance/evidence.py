"""The evidence text view of a stored document and exact, verifiable source spans.

A claim or fact points at ``[start, end)`` in the view of ONE document (identified by its content hash). The span carries the SHA-256 of the
passage and of the whole view, so evidence that is not in the original content cannot be fabricated, and a changed document cannot silently
keep old evidence. The view is derived deterministically from the stored bytes: HTML is reduced to inert text, other text types are decoded.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from typing import Iterable

from app.context.quarantine import ALLOWED_CHARSETS, MAX_TEXT, html_to_text

VIEW_VERSION = "EVIDENCE_VIEW_V1"
MAX_SPAN = 600


class SpanError(ValueError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def evidence_view(body: bytes, mime: str, charset: str | None = None) -> str:
    """Deterministic text view. Binary types (PDF) have no view: nothing is extracted from them in this phase."""
    base = (mime or "").split(";")[0].strip().lower()
    if base == "application/pdf" or base not in {"text/plain", "text/html", "text/csv", "application/json", "application/xml", "text/xml"}:
        raise SpanError("NO_TEXT_VIEW")
    name = (charset or "").lower()
    if name and name not in ALLOWED_CHARSETS:
        raise SpanError("CHARSET_NOT_ALLOWED")
    try:
        # P10 does not store the declared charset, so the order is fixed (UTF-8, then Latin-1): the view and every span digest are reproducible.
        decoded = bytes(body).decode(name.replace("utf8", "utf-8") if name else "utf-8", errors="strict").lstrip("\ufeff")
    except UnicodeDecodeError:
        if name:
            raise SpanError("ENCODING_INVALID") from None
        decoded = bytes(body).decode("latin-1")
    except LookupError:
        raise SpanError("ENCODING_INVALID") from None
    if base == "text/html":
        return html_to_text(decoded)[0]
    return decoded[:MAX_TEXT]


def digest(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    span_digest: str
    view_digest: str

    def __post_init__(self) -> None:
        if not 0 <= self.start < self.end or self.end - self.start > MAX_SPAN:
            raise SpanError("SPAN_BOUNDS")


def make_span(view: str, start: int, end: int) -> Span:
    if not 0 <= start < end <= len(view):
        raise SpanError("SPAN_OUT_OF_RANGE")
    return Span(start, end, digest(view[start:end]), digest(view))


def passage(view: str, span: Span) -> str:
    return view[span.start:span.end]


def validate_span(view: str, span: Span, *, must_contain: Iterable[str] = ()) -> str:
    """Raises unless the span is inside THIS view, hashes to what was recorded, and (optionally) contains every given token verbatim."""
    if span.end > len(view):
        raise SpanError("SPAN_OUT_OF_RANGE")
    if span.view_digest != digest(view):
        raise SpanError("VIEW_CHANGED")
    text = view[span.start:span.end]
    if digest(text) != span.span_digest:
        raise SpanError("SPAN_DIGEST_MISMATCH")
    for token in must_contain:
        if token not in text:
            raise SpanError("VALUE_NOT_IN_SPAN")
    return text
