from __future__ import annotations

from typing import Any
from uuid import UUID

from fastmcp import FastMCP
from pydantic import BaseModel

from sage.models.study import SyllabusCreate
from sage.services import study
from sage.upstream.cmo import CmoClient

mcp = FastMCP("SAGE")


def _dump(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, list):
        return [_dump(item) for item in value]
    if isinstance(value, dict):
        return {key: _dump(item) for key, item in value.items()}
    return value


@mcp.resource("cmo://{id_or_reference}")
async def read_cmo(id_or_reference: str) -> str:
    """Full markdown text of one CHED CMO (fetched from upstream kurso)."""
    document = await study.get_cmo(id_or_reference)
    if document.markdown:
        return document.markdown
    async with CmoClient() as client:
        return await client.get_fulltext(document.id)


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True})
async def search_programs(query: str | None = None, limit: int = 20) -> list[dict]:
    """Search CHED curriculum-program CMOs for the program picker."""
    return await study.list_programs(query, limit=limit)


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True})
async def search_cmo(
    query: str,
    year: int | None = None,
    category: str | None = None,
    limit: int = 10,
) -> list[dict]:
    """Search CHED CMO documents via upstream kurso."""
    return await study.search_cmo(query, year=year, category=category, limit=limit)


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True})
async def get_cmo(id_or_reference: str) -> dict:
    """Fetch one CHED CMO document by upstream id or CMO reference."""
    return _dump(await study.get_cmo(id_or_reference))


@mcp.tool(annotations={"destructiveHint": False, "idempotentHint": True})
async def get_courses(id_or_reference: str, refresh: bool = False) -> dict:
    """Extract (or return cached) courses from one CMO with provenance."""
    return await study.get_courses(id_or_reference, refresh=refresh)


@mcp.tool(annotations={"readOnlyHint": True})
async def get_course(course_id: str) -> dict:
    """Fetch one stored course by id."""
    return _dump(await study.get_course(course_id))


@mcp.tool(annotations={"readOnlyHint": True})
async def get_topics(course_id: str) -> dict:
    """List study topics for a course (syllabus-derived preferred)."""
    return await study.get_topics(course_id)


@mcp.tool(annotations={"destructiveHint": False})
async def upload_syllabus(
    text: str,
    title: str | None = None,
    course_hint: str | None = None,
    course_id: str | None = None,
    source_filename: str | None = None,
) -> dict:
    """Register a user-provided class syllabus; parses metadata + topics and attaches it to a course."""
    payload = SyllabusCreate(
        text=text,
        title=title,
        course_hint=course_hint,
        course_id=UUID(course_id) if course_id else None,
        source_filename=source_filename,
    )
    return await study.register_syllabus(payload)


@mcp.tool(annotations={"readOnlyHint": True})
async def get_syllabus(syllabus_id: str) -> dict:
    """Fetch a stored syllabus with its course and parsed topics."""
    return await study.get_syllabus(syllabus_id)


@mcp.tool(annotations={"destructiveHint": False, "idempotentHint": True})
async def get_study_brief(course_id: str, refresh: bool = False) -> dict:
    """Get (or rebuild) the study brief: overview + upstream references + starter prompt."""
    return _dump(await study.build_study_brief(course_id, refresh=refresh))
