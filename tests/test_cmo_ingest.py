"""Ingest orchestration and /sources router tests.

Uses httpx.MockTransport, an in-test PDF built with PyMuPDF and a fake
asyncpg-like pool. No network, no database.
"""

import httpx
import pytest
from fastapi import FastAPI

from sage.routers import sources as sources_router
from sage.services import cmo_documents
from sage.services.ingest import cmo_sources
from sage.services.ingest.cmo_sources import (
    PreparedSource,
    SourceEntry,
    SourceKind,
    parse_listing_html,
)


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

    monkeypatch.setattr(cmo_sources, "get_db_pool", fake_get_db_pool)
    return conn


def make_pdf(lines: list[str]) -> bytes:
    import fitz

    document = fitz.open()
    page = document.new_page()
    y = 72
    for line in lines:
        page.insert_text((72, y), line)
        y += 20
    data = document.tobytes()
    document.close()
    return data


PDF_URL = "https://legacy.ched.gov.ph/wp-content/uploads/2025/CMO-16-Series-2025.pdf"
PDF_REF = "CMO No. 16, series of 2025"
LISTING_URL = "https://legacy.ched.gov.ph/2025-ched-memorandum-orders/"

TWO_ENTRY_LISTING = """
<html><body>
<a href="/wp-content/uploads/2025/CMO-No.01-s2025.pdf">CMO No. 01, series of 2025 - Scholarships for Students</a>
<a href="/wp-content/uploads/2025/CMO-No.02-s2025.pdf">CMO No. 02, series of 2025 - Research Journal Policy</a>
</body></html>
"""


async def test_ingest_single_pdf_url(fake_db):
    conn = fake_db
    pdf = make_pdf(["CHED Memorandum Order text", "Guidelines for curriculum"])
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(str(request.url))
        return httpx.Response(200, content=pdf)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        summary = await cmo_sources.ingest_source(PDF_URL, client=client)

    assert requests == [PDF_URL]
    assert summary["status"] == "ingested"
    assert summary["source_type"] == "pdf"
    assert summary["discovered"] == 1
    assert summary["inserted"] == 1
    assert summary["updated"] == 0
    assert summary["skipped"] == 0
    assert summary["failed"] == 0
    assert summary["failures"] == []

    document = summary["document"]
    assert document["cmo_reference"] == PDF_REF
    assert document["academic_year"] == "2025"
    assert document["source"] == "ched_cmo_pdf"
    assert document["status"] == "inserted"
    assert document["text_chars"] > 0

    stored = conn.docs[PDF_REF]
    assert "CHED Memorandum Order text" in stored["text"]
    assert stored["source"] == "ched_cmo_pdf"
    assert stored["text_chars"] == len(stored["text"])
    assert document["text_chars"] == stored["text_chars"]


async def test_pdf_rerun_skips_without_refetching(fake_db):
    conn = fake_db
    pdf = make_pdf(["CHED Memorandum Order text"])
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(str(request.url))
        return httpx.Response(200, content=pdf)

    prepared = PreparedSource(
        kind=SourceKind.pdf,
        entries=[cmo_sources.parse_pdf_url(PDF_URL)],
        pdf_bytes=pdf,
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        first = await cmo_sources.ingest_prepared(prepared, client=client)
        second = await cmo_sources.ingest_prepared(prepared, client=client)
        forced = await cmo_sources.ingest_prepared(prepared, force=True, client=client)

    assert requests == []
    assert first["status"] == "ingested"
    assert first["inserted"] == 1
    assert second["status"] == "skipped"
    assert second["skipped"] == 1
    assert second["inserted"] == 0
    assert second["document"]["status"] == "skipped"
    assert second["document"]["source"] == "ched_cmo_pdf"
    assert forced["updated"] == 1
    assert forced["status"] == "ingested"
    assert forced["document"]["status"] == "updated"
    assert "CHED Memorandum Order text" in conn.docs[PDF_REF]["text"]


async def test_force_overwrites_existing_text(fake_db):
    conn = fake_db
    await cmo_documents.upsert_document(
        conn,
        cmo_reference=PDF_REF,
        academic_year="2025",
        title="Old title",
        category="curriculum_program",
        url=PDF_URL,
        text="old extracted text",
        source="ched_cmo_corpus",
    )
    pdf = make_pdf(["Fresh PDF text body"])

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=pdf)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        skipped = await cmo_sources.ingest_source(PDF_URL, client=client)
        assert skipped["status"] == "skipped"
        assert skipped["skipped"] == 1
        assert skipped["document"]["status"] == "skipped"
        assert skipped["document"]["source"] == "ched_cmo_corpus"
        assert conn.docs[PDF_REF]["text"] == "old extracted text"
        forced = await cmo_sources.ingest_source(PDF_URL, force=True, client=client)

    assert forced["status"] == "ingested"
    assert forced["updated"] == 1
    assert forced["document"]["status"] == "updated"
    assert forced["document"]["source"] == "ched_cmo_pdf"
    assert "Fresh PDF text body" in conn.docs[PDF_REF]["text"]


async def test_listing_ingest_skips_existing_before_download(fake_db):
    conn = fake_db
    await cmo_documents.upsert_document(
        conn,
        cmo_reference="CMO No. 1, series of 2025",
        academic_year="2025",
        title="Scholarships for Students",
        category="scholarship_student_services",
        url=f"{LISTING_URL}CMO-No.01-s2025.pdf",
        text="existing text",
        source="ched_cmo_corpus",
    )
    pdf = make_pdf(["Research journal policy text"])
    fetched = []

    def handler(request: httpx.Request) -> httpx.Response:
        fetched.append(str(request.url))
        if str(request.url) == LISTING_URL:
            return httpx.Response(200, text=TWO_ENTRY_LISTING)
        return httpx.Response(200, content=pdf)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        first = await cmo_sources.ingest_source(LISTING_URL, client=client)
        assert fetched == [
            LISTING_URL,
            "https://legacy.ched.gov.ph/wp-content/uploads/2025/CMO-No.02-s2025.pdf",
        ]
        assert first["source_type"] == "listing"
        assert first["discovered"] == 2
        assert first["skipped"] == 1
        assert first["inserted"] == 1
        assert first["failed"] == 0
        assert first["status"] == "ingested"
        assert conn.docs["CMO No. 1, series of 2025"]["text"] == "existing text"
        assert "Research journal policy text" in conn.docs["CMO No. 2, series of 2025"]["text"]
        assert conn.docs["CMO No. 2, series of 2025"]["source"] == "ched_cmo_listing"

        fetched.clear()
        second = await cmo_sources.ingest_source(LISTING_URL, client=client)

    assert fetched == [LISTING_URL]
    assert second["status"] == "skipped"
    assert second["skipped"] == 2
    assert second["inserted"] == 0
    assert second["updated"] == 0


async def test_ingest_matches_existing_corpus_row_by_url_without_duplicate(fake_db):
    conn = fake_db
    corpus_ref = "CMO No. 16, Series of 2025"
    await cmo_documents.upsert_document(
        conn,
        cmo_reference=corpus_ref,
        academic_year="2025",
        title="Corpus title",
        category="curriculum_program",
        url=PDF_URL,
        text="corpus body text",
        source="ched_cmo_corpus",
    )
    pdf = make_pdf(["Fresh PDF text"])

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=pdf)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        skipped = await cmo_sources.ingest_source(PDF_URL, client=client)

    assert skipped["status"] == "skipped"
    assert skipped["document"]["cmo_reference"] == corpus_ref
    assert skipped["document"]["title"] == "Corpus title"
    assert list(conn.docs) == [corpus_ref]
    assert conn.docs[corpus_ref]["text"] == "corpus body text"

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        forced = await cmo_sources.ingest_source(PDF_URL, force=True, client=client)

    assert forced["status"] == "ingested"
    assert forced["updated"] == 1
    assert forced["document"]["cmo_reference"] == corpus_ref
    assert list(conn.docs) == [corpus_ref]
    assert "Fresh PDF text" in conn.docs[corpus_ref]["text"]
    assert conn.docs[corpus_ref]["source"] == "ched_cmo_pdf"


async def test_listing_ingest_matches_existing_corpus_ref_by_url(fake_db):
    conn = fake_db
    corpus_ref = "CMO No. 01, Series of 2025"
    url = "https://legacy.ched.gov.ph/wp-content/uploads/2025/CMO-No.01-s2025.pdf"
    await cmo_documents.upsert_document(
        conn,
        cmo_reference=corpus_ref,
        academic_year="2025",
        title="Existing Corpus Title",
        category="scholarship_student_services",
        url=url,
        text="existing corpus text",
        source="ched_cmo_corpus",
    )
    pdf = make_pdf(["Research journal policy text"])
    fetched = []

    def handler(request: httpx.Request) -> httpx.Response:
        fetched.append(str(request.url))
        if str(request.url) == LISTING_URL:
            return httpx.Response(200, text=TWO_ENTRY_LISTING)
        return httpx.Response(200, content=pdf)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        summary = await cmo_sources.ingest_source(LISTING_URL, client=client)

    assert summary["status"] == "ingested"
    assert summary["discovered"] == 2
    assert summary["skipped"] == 1
    assert summary["inserted"] == 1
    assert fetched == [
        LISTING_URL,
        "https://legacy.ched.gov.ph/wp-content/uploads/2025/CMO-No.02-s2025.pdf",
    ]
    assert set(conn.docs) == {corpus_ref, "CMO No. 2, series of 2025"}
    assert conn.docs[corpus_ref]["text"] == "existing corpus text"


async def test_listing_records_per_document_failures(fake_db):
    conn = fake_db
    html = """
    <a href="/uploads/CMO-No.01-s2025.pdf">CMO No. 01, series of 2025 - Scholarships for Students</a>
    <a href="/uploads/CMO-No.02-s2025.pdf">CMO No. 02, series of 2025 - Research Journal Policy</a>
    <a href="/uploads/CMO-No.03-s2025.pdf">CMO No. 03, series of 2025 - Curriculum Program Standards</a>
    """
    pdf = make_pdf(["Valid document text"])

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == LISTING_URL:
            return httpx.Response(200, text=html)
        if url.endswith("CMO-No.01-s2025.pdf"):
            return httpx.Response(200, content=pdf)
        if url.endswith("CMO-No.02-s2025.pdf"):
            return httpx.Response(500, text="server error")
        return httpx.Response(200, content=b"not a pdf file")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        summary = await cmo_sources.ingest_source(LISTING_URL, client=client)

    assert summary["status"] == "partial"
    assert summary["discovered"] == 3
    assert summary["inserted"] == 1
    assert summary["failed"] == 2
    failure_refs = {failure["cmo_reference"] for failure in summary["failures"]}
    assert failure_refs == {"CMO No. 2, series of 2025", "CMO No. 3, series of 2025"}
    for failure in summary["failures"]:
        assert failure["url"].startswith("https://legacy.ched.gov.ph/uploads/")
        assert failure["error"]
    assert "CMO No. 1, series of 2025" in conn.docs
    assert "CMO No. 2, series of 2025" not in conn.docs
    assert "CMO No. 3, series of 2025" not in conn.docs


async def test_all_documents_failed_status(fake_db):
    pdf_bytes = b"not a pdf file"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=pdf_bytes)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        summary = await cmo_sources.ingest_source(PDF_URL, client=client)

    assert summary["status"] == "failed"
    assert summary["discovered"] == 1
    assert summary["failed"] == 1
    assert summary["failures"][0]["cmo_reference"] == PDF_REF
    assert summary["document"]["status"] == "failed"


async def test_prepare_source_listing_applies_page_year(fake_db):
    html = """
    <a href="/uploads/CMO-No.01-s2025.pdf">CMO No. 01, series of 2025 - Scholarships for Students</a>
    <a href="/uploads/CMO-No.02-s2024.pdf">CMO No. 02, series of 2024 - Old Policy</a>
    """
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(str(request.url))
        return httpx.Response(200, text=html)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        prepared = await cmo_sources.prepare_source(LISTING_URL, client=client)

    assert requests == [LISTING_URL]
    assert prepared.kind is SourceKind.listing
    assert [entry.cmo_reference for entry in prepared.entries] == ["CMO No. 1, series of 2025"]
    assert prepared.pdf_bytes is None


async def test_prepare_source_index_csv(fake_db):
    csv_text = (
        "year,cmo_no,cmo_reference,title,category,url\n"
        '2000,1,"CMO No. 01, Series of 2000",First CMO,administrative_governance,'
        "https://example.gov/CMO-No.01-s2000.pdf\n"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=csv_text)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        prepared = await cmo_sources.prepare_source(
            "https://example.gov/cmo_index.csv", client=client
        )

    assert prepared.kind is SourceKind.index_csv
    assert len(prepared.entries) == 1
    assert prepared.entries[0].cmo_reference == "CMO No. 01, Series of 2000"


async def test_parse_listing_html_shared_fixture(fake_db):
    entries = parse_listing_html(TWO_ENTRY_LISTING, LISTING_URL, page_year="2025")
    assert [entry.cmo_reference for entry in entries] == [
        "CMO No. 1, series of 2025",
        "CMO No. 2, series of 2025",
    ]


@pytest.fixture
def sources_app():
    app = FastAPI()
    app.include_router(sources_router.router)
    return app


async def test_post_sources_invalid_url_returns_400(sources_app):
    transport = httpx.ASGITransport(app=sources_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/sources", json={"url": "ftp://example.gov/a.pdf"})
    assert response.status_code == 400


async def test_post_sources_network_error_returns_502(sources_app, monkeypatch):
    async def boom(url, client=None):
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(sources_router, "prepare_source", boom)
    transport = httpx.ASGITransport(app=sources_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post(
            "/sources", json={"url": "https://example.gov/CMO-No.01-s2025.pdf"}
        )
    assert response.status_code == 502


async def test_post_sources_pdf_returns_summary(sources_app, monkeypatch):
    entry = SourceEntry(
        cmo_reference=PDF_REF,
        academic_year="2025",
        title="CMO 16 Series 2025",
        category="administrative_governance",
        url=PDF_URL,
    )
    calls = []

    async def fake_prepare(url):
        assert url == PDF_URL
        return PreparedSource(kind=SourceKind.pdf, entries=[entry], pdf_bytes=b"pdf")

    async def fake_ingest(prepared, force=False, client=None):
        calls.append((prepared, force))
        return {
            "status": "ingested",
            "source_type": "pdf",
            "discovered": 1,
            "inserted": 1,
            "document": {"cmo_reference": PDF_REF, "status": "inserted"},
        }

    monkeypatch.setattr(sources_router, "prepare_source", fake_prepare)
    monkeypatch.setattr(sources_router, "ingest_prepared", fake_ingest)
    transport = httpx.ASGITransport(app=sources_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/sources", json={"url": PDF_URL, "force": True})
    assert response.status_code == 200
    assert response.json()["status"] == "ingested"
    assert response.json()["document"]["cmo_reference"] == PDF_REF
    assert len(calls) == 1
    assert calls[0][0].kind is SourceKind.pdf
    assert calls[0][1] is True


async def test_post_sources_listing_schedules_background_ingest(sources_app, monkeypatch):
    entries = [
        SourceEntry(
            cmo_reference="CMO No. 1, series of 2025",
            academic_year="2025",
            title="Scholarships for Students",
            category="scholarship_student_services",
            url="https://legacy.ched.gov.ph/uploads/CMO-No.01-s2025.pdf",
        ),
        SourceEntry(
            cmo_reference="CMO No. 2, series of 2025",
            academic_year="2025",
            title="Research Journal Policy",
            category="research_journals",
            url="https://legacy.ched.gov.ph/uploads/CMO-No.02-s2025.pdf",
        ),
    ]
    calls = []

    async def fake_prepare(url):
        return PreparedSource(kind=SourceKind.listing, entries=entries)

    async def fake_ingest(prepared, force=False, client=None):
        calls.append((prepared.kind, len(prepared.entries), force))
        return {"status": "ingested"}

    monkeypatch.setattr(sources_router, "prepare_source", fake_prepare)
    monkeypatch.setattr(sources_router, "ingest_prepared", fake_ingest)
    transport = httpx.ASGITransport(app=sources_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/sources", json={"url": LISTING_URL})
    assert response.status_code == 200
    assert response.json() == {
        "status": "ingestion_started",
        "source_type": "listing",
        "discovered": 2,
    }
    assert calls == [(SourceKind.listing, 2, False)]


async def test_post_sources_background_failure_is_logged_not_raised(sources_app, monkeypatch):
    entry = SourceEntry(
        cmo_reference="CMO No. 1, series of 2025",
        academic_year="2025",
        title="Scholarships for Students",
        category="scholarship_student_services",
        url="https://legacy.ched.gov.ph/uploads/CMO-No.01-s2025.pdf",
    )

    async def fake_prepare(url):
        return PreparedSource(kind=SourceKind.listing, entries=[entry])

    async def failing_ingest(prepared, force=False, client=None):
        raise RuntimeError("db down")

    monkeypatch.setattr(sources_router, "prepare_source", fake_prepare)
    monkeypatch.setattr(sources_router, "ingest_prepared", failing_ingest)
    transport = httpx.ASGITransport(app=sources_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/sources", json={"url": LISTING_URL})
    assert response.status_code == 200
    assert response.json()["status"] == "ingestion_started"
