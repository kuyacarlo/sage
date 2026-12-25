"""Tests for cmo_documents storage/read services, HTTP mirrors and MCP tools.

No real database or network: a fake asyncpg-like pool is injected by
monkeypatching sage.services.cmo_documents.get_db_pool.
"""

import httpx
import pytest
from fastapi import FastAPI

from sage.routers import commons
from sage.services import cmo_documents
from sage.services.ingest import cmo_sources
from sage.services.mcp_tools import server as mcp_server


class _Acquire:
    def __init__(self, conn):
        self._conn = conn

    async def __aenter__(self):
        return self._conn

    async def __aexit__(self, *exc):
        return False


class FakeConn:
    def __init__(self):
        self.docs: dict[str, dict] = {}
        self.calls: list[tuple[str, tuple]] = []
        self.search_results: list[dict] = []

    async def execute(self, sql, *args):
        self.calls.append((sql, args))
        if "CREATE TABLE" in sql:
            return
        if "INSERT INTO cmo_documents" in sql:
            ref, year, title, category, url, text, text_chars, source = args
            self.docs[ref] = {
                "cmo_reference": ref,
                "academic_year": year,
                "title": title,
                "category": category,
                "url": url,
                "text": text,
                "text_chars": text_chars,
                "source": source,
                "created_at": None,
                "updated_at": None,
            }

    async def fetchrow(self, sql, value):
        self.calls.append((sql, (value,)))
        if "WHERE url = $1" in sql:
            doc = next((d for d in self.docs.values() if d.get("url") == value), None)
        else:
            doc = self.docs.get(value)
        return dict(doc) if doc is not None else None

    async def fetch(self, sql, *args):
        self.calls.append((sql, args))
        return [dict(row) for row in self.search_results]


class FakePool:
    def __init__(self, conn):
        self.conn = conn

    def acquire(self):
        return _Acquire(self.conn)


@pytest.fixture
def fake_db(monkeypatch):
    conn = FakeConn()
    pool = FakePool(conn)

    async def fake_get_db_pool():
        return pool

    monkeypatch.setattr(cmo_documents, "get_db_pool", fake_get_db_pool)
    return conn


async def _seed(
    conn,
    *,
    cmo_reference: str = "CMO No. 16, series of 2025",
    academic_year: str | None = "2025",
    title: str = "Curriculum Standards",
    category: str = "curriculum_program",
    url: str = "https://example.gov/CMO-16-Series-2025.pdf",
    text: str = "curriculum body text",
    source: str = "ched_cmo_pdf",
    force: bool = False,
) -> str:
    return await cmo_documents.upsert_document(
        conn,
        cmo_reference=cmo_reference,
        academic_year=academic_year,
        title=title,
        category=category,
        url=url,
        text=text,
        source=source,
        force=force,
    )


async def _upsert_listing(conn, *, text: str, source: str, force: bool = False) -> str:
    return await cmo_documents.upsert_document(
        conn,
        cmo_reference="CMO No. 1, series of 2025",
        academic_year="2025",
        title="Scholarships",
        category="scholarship_student_services",
        url="https://example.gov/CMO-No.01-s2025.pdf",
        text=text,
        source=source,
        force=force,
    )


async def test_upsert_document_insert_skip_and_force(fake_db):
    conn = fake_db
    assert await _upsert_listing(conn, text="hello", source="ched_cmo_listing") == "inserted"
    stored = conn.docs["CMO No. 1, series of 2025"]
    assert stored["text"] == "hello"
    assert stored["text_chars"] == 5
    assert stored["source"] == "ched_cmo_listing"

    assert await _upsert_listing(conn, text="new text", source="ched_cmo_pdf") == "skipped"
    stored = conn.docs["CMO No. 1, series of 2025"]
    assert stored["text"] == "hello"
    assert stored["source"] == "ched_cmo_listing"

    assert (
        await _upsert_listing(conn, text="new text", source="ched_cmo_pdf", force=True) == "updated"
    )
    stored = conn.docs["CMO No. 1, series of 2025"]
    assert stored["text"] == "new text"
    assert stored["text_chars"] == 8
    assert stored["source"] == "ched_cmo_pdf"


async def test_upsert_document_fills_empty_text_without_force(fake_db):
    conn = fake_db
    assert await _seed(conn, text="") == "inserted"
    assert await _seed(conn, text="filled text") == "updated"
    assert conn.docs["CMO No. 16, series of 2025"]["text"] == "filled text"


async def test_upsert_document_matches_existing_corpus_row_by_url(fake_db):
    conn = fake_db
    corpus_ref = "CMO No. 16, Series of 2025"
    assert (
        await _seed(
            conn,
            cmo_reference=corpus_ref,
            text="corpus text",
            source="ched_cmo_corpus",
        )
        == "inserted"
    )

    outcome = await cmo_documents.upsert_document(
        conn,
        cmo_reference="CMO No. 16, series of 2025",
        academic_year="2025",
        title="Different title",
        category="curriculum_program",
        url="https://example.gov/CMO-16-Series-2025.pdf",
        text="reingested text",
        source="ched_cmo_listing",
    )
    assert outcome == "skipped"
    assert list(conn.docs) == [corpus_ref]
    assert conn.docs[corpus_ref]["text"] == "corpus text"

    forced = await cmo_documents.upsert_document(
        conn,
        cmo_reference="CMO No. 16, series of 2025",
        academic_year="2025",
        title="Updated title",
        category="curriculum_program",
        url="https://example.gov/CMO-16-Series-2025.pdf",
        text="reingested text",
        source="ched_cmo_listing",
        force=True,
    )
    assert forced == "updated"
    assert list(conn.docs) == [corpus_ref]
    assert conn.docs[corpus_ref]["text"] == "reingested text"
    assert conn.docs[corpus_ref]["source"] == "ched_cmo_listing"


async def test_search_cmo_returns_snippet_and_applies_filters(fake_db):
    conn = fake_db
    conn.search_results = [
        {
            "cmo_reference": "CMO No. 16, series of 2025",
            "academic_year": "2025",
            "title": "Curriculum Standards",
            "category": "curriculum_program",
            "url": "https://example.gov/CMO-16-Series-2025.pdf",
            "text_chars": 1000,
            "source": "ched_cmo_pdf",
            "snippet": "curriculum snippet text",
        }
    ]

    rows = await cmo_documents.search_cmo(
        "curriculum",
        year_min=2020,
        year_max=2025,
        category="curriculum_program",
        limit=5,
    )

    assert rows == conn.search_results
    sql, args = conn.calls[-1]
    assert "ILIKE" in sql
    assert "left(coalesce(text, ''), 400) AS snippet" in sql
    assert "ORDER BY academic_year DESC" in sql
    assert list(args) == ["%curriculum%", "2020", "2025", "curriculum_program", 5]


async def test_search_cmo_ignores_invalid_years_and_clamps_limit(fake_db):
    conn = fake_db
    await cmo_documents.search_cmo("x", year_min=99, year_max=99999, limit=500)
    sql, args = conn.calls[-1]
    assert list(args) == ["%x%", 100]
    assert "academic_year >=" not in sql
    assert "academic_year <=" not in sql
    assert "category =" not in sql


async def test_get_cmo_pagination_and_clamps(fake_db):
    conn = fake_db
    await _seed(conn, text="abcdefghij")
    ref = "CMO No. 16, series of 2025"

    full = await cmo_documents.get_cmo(ref)
    assert full is not None
    assert full["text"] == "abcdefghij"
    assert full["text_chars"] == 10
    assert full["offset"] == 0
    assert full["limit_chars"] == 20000
    assert full["has_more"] is False
    assert full["source"] == "ched_cmo_pdf"

    page = await cmo_documents.get_cmo(ref, offset=3, limit_chars=4)
    assert page is not None
    assert page["text"] == "defg"
    assert page["has_more"] is True
    assert page["offset"] == 3
    assert page["limit_chars"] == 4

    tail = await cmo_documents.get_cmo(ref, offset=8, limit_chars=10)
    assert tail is not None
    assert tail["text"] == "ij"
    assert tail["has_more"] is False

    past_end = await cmo_documents.get_cmo(ref, offset=50, limit_chars=10)
    assert past_end is not None
    assert past_end["text"] == ""
    assert past_end["has_more"] is False

    clamped = await cmo_documents.get_cmo(ref, offset=-5, limit_chars=0)
    assert clamped is not None
    assert clamped["offset"] == 0
    assert clamped["limit_chars"] == 1
    assert clamped["text"] == "a"
    assert clamped["has_more"] is True

    huge = await cmo_documents.get_cmo(ref, limit_chars=999999)
    assert huge is not None
    assert huge["limit_chars"] == 200000


async def test_get_cmo_and_text_not_found(fake_db):
    assert await cmo_documents.get_cmo("missing") is None
    assert await cmo_documents.get_cmo_text("missing") is None

    await _seed(fake_db, text="full text body")
    assert await cmo_documents.get_cmo_text("CMO No. 16, series of 2025") == "full text body"


@pytest.fixture
def app_client(fake_db):
    app = FastAPI()
    app.include_router(commons.router)
    return app


async def test_http_search_documents(fake_db, app_client):
    fake_db.search_results = [
        {
            "cmo_reference": "CMO No. 16, series of 2025",
            "academic_year": "2025",
            "title": "Curriculum Standards",
            "category": "curriculum_program",
            "url": "https://example.gov/CMO-16-Series-2025.pdf",
            "text_chars": 1200,
            "source": "ched_cmo_pdf",
            "snippet": "curriculum snippet",
        }
    ]
    transport = httpx.ASGITransport(app=app_client)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get(
            "/commons/documents/search",
            params={"q": "curriculum", "year_min": 2020, "limit": 5},
        )
    assert response.status_code == 200
    body = response.json()
    assert body[0]["cmo_reference"] == "CMO No. 16, series of 2025"
    assert body[0]["snippet"] == "curriculum snippet"
    sql, args = fake_db.calls[-1]
    assert list(args) == ["%curriculum%", "2020", 5]


async def test_http_search_requires_query(app_client):
    transport = httpx.ASGITransport(app=app_client)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/commons/documents/search")
    assert response.status_code == 422


async def test_http_get_document_pagination_and_404(fake_db, app_client):
    await _seed(fake_db, text="0123456789")
    ref = "CMO No. 16, series of 2025"
    transport = httpx.ASGITransport(app=app_client)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get(
            f"/commons/documents/{ref}",
            params={"offset": 2, "limit_chars": 4},
        )
        missing = await client.get("/commons/documents/CMO No. 999, series of 2025")
    assert response.status_code == 200
    body = response.json()
    assert body["text"] == "2345"
    assert body["has_more"] is True
    assert body["text_chars"] == 10
    assert missing.status_code == 404


async def test_mcp_search_get_and_resource(fake_db):
    await _seed(fake_db, cmo_reference="CMO No. 2, series of 2025", text="research text")
    fake_db.search_results = [
        {
            "cmo_reference": "CMO No. 2, series of 2025",
            "academic_year": "2025",
            "title": "Curriculum Standards",
            "category": "curriculum_program",
            "url": "https://example.gov/CMO-16-Series-2025.pdf",
            "text_chars": 13,
            "source": "ched_cmo_pdf",
            "snippet": "research text",
        }
    ]

    results = await mcp_server.search_cmo("research")
    assert results == fake_db.search_results

    document = await mcp_server.get_cmo("CMO No. 2, series of 2025")
    assert document["text"] == "research text"
    with pytest.raises(ValueError):
        await mcp_server.get_cmo("missing")

    assert await mcp_server.read_cmo_document("CMO No. 2, series of 2025") == "research text"
    with pytest.raises(ValueError):
        await mcp_server.read_cmo_document("missing")


async def test_mcp_ingest_source_forwards(monkeypatch):
    calls = []

    async def fake_ingest(url, force=False):
        calls.append((url, force))
        return {"status": "ingested"}

    monkeypatch.setattr(cmo_sources, "ingest_source", fake_ingest)
    result = await mcp_server.ingest_source("https://example.gov/CMO-No.01-s2000.pdf", force=True)
    assert result == {"status": "ingested"}
    assert calls == [("https://example.gov/CMO-No.01-s2000.pdf", True)]
