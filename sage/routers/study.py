from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Query

from sage.models.study import CmoDocument, Course, StudyBrief, SyllabusCreate
from sage.services import study

router = APIRouter(prefix="/api", tags=["study"])


@router.get("/programs")
async def list_programs(
    q: str | None = Query(None, max_length=200),
    limit: int = Query(20, ge=1, le=100),
):
    """List/search upstream curriculum-program CMOs for the program picker."""
    return await study.list_programs(q, limit=limit)


@router.get("/search")
async def search_cmo(
    q: str = Query(..., min_length=1, max_length=500),
    year: int | None = None,
    category: str | None = None,
    limit: int = Query(10, ge=1, le=10),
):
    """Search CHED CMOs upstream (proxy through the kurso API)."""
    return await study.search_cmo(q, year=year, category=category, limit=limit)


@router.get("/cmo/{id_or_reference}", response_model=CmoDocument)
async def get_cmo(id_or_reference: str):
    """Fetch one CMO document from upstream by id or CMO reference."""
    return await study.get_cmo(id_or_reference)


@router.get("/cmo/{id_or_reference}/courses")
async def get_cmo_courses(id_or_reference: str, refresh: bool = False):
    """Extract (or return cached) courses from one CMO with provenance."""
    return await study.get_courses(id_or_reference, refresh=refresh)


@router.get("/courses/{course_id}", response_model=Course)
async def get_course(course_id: UUID):
    return await study.get_course(course_id)


@router.get("/courses/{course_id}/topics")
async def get_course_topics(course_id: UUID):
    return await study.get_topics(course_id)


@router.get("/courses/{course_id}/syllabi")
async def get_course_syllabi(course_id: UUID):
    return await study.list_syllabi(course_id)


@router.get("/courses/{course_id}/study-brief", response_model=StudyBrief)
async def get_study_brief(course_id: UUID):
    """Return the cached study brief if still fresh, otherwise rebuild it."""
    return await study.build_study_brief(course_id)


@router.post("/courses/{course_id}/study-brief", response_model=StudyBrief)
async def build_study_brief(course_id: UUID, refresh: bool = False):
    """Build/refresh the overview + references + starter prompt for a course."""
    return await study.build_study_brief(course_id, refresh=refresh)


@router.post("/syllabi", status_code=201)
async def create_syllabus(payload: SyllabusCreate):
    """Register a user-provided syllabus: parse metadata + topics, attach to a course."""
    return await study.register_syllabus(payload)


@router.get("/syllabi/{syllabus_id}")
async def get_syllabus(syllabus_id: UUID):
    return await study.get_syllabus(syllabus_id)
