"""Single owner of the cmo_documents table: DDL, SQL, read and write.

cmo_documents stores one row per CHED Memorandum Order with its extracted
plain text. Other modules (corpus loader, URL ingest, HTTP/MCP read surface)
go through this module so the schema and queries have one source of truth.
"""

import re
from typing import Any

from sage.database import get_db_pool

CREATE_TABLE_SQL = """CREATE TABLE IF NOT EXISTS cmo_documents (
    cmo_reference text PRIMARY KEY,
    academic_year text,
    title         text,
    category      text,
    url           text,
    text          text,
    text_chars    integer,
    source        text NOT NULL DEFAULT 'ched_cmo_corpus',
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now()
);"""

UPSERT_SQL = """INSERT INTO cmo_documents (
    cmo_reference, academic_year, title, category, url, text, text_chars, source
) VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
ON CONFLICT (cmo_reference) DO UPDATE SET
    academic_year = EXCLUDED.academic_year,
    title         = EXCLUDED.title,
    category      = EXCLUDED.category,
    url           = EXCLUDED.url,
    text          = EXCLUDED.text,
    text_chars    = EXCLUDED.text_chars,
    source        = EXCLUDED.source,
    updated_at    = now();"""

_SELECT_COLUMNS = (
    "cmo_reference, academic_year, title, category, url, text, text_chars, "
    "source, created_at, updated_at"
)
_SEARCH_COLUMNS = (
    "cmo_reference, academic_year, title, category, url, text_chars, source, "
    "left(coalesce(text, ''), 400) AS snippet"
)
_YEAR_RE = re.compile(r"^\d{4}$")


async def ensure_cmo_documents_table(conn) -> None:
    """Create the cmo_documents table if it does not exist."""
    await conn.execute(CREATE_TABLE_SQL)


async def fetch_document(conn, cmo_reference: str) -> dict[str, Any] | None:
    """Fetch one document row (including full text) by reference."""
    row = await conn.fetchrow(
        f"SELECT {_SELECT_COLUMNS} FROM cmo_documents WHERE cmo_reference = $1",
        cmo_reference,
    )
    if row is None:
        return None
    return dict(row)


async def upsert_document(
    conn,
    *,
    cmo_reference: str,
    academic_year: str | None,
    title: str,
    category: str,
    url: str,
    text: str,
    source: str,
    force: bool = False,
) -> str:
    """Upsert one document. Returns ``inserted``, ``updated`` or ``skipped``.

    An existing row with non-empty text is left untouched unless ``force`` is
    true. An existing row with empty text is filled in even without force.
    """
    text = text or ""
    existing = await fetch_document(conn, cmo_reference)
    if existing is not None and existing.get("text") and not force:
        return "skipped"
    await conn.execute(
        UPSERT_SQL,
        cmo_reference,
        academic_year,
        title,
        category,
        url,
        text,
        len(text),
        source,
    )
    return "inserted" if existing is None else "updated"


def _year_param(value: int | str | None) -> str | None:
    """Return a 4-digit year string, or None when the value is unusable."""
    if value is None:
        return None
    text = str(value).strip()
    return text if _YEAR_RE.fullmatch(text) else None


async def search_cmo(
    query: str,
    year_min: int | None = None,
    year_max: int | None = None,
    category: str | None = None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Search CMO documents by text/metadata with optional year/category filters.

    Returns metadata dicts with a 400-character ``snippet``; full text is read
    through :func:`get_cmo`.
    """
    limit = max(1, min(int(limit), 100))
    clauses = ["(title ILIKE $1 OR text ILIKE $1 OR cmo_reference ILIKE $1)"]
    params: list[Any] = [f"%{query}%"]

    ymin = _year_param(year_min)
    ymax = _year_param(year_max)
    if ymin is not None:
        params.append(ymin)
        clauses.append(f"academic_year >= ${len(params)}")
    if ymax is not None:
        params.append(ymax)
        clauses.append(f"academic_year <= ${len(params)}")
    if category:
        params.append(category)
        clauses.append(f"category = ${len(params)}")
    params.append(limit)

    sql = f"""SELECT {_SEARCH_COLUMNS}
FROM cmo_documents
WHERE {" AND ".join(clauses)}
ORDER BY academic_year DESC NULLS LAST, cmo_reference ASC
LIMIT ${len(params)}"""

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(sql, *params)

    results: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item.setdefault("snippet", "")
        results.append(item)
    return results


async def get_cmo(
    cmo_reference: str,
    offset: int = 0,
    limit_chars: int = 20000,
) -> dict[str, Any] | None:
    """Return document metadata plus a text slice, or None when missing."""
    offset = max(int(offset), 0)
    limit_chars = max(1, min(int(limit_chars), 200000))

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        doc = await fetch_document(conn, cmo_reference)
    if doc is None:
        return None

    text = doc.get("text") or ""
    chunk = text[offset : offset + limit_chars]
    return {
        "cmo_reference": doc.get("cmo_reference") or cmo_reference,
        "academic_year": doc.get("academic_year"),
        "title": doc.get("title"),
        "category": doc.get("category"),
        "url": doc.get("url"),
        "text_chars": len(text),
        "source": doc.get("source"),
        "offset": offset,
        "limit_chars": limit_chars,
        "text": chunk,
        "has_more": offset + len(chunk) < len(text),
    }


async def get_cmo_text(cmo_reference: str) -> str | None:
    """Return the full extracted text for a document, or None when missing."""
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        doc = await fetch_document(conn, cmo_reference)
    if doc is None:
        return None
    return doc.get("text") or ""
