from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from sage.models.study import ExtractedCourse

_CODE = r"[A-Z]{2,6}[ -]?\d{1,3}[A-Z]?"
_CODE_LINE_RE = re.compile(
    rf"^\s*(?:[-*•]|\d+\.)?\s*(?P<code>{_CODE})\s*(?:[—–:|-]|\s{{2,}})\s*"
    r"(?P<title>[A-Za-z][^\n]{2,140}?)\s*"
    r"(?:\((?P<units>\d+(?:\.\d+)?)\s*units?\)|[-–—]\s*(?P<units2>\d+(?:\.\d+)?)\s*units?)?\s*$",
    re.I,
)
_UNITS_INLINE_RE = re.compile(
    r"(?P<title>[A-Z][A-Za-z&,/()'’ -]{3,100}?)\s+(?P<units>\d+(?:\.\d+)?)\s*units?\b"
)
_UNITS_BAD_TITLE = re.compile(
    r"\b(require|requires|required|student|students|shall|must|total|complete|minimum|"
    r"maximum|semester|course units|credits|no\. of|number of|including|excluding|"
    r"lecture|laboratory|units for|contact hours|prerequisite)\b",
    re.I,
)
_EQUIPMENT_TITLE_RE = re.compile(
    r"\b(?:burette|beaker|flask|burner|furnace|crusher|pulverizer|oven|balance|microscope|"
    r"tensiometer|thermometer|thermocouple|pipettes?|funnels?|cylinders?|hot plate|molds?|"
    r"crucibles?|tongs|sieve|screens|lathe|roller|kit|hood|cell|electroplating|electrowinning|"
    r"spectrophotometer|goniometer|stereonet|polishing|welder|mask|gloves|apron|hammer|anvil|"
    r"motor|printer|plotter|calorimeter|glass slides|specimens)\b",
    re.I,
)
_EQUIPMENT_HEADING_RE = re.compile(
    r"(?:laboratory\s+(?:requirements?|equipment)|equipment\s+and\s+resources|"
    r"lab\s+requirements|annex\s+iv\b.*equipment|annex\s+iv\s*[-—~])",
    re.I,
)
_PROGRAM_OF_STUDY_RE = re.compile(r"(?:course\s+units|first\s+semester|second\s+semester)", re.I)
_CODE_UNIT_TOKEN_RE = re.compile(r"\b([A-Z]{2,6})\s*-?\s*(\d{1,3})\s+(\d)\b")
_COURSE_TITLE_LABEL_RE = re.compile(r"Course\s+(?:Title|Name)", re.I)
_COURSE_TITLE_STOP_RE = re.compile(
    r"(?:Course\s+Description|Course\s+Credits?|Contact\s+Hours|Pre-?requisite|"
    r"\b(?:This|The|It)\s+(?:course|is|will|deals|covers|includes|focuses|examines|"
    r"explores|emphasizes|aims|equips|provides|introduces)\b|[|_—–=])",
    re.I,
)
_COURSE_TITLE_TRAILING_STOPWORDS = {
    "and",
    "or",
    "the",
    "of",
    "in",
    "for",
    "with",
    "to",
    "a",
    "an",
}
_PROGRAM_PAREN_RE = re.compile(r"\(([A-Z][A-Za-z]*(?:\s+[A-Z][A-Za-z]*){0,3})\)")
_PROGRAM_TITLE_RE = re.compile(r"(?:Bachelor of(?: Science| Arts)?|Bachelor of)\s+(.+)", re.I)
_MD_EMPHASIS_RE = re.compile(r"[*_`]+")
_BAD_UNIT_TITLES = re.compile(
    r"\b(total|minimum|maximum|number of|no\. of|first semester|second semester|"
    r"course units|week|module|chapter|section|article)\b",
    re.I,
)
_TITLE_STRIP_SUFFIX_RE = re.compile(
    r"\s*(?:\((?:\d+(?:\.\d+)?)\s*units?\)|[-–—]\s*\d+(?:\.\d+)?\s*units?)\s*$", re.I
)
_OCR_NOISE_TAIL_RE = re.compile(r"(?:\s+(?:ae|se|ree|ee|tt|oe|ai|a|al|es))+$", re.I)
_GENERIC_TITLE_RE = re.compile(
    r"^(?:course|course\s+credits?|electives?|units?|description)$", re.I
)


@dataclass
class CourseExtractionResult:
    courses: list[ExtractedCourse]
    diagnostics: dict[str, Any] = field(default_factory=dict)


def _clean(value: str) -> str:
    value = _MD_EMPHASIS_RE.sub("", value)
    value = value.replace("|", " ").replace("\u00a0", " ")
    return re.sub(r"\s+", " ", value).strip(" -–—:;.,")


def _clean_title(value: str) -> str:
    value = _clean(value)
    value = _TITLE_STRIP_SUFFIX_RE.sub("", value)
    return value.strip(" -–—:;.,")


def _strip_ocr_tail(value: str) -> str:
    cleaned = value
    for _ in range(3):
        next_value = _OCR_NOISE_TAIL_RE.sub("", cleaned).strip(" -–—:;.,")
        words = next_value.split()
        if len(words) > 2 and words[-1].lower() in {"course", "courses"}:
            next_value = " ".join(words[:-1]).strip(" -–—:;.,")
        if next_value == cleaned:
            break
        cleaned = next_value
    return cleaned


def _valid_course(title: str) -> bool:
    if not title or len(title) < 3 or len(title) > 160:
        return False
    if not any(ch.isalpha() for ch in title):
        return False
    if not title[0].isupper():
        return False
    if _GENERIC_TITLE_RE.match(title):
        return False
    if (
        _BAD_UNIT_TITLES.search(title)
        and len(title.split()) <= 8
        and title.lower().startswith(
            tuple(
                word for word in ("total", "minimum", "maximum", "first", "second", "no.", "number")
            )
        )
    ):
        return False
    return True


def _extract_program_code(markdown: str) -> str | None:
    first = next((line.strip() for line in markdown.splitlines() if line.strip()), "")
    first = _clean(first).lstrip("# ").strip()
    ignored = {"psg", "psgs", "cmo", "cmos", "hei", "heis", "ched"}
    for match in _PROGRAM_PAREN_RE.finditer(first):
        candidate = match.group(1).strip()
        if candidate.lower() in ignored:
            continue
        if 2 <= len(candidate) <= 30 and any(ch.isupper() for ch in candidate):
            return candidate
    return None


def _add(
    bucket: dict[tuple[str, str], ExtractedCourse],
    *,
    program_code: str | None,
    code: str,
    title: str,
    units: str | None,
    evidence: str,
) -> None:
    title = _clean_title(title)
    code = _clean(code).upper()
    if not _valid_course(title):
        return
    key = (code.lower(), title.lower())
    if key in bucket:
        return
    bucket[key] = ExtractedCourse(
        program_code=program_code,
        course_code=code,
        course_title=title,
        units=units,
        evidence=evidence[:300],
    )


def _table_rows(lines: list[str]) -> list[tuple[list[str], str]]:
    """Return parsed markdown table rows: (cells, evidence line) for pipe tables."""
    rows: list[tuple[list[str], str]] = []
    block: list[str] = []

    def flush() -> None:
        nonlocal block
        if len(block) < 2:
            block = []
            return
        header = [cell.strip().lower() for cell in block[0].strip().strip("|").split("|")]
        separator = re.match(r"^\s*\|?[\s:|-]+\|?\s*$", block[1])
        if separator is None or not any("|" in line for line in block):
            block = []
            return
        has_course_header = any(
            word in cell for cell in header for word in ("course", "code", "subject", "units")
        )
        if not has_course_header:
            block = []
            return
        for line in block[2:]:
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if cells and any(cells):
                rows.append((cells, line))
        block = []

    for line in lines:
        if "|" in line:
            block.append(line)
        else:
            flush()
    flush()
    return rows


def _course_title_line(title: str) -> str | None:
    candidate = _clean(title)
    candidate = re.split(r"\s+[—–:]\s+", candidate, maxsplit=1)[0]
    candidate = _strip_ocr_tail(candidate)
    candidate = candidate.strip(" .;:,-—–^")
    if not _valid_course(candidate):
        return None
    low = candidate.lower()
    if low.startswith(("the course", "this course", "it covers", "it includes", "it deals")):
        return None
    if _EQUIPMENT_TITLE_RE.search(candidate):
        return None
    words = candidate.split()
    if len(words) > 18:
        return None
    if words[-1].lower() in _COURSE_TITLE_TRAILING_STOPWORDS:
        return None
    if candidate.lower().startswith(("description", "credits", "credit", "units")):
        return None
    return candidate


def _title_lines(
    lines: list[str], program_code: str | None, bucket: dict[tuple[str, str], ExtractedCourse]
) -> int:
    """Extract course titles from prose-style CMO course specifications.

    Many CHED PSG annexes list courses as ``Course Title | ...`` or
    ``Course Name ...`` inside noisy OCR prose rather than as markdown tables.
    """
    found = 0
    for line in lines:
        compact = _clean(line)
        for match in _COURSE_TITLE_LABEL_RE.finditer(compact):
            remainder = compact[match.end() :].lstrip(" |_—–:.-")
            stop = _COURSE_TITLE_STOP_RE.search(remainder)
            raw_title = remainder[: stop.start()] if stop else remainder
            title = _course_title_line(raw_title)
            if title is None:
                continue
            _add(
                bucket,
                program_code=program_code,
                code="",
                title=title,
                units=None,
                evidence=line[:300],
            )
            found += 1
    return found


def _table_courses(
    lines: list[str], program_code: str | None, bucket: dict[tuple[str, str], ExtractedCourse]
) -> int:
    rows = _table_rows(lines)
    if not rows:
        return 0
    header_line = next((line for line in lines if "|" in line), "")
    header = [cell.strip().lower() for cell in header_line.strip().strip("|").split("|")]
    code_idx = next((i for i, cell in enumerate(header) if "code" in cell), None)
    title_idx = next(
        (
            i
            for i, cell in enumerate(header)
            if "course" in cell and "units" not in cell and "code" not in cell
        ),
        None,
    )
    if title_idx is None:
        title_idx = next((i for i, cell in enumerate(header) if "title" in cell), None)
    if title_idx is None:
        title_idx = next((i for i, cell in enumerate(header) if "subject" in cell), None)
    units_idx = next((i for i, cell in enumerate(header) if "unit" in cell), None)
    for cells, evidence in rows:
        if title_idx is None or title_idx >= len(cells):
            continue
        title = cells[title_idx]
        code = cells[code_idx] if code_idx is not None and code_idx < len(cells) else ""
        if not code:
            code_match = re.match(rf"^({_CODE})\s+", title, re.I)
            if code_match:
                code = code_match.group(1)
                title = title[code_match.end() :]
        units = cells[units_idx] if units_idx is not None and units_idx < len(cells) else None
        if units:
            units = units.strip()
            if not re.match(r"^\d+(?:\.\d+)?$", units):
                units = None
        _add(
            bucket,
            program_code=program_code,
            code=code,
            title=title,
            units=units,
            evidence=evidence,
        )
    return sum(1 for _ in rows)


def extract_courses(markdown: str) -> CourseExtractionResult:
    """Extract course entries from a CMO markdown document, conservatively.

    Provenance is kept in ``evidence``. Sources of rows:
    - real markdown pipe tables with course/code/subject/units headers;
    - explicit ``CODE — Title`` lines and ``Title N units`` lines;
    - explicit ``GE 1 3`` style tokens in flattened program-of-study lines.

    OCR-derived program-of-study tables are often flattened into one line by the
    upstream Markdown pass; only explicit code+units tokens are taken from those.
    """
    if not markdown or not markdown.strip():
        return CourseExtractionResult(
            [],
            {
                "method": "none",
                "tables_seen": 0,
                "courses_found": 0,
                "warnings": ["empty markdown"],
            },
        )

    lines = markdown.splitlines()
    program_code = _extract_program_code(markdown)
    bucket: dict[tuple[str, str], ExtractedCourse] = {}
    methods: set[str] = set()
    warnings: list[str] = []

    table_rows = _table_courses(lines, program_code, bucket)
    if table_rows:
        methods.add("tables")

    if _title_lines(lines, program_code, bucket):
        methods.add("course_title_lines")

    skip_unit_lines = False
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            skip_unit_lines = bool(_EQUIPMENT_HEADING_RE.search(stripped))
            continue
        if "|" in line and not _PROGRAM_OF_STUDY_RE.search(stripped):
            continue
        code_match = _CODE_LINE_RE.match(stripped)
        if code_match:
            title = code_match.group("title")
            title = re.split(r"\s+[-–—]\s+", title, maxsplit=1)[0]
            units = code_match.group("units") or code_match.group("units2")
            _add(
                bucket,
                program_code=program_code,
                code=code_match.group("code"),
                title=title,
                units=units,
                evidence=stripped,
            )
            methods.add("code_lines")
            continue
        units_matches = list(_UNITS_INLINE_RE.finditer(stripped))
        if units_matches and not skip_unit_lines:
            for match in units_matches:
                title = match.group("title")
                try:
                    units_value = float(match.group("units"))
                except ValueError:
                    continue
                if units_value > 6 or _UNITS_BAD_TITLE.search(title) or len(title.split()) > 10:
                    continue
                if _EQUIPMENT_TITLE_RE.search(title):
                    continue
                if title.lower().startswith(
                    (
                        "total",
                        "minimum",
                        "maximum",
                        "first",
                        "second",
                        "unit",
                        "units",
                        "for ",
                        "lecture",
                        "laboratory",
                        "number",
                        "no.",
                    )
                ):
                    continue
                if title.lower().endswith("only") or title.lower().endswith("only)"):
                    continue
                _add(
                    bucket,
                    program_code=program_code,
                    code="",
                    title=title,
                    units=match.group("units"),
                    evidence=stripped,
                )
                methods.add("unit_lines")
            continue

        if _PROGRAM_OF_STUDY_RE.search(stripped) and ("course units" in stripped.lower()):
            found_any = False
            for token in _CODE_UNIT_TOKEN_RE.finditer(stripped):
                code = f"{token.group(1)} {token.group(2)}"
                _add(
                    bucket,
                    program_code=program_code,
                    code=code,
                    title=code,
                    units=token.group(3),
                    evidence=stripped,
                )
                found_any = True
            if found_any:
                methods.add("program_of_study_tokens")
            else:
                warnings.append(
                    "program-of-study line had no explicit code+units tokens; OCR table left unparsed"
                )

    courses = sorted(
        bucket.values(), key=lambda item: (item.course_code, item.course_title.lower())
    )
    if not courses:
        warnings.append("no parseable course rows; document may need OCR-table parsing or LLM")
    return CourseExtractionResult(
        courses=courses,
        diagnostics={
            "method": "+".join(sorted(methods)) or "none",
            "tables_seen": table_rows,
            "courses_found": len(courses),
            "program_code": program_code,
            "warnings": warnings[:10],
        },
    )
