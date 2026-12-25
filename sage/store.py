from __future__ import annotations

import hashlib
import json
from typing import Any
from uuid import UUID

import asyncpg

from sage.database import get_db_pool
from sage.models.study import (
    Course,
    ExtractedCourse,
    ExtractedTopic,
    Reference,
    StudyBrief,
    Syllabus,
    Topic,
)

_COURSE_COLUMNS = (
    "id, upstream_document_id, cmo_reference, program_code, course_code, course_title, "
    "units, classification, year_level, semester, competency_tags, source, evidence, "
    "created_at, updated_at"
)
_TOPIC_COLUMNS = (
    "id, course_id, syllabus_id, topic_order, topic_name, competency, summary, "
    "study_prompt, source, evidence, created_at"
)
_SYLLABUS_COLUMNS = (
    "id, course_id, title, source_filename, raw_text, course_code, course_title, "
    "content_hash, created_at"
)


def _json(value: Any) -> Any:
    if isinstance(value, str):
        return json.loads(value)
    return value


def _course(row: asyncpg.Record | dict[str, Any]) -> Course:
    return Course(**dict(row))


def _topic(row: asyncpg.Record | dict[str, Any]) -> Topic:
    return Topic(**dict(row))


def _syllabus(row: asyncpg.Record | dict[str, Any]) -> Syllabus:
    return Syllabus(**dict(row))


async def create_extraction_run(
    kind: str,
    input_hash: str,
    extractor: str,
    status: str,
    diagnostics: dict[str, Any] | None = None,
    conn: asyncpg.Connection | None = None,
) -> UUID:
    pool = await get_db_pool()
    if conn is None:
        async with pool.acquire() as acquired:
            return await create_extraction_run(
                kind, input_hash, extractor, status, diagnostics, acquired
            )
    run_id = await conn.fetchval(
        """
        INSERT INTO extraction_runs (kind, input_hash, extractor, status, diagnostics)
        VALUES ($1, $2, $3, $4, $5::jsonb)
        RETURNING id
        """,
        kind,
        input_hash,
        extractor,
        status,
        json.dumps(diagnostics or {}),
    )
    return run_id


async def save_cmo_courses(
    *,
    cmo_reference: str,
    upstream_document_id: str | None,
    courses: list[ExtractedCourse],
    input_hash: str,
    extractor: str,
    diagnostics: dict[str, Any] | None = None,
) -> tuple[list[Course], UUID]:
    """Upsert courses extracted from one CMO and return stored rows + run id."""
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            status = "ok" if courses else "empty"
            run_id = await create_extraction_run(
                "cmo_courses", input_hash, extractor, status, diagnostics, conn
            )
            saved: list[Course] = []
            for item in courses:
                existing = await conn.fetchrow(
                    f"""
                    SELECT {_COURSE_COLUMNS} FROM courses
                    WHERE source = 'cmo'
                      AND cmo_reference = $1
                      AND coalesce(course_code, '') = $2
                      AND lower(course_title) = lower($3)
                    """,
                    cmo_reference,
                    item.course_code or "",
                    item.course_title,
                )
                if existing is not None:
                    row = await conn.fetchrow(
                        f"""
                        UPDATE courses SET
                            upstream_document_id = $2,
                            program_code = $3,
                            units = $4,
                            classification = $5,
                            year_level = $6,
                            semester = $7,
                            competency_tags = $8,
                            evidence = $9,
                            extraction_run_id = $10,
                            updated_at = now()
                        WHERE id = $1
                        RETURNING {_COURSE_COLUMNS}
                        """,
                        existing["id"],
                        upstream_document_id,
                        item.program_code,
                        item.units,
                        item.classification,
                        item.year_level,
                        item.semester,
                        item.competency_tags,
                        item.evidence,
                        run_id,
                    )
                else:
                    row = await conn.fetchrow(
                        f"""
                        INSERT INTO courses (
                            upstream_document_id, cmo_reference, program_code, course_code,
                            course_title, units, classification, year_level, semester,
                            competency_tags, source, evidence, extraction_run_id
                        ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, 'cmo', $11, $12)
                        RETURNING {_COURSE_COLUMNS}
                        """,
                        upstream_document_id,
                        cmo_reference,
                        item.program_code,
                        item.course_code or "",
                        item.course_title,
                        item.units,
                        item.classification,
                        item.year_level,
                        item.semester,
                        item.competency_tags,
                        item.evidence,
                        run_id,
                    )
                saved.append(_course(row))
            if saved:
                await conn.execute(
                    """
                    DELETE FROM courses
                    WHERE source = 'cmo' AND cmo_reference = $1
                      AND NOT (id = ANY($2::uuid[]))
                    """,
                    cmo_reference,
                    [course.id for course in saved],
                )
            return saved, run_id


async def latest_cmo_extractor(cmo_reference: str) -> str | None:
    """Return the extractor version string for the most recent courses of a CMO."""
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        value = await conn.fetchval(
            """
            SELECT er.extractor
            FROM extraction_runs er
            JOIN courses c ON c.extraction_run_id = er.id
            WHERE c.cmo_reference = $1
            ORDER BY er.created_at DESC
            LIMIT 1
            """,
            cmo_reference,
        )
    return str(value) if value is not None else None


async def list_courses_for_cmo(cmo_reference: str) -> list[Course]:
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            f"SELECT {_COURSE_COLUMNS} FROM courses WHERE cmo_reference = $1 "
            "ORDER BY year_level NULLS LAST, semester NULLS LAST, course_code, course_title",
            cmo_reference,
        )
    return [_course(row) for row in rows]


async def get_course(course_id: UUID | str) -> Course | None:
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(f"SELECT {_COURSE_COLUMNS} FROM courses WHERE id = $1", course_id)
    return _course(row) if row else None


async def find_course(
    *, course_code: str | None = None, course_title: str | None = None
) -> Course | None:
    """Find an existing course by code first, then by lower(title)."""
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        if course_code:
            row = await conn.fetchrow(
                f"SELECT {_COURSE_COLUMNS} FROM courses WHERE lower(course_code) = lower($1) "
                "ORDER BY created_at LIMIT 1",
                course_code,
            )
            if row:
                return _course(row)
        if course_title:
            row = await conn.fetchrow(
                f"SELECT {_COURSE_COLUMNS} FROM courses "
                "WHERE lower(course_title) = lower($1) ORDER BY created_at LIMIT 1",
                course_title,
            )
            if row:
                return _course(row)
    return None


async def create_course_from_syllabus(
    *, course_code: str | None, course_title: str, evidence: str | None = None
) -> Course:
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            f"""
            INSERT INTO courses (
                course_code, course_title, source, evidence, competency_tags
            ) VALUES ($1, $2, 'syllabus', $3, '{{}}')
            RETURNING {_COURSE_COLUMNS}
            """,
            course_code or "",
            course_title,
            evidence,
        )
    return _course(row)


async def ensure_course_for_syllabus(
    *, course_code: str | None, course_title: str | None, fallback_title: str
) -> Course:
    """Resolve a syllabus to a course: existing match, else create a syllabus-source course."""
    title = (course_title or fallback_title).strip() or fallback_title
    existing = await find_course(course_code=course_code, course_title=course_title or title)
    if existing is not None:
        return existing
    return await create_course_from_syllabus(course_code=course_code, course_title=title)


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


async def save_syllabus(
    *,
    course_id: UUID | None,
    text: str,
    title: str | None = None,
    source_filename: str | None = None,
    course_code: str | None = None,
    course_title: str | None = None,
) -> Syllabus:
    pool = await get_db_pool()
    digest = content_hash(text)
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            f"""
            INSERT INTO syllabi (
                course_id, title, source_filename, raw_text, course_code, course_title,
                content_hash
            ) VALUES ($1, $2, $3, $4, $5, $6, $7)
            RETURNING {_SYLLABUS_COLUMNS}
            """,
            course_id,
            title,
            source_filename,
            text,
            course_code,
            course_title,
            digest,
        )
    return _syllabus(row)


async def get_syllabus(syllabus_id: UUID | str) -> Syllabus | None:
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            f"SELECT {_SYLLABUS_COLUMNS} FROM syllabi WHERE id = $1", syllabus_id
        )
    return _syllabus(row) if row else None


async def list_syllabi(course_id: UUID | str | None = None) -> list[Syllabus]:
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        if course_id is None:
            rows = await conn.fetch(
                f"SELECT {_SYLLABUS_COLUMNS} FROM syllabi ORDER BY created_at DESC"
            )
        else:
            rows = await conn.fetch(
                f"SELECT {_SYLLABUS_COLUMNS} FROM syllabi WHERE course_id = $1 "
                "ORDER BY created_at DESC",
                course_id,
            )
    return [_syllabus(row) for row in rows]


async def replace_topics(
    *,
    course_id: UUID | str,
    topics: list[ExtractedTopic],
    source: str,
    syllabus_id: UUID | str | None = None,
) -> list[Topic]:
    """Replace all topics for one (course, source[, syllabus]) slice."""
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            if syllabus_id is not None:
                await conn.execute(
                    "DELETE FROM topics WHERE course_id = $1 AND syllabus_id = $2",
                    course_id,
                    syllabus_id,
                )
            else:
                await conn.execute(
                    "DELETE FROM topics WHERE course_id = $1 AND source = $2",
                    course_id,
                    source,
                )
            saved: list[Topic] = []
            for index, item in enumerate(topics):
                row = await conn.fetchrow(
                    f"""
                    INSERT INTO topics (
                        course_id, syllabus_id, topic_order, topic_name, competency,
                        summary, study_prompt, source, evidence
                    ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
                    RETURNING {_TOPIC_COLUMNS}
                    """,
                    course_id,
                    syllabus_id,
                    item.topic_order if item.topic_order else index,
                    item.topic_name,
                    item.competency,
                    item.summary,
                    item.study_prompt,
                    source,
                    item.evidence,
                )
                saved.append(_topic(row))
    return saved


async def list_topics(course_id: UUID | str) -> list[Topic]:
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            f"SELECT {_TOPIC_COLUMNS} FROM topics WHERE course_id = $1 "
            "ORDER BY topic_order, created_at, id",
            course_id,
        )
    return [_topic(row) for row in rows]


async def save_study_brief(
    *,
    course_id: UUID | str,
    overview: str,
    references: list[Reference],
    starter_prompt: str,
    source_hash: str,
) -> StudyBrief:
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            INSERT INTO study_briefs (course_id, overview, refs, starter_prompt, source_hash)
            VALUES ($1, $2, $3::jsonb, $4, $5)
            ON CONFLICT (course_id) DO UPDATE SET
                overview = EXCLUDED.overview,
                refs = EXCLUDED.refs,
                starter_prompt = EXCLUDED.starter_prompt,
                source_hash = EXCLUDED.source_hash,
                updated_at = now()
            RETURNING course_id, overview, refs, starter_prompt, source_hash, updated_at
            """,
            course_id,
            overview,
            json.dumps([ref.model_dump() for ref in references]),
            starter_prompt,
            source_hash,
        )
    data = dict(row)
    data["references"] = [_json(r) for r in _json(data.pop("refs")) or []]
    return StudyBrief(**data)


async def get_study_brief(course_id: UUID | str) -> StudyBrief | None:
    pool = await get_db_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT course_id, overview, refs, starter_prompt, source_hash, updated_at "
            "FROM study_briefs WHERE course_id = $1",
            course_id,
        )
    if row is None:
        return None
    data = dict(row)
    data["references"] = [_json(r) for r in _json(data.pop("refs")) or []]
    return StudyBrief(**data)
