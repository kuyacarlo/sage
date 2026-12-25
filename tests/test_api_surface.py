from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from sage.models.study import Reference, StudyBrief
from sage.routers import study as study_router
from sage.services import study as study_service
from sage.services.study import NotFoundError
from sage.upstream.cmo import UpstreamError, UpstreamNotFound


def make_app() -> FastAPI:
    app = FastAPI()
    app.include_router(study_router.router)

    @app.exception_handler(NotFoundError)
    async def _not_found(_, exc):  # type: ignore[no-untyped-def]
        from fastapi.responses import JSONResponse

        return JSONResponse(status_code=404, content={"error": str(exc)})

    @app.exception_handler(UpstreamNotFound)
    async def _upstream_not_found(_, exc):  # type: ignore[no-untyped-def]
        from fastapi.responses import JSONResponse

        return JSONResponse(status_code=404, content={"error": str(exc)})

    @app.exception_handler(UpstreamError)
    async def _upstream_error(_, exc):  # type: ignore[no-untyped-def]
        from fastapi.responses import JSONResponse

        return JSONResponse(status_code=502, content={"error": str(exc)})

    return app


def test_search_and_cmo_error_mapping(monkeypatch):
    async def fake_search(query, **kwargs):
        return [{"id": "doc-1", "cmo_reference": "CMO No. 1", "title": query}]

    async def missing_cmo(_):
        raise UpstreamNotFound("no match")

    async def broken_cmo(_):
        raise UpstreamError("upstream down", 500)

    monkeypatch.setattr(study_service, "search_cmo", fake_search)
    monkeypatch.setattr(study_service, "get_cmo", missing_cmo)
    client = TestClient(make_app())

    response = client.get("/api/search", params={"q": "curriculum"})
    assert response.status_code == 200
    assert response.json()[0]["title"] == "curriculum"
    assert client.get("/api/cmo/nope").status_code == 404

    monkeypatch.setattr(study_service, "get_cmo", broken_cmo)
    assert client.get("/api/cmo/boom").status_code == 502


def test_programs_route(monkeypatch):
    async def fake_programs(query=None, limit=20):
        return [
            {
                "id": "doc-1",
                "cmo_reference": "CMO No. 30, Series of 2004",
                "title": "Teacher Education Curriculum",
                "document_url": "https://kurso.test/api/v1/documents/doc-1",
            }
        ]

    monkeypatch.setattr(study_service, "list_programs", fake_programs)
    client = TestClient(make_app())
    response = client.get("/api/programs", params={"q": "education"})
    assert response.status_code == 200
    assert response.json()[0]["cmo_reference"] == "CMO No. 30, Series of 2004"


def test_syllabus_payload_limits():
    import pytest
    from pydantic import ValidationError

    from sage.models.study import SyllabusCreate

    with pytest.raises(ValidationError):
        SyllabusCreate(text="")
    with pytest.raises(ValidationError):
        SyllabusCreate(text="x" * 200_001)
    with pytest.raises(ValidationError):
        SyllabusCreate(text="ok", title="x" * 201)


def test_courses_and_study_brief_routes(monkeypatch):
    course_id = "11111111-1111-1111-1111-111111111111"

    async def fake_courses(id_or_reference, refresh=False):
        return {"cmo_reference": id_or_reference, "courses": [], "extraction": {"cached": True}}

    async def fake_brief(course_id, refresh=False):
        return StudyBrief(
            course_id=course_id,
            overview="overview",
            references=[Reference(label="CMO", url="https://kurso.test/doc")],
            starter_prompt="start",
            source_hash="abc",
        )

    monkeypatch.setattr(study_service, "get_courses", fake_courses)
    monkeypatch.setattr(study_service, "build_study_brief", fake_brief)
    client = TestClient(make_app())

    response = client.get("/api/cmo/CMO%20No.%2030/courses")
    assert response.status_code == 200
    assert response.json()["extraction"]["cached"] is True

    brief = client.post(f"/api/courses/{course_id}/study-brief")
    assert brief.status_code == 200
    body = brief.json()
    assert body["overview"] == "overview"
    assert body["references"][0]["label"] == "CMO"
    assert body["course_id"] == course_id
