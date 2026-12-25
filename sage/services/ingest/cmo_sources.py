"""Fetch CHED CMO sources (listing page, index CSV/JSONL, single PDF) into cmo_documents.

Parsers are pure (no network, no DB). ``prepare_source`` does the single
network fetch for a source and ``ingest_prepared`` downloads/extracts/upserts
each document.
"""

import csv
import html as html_lib
import io
import json
import posixpath
import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Any
from urllib.parse import unquote, urljoin, urlparse

import httpx

from sage.database import get_db_pool
from sage.services.cmo_documents import (
    ensure_cmo_documents_table,
    fetch_document,
    upsert_document,
)
from sage.services.etl.local_parser import process_pdf_locally

USER_AGENT = "sage-cmo-ingest/1.0"

ANCHOR_RE = re.compile(
    r"CMO\s*No\.?\s*([0-9A-Za-z.\-]+)\s*,?\s*(?:series\s*of\s*)?(\d{4})\s*"
    r"[\u2013\u2014\-–—:]?\s*(.*)",
    re.I,
)
_ANCHOR_TAG_RE = re.compile(
    r'<a[^>]*href=["\']([^"\']*\.pdf[^"\']*)["\'][^>]*>(.*?)</a>', re.I | re.S
)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_PAGE_YEAR_RE = re.compile(r"/(\d{4})-ched-memorandum-orders", re.I)
_URL_PDF_RE = re.compile(
    r"CMO[\s._-]*NO\.?[\s._-]*([0-9A-Za-z]+(?:-[0-9A-Za-z]+)?)[\s._-]+"
    r"(?:SERIES|S\.?)(?![A-Za-z])[\s._-]*((?:19|20)\d{2})",
    re.I,
)
_URL_PDF_BARE_RE = re.compile(
    r"CMO[\s._-]*([0-9A-Za-z]+(?:-[0-9A-Za-z]+)?)[\s._-]+"
    r"(?:SERIES|S\.?)(?![A-Za-z])[\s._-]*((?:19|20)\d{2})",
    re.I,
)
_URL_CMO_NO_RE = re.compile(r"CMO[\s._-]*NO\.?[\s._-]*([0-9A-Za-z]+(?:-[0-9A-Za-z]+)?)", re.I)
_STEM_YEAR_RE = re.compile(r"(?<!\d)((?:19|20)\d{2})(?!\d)")

CATEGORY_RULES = [
    (
        re.compile(r"scholarship|student|fellowship|stipend|tuition|financial assistance", re.I),
        "scholarship_student_services",
    ),
    (
        re.compile(r"research|journal|rd&s?|innovation|publication", re.I),
        "research_journals",
    ),
    (
        re.compile(r"faculty|teacher|professional development|training|workshop", re.I),
        "faculty_development",
    ),
    (
        re.compile(
            r"curriculum|program|course|syllabus|k-12|k to 12|shs|stem|medical|nursing|"
            r"pharmacy|radiologic|teacher education|boracay",
            re.I,
        ),
        "curriculum_program",
    ),
    (
        re.compile(
            r"university|college|institution|heis|accredit| autonomy|deregulated|"
            r"state university|private higher",
            re.I,
        ),
        "curriculum_college",
    ),
]


class SourceKind(StrEnum):
    listing = "listing"
    index_csv = "index_csv"
    index_jsonl = "index_jsonl"
    pdf = "pdf"


@dataclass(frozen=True)
class SourceEntry:
    cmo_reference: str
    academic_year: str | None
    title: str
    category: str
    url: str


@dataclass
class PreparedSource:
    kind: SourceKind
    entries: list[SourceEntry]
    pdf_bytes: bytes | None = None


def _normalize_cmo_no(value: str) -> str:
    return re.sub(r"^0+(?=\d)", "", value)


def guess_category(title: str) -> str:
    """Best-effort category guess, same keyword rules as refresh-data.mjs."""
    for pattern, category in CATEGORY_RULES:
        if pattern.search(title):
            return category
    return "administrative_governance"


def classify_url(url: str) -> SourceKind:
    """Classify a source URL, rejecting anything that is not http(s)."""
    raw = url.strip() if isinstance(url, str) else ""
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"unsupported source URL: {url!r}")
    path = parsed.path.lower()
    if path.endswith(".pdf"):
        return SourceKind.pdf
    if path.endswith(".csv"):
        return SourceKind.index_csv
    if path.endswith(".jsonl"):
        return SourceKind.index_jsonl
    return SourceKind.listing


def parse_listing_html(
    html: str, base_url: str, page_year: str | int | None = None
) -> list[SourceEntry]:
    """Parse CMO PDF anchors from a CHED year listing page."""
    entries: list[SourceEntry] = []
    for match in _ANCHOR_TAG_RE.finditer(html or ""):
        href = html_lib.unescape(match.group(1))
        if not re.search(r"cmo", href, re.I):
            continue
        raw_text = _HTML_TAG_RE.sub(" ", match.group(2))
        clean = re.sub(r"\s+", " ", html_lib.unescape(raw_text)).strip()
        parsed = ANCHOR_RE.match(clean)
        if not parsed:
            continue

        cmo_no = _normalize_cmo_no(parsed.group(1))
        year = int(parsed.group(2))
        if page_year is not None and str(year) != str(page_year):
            continue

        title = parsed.group(3).strip()
        title = re.sub(r"\s*\(.*$", "", title).strip() or title
        url = urljoin(base_url, href)
        entries.append(
            SourceEntry(
                cmo_reference=f"CMO No. {cmo_no}, series of {year}",
                academic_year=str(year),
                title=title,
                category=guess_category(title),
                url=url,
            )
        )
    return entries


def _entry_from_index_row(row: dict[str, Any]) -> SourceEntry | None:
    url = str(row.get("url") or "").strip()
    if not url:
        return None

    year_raw = row.get("year") or row.get("academic_year")
    year = str(year_raw).strip() if year_raw is not None else ""
    year = year or None

    cmo_reference = str(row.get("cmo_reference") or "").strip()
    if not cmo_reference:
        cmo_no = str(row.get("cmo_no") or "").strip()
        if not cmo_no or not year:
            return None
        cmo_reference = f"CMO No. {_normalize_cmo_no(cmo_no)}, series of {year}"

    title = str(row.get("title") or "").strip() or cmo_reference
    category = str(row.get("category") or "").strip() or guess_category(title)
    return SourceEntry(
        cmo_reference=cmo_reference,
        academic_year=year,
        title=title,
        category=category,
        url=url,
    )


def parse_index_csv(text: str) -> list[SourceEntry]:
    """Parse a CHED CMO index CSV into entries."""
    entries: list[SourceEntry] = []
    reader = csv.DictReader(io.StringIO(text or ""))
    for row in reader:
        entry = _entry_from_index_row(dict(row))
        if entry is not None:
            entries.append(entry)
    return entries


def parse_index_jsonl(text: str) -> list[SourceEntry]:
    """Parse a CHED CMO index JSONL into entries."""
    entries: list[SourceEntry] = []
    for line in (text or "").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        try:
            row = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if not isinstance(row, dict):
            continue
        entry = _entry_from_index_row(row)
        if entry is not None:
            entries.append(entry)
    return entries


def _parse_pdf_stem(stem: str) -> tuple[str | None, str | None]:
    for pattern in (_URL_PDF_RE, _URL_PDF_BARE_RE):
        match = pattern.search(stem)
        if match:
            return _normalize_cmo_no(match.group(1)), match.group(2)
    cmo_match = _URL_CMO_NO_RE.search(stem)
    year_match = _STEM_YEAR_RE.search(stem)
    cmo_no = _normalize_cmo_no(cmo_match.group(1)) if cmo_match else None
    year = year_match.group(1) if year_match else None
    if cmo_no and year:
        return cmo_no, year
    return None, year


def parse_pdf_url(url: str) -> SourceEntry:
    """Derive a deterministic entry from a single CMO PDF URL."""
    path = urlparse(url).path
    filename = unquote(posixpath.basename(path)) or url.rstrip("/").rsplit("/", 1)[-1]
    stem = re.sub(r"\.pdf$", "", filename, flags=re.I).strip() or "document"
    cmo_no, year = _parse_pdf_stem(stem)
    if cmo_no and year:
        cmo_reference = f"CMO No. {cmo_no}, series of {year}"
    else:
        cmo_reference = stem
    title = re.sub(r"[\s._-]+", " ", stem).strip() or stem
    return SourceEntry(
        cmo_reference=cmo_reference,
        academic_year=year,
        title=title,
        category=guess_category(title),
        url=url,
    )


def _page_year_from_url(url: str) -> str | None:
    match = _PAGE_YEAR_RE.search(url or "")
    return match.group(1) if match else None


def _new_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        follow_redirects=True,
        timeout=60.0,
        headers={"User-Agent": USER_AGENT},
    )


async def prepare_source(url: str, client: httpx.AsyncClient | None = None) -> PreparedSource:
    """Classify and fetch a source, returning parsed entries (and PDF bytes)."""
    kind = classify_url(url)
    owns_client = client is None
    if owns_client:
        client = _new_client()
    try:
        assert client is not None
        response = await client.get(url)
        response.raise_for_status()
        if kind is SourceKind.listing:
            page_year = _page_year_from_url(url) or _page_year_from_url(str(response.url))
            entries = parse_listing_html(
                response.text, str(response.url) or url, page_year=page_year
            )
            return PreparedSource(kind=kind, entries=entries)
        if kind is SourceKind.pdf:
            entry = parse_pdf_url(url)
            return PreparedSource(kind=kind, entries=[entry], pdf_bytes=response.content)
        if kind is SourceKind.index_csv:
            entries = parse_index_csv(response.text)
        else:
            entries = parse_index_jsonl(response.text)
        return PreparedSource(kind=kind, entries=entries)
    finally:
        if owns_client:
            await client.aclose()


async def extract_pdf_text(pdf_bytes: bytes) -> str:
    """Extract plain text from PDF bytes using the local parser."""
    pages = await process_pdf_locally(pdf_bytes)
    return "\n".join(pages).strip()


def _failure(entry: SourceEntry, error: Exception) -> dict[str, str]:
    return {
        "cmo_reference": entry.cmo_reference,
        "url": entry.url,
        "error": str(error),
    }


def _pdf_document(
    entry: SourceEntry,
    *,
    text_chars: int,
    source: str | None,
    status: str,
) -> dict[str, Any]:
    return {
        "cmo_reference": entry.cmo_reference,
        "academic_year": entry.academic_year,
        "title": entry.title,
        "category": entry.category,
        "url": entry.url,
        "text_chars": text_chars,
        "source": source,
        "status": status,
    }


async def ingest_prepared(
    prepared: PreparedSource,
    force: bool = False,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Download, extract and upsert every entry in a prepared source."""
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        await ensure_cmo_documents_table(conn)

    source = f"ched_cmo_{prepared.kind.value}"
    is_pdf = prepared.kind is SourceKind.pdf
    inserted = updated = skipped = failed = 0
    failures: list[dict[str, str]] = []
    document: dict[str, Any] | None = None

    needs_client = not (is_pdf and prepared.pdf_bytes is not None)
    created_client = False
    if needs_client and client is None:
        client = _new_client()
        created_client = True

    try:
        for entry in prepared.entries:
            async with pool.acquire() as conn:
                existing = await fetch_document(conn, entry.cmo_reference)
            if existing and existing.get("text") and not force:
                skipped += 1
                if is_pdf:
                    document = _pdf_document(
                        entry,
                        text_chars=existing.get("text_chars") or len(existing.get("text") or ""),
                        source=existing.get("source"),
                        status="skipped",
                    )
                continue

            pdf_bytes = prepared.pdf_bytes if is_pdf else None
            if pdf_bytes is None:
                try:
                    assert client is not None
                    response = await client.get(entry.url)
                    response.raise_for_status()
                    pdf_bytes = response.content
                except Exception as exc:
                    failed += 1
                    failures.append(_failure(entry, exc))
                    if is_pdf:
                        document = _pdf_document(
                            entry, text_chars=0, source=source, status="failed"
                        )
                    continue

            try:
                text = await extract_pdf_text(pdf_bytes)
                if not text:
                    raise ValueError("no text extracted from PDF")
            except Exception as exc:
                failed += 1
                failures.append(_failure(entry, exc))
                if is_pdf:
                    document = _pdf_document(entry, text_chars=0, source=source, status="failed")
                continue

            try:
                async with pool.acquire() as conn:
                    outcome = await upsert_document(
                        conn,
                        cmo_reference=entry.cmo_reference,
                        academic_year=entry.academic_year,
                        title=entry.title,
                        category=entry.category,
                        url=entry.url,
                        text=text,
                        source=source,
                        force=force,
                    )
            except Exception as exc:
                failed += 1
                failures.append(_failure(entry, exc))
                if is_pdf:
                    document = _pdf_document(entry, text_chars=0, source=source, status="failed")
                continue

            if outcome == "inserted":
                inserted += 1
            elif outcome == "updated":
                updated += 1
            else:
                skipped += 1
            if is_pdf:
                document = _pdf_document(entry, text_chars=len(text), source=source, status=outcome)
    finally:
        if created_client and client is not None:
            await client.aclose()

    discovered = len(prepared.entries)
    if discovered > 0 and failed == discovered:
        status = "failed"
    elif failed > 0:
        status = "partial"
    elif inserted == 0 and updated == 0 and skipped > 0:
        status = "skipped"
    else:
        status = "ingested"

    summary: dict[str, Any] = {
        "status": status,
        "source_type": prepared.kind.value,
        "discovered": discovered,
        "inserted": inserted,
        "updated": updated,
        "skipped": skipped,
        "failed": failed,
        "failures": failures,
    }
    if is_pdf:
        summary["document"] = document
    return summary


async def ingest_source(
    url: str,
    force: bool = False,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Prepare and ingest a CHED CMO source URL."""
    prepared = await prepare_source(url, client=client)
    return await ingest_prepared(prepared, force=force, client=client)
