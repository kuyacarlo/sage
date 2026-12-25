from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import quote
from uuid import UUID

from sage import store
from sage.config import settings
from sage.extract.courses import extract_courses
from sage.extract.syllabus import parse_syllabus
from sage.models.study import (
    CmoDocument,
    Course,
    ExtractedTopic,
    Reference,
    StudyBrief,
    SyllabusCreate,
    Topic,
)
from sage.programs import select_programs
from sage.upstream.cmo import CmoClient, UpstreamError

EXTRACTOR_VERSION = "courses-v2"
BRIEF_VERSION = "brief-v2"

logger = logging.getLogger("sage.study")


class NotFoundError(Exception):
    pass


@asynccontextmanager
async def _client(client: CmoClient | None) -> AsyncIterator[CmoClient]:
    if client is not None:
        yield client
        return
    async with CmoClient() as own:
        yield own


def _hash_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _document_url(document_id: str) -> str:
    base = (settings.kurso_api_base_url or "").rstrip("/")
    return f"{base}/api/v1/documents/{document_id}"


async def _cache_document(document: CmoDocument) -> None:
    try:
        await store.cache_upstream_document(
            id=document.id,
            cmo_reference=document.cmo_reference,
            title=document.title,
            year=document.year,
            category=document.category,
            source_url=document.source_url,
            document_url=_document_url(document.id),
            markdown=document.markdown,
        )
    except Exception as exc:  # cache writes must never break a live request
        logger.warning("could not cache upstream document %s: %s", document.id, exc)


async def _cache_items(items: list[dict[str, Any]]) -> None:
    for item in items:
        if not item.get("id"):
            continue
        try:
            await store.cache_upstream_document(
                id=str(item["id"]),
                cmo_reference=str(item.get("cmo_reference") or ""),
                title=str(item.get("title") or ""),
                year=item.get("year"),
                category=item.get("category"),
                source_url=item.get("source_url"),
                document_url=item.get("document_url") or _document_url(str(item["id"])),
                markdown=None,
            )
        except Exception as exc:
            logger.warning("could not cache upstream item %s: %s", item.get("id"), exc)


async def get_cmo(id_or_reference: str, client: CmoClient | None = None) -> CmoDocument:
    try:
        async with _client(client) as cmo:
            document = await cmo.resolve(id_or_reference)
        await _cache_document(document)
        return document
    except UpstreamError:
        cached = await store.get_cached_document(id_or_reference)
        if cached is not None:
            return cached
        raise


async def search_cmo(
    query: str,
    *,
    year: int | None = None,
    category: str | None = None,
    limit: int = 10,
    client: CmoClient | None = None,
) -> list[dict[str, Any]]:
    try:
        async with _client(client) as cmo:
            items = await cmo.search(query, year=year, category=category, limit=limit)
        out = [item.model_dump(mode="json") for item in items]
        for item in out:
            item["document_url"] = _document_url(item["id"])
        await _cache_items(out)
        return out
    except UpstreamError:
        logger.warning("kurso unavailable for search; using cached documents")
        return await store.search_cached_documents(query, year=year, category=category, limit=limit)


async def list_programs(
    query: str | None = None,
    *,
    limit: int = 20,
    client: CmoClient | None = None,
) -> list[dict[str, Any]]:
    """List/search upstream CHED curriculum-program CMOs for the program picker."""
    q = (query or "").strip()
    try:
        async with _client(client) as cmo:
            if q:
                items = await cmo.search(
                    q, category="curriculum_program", limit=max(1, min(limit, 10))
                )
            else:
                items = await cmo.list_documents(category="curriculum_program", limit=100)
        out: list[dict[str, Any]] = []
        for item in items:
            data = item.model_dump(mode="json")
            data["document_url"] = _document_url(item.id)
            out.append(data)
        await _cache_items(out)
        selected = select_programs(out, limit=limit)
        if not selected and q and limit:
            cached = await store.list_cached_programs(q, max(limit * 10, 200))
            return select_programs(cached, limit=limit)
        return selected
    except UpstreamError:
        logger.warning("kurso unavailable for programs; using cached documents")
        cached = await store.list_cached_programs(q, max(limit * 10, 200))
        return select_programs(cached, limit=limit)


async def get_courses(
    id_or_reference: str,
    *,
    refresh: bool = False,
    client: CmoClient | None = None,
) -> dict[str, Any]:
    """Resolve a CMO upstream (or from cache), extract its courses, and persist them."""
    try:
        async with _client(client) as cmo:
            document = await cmo.resolve(id_or_reference)
        await _cache_document(document)
    except UpstreamError:
        cached = await store.get_cached_document(id_or_reference)
        if cached is None:
            raise
        logger.warning("kurso unavailable; using cached document for %s", id_or_reference)
        document = cached

    existing = await store.list_courses_for_cmo(document.cmo_reference)
    if existing and not refresh:
        extractor = await store.latest_cmo_extractor(document.cmo_reference)
        if extractor and extractor.startswith(EXTRACTOR_VERSION):
            return {
                "cmo_reference": document.cmo_reference,
                "title": document.title,
                "upstream_document_id": document.id,
                "courses": [course.model_dump(mode="json") for course in existing],
                "extraction": {"cached": True, "courses_found": len(existing)},
            }

    result = extract_courses(document.markdown)
    ext = result.diagnostics.get("method", "deterministic")
    saved, run_id = await store.save_cmo_courses(
        cmo_reference=document.cmo_reference,
        upstream_document_id=document.id,
        courses=result.courses,
        input_hash=_hash_text(document.markdown),
        extractor=f"{EXTRACTOR_VERSION}:{ext}",
        diagnostics=result.diagnostics,
    )
    return {
        "cmo_reference": document.cmo_reference,
        "title": document.title,
        "upstream_document_id": document.id,
        "courses": [course.model_dump(mode="json") for course in saved],
        "extraction": {
            "cached": False,
            "run_id": str(run_id),
            "courses_found": len(saved),
            "diagnostics": result.diagnostics,
        },
    }


async def get_course(course_id: UUID | str) -> Course:
    course = await store.get_course(course_id)
    if course is None:
        raise NotFoundError(f"course not found: {course_id}")
    return course


def _baseline_topics(course: Course) -> list[ExtractedTopic]:
    """Deterministic fallback topics derived only from the stored course record."""
    names = [tag.strip() for tag in course.competency_tags if tag and tag.strip()]
    if not names:
        names = [course.course_title]
    return [
        ExtractedTopic(
            topic_order=index,
            topic_name=name[:160],
            competency=course.course_title,
            summary="",
            study_prompt=f"Explain {name} in your own words and give one example.",
            evidence=course.evidence or f"Derived from course record: {course.course_title}",
        )
        for index, name in enumerate(names)
    ]


def _select_topics(topics: list[Topic]) -> tuple[list[Topic], str]:
    """Prefer syllabus-derived topics over CMO/baseline topics."""
    syllabus_topics = [topic for topic in topics if topic.source == "syllabus"]
    if syllabus_topics:
        return syllabus_topics, "syllabus"
    cmo_topics = [topic for topic in topics if topic.source == "cmo"]
    if cmo_topics:
        return cmo_topics, "cmo"
    return [], "none"


async def get_topics(course_id: UUID | str) -> dict[str, Any]:
    course = await get_course(course_id)
    topics = await store.list_topics(course.id)
    selected, source = _select_topics(topics)
    if source == "syllabus":
        # If a course has several syllabi, expose the most recent syllabus's topics.
        syllabi = await store.list_syllabi(course.id)
        if syllabi:
            latest_id = syllabi[0].id
            selected = [topic for topic in selected if topic.syllabus_id == latest_id] or selected
    if not selected:
        selected = await store.replace_topics(
            course_id=course.id, topics=_baseline_topics(course), source="cmo"
        )
        source = "cmo"
    return {
        "course_id": str(course.id),
        "course_title": course.course_title,
        "source": source,
        "topics": [topic.model_dump(mode="json") for topic in selected],
    }


async def register_syllabus(payload: SyllabusCreate) -> dict[str, Any]:
    """Parse a user-provided syllabus, attach it to a course, and store its topics."""
    parsed = parse_syllabus(payload.text, course_hint=payload.course_hint)

    if payload.course_id is not None:
        course = await store.get_course(payload.course_id)
        if course is None:
            raise NotFoundError(f"course not found: {payload.course_id}")
    else:
        fallback_title = (
            parsed.title or payload.title or payload.course_hint or "Untitled syllabus course"
        )
        course = await store.ensure_course_for_syllabus(
            course_code=parsed.course_code,
            course_title=parsed.course_title,
            fallback_title=fallback_title,
        )

    syllabus = await store.save_syllabus(
        course_id=course.id,
        text=payload.text,
        title=payload.title or parsed.title or course.course_title,
        source_filename=payload.source_filename,
        course_code=parsed.course_code or course.course_code,
        course_title=parsed.course_title or course.course_title,
    )
    topic_rows = await store.replace_topics(
        course_id=course.id,
        topics=parsed.topics,
        source="syllabus",
        syllabus_id=syllabus.id,
    )
    return {
        "syllabus": syllabus.model_dump(mode="json"),
        "course": course.model_dump(mode="json"),
        "topics": [topic.model_dump(mode="json") for topic in topic_rows],
        "diagnostics": parsed.diagnostics,
    }


async def get_syllabus(syllabus_id: UUID | str) -> dict[str, Any]:
    syllabus = await store.get_syllabus(syllabus_id)
    if syllabus is None:
        raise NotFoundError(f"syllabus not found: {syllabus_id}")
    topics = (
        [
            topic
            for topic in await store.list_topics(syllabus.course_id)
            if str(topic.syllabus_id) == str(syllabus.id)
        ]
        if syllabus.course_id
        else []
    )
    course = await store.get_course(syllabus.course_id) if syllabus.course_id else None
    return {
        "syllabus": syllabus.model_dump(mode="json"),
        "course": course.model_dump(mode="json") if course else None,
        "topics": [topic.model_dump(mode="json") for topic in topics],
    }


def _build_overview(course: Course, topics: list[Topic]) -> str:
    source = course.cmo_reference or "the provided syllabus"
    head = (
        f"{course.course_title} ({course.course_code})"
        if course.course_code
        else course.course_title
    )
    units = f"{course.units}-unit " if course.units else ""
    intro = (
        f"{head} is a {units}course drawn from {source}. "
        "This overview is assembled from SAGE's extracted course and topic records; "
        "verify consequential details against the linked CMO or syllabus."
    )
    if topics:
        names = "; ".join(topic.topic_name for topic in topics[:12])
        more = f" (+{len(topics) - 12} more)" if len(topics) > 12 else ""
        return f"{intro} Key topics: {names}{more}."
    return f"{intro} No topics have been extracted yet; upload a class syllabus to add them."


def _build_starter_prompt(course: Course, topics: list[Topic], overview: str) -> str:
    names = ", ".join(topic.topic_name for topic in topics[:12]) or course.course_title
    return (
        f"You are helping me study {course.course_title}"
        f"{f' ({course.course_code})' if course.course_code else ''}. "
        f"Focus topics: {names}. "
        "Start by asking me one diagnostic question to find out what I already know, "
        "then teach the weakest topic first with a concrete example and a short practice task."
    )


async def _build_references(
    course: Course, topics: list[Topic], client: CmoClient | None
) -> list[Reference]:
    refs: list[Reference] = []
    base = (settings.kurso_api_base_url or "").rstrip("/")
    document: CmoDocument | None = None
    if course.cmo_reference or course.upstream_document_id:
        try:
            async with _client(client) as cmo:
                document = await cmo.resolve(
                    course.upstream_document_id or course.cmo_reference or ""
                )
        except Exception:  # references are best-effort; fall back to cached metadata
            try:
                document = await store.get_cached_document(
                    course.upstream_document_id or course.cmo_reference or ""
                )
            except Exception:
                document = None

    if document is not None:
        refs.append(
            Reference(
                label=f"{document.cmo_reference} — {document.title}",
                url=f"{base}/api/v1/documents/{document.id}",
                kind="cmo_document",
            )
        )
        if document.source_url:
            refs.append(
                Reference(
                    label="Official CHED source PDF",
                    url=document.source_url,
                    kind="source_pdf",
                )
            )
    elif course.cmo_reference:
        refs.append(
            Reference(
                label=f"{course.cmo_reference} (search upstream)",
                url=f"{base}/api/v1/search?dataset=cmo&q={quote(course.cmo_reference)}",
                kind="cmo_search",
            )
        )

    if course.course_title:
        refs.append(
            Reference(
                label=f"Search CHED CMOs for: {course.course_title}",
                url=(f"{base}/api/v1/search?dataset=cmo&q={quote(course.course_title)}&limit=10"),
                kind="search",
            )
        )
    if topics:
        refs.append(
            Reference(
                label="Course topic outline (SAGE)",
                url=f"{base}/api/v1/search?dataset=cmo&q={quote(topics[0].topic_name)}",
                kind="search",
            )
        )
    return refs


def _brief_hash(course: Course, topics: list[Topic]) -> str:
    raw = {
        "version": BRIEF_VERSION,
        "course": course.model_dump(mode="json"),
        "topics": [(t.topic_name, t.study_prompt, t.competency) for t in topics],
    }
    return _hash_text(json.dumps(raw, sort_keys=True, default=str))


async def build_study_brief(
    course_id: UUID | str,
    *,
    refresh: bool = False,
    client: CmoClient | None = None,
) -> StudyBrief:
    course = await get_course(course_id)
    topic_data = await get_topics(course.id)
    topic_ids = [topic["id"] for topic in topic_data["topics"]]
    all_topics = await store.list_topics(course.id)
    topics = [topic for topic in all_topics if str(topic.id) in set(topic_ids)]
    source_hash = _brief_hash(course, topics)

    if not refresh:
        cached = await store.get_study_brief(course.id)
        if cached is not None and cached.source_hash == source_hash:
            return cached

    overview = _build_overview(course, topics)
    references = await _build_references(course, topics, client)
    starter_prompt = _build_starter_prompt(course, topics, overview)
    return await store.save_study_brief(
        course_id=course.id,
        overview=overview,
        references=references,
        starter_prompt=starter_prompt,
        source_hash=source_hash,
    )


async def get_cached_brief(course_id: UUID | str) -> StudyBrief | None:
    return await store.get_study_brief(course_id)


async def list_syllabi(course_id: UUID | str | None = None) -> list[dict[str, Any]]:
    rows = await store.list_syllabi(course_id)
    return [row.model_dump(mode="json") for row in rows]
