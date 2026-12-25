from __future__ import annotations

import uuid
from typing import cast

from sage.models.study import CmoDocument, ExtractedCourse
from sage.services import study
from sage.upstream.cmo import CmoClient, UpstreamError


class FailingClient:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return None

    async def resolve(self, _value):
        raise UpstreamError("upstream down", 500)

    async def search(self, *args, **kwargs):
        raise UpstreamError("upstream down", 500)

    async def list_documents(self, *args, **kwargs):
        raise UpstreamError("upstream down", 500)


async def test_programs_fall_back_to_cache(monkeypatch):
    async def cached(_query, _limit):
        return [
            {
                "id": "doc-74",
                "cmo_reference": "CMO No. 74, Series of 2017",
                "year": 2017,
                "title": "Policies, Standards and Guidelines for the Bachelor of Elementary Education (BEEd) Program",
                "document_url": "https://kurso.test/api/v1/documents/doc-74",
            },
            {
                "id": "doc-21",
                "cmo_reference": "CMO No. 21, Series of 2025",
                "year": 2025,
                "title": "Amendment to CHED Memorandum Order No. 15, Series of 2019 on Policies, Standards, and Guidelines for Graduate Programs",
                "document_url": "https://kurso.test/api/v1/documents/doc-21",
            },
        ]

    monkeypatch.setattr(study.store, "list_cached_programs", cached)
    out = await study.list_programs("Elementary", limit=5, client=cast(CmoClient, FailingClient()))
    assert len(out) == 1
    assert out[0]["cmo_reference"] == "CMO No. 74, Series of 2017"
    assert out[0]["title"] == "Bachelor of Elementary Education (BEEd)"


async def test_search_falls_back_to_cache(monkeypatch):
    async def cached(_query, *, year=None, category=None, limit=10):
        return [
            {"id": "doc-1", "cmo_reference": "CMO No. 30, Series of 2004", "title": "Teacher Ed"}
        ]

    monkeypatch.setattr(study.store, "search_cached_documents", cached)
    out = await study.search_cmo("teacher", client=cast(CmoClient, FailingClient()))
    assert out[0]["title"] == "Teacher Ed"


async def test_get_cmo_falls_back_to_cached_document(monkeypatch):
    cached = CmoDocument(
        id="doc-74",
        cmo_reference="CMO No. 74, Series of 2017",
        title="BEEd",
        markdown="# Cached body",
    )

    async def fake_cached(_value):
        return cached

    monkeypatch.setattr(study.store, "get_cached_document", fake_cached)
    out = await study.get_cmo("CMO No. 74, Series of 2017", client=cast(CmoClient, FailingClient()))
    assert out.markdown == "# Cached body"


async def test_get_courses_extracts_from_cached_document(monkeypatch):
    cached = CmoDocument(
        id="doc-74",
        cmo_reference="CMO No. 74, Series of 2017",
        title="BEEd",
        markdown=(
            "# CMO No. 74, Series of 2017 — BEEd\n\n"
            "| Course Code | Course Title | Units |\n"
            "| --- | --- | --- |\n"
            "| EDUC 101 | Assessment in Learning 1 | 3 |\n"
        ),
    )
    run_id = uuid.uuid4()

    async def fake_cached(_value):
        return cached

    async def no_existing(_ref):
        return []

    async def save(**kwargs):
        assert kwargs["cmo_reference"] == "CMO No. 74, Series of 2017"
        assert kwargs["courses"][0].course_title == "Assessment in Learning 1"
        return [], run_id

    monkeypatch.setattr(study.store, "get_cached_document", fake_cached)
    monkeypatch.setattr(study.store, "list_courses_for_cmo", no_existing)
    monkeypatch.setattr(study.store, "save_cmo_courses", save)
    out = await study.get_courses(
        "CMO No. 74, Series of 2017", client=cast(CmoClient, FailingClient())
    )
    assert out["cmo_reference"] == "CMO No. 74, Series of 2017"
    assert out["extraction"]["run_id"] == str(run_id)
    assert ExtractedCourse(course_title="Assessment in Learning 1")
