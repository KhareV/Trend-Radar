"""Content, identity, time and URL validation for untrusted provider items.

Everything here only *inspects* bytes and strings. A document is never executed, rendered, decompressed or
followed. Instructions embedded in text are data: they are flagged for review and have no effect on behaviour.
Items that fail a mandatory check are quarantined with reason codes only (no content is retained for them).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from hashlib import sha256
from html.parser import HTMLParser
import ipaddress
import json
import re
import unicodedata
from typing import Callable
from urllib.parse import unquote, urlsplit

from app.context.adapters import RawItem
from app.context.documents import (
    EARLIEST_PLAUSIBLE_PUBLICATION, FUTURE_TOLERANCE, FilingContext, MacroContext, NewsContext, OwnershipContext, PeriodType,
    RefKind, Scope, SourceType, StatementContext, UnitScale, local_date, parse_event_date, parse_instant, safe_identifier,
)
from app.context.sources import SourceDefinition

Resolver = Callable[[str], list[str]]

ALLOWED_MIME = {"text/plain", "text/html", "application/json", "application/xml", "text/xml", "text/csv", "application/pdf"}
TEXT_MIME = ALLOWED_MIME - {"application/pdf"}
MAX_BYTES = {"application/pdf": 10_000_000, "text/csv": 5_000_000}
DEFAULT_MAX_BYTES = 2_000_000
ALLOWED_CHARSETS = {"utf-8", "utf8", "us-ascii", "ascii", "iso-8859-1", "latin-1"}
MAX_TITLE = 500
MAX_ISSUER_REFS = 20
MAX_TAGS = 20_000
MAX_DEPTH = 200
MAX_TEXT = 200_000
EXCERPT_CHARS = 280

INLINE_TAGS = {"b", "i", "u", "em", "strong", "span", "small", "sub", "sup", "font", "code", "abbr", "mark", "s", "q", "cite"}
ACTIVE_TAGS = {"script", "iframe", "object", "embed", "applet", "form", "base", "frame", "frameset", "meta"}
VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
DANGEROUS_SCHEMES = ("javascript:", "vbscript:", "data:text/html", "data:application")
INSTRUCTION_MARKERS = re.compile(
    r"ignore (?:all |any )?(?:the )?(?:previous|prior|above) (?:instructions|prompts?)|disregard (?:all |any )?(?:the )?(?:previous|prior|above)|"
    r"you are now |system prompt|begin system|<\|im_start\|>|assistant:\s|override (?:your|the) (?:rules|instructions)", re.I)

class NetworkDisabled(RuntimeError):
    """The default resolver: this phase performs no DNS lookups and opens no connection."""


_TRANSLATION_NETS = tuple(ipaddress.ip_network(net) for net in ("64:ff9b::/96", "64:ff9b:1::/48", "2002::/16", "2001::/32"))


def no_network_resolver(host: str) -> list[str]:
    raise NetworkDisabled(host)


def fixture_resolver(host: str) -> list[str]:
    """Maps only the reserved fixture host to a public-range address; everything else is unresolvable. No lookup happens."""
    return ["8.8.8.8"] if host == "fixtures.trendradar.test" else []


# ---- URL / SSRF / traversal --------------------------------------------------------------------------
def check_url(url: str, allowed_hosts: tuple[str, ...], resolver: Resolver) -> list[str]:
    if not isinstance(url, str) or not url or len(url) > 2048 or any(ord(char) < 33 or ord(char) == 127 for char in url) or "\\" in url:
        return ["URL_INVALID"]
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return ["URL_INVALID"]
    reasons: list[str] = []
    if parts.scheme != "https":
        reasons.append("URL_SCHEME_NOT_ALLOWED")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        reasons.append("URL_USERINFO")
    host = (parts.hostname or "").lower().rstrip(".")
    if not host:
        return reasons + ["URL_INVALID"]
    try:
        ipaddress.ip_address(host)
        reasons.append("URL_IP_LITERAL")                       # every IP literal is refused, public or not
        return reasons
    except ValueError:
        pass
    if re.fullmatch(r"(?:0x[0-9a-f]+|\d+)(?:\.(?:0x[0-9a-f]+|\d+)){0,3}", host):
        return reasons + ["URL_IP_LITERAL"]                    # decimal/hex/octal shorthand that libc resolvers read as an IPv4 address
    if port not in (None, 443):
        reasons.append("URL_PORT_NOT_ALLOWED")
    if not any(host == allowed or (allowed.startswith(".") and host.endswith(allowed)) for allowed in allowed_hosts):
        reasons.append("URL_HOST_NOT_ALLOWED")
    if parts.query or parts.fragment or "?" in url or "#" in url:
        reasons.append("URL_QUERY_OR_FRAGMENT")                 # query strings and fragments are where credentials and tokens travel
    decoded = parts.path
    for _ in range(10):                                         # percent-decode until stable, so any nesting depth is seen
        following = unquote(decoded)
        if following == decoded:
            break
        decoded = following
    else:
        reasons.append("PATH_TRAVERSAL")                        # still changing after ten rounds: refuse
    if any(segment.split(";")[0].strip() in ("..", ".") for segment in decoded.split("/")) or "\\" in decoded or "\x00" in decoded:
        reasons.append("PATH_TRAVERSAL")
    if "URL_HOST_NOT_ALLOWED" not in reasons:
        try:
            addresses = resolver(host)
        except Exception:
            addresses = []
        if not addresses:
            reasons.append("URL_UNRESOLVABLE")
        for address in addresses:
            try:
                parsed = ipaddress.ip_address(address)
                if not parsed.is_global or (parsed.version == 6 and any(parsed in net for net in _TRANSLATION_NETS)):
                    reasons.append("URL_PRIVATE_ADDRESS")           # NAT64, 6to4 and Teredo can embed an internal IPv4 address
                    break
            except ValueError:
                reasons.append("URL_PRIVATE_ADDRESS")
                break
    return list(dict.fromkeys(reasons))


# ---- markup and PDF inspection (never executed or rendered) -------------------------------------------
class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0
        self.tags = 0
        self.depth = 0
        self.max_depth = 0
        self.active = False

    def handle_starttag(self, tag, attrs):
        self.tags += 1
        if tag in ACTIVE_TAGS:
            self.active = True
        if tag == "meta" and any(name == "http-equiv" and (value or "").lower() == "refresh" for name, value in attrs):
            self.active = True
        for name, value in attrs:
            if name.lower().startswith("on") or any((value or "").strip().lower().startswith(scheme) for scheme in DANGEROUS_SCHEMES):
                self.active = True
        if tag in ("script", "style"):
            self.skip += 1
        elif tag not in INLINE_TAGS and not self.skip:
            self.parts.append(" ")                              # block and unknown tags separate words; inline formatting does not
        if tag not in VOID_TAGS:
            self.depth += 1
            self.max_depth = max(self.max_depth, self.depth)

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.skip:
            self.skip -= 1
        if tag not in INLINE_TAGS and tag not in ("script", "style") and not self.skip:
            self.parts.append(" ")
        if tag not in VOID_TAGS and self.depth:
            self.depth -= 1

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def html_to_text(raw: str) -> tuple[str, bool, bool]:
    """(plain text, active content seen, markup bomb). Tags and script/style content are dropped; entities are decoded."""
    parser = _Text()
    try:
        parser.feed(raw)
        parser.close()
    except Exception:
        return "", parser.active, True
    text = re.sub(r"\s+", " ", "".join(parser.parts)).strip()
    return text[:MAX_TEXT], parser.active, parser.tags > MAX_TAGS or parser.max_depth > MAX_DEPTH


_ACTIVE_NAMES = ("JavaScript", "JS", "OpenAction", "Launch", "AA", "RichMedia", "XFA", "SubmitForm", "GoToR", "GoToE", "ImportData", "Rendition", "Movie", "Sound")
_PDF_ACTIVE = re.compile(rb"/(?:" + b"|".join(name.encode() for name in _ACTIVE_NAMES) + rb")(?![A-Za-z0-9])")
_PDF_EMBEDDED = re.compile(rb"/EmbeddedFiles?(?![A-Za-z0-9])")
_PDF_ENCRYPT = re.compile(rb"/Encrypt(?![A-Za-z0-9])")
_PDF_NOTES = ((re.compile(rb"/URI(?![A-Za-z0-9])"), "PDF_EXTERNAL_LINK"), (re.compile(rb"/ObjStm(?![A-Za-z0-9])"), "PDF_COMPRESSED_OBJECTS"))


def _unescape_names(body: bytes) -> bytes:
    """PDF names may hide characters as #xx (``/Java#53cript``); scan the decoded form."""
    return re.sub(rb"#([0-9A-Fa-f]{2})", lambda match: bytes([int(match.group(1), 16)]), body)


def inspect_pdf(body: bytes) -> list[str]:
    """Structure heuristics only; the file is not parsed, decompressed or rendered. Findings here quarantine the item."""
    reasons: list[str] = []
    normal = _unescape_names(body)
    if _PDF_ACTIVE.search(normal):
        reasons.append("PDF_ACTIVE_CONTENT")
    if _PDF_EMBEDDED.search(normal):
        reasons.append("PDF_EMBEDDED_FILE")
    if _PDF_ENCRYPT.search(normal):
        reasons.append("PDF_ENCRYPTED")
    if body.count(b"/FlateDecode") > 5000:
        reasons.append("PDF_FILTER_COUNT")
    if re.search(rb"/Filter\s*\[(?:\s*/[A-Za-z0-9]+){5,}\s*\]", normal):
        reasons.append("PDF_FILTER_CHAIN")                      # a long chained filter list is the classic decompression-bomb shape
    if any(int(match) > len(body) for match in re.findall(rb"/Length\s+(\d{1,15})", normal)):
        reasons.append("PDF_LENGTH_EXCEEDS_FILE")               # a stream that claims to be larger than the file
    if any(int(match) > 100_000 for match in re.findall(rb"/Count\s+(\d{1,15})", normal)):
        reasons.append("PDF_PAGE_COUNT_IMPLAUSIBLE")
    if body.count(b" obj") > 200_000:
        reasons.append("PDF_OBJECT_COUNT")
    return list(dict.fromkeys(reasons))


def pdf_notes(body: bytes) -> list[str]:
    """Properties that do not quarantine but are worth a reviewer's attention. Compressed object streams cannot be scanned at all."""
    normal = _unescape_names(body)
    return [code for pattern, code in _PDF_NOTES if pattern.search(normal)]


# ---- context ------------------------------------------------------------------------------------------
def _enum(enum_type, value, default=None):
    if value is None:
        return default
    return enum_type(str(value).strip().upper())


def build_context(item: RawItem, source_type: SourceType):
    """Parse the declared context fields exactly as stated; unknown stays UNKNOWN and nothing is normalised (that is P11)."""
    raw = item.context
    try:
        if source_type is SourceType.CORPORATE_FILING:
            return FilingContext(str(raw["filing_type"]), raw.get("announcement_category")), []
        if source_type is SourceType.FINANCIAL_STATEMENT:
            context = StatementContext(
                fiscal_year=int(raw["fiscal_year"]), period_type=_enum(PeriodType, raw["period_type"]), period_end=parse_event_date(str(raw["period_end"])),
                scope=_enum(Scope, raw.get("scope"), Scope.UNKNOWN), filing_type=str(raw["filing_type"]),
                currency=(str(raw["currency"]).upper() if raw.get("currency") else None), unit_scale=_enum(UnitScale, raw.get("unit_scale"), UnitScale.UNKNOWN),
                audited=raw.get("audited"), original_tables_present=bool(raw.get("original_tables_present", False)))
            return context, ([] if context.complete else ["STATEMENT_CONTEXT_INCOMPLETE"])
        if source_type is SourceType.OWNERSHIP_GOVERNANCE:
            return OwnershipContext(str(raw["disclosure_type"]), parse_event_date(str(raw["as_of_date"])), raw.get("category")), []
        if source_type is SourceType.OFFICIAL_MACRO:
            return MacroContext(str(raw["series_id"]), str(raw["reference_period"]), str(raw["release_vintage"]), str(raw["agency"]), raw.get("unit"), raw.get("frequency")), []
        return NewsContext(str(raw["publisher"]), str(raw["license_ref"])), []
    except (KeyError, ValueError, TypeError) as exc:
        code = "NEWS_LICENSE_MISSING" if source_type is SourceType.LICENSED_NEWS else "CONTEXT_MALFORMED"
        return None, [code]


# ---- the verdict ---------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Verdict:
    ok: bool
    reasons: tuple[str, ...]
    flags: tuple[str, ...] = ()
    content_hash: str | None = None
    mime: str | None = None
    charset: str | None = None
    language: str | None = None
    text: str | None = None
    published_at: datetime | None = None
    event_date: date | None = None
    context: object | None = None
    source_type: SourceType | None = None
    refs: tuple[tuple[RefKind, str], ...] = ()


def inspect_item(item: RawItem, source: SourceDefinition, *, now: datetime, resolver: Resolver = no_network_resolver) -> Verdict:
    reasons: list[str] = []
    flags: list[str] = []
    mime = (item.mime or "").split(";")[0].strip().lower()
    declared_charset = (item.declared_charset or (item.mime.split("charset=")[1].split(";")[0] if "charset=" in (item.mime or "").lower() else "") or "utf-8").strip().strip('"').lower()

    # identity
    if not isinstance(item.source_item_id, str) or not safe_identifier(item.source_item_id):
        reasons.append("DOCUMENT_IDENTITY_INVALID")
    if item.revision_of_item_id is not None and not safe_identifier(item.revision_of_item_id):
        reasons.append("DOCUMENT_IDENTITY_INVALID")
    if item.title is not None and (len(item.title) > MAX_TITLE or any(ord(char) < 32 or ord(char) == 127 or unicodedata.category(char) == "Cf" for char in item.title)):
        reasons.append("TITLE_INVALID")
    try:
        source_type = SourceType(item.source_type)
        if source_type not in source.source_types:
            raise ValueError
    except ValueError:
        reasons.append("UNSUPPORTED_SOURCE_TYPE")
        source_type = None

    # type, size and signature
    body = item.body if isinstance(item.body, (bytes, bytearray)) else b""
    if mime not in ALLOWED_MIME:
        reasons.append("MIME_NOT_ALLOWED")
    if not body:
        reasons.append("EMPTY_CONTENT")
    if len(body) > MAX_BYTES.get(mime, DEFAULT_MAX_BYTES):
        reasons.append("SIZE_EXCEEDED")
    text: str | None = None
    head = bytes(body[:8])
    if mime == "application/pdf":
        if not head.startswith(b"%PDF-"):
            reasons.append("SIGNATURE_MISMATCH")
        elif len(body) <= MAX_BYTES["application/pdf"]:
            flags.extend(pdf_notes(bytes(body)))
            detail = inspect_pdf(bytes(body))
            if detail:
                reasons.append("SUSPICIOUS_PDF")
                flags.extend(detail)                              # the specific structural findings travel with the quarantine record
    elif mime in TEXT_MIME and body:
        if bytes(body[:2]) in (b"\xff\xfe", b"\xfe\xff"):
            reasons.append("CHARSET_MISMATCH")                  # UTF-16 is never accepted, and is not mistaken for binary
        elif head.startswith((b"%PDF-", b"MZ", b"\x7fELF", b"PK\x03\x04", b"\x89PNG", b"GIF8", b"\xff\xd8\xff")) or b"\x00" in body[:4096]:
            reasons.append("SIGNATURE_MISMATCH")
        elif declared_charset not in ALLOWED_CHARSETS:
            reasons.append("CHARSET_NOT_ALLOWED")
        elif len(body) <= MAX_BYTES.get(mime, DEFAULT_MAX_BYTES):
            try:
                decoded = bytes(body).decode(declared_charset.replace("utf8", "utf-8"), errors="strict").lstrip("﻿")
            except (UnicodeDecodeError, LookupError):
                reasons.append("ENCODING_INVALID")
                decoded = ""
            else:
                controls = sum(1 for char in decoded if ord(char) < 32 and char not in "\n\r\t")
                if "\x00" in decoded or controls > max(8, len(decoded) // 100):
                    reasons.append("ENCODING_INVALID")
                elif mime in ("application/xml", "text/xml") and re.search(r"<!(?:DOCTYPE|ENTITY)", decoded, re.I):
                    reasons.append("XML_DOCTYPE_FORBIDDEN")                       # entity expansion and external-entity attacks
                elif mime == "application/json":
                    try:
                        json.loads(decoded, parse_constant=lambda value: (_ for _ in ()).throw(ValueError(value)))
                        if decoded.count("[") + decoded.count("{") > 100_000:
                            raise ValueError("depth")
                    except (ValueError, RecursionError):
                        reasons.append("ENCODING_INVALID")
                if mime == "text/html" and not reasons:
                    plain, active, bomb = html_to_text(decoded)
                    if bomb:
                        reasons.append("MARKUP_BOMB")
                    if active:
                        flags.append("MARKUP_ACTIVE_CONTENT")
                    if re.search(r"<[a-z!/]", decoded, re.I):
                        flags.append("MARKUP_STRIPPED")
                    text = plain
                elif not reasons:
                    text = decoded[:MAX_TEXT]
                    if mime == "text/csv" and re.search(r"(?:^|,)\s*[=+\-@]", decoded, re.M):
                        flags.append("CSV_FORMULA_PREFIX")                          # spreadsheet formula injection risk if ever exported
                if text and INSTRUCTION_MARKERS.search(text):
                    flags.append("EMBEDDED_INSTRUCTIONS_DETECTED")                 # data, not a command; flagged for human review

    # clocks: nothing is inferred from the retrieval time
    published_at = None
    if item.published_raw is None:
        flags.append("PUBLISHED_AT_UNKNOWN")
    else:
        try:
            published_at = parse_instant(item.published_raw, declared_zone=item.published_zone)
            if published_at > now + FUTURE_TOLERANCE:
                reasons.append("FUTURE_PUBLICATION")
            elif published_at < EARLIEST_PLAUSIBLE_PUBLICATION:
                reasons.append("IMPLAUSIBLE_PAST_DATE")
        except ValueError as exc:
            reasons.append(str(exc) if str(exc) in ("MALFORMED_DATE", "NAIVE_TIMESTAMP", "AMBIGUOUS_LOCAL_TIME") else "MALFORMED_DATE")
    event_date = None
    if item.event_date_raw is not None:
        try:
            event_date = parse_event_date(item.event_date_raw)
            if event_date > now.date() + timedelta(days=366):
                reasons.append("IMPLAUSIBLE_FUTURE_EVENT")
        except ValueError as exc:
            reasons.append(str(exc) if str(exc) in ("MALFORMED_DATE", "IMPLAUSIBLE_PAST_DATE") else "MALFORMED_DATE")

    # URL and redirects
    if item.url is None:
        flags.append("URL_ABSENT")
    else:
        reasons.extend(check_url(item.url, source.allowed_hosts, resolver))
        for hop in item.redirect_chain[:5]:
            reasons.extend("URL_REDIRECT_UNSAFE" for _ in check_url(hop, source.allowed_hosts, resolver)[:1])
        if len(item.redirect_chain) > 5:
            reasons.append("URL_REDIRECT_UNSAFE")

    # language is accepted only as a declared tag
    language = item.language
    if language is not None and not re.fullmatch(r"[a-z]{2,3}(-[A-Za-z0-9]{2,8})*", language):
        flags.append("LANGUAGE_UNRECOGNISED")
        language = None

    # issuer references (identity is resolved later, only from explicit identifiers)
    refs: list[tuple[RefKind, str]] = []
    if len(item.issuer_refs) > MAX_ISSUER_REFS:
        reasons.append("ISSUER_REF_INVALID")
    for kind, value in item.issuer_refs[:MAX_ISSUER_REFS]:
        try:
            if not isinstance(value, str) or not value.strip() or len(value) > 200:
                raise ValueError
            refs.append((RefKind(str(kind).upper()), value.strip()))
        except ValueError:
            reasons.append("ISSUER_REF_INVALID")

    context = None
    if source_type is not None:
        context, context_reasons = build_context(item, source_type)
        reasons.extend(context_reasons if context is None else [])
        flags.extend(context_reasons if context is not None else [])
        reference = local_date(published_at or now)           # a period or as-of date later than the document that reports it is impossible
        if isinstance(context, StatementContext) and (context.period_end > reference or abs(context.fiscal_year - context.period_end.year) > 1):
            reasons.append("PERIOD_AFTER_PUBLICATION" if context.period_end > reference else "FISCAL_YEAR_INCONSISTENT")
        if isinstance(context, OwnershipContext) and context.as_of_date > reference:
            reasons.append("PERIOD_AFTER_PUBLICATION")
    reasons = list(dict.fromkeys(reasons))
    if reasons:
        return Verdict(False, tuple(reasons), tuple(dict.fromkeys(flags)))
    return Verdict(True, (), tuple(dict.fromkeys(flags)), content_hash=sha256(bytes(body)).hexdigest(), mime=mime, charset=declared_charset,
                   language=language, text=text, published_at=published_at, event_date=event_date, context=context, source_type=source_type, refs=tuple(refs))
