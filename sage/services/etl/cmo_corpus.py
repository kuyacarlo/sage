#!/usr/bin/env python3
"""Read the CHED CMO OCR text corpus and upsert it into cmo_documents.

The CMO index (cmo_index.csv/jsonl) only carries metadata. The OCR'd text
of each CMO lives one file per document under::

    <CORPUS_DIR>/<year>/<url-basename-without-.pdf>.txt

Example: url=.../CMO-No.01-s2000.pdf, year=2000
         -> downloads/2000/CMO-No.01-s2000.txt

Corpus dir defaults to the local download tree and can be overridden with
CHED_CMO_CORPUS_DIR.
"""
import json
import logging
import os
from typing import Any

from sage.database import get_db_pool
from sage.services.etl.load_cmo_dataset import all_rows

logger = logging.getLogger(__name__)

CORPUS_DIR = os.environ.get(
    "CHED_CMO_CORPUS_DIR",
    "/home/kaoru/Desktop/Data/cmo/ched-cmo-search/downloads",
)

UPSERT_SQL = """INSERT INTO cmo_documents (
    cmo_reference, academic_year, title, category, url, text, text_chars, source
) VALUES ($1, $2, $3, $4, $5, $6, $7, 'ched_cmo_corpus')
ON CONFLICT (cmo_reference) DO UPDATE SET
    academic_year = EXCLUDED.academic_year,
    title         = EXCLUDED.title,
    category      = EXCLUDED.category,
    url           = EXCLUDED.url,
    text          = EXCLUDED.text,
    text_chars    = EXCLUDED.text_chars,
    updated_at    = now();"""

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


def _row_year(row: dict[str, Any]) -> str:
    return str(row.get("year") or row.get("academic_year") or "")


def text_path_for_row(row: dict[str, Any]) -> str | None:
    """Resolve the OCR .txt path for an index row, or None if missing."""
    year = _row_year(row)
    url = row.get("url") or ""
    if not year or not url:
        return None
    base = os.path.basename(url.split("?")[0])
    if base.lower().endswith(".pdf"):
        base = base[:-4]
    if not base:
        return None
    path = os.path.join(CORPUS_DIR, year, base + ".txt")
    return path if os.path.isfile(path) else None


def _read_text(path: str | None) -> str:
    if not path:
        return ""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        logger.warning("failed to read corpus text at %s", path)
        return ""


def iter_documents() -> list[dict[str, Any]]:
    """One dict per index row, with resolved text_path and text contents."""
    docs: list[dict[str, Any]] = []
    for row in all_rows():
        path = text_path_for_row(row)
        docs.append(
            {
                "cmo_reference": row.get("cmo_reference") or "",
                "academic_year": _row_year(row) or None,
                "title": row.get("title") or "",
                "category": row.get("category") or "",
                "url": row.get("url") or "",
                "text_path": path,
                "text": _read_text(path),
            }
        )
    return docs


def corpus_stats() -> dict[str, Any]:
    """Aggregate stats over the index rows and their resolved corpus text."""
    docs = iter_documents()
    years: dict[str, int] = {}
    with_text = 0
    total_chars = 0
    for doc in docs:
        year = doc["academic_year"] or "unknown"
        years[year] = years.get(year, 0) + 1
        if doc["text"]:
            with_text += 1
            total_chars += len(doc["text"])
    return {
        "total_rows": len(docs),
        "with_text": with_text,
        "missing_text": len(docs) - with_text,
        "total_chars": total_chars,
        "years": years,
    }


async def ensure_cmo_documents_table(conn) -> None:
    """Create the cmo_documents table if it does not exist."""
    await conn.execute(CREATE_TABLE_SQL)


async def load_corpus_into_db(batch_size: int = 50) -> dict[str, int]:
    """Upsert every index row (with its OCR text) into cmo_documents.

    Idempotent: conflicts on cmo_reference update in place.

    Returns:
        Dict with 'inserted', 'failed', and 'missing_text' counts.
    """
    docs = iter_documents()
    inserted = failed = missing_text = 0

    pool = await get_db_pool()
    async with pool.acquire() as conn:
        await ensure_cmo_documents_table(conn)
        for i in range(0, len(docs), batch_size):
            for doc in docs[i : i + batch_size]:
                if not doc["text"]:
                    missing_text += 1
                if not doc["cmo_reference"]:
                    failed += 1
                    continue
                try:
                    await conn.execute(
                        UPSERT_SQL,
                        doc["cmo_reference"],
                        doc["academic_year"],
                        doc["title"],
                        doc["category"],
                        doc["url"],
                        doc["text"],
                        len(doc["text"]),
                    )
                    inserted += 1
                except Exception:
                    logger.exception(
                        "failed to upsert cmo_document %r", doc["cmo_reference"]
                    )
                    failed += 1

    return {"inserted": inserted, "failed": failed, "missing_text": missing_text}


if __name__ == "__main__":
    print(json.dumps(corpus_stats(), indent=1))
