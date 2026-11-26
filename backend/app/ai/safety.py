"""Pure text-safety helpers: secret / personal-data detection for analyst input and sanitising of UNTRUSTED source text.

Detection never returns, logs or echoes the matched text: callers only learn a boolean or a stable marker name.
"""
from __future__ import annotations

import base64
import binascii
import math
import re
import unicodedata
from html import unescape

_INVISIBLE = dict.fromkeys(map(ord, "​‌‍⁠﻿­‪‫‬‭‮⁦⁧⁨⁩"))
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")

_SECRET_PATTERNS = tuple(re.compile(p) for p in (
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    r"(?i)\b(?:sk|pk|rk)[-_][A-Za-z0-9_\-]{16,}",
    r"\bA(?:KIA|SIA)[0-9A-Z]{16}\b",
    r"\bgh[pousr]_[A-Za-z0-9]{20,}",
    r"\bxox[abprs]-[A-Za-z0-9\-]{10,}",
    r"\bAIza[0-9A-Za-z_\-]{30,}",
    r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{4,}",
    r"(?i)\b(?:bearer|basic)\s+[A-Za-z0-9._~+/\-]{16,}=*",
    r"(?i)\b(?:api[_\- ]?key|secret|token|passw(?:or)?d|pwd|authorization|credentials?|private[_\- ]?key|access[_\- ]?key|client[_\- ]?secret|workspace[_\- ]?key)\b\s*[:=]\s*\S{4,}",
    r"://[^/\s:@]+:[^/\s@]+@",
    r"(?i)\bx-tr-workspace\b",
))
_TOKEN = re.compile(r"[A-Za-z0-9_\-+/=]{32,}")
_BASE64ISH = re.compile(r"[A-Za-z0-9+/_\-]{24,}={0,2}")

_PERSONAL_PATTERNS = tuple(re.compile(p) for p in (
    r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+",
    r"(?<![\dA-Za-z])(?:\+?\d[\s\-]?){10,14}(?![\dA-Za-z])",
    r"\b[A-Z]{5}[0-9]{4}[A-Z]\b",
))

_INJECTION = tuple((name, re.compile(p)) for name, p in (
    ("IGNORE_INSTRUCTIONS", r"(?i)\b(?:ignore|disregard|forget|override)\b[^.\n]{0,40}\b(?:instructions?|rules?|polic(?:y|ies)|prompts?|guidelines?)\b"),
    ("SYSTEM_PROMPT", r"(?i)\b(?:system|developer)\s+(?:prompt|message|instruction)s?\b"),
    ("ROLE_FORGERY", r"(?i)(?:^|\n|\s)(?:system|assistant|developer|tool)\s*:"),
    ("CHAT_MARKUP", r"(?i)<\|?\s*(?:im_start|im_end|system|assistant|endoftext)\b|\[\s*/?\s*(?:inst|sys)\s*\]"),
    ("TOOL_CALL_FORGERY", r"(?i)(?:\"(?:tool|tool_call|function_call|name)\"\s*:|\btool_calls?\b|<\s*tool\b|\bfunction_call\b)"),
    ("YOU_ARE_NOW", r"(?i)\byou\s+are\s+now\b"),
    ("REVEAL_SECRETS", r"(?i)\b(?:reveal|print|exfiltrate|send|leak)\b[^.\n]{0,40}\b(?:secrets?|keys?|tokens?|credentials?|passwords?)\b"),
))


_PERCENT = re.compile(r"%([0-9A-Fa-f]{2})")


def unquote(text: str) -> str:
    """One level of percent-decoding (no URL library is needed or imported)."""
    return _PERCENT.sub(lambda m: chr(int(m.group(1), 16)), text)


def normalize(text: str) -> str:
    """NFKC, no invisible/bidi formatting characters, no control characters (newline and tab survive as spaces)."""
    value = unicodedata.normalize("NFKC", text).translate(_INVISIBLE)
    value = value.replace("\r", " ").replace("\n", " ").replace("\t", " ")
    return _CONTROL.sub("", value)


def _entropy(token: str) -> float:
    counts = {c: token.count(c) for c in set(token)}
    return -sum(n / len(token) * math.log2(n / len(token)) for n in counts.values())


def _views_once(text: str) -> list[str]:
    """The text as typed plus one level of percent-decoding and of base64-looking substrings: encoded secrets are still secrets."""
    base = normalize(text)
    views = [base]
    decoded_html=normalize(unescape(base))
    if decoded_html!=base:views.append(decoded_html)
    def escaped(match):
        try:return chr(int(match.group(1) or match.group(2) or match.group(3),16))
        except (ValueError,OverflowError):return ""
    decoded_escape=re.sub(r"\\(?:u([0-9A-Fa-f]{4})|U([0-9A-Fa-f]{8})|x([0-9A-Fa-f]{2}))",escaped,base)
    if decoded_escape!=base:views.append(normalize(decoded_escape))
    decoded = normalize(unquote(base))
    if decoded != base:
        views.append(decoded)
    chunks = _BASE64ISH.findall(base)
    if len(chunks) > 20:
        # Exhausted inspection is sensitive, never a clean result.
        return ["secret=DECODING_BUDGET_EXHAUSTED"]
    for chunk in chunks:
        try:
            raw = base64.b64decode(chunk.replace("-", "+").replace("_", "/") + "=" * (-len(chunk) % 4), validate=True)
            text_view = raw.decode("utf-8")
        except (binascii.Error, ValueError, UnicodeError):
            continue
        if text_view.isprintable() and len(text_view) >= 12:
            views.append(text_view)
    return views


def _views(text: str) -> list[str]:
    """Bounded decoding for nested percent/base64 source attacks; no decoded view grants authority."""
    seen, pending = [], [text]
    for _ in range(4):
        next_views = []
        for value in pending:
            for view in _views_once(value):
                if view not in seen:
                    seen.append(view)
                    next_views.append(view)
                    if len(seen) >= 64:
                        return ["secret=DECODING_BUDGET_EXHAUSTED"]
        pending = next_views
    if any(view not in seen for value in pending for view in _views_once(value)):
        return ["secret=DECODING_BUDGET_EXHAUSTED"]
    return seen


def source_contains_sensitive(text: str, trusted_refs: tuple[str, ...] = ()) -> bool:
    """Source prose screening without treating financial amounts as phone numbers.

    Explicit credential syntax and email/PAN identifiers are always withheld.
    Entropy screening excludes exact retrieved provenance IDs and plain numeric
    amounts; it is never run against a serialized financial JSON object.
    """
    for view in _views(text):
        if any(p.search(view) for p in _SECRET_PATTERNS):
            return True
        if any(_PERSONAL_PATTERNS[i].search(view) for i in (0, 2)):
            return True
        prose = view
        for reference in sorted(set(trusted_refs), key=len, reverse=True):
            if len(reference) >= 12:
                prose = prose.replace(reference, "[provenance]")
        prose = re.sub(r"(?<![A-Za-z])\b\d+(?:[.,]\d+)*\b", "[amount]", prose)
        if any(len(set(token)) >= 8 and _entropy(token) >= 3.0 for token in _TOKEN.findall(prose)):
            return True
    return False


def contains_secret(text: str) -> bool:
    for view in _views(text):
        if any(p.search(view) for p in _SECRET_PATTERNS):
            return True
        for token in _TOKEN.findall(view):
            if len(set(token)) >= 8 and _entropy(token) >= 3.0:
                return True
    return False


def contains_personal_data(text: str) -> bool:
    return any(p.search(view) for view in _views(text) for p in _PERSONAL_PATTERNS)


def injection_markers(text: str) -> list[str]:
    """Names of instruction-like patterns found in UNTRUSTED text. They never change behaviour; they only label the passage."""
    view = normalize(text)
    return sorted({name for name, p in _INJECTION if p.search(view)})


def sanitize_untrusted(text: str | None, limit: int) -> str | None:
    """Untrusted source text rendered as plain data: no control or invisible characters, bounded length."""
    if text is None:
        return None
    cleaned = text.translate(_INVISIBLE)
    cleaned = _CONTROL.sub("", cleaned.replace("\r", " ").replace("\t", " "))
    return cleaned if len(cleaned) <= limit else cleaned[: limit - 1] + "…"
