from __future__ import annotations

import re

from sage.models.study import ExtractedTopic, ParsedSyllabus

_MD_RE = re.compile(r"[*_`]+")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_PREFIXED_TOPIC_RE = re.compile(
    r"^\s*(?:week|module|unit|topic|lesson|chapter)\s*\d+\s*[:\-–—.)]*\s*(?P<name>.+?)\s*$",
    re.I,
)
_NUMBERED_OR_BULLET_RE = re.compile(r"^\s*(?:\d+[.)]|[-*•])\s+(?P<name>.+?)\s*$")
_CODE_LINE_RE = re.compile(r"^\s*(?:course\s*)?code\s*[:\-–—]\s*(?P<value>.+?)\s*$", re.I)
_TITLE_LINE_RE = re.compile(
    r"^\s*(?:course\s*(?:title|name)|subject)\s*[:\-–—]\s*(?P<value>.+?)\s*$", re.I
)
_CODE_PREFIX_RE = re.compile(r"^(?P<code>[A-Z]{2,6}[ -]?\d{1,3}[A-Z]?)\s+[—–:|-]?\s*(?P<rest>.+)$")
_BOILERPLATE_RE = re.compile(
    r"\b(grading|grade|attendance|polic(y|ies)|instructor|professor|teacher|email|e-mail|"
    r"office hours|consultation|academic integrity|plagiarism|deadline|late submission|"
    r"textbook|references|bibliography|evaluation|classroom|contact|course description|"
    r"learning outcomes?|objectives?|requirements?|materials|rubric|schedule of assessment|"
    r"university|college|department|syllabus)\b",
    re.I,
)
_GENERIC_HEADINGS = {"syllabus", "course syllabus", "course outline", "outline", "contents"}
_OUTLINE_CONTEXT_RE = re.compile(
    r"\b(topics?|outline|schedule|content|lessons?|modules?|units?|curriculum|coverage|"
    r"course map|weekly plan)\b",
    re.I,
)


def _clean(value: str) -> str:
    value = _MD_RE.sub("", value)
    value = value.replace("\u00a0", " ")
    return re.sub(r"\s+", " ", value).strip(" -–—:;.,")


def _topic_name(value: str) -> str:
    cleaned = _clean(value)
    match = _PREFIXED_TOPIC_RE.match(cleaned)
    if match:
        cleaned = _clean(match.group("name"))
    return cleaned


def _is_boilerplate(value: str) -> bool:
    return bool(_BOILERPLATE_RE.search(value))


def _valid_topic(name: str) -> bool:
    if len(name) < 3 or len(name) > 160:
        return False
    if not any(ch.isalpha() for ch in name):
        return False
    if _is_boilerplate(name):
        return False
    return True


def _study_prompt(name: str) -> str:
    return f"Explain {name} in your own words and give one example."


def parse_syllabus(text: str, course_hint: str | None = None) -> ParsedSyllabus:
    """Parse a user-provided class syllabus into course metadata + ordered topics."""
    if not text or not text.strip():
        return ParsedSyllabus(
            title=course_hint,
            course_title=course_hint,
            topics=[],
            diagnostics={"method": "none", "topics_found": 0, "warnings": ["empty text"]},
        )

    lines = text.splitlines()
    heading: str | None = None
    explicit_code: str | None = None
    explicit_title: str | None = None
    for raw in lines:
        stripped = raw.strip()
        if not stripped:
            continue
        heading_match = _HEADING_RE.match(stripped)
        if heading_match and heading is None and len(heading_match.group(1)) == 1:
            candidate = _clean(heading_match.group(2))
            if candidate and candidate.lower() not in _GENERIC_HEADINGS:
                heading = candidate
        code_match = _CODE_LINE_RE.match(stripped)
        if code_match and explicit_code is None:
            explicit_code = _clean(code_match.group("value"))
        title_match = _TITLE_LINE_RE.match(stripped)
        if title_match and explicit_title is None:
            explicit_title = _clean(title_match.group("value"))

    if explicit_title and explicit_code is None:
        prefix = _CODE_PREFIX_RE.match(explicit_title)
        if prefix and len(prefix.group("rest")) >= 3:
            explicit_code = _clean(prefix.group("code"))
            explicit_title = _clean(prefix.group("rest"))
    if explicit_code and explicit_title is None:
        prefix = _CODE_PREFIX_RE.match(explicit_code + " " + (course_hint or ""))
        if prefix:
            explicit_title = _clean(prefix.group("rest"))

    course_code = explicit_code
    course_title = explicit_title or course_hint
    title = explicit_title or heading or course_hint
    if course_title is None and heading and heading.lower() not in _GENERIC_HEADINGS:
        course_title = heading
    if title is None:
        title = course_title

    topics: list[ExtractedTopic] = []
    seen: set[str] = set()
    current_parent: str | None = None
    in_outline = False
    warnings: list[str] = []

    def add_topic(name: str, evidence: str, competency: str | None) -> None:
        cleaned = _topic_name(name)
        if not _valid_topic(cleaned):
            return
        key = cleaned.lower()
        if key in seen:
            return
        seen.add(key)
        topics.append(
            ExtractedTopic(
                topic_order=len(topics),
                topic_name=cleaned,
                competency=competency,
                summary="",
                study_prompt=_study_prompt(cleaned),
                evidence=evidence[:200],
            )
        )

    for raw in lines:
        stripped = raw.strip()
        if not stripped:
            continue
        heading_match = _HEADING_RE.match(stripped)
        if heading_match:
            level = len(heading_match.group(1))
            text_heading = _clean(heading_match.group(2))
            if not text_heading:
                continue
            lowered = text_heading.lower()
            if level == 1:
                if title is None or lowered in _GENERIC_HEADINGS:
                    continue
                in_outline = bool(_OUTLINE_CONTEXT_RE.search(text_heading))
                current_parent = None
                continue
            if _is_boilerplate(text_heading):
                in_outline = False
                current_parent = None
                continue
            if _PREFIXED_TOPIC_RE.match(text_heading):
                in_outline = True
                add_topic(text_heading, stripped, None)
                current_parent = _topic_name(text_heading)
                continue
            if lowered in _GENERIC_HEADINGS or _OUTLINE_CONTEXT_RE.search(text_heading):
                in_outline = True
                current_parent = None
                continue
            in_outline = True
            add_topic(text_heading, stripped, None)
            current_parent = text_heading
            continue

        if _PREFIXED_TOPIC_RE.match(stripped):
            add_topic(stripped, stripped, current_parent)
            continue

        bullet = _NUMBERED_OR_BULLET_RE.match(stripped)
        if bullet:
            name = bullet.group("name")
            if in_outline or current_parent is not None:
                add_topic(name, stripped, current_parent)
            continue

        if _OUTLINE_CONTEXT_RE.search(stripped) and len(stripped) <= 80:
            in_outline = True
            continue

        if in_outline and _valid_topic(_clean(stripped)) and len(stripped) <= 160:
            add_topic(stripped, stripped, current_parent)

        if len(topics) >= 60:
            warnings.append("topic cap of 60 reached")
            break

    if not topics:
        warnings.append("no topics extracted; syllabus may use an unsupported outline format")
    return ParsedSyllabus(
        title=title,
        course_code=course_code,
        course_title=course_title,
        topics=topics,
        diagnostics={
            "method": "headings+outline" if topics else "none",
            "topics_found": len(topics),
            "warnings": warnings,
        },
    )
