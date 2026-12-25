"""Tests for sage.services.etl.cmo_corpus.

No real dataset or database is required: a tmp corpus dir and a tmp CSV
index are injected via monkeypatching.
"""

import csv

import pytest

from sage.services.etl import cmo_corpus, load_cmo_dataset

CSV_HEADER = [
    "year",
    "cmo_no",
    "cmo_reference",
    "title",
    "category",
    "url",
]

ROWS = [
    {
        "year": "2000",
        "cmo_no": "1",
        "cmo_reference": "CMO No. 01, Series of 2000",
        "title": "First CMO",
        "category": "curriculum_program",
        "url": "https://example.gov/CMO-No.01-s2000.pdf",
    },
    {
        "year": "2001",
        "cmo_no": "2",
        "cmo_reference": "CMO No. 02, Series of 2001",
        "title": "Second CMO",
        "category": "research_journals",
        "url": "https://example.gov/CMO-No.02-s2001.pdf",
    },
    {
        "year": "2002",
        "cmo_no": "3",
        "cmo_reference": "CMO No. 03, Series of 2002",
        "title": "Missing text CMO",
        "category": "elective",
        "url": "https://example.gov/CMO-No.03-s2002.pdf",
    },
]


@pytest.fixture
def corpus_env(tmp_path, monkeypatch):
    """Point the index and corpus dir at tmp fixtures."""
    corpus_dir = tmp_path / "downloads"
    (corpus_dir / "2000").mkdir(parents=True)
    (corpus_dir / "2001").mkdir(parents=True)
    (corpus_dir / "2000" / "CMO-No.01-s2000.txt").write_text("first corpus text", encoding="utf-8")
    (corpus_dir / "2001" / "CMO-No.02-s2001.txt").write_text(
        "second corpus text!!", encoding="utf-8"
    )
    # 2002 has no .txt file -> missing

    csv_path = tmp_path / "cmo_index.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_HEADER)
        writer.writeheader()
        writer.writerows(ROWS)

    monkeypatch.setattr(cmo_corpus, "CORPUS_DIR", str(corpus_dir))
    monkeypatch.setattr(load_cmo_dataset, "CSV_PATH", str(csv_path))
    monkeypatch.setattr(load_cmo_dataset, "JSONL_PATH", str(tmp_path / "nonexistent.jsonl"))
    return corpus_dir


def test_text_path_for_row_resolves(corpus_env):
    row = ROWS[0]
    expected = str(corpus_env / "2000" / "CMO-No.01-s2000.txt")
    assert cmo_corpus.text_path_for_row(row) == expected


def test_text_path_for_row_missing_returns_none(corpus_env):
    assert cmo_corpus.text_path_for_row(ROWS[2]) is None


def test_text_path_for_row_no_year_or_url(corpus_env):
    assert cmo_corpus.text_path_for_row({"url": "https://x/a.pdf"}) is None
    assert cmo_corpus.text_path_for_row({"year": "2000"}) is None


def test_iter_documents(corpus_env):
    docs = cmo_corpus.iter_documents()
    assert len(docs) == 3
    by_ref = {d["cmo_reference"]: d for d in docs}

    first = by_ref["CMO No. 01, Series of 2000"]
    assert first["academic_year"] == "2000"
    assert first["title"] == "First CMO"
    assert first["category"] == "curriculum_program"
    assert first["text"] == "first corpus text"
    assert first["text_path"].endswith("2000/CMO-No.01-s2000.txt")

    missing = by_ref["CMO No. 03, Series of 2002"]
    assert missing["text"] == ""
    assert missing["text_path"] is None


def test_corpus_stats(corpus_env):
    stats = cmo_corpus.corpus_stats()
    assert stats["total_rows"] == 3
    assert stats["with_text"] == 2
    assert stats["missing_text"] == 1
    assert stats["total_chars"] == len("first corpus text") + len("second corpus text!!")
    assert stats["years"] == {"2000": 1, "2001": 1, "2002": 1}


class _FakeAcquire:
    def __init__(self, conn):
        self._conn = conn

    async def __aenter__(self):
        return self._conn

    async def __aexit__(self, *exc):
        return False


class _FakeConn:
    def __init__(self):
        self.calls = []

    async def execute(self, sql, *args):
        self.calls.append((sql, args))


class _FakePool:
    def __init__(self, conn):
        self._conn = conn

    def acquire(self):
        return _FakeAcquire(self._conn)


async def test_load_corpus_into_db_upserts(corpus_env, monkeypatch):
    conn = _FakeConn()
    pool = _FakePool(conn)

    async def fake_get_db_pool():
        return pool

    monkeypatch.setattr(cmo_corpus, "get_db_pool", fake_get_db_pool)

    result = await cmo_corpus.load_corpus_into_db(batch_size=2)

    assert result == {"inserted": 3, "failed": 0, "missing_text": 1}

    # 1 CREATE TABLE + 3 upserts
    assert len(conn.calls) == 4
    create_sql, _ = conn.calls[0]
    assert "CREATE TABLE IF NOT EXISTS cmo_documents" in create_sql

    upserts = [c for c in conn.calls[1:] if "INSERT INTO cmo_documents" in c[0]]
    assert len(upserts) == 3
    for sql, args in upserts:
        assert "ON CONFLICT (cmo_reference) DO UPDATE" in sql
        # $1..$8 args: cmo_reference, academic_year, title, category, url, text,
        # text_chars, source
        assert len(args) == 8
        assert args[6] == len(args[5])
        assert args[7] == "ched_cmo_corpus"

    by_ref = {args[0]: args for _, args in upserts}
    first = by_ref["CMO No. 01, Series of 2000"]
    assert first[5] == "first corpus text"
    assert first[6] == len("first corpus text")
    missing = by_ref["CMO No. 03, Series of 2002"]
    assert missing[5] == ""
    assert missing[6] == 0


async def test_load_corpus_into_db_counts_failures(corpus_env, monkeypatch):
    class _BoomConn(_FakeConn):
        async def execute(self, sql, *args):
            if "INSERT INTO cmo_documents" in sql:
                raise RuntimeError("db down")
            return await super().execute(sql, *args)

    conn = _BoomConn()
    pool = _FakePool(conn)

    async def fake_get_db_pool():
        return pool

    monkeypatch.setattr(cmo_corpus, "get_db_pool", fake_get_db_pool)

    result = await cmo_corpus.load_corpus_into_db()
    assert result == {"inserted": 0, "failed": 3, "missing_text": 1}
