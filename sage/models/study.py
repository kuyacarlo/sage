from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class CmoDocument(BaseModel):
    """A CMO document as served by the upstream kurso service."""

    id: str
    cmo_reference: str
    title: str
    year: int | None = None
    category: str | None = None
    source_url: str | None = None
    markdown: str = ""
    fulltext_url: str | None = None
    text_length: int | None = None


class ExtractedCourse(BaseModel):
    program_code: str | None = None
    course_code: str = ""
    course_title: str
    units: str | None = None
    classification: str | None = None
    year_level: int | None = None
    semester: int | None = None
    competency_tags: list[str] = Field(default_factory=list)
    evidence: str | None = None


class Course(BaseModel):
    id: UUID
    upstream_document_id: str | None = None
    cmo_reference: str | None = None
    program_code: str | None = None
    course_code: str = ""
    course_title: str
    units: str | None = None
    classification: str | None = None
    year_level: int | None = None
    semester: int | None = None
    competency_tags: list[str] = Field(default_factory=list)
    source: str = "cmo"
    evidence: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class ExtractedTopic(BaseModel):
    topic_order: int = 0
    topic_name: str
    competency: str | None = None
    summary: str = ""
    study_prompt: str = ""
    evidence: str | None = None


class Topic(ExtractedTopic):
    id: UUID
    course_id: UUID
    syllabus_id: UUID | None = None
    source: str = "cmo"
    created_at: datetime | None = None


class ParsedSyllabus(BaseModel):
    title: str | None = None
    course_code: str | None = None
    course_title: str | None = None
    topics: list[ExtractedTopic] = Field(default_factory=list)
    diagnostics: dict = Field(default_factory=dict)


class SyllabusCreate(BaseModel):
    text: str = Field(min_length=1, max_length=200_000)
    title: str | None = Field(None, max_length=200)
    source_filename: str | None = Field(None, max_length=255)
    course_hint: str | None = Field(None, max_length=200)
    course_id: UUID | None = None


class Syllabus(BaseModel):
    id: UUID
    course_id: UUID | None = None
    title: str | None = None
    source_filename: str | None = None
    raw_text: str
    course_code: str | None = None
    course_title: str | None = None
    content_hash: str
    created_at: datetime | None = None


class Reference(BaseModel):
    label: str
    url: str
    kind: str = "upstream"


class StudyBrief(BaseModel):
    course_id: UUID
    overview: str
    references: list[Reference] = Field(default_factory=list)
    starter_prompt: str
    source_hash: str
    updated_at: datetime | None = None
