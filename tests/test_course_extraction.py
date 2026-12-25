from __future__ import annotations

import json
from pathlib import Path

from sage.extract.courses import extract_courses

FIXTURES = Path(__file__).parent / "fixtures" / "courses"

SYNTHETIC_TABLE = """# CMO No. 42, Series of 2025 — Bachelor of Science in Computer Science (BSCS)

## Sample Curriculum

| Course Code | Course Title | Units | Classification |
| --- | --- | --- | --- |
| CS 101 | Introduction to Computing | 3 | Core |
| CS 102 | Data Structures and Algorithms | 3 | Core |
| GE 1 | Understanding the Self | 3 | GE |

## Course List

- CS 201 — Discrete Mathematics — 3 units
- CS 202: Operating Systems (3 units)
- Algorithms in Practice 3 units
"""


def test_markdown_table_and_code_lines_extracted_with_provenance():
    result = extract_courses(SYNTHETIC_TABLE)
    by_title = {course.course_title: course for course in result.courses}

    assert "Introduction to Computing" in by_title
    intro = by_title["Introduction to Computing"]
    assert intro.course_code.upper() == "CS 101"
    assert intro.units == "3"
    assert intro.program_code == "BSCS"
    assert "CS 101" in (intro.evidence or "")
    assert "tables" in result.diagnostics["method"]

    assert by_title["Introduction to Computing"].classification is None
    assert "Data Structures and Algorithms" in by_title
    assert by_title["Discrete Mathematics"].course_code.upper() == "CS 201"
    assert by_title["Operating Systems"].course_code.upper() == "CS 202"
    assert by_title["Algorithms in Practice"].units == "3"
    assert result.diagnostics["tables_seen"] >= 1
    assert result.diagnostics["courses_found"] == len(result.courses)


def test_empty_or_noise_markdown_returns_empty_with_diagnostics():
    assert extract_courses("").courses == []
    noisy = "# CMO No. 1, Series of 2020\n\nThis memorandum covers policies for all HEIs.\nTotal 107 units.\n"
    result = extract_courses(noisy)
    assert result.courses == []
    assert result.diagnostics["method"] == "none"
    assert result.diagnostics["warnings"]


def test_real_cmo38_extracts_program_of_study_codes():
    payload = json.loads((FIXTURES / "cmo38_s2017.json").read_text(encoding="utf-8"))
    result = extract_courses(payload["markdown"])
    codes = {course.course_code for course in result.courses}
    assert result.diagnostics["program_code"] == "BA History"
    assert "GE 1" in codes
    assert "NSTP 1" in codes
    assert all(course.evidence for course in result.courses)
    assert any("program_of_study_tokens" in result.diagnostics["method"] for _ in [0])


def test_course_descriptions_and_lab_equipment_are_not_courses():
    markdown = """# CMO No. 16, Series of 2025

## Course Specifications

Course Name STATICS OF RIGID BODIES The course deals with the forces acting on non-moving bodies. It covers
Course Credits 3 units

Course Name The course deals with the forces acting on bodies in motion. It includes
Course Credits 3 units

## ANNEX IV — LABORATORY REQUIREMENTS FOR BS METALLURGICAL ENGINEERING

2. Fire Assaying of Ores crusher 1 unit
3. Determination of gold in Bunsen burner 1 unit
"""
    result = extract_courses(markdown)
    titles = [course.course_title for course in result.courses]
    assert "STATICS OF RIGID BODIES" in titles
    assert not any("The course deals" in title for title in titles)
    assert not any("Bunsen burner" in title for title in titles)
    assert not any("crusher" in title.lower() for title in titles)


def test_real_cmo74_extracts_beed_annex_course_titles():
    payload = json.loads((FIXTURES / "cmo74_s2017.json").read_text(encoding="utf-8"))
    result = extract_courses(payload["markdown"])
    titles = {course.course_title for course in result.courses}
    assert result.diagnostics["program_code"] == "BEEd"
    assert "course_title_lines" in result.diagnostics["method"]
    assert "The Child and Adolescent Learners and Learning Principles" in titles
    assert "The Teaching Profession" in titles
    assert "Content and Pedagogy in the Mother-tongue" in titles
    assert "Teaching Arts in the Elementary Grades" in titles
    assert "Research in Teaching" in titles
    assert "Course Credit" not in titles
    assert "Elective" not in titles
    assert all(course.evidence for course in result.courses)
    assert len(result.courses) >= 20


def test_real_cmo30_extracts_unit_listed_course_titles():
    payload = json.loads((FIXTURES / "cmo30_s2004.json").read_text(encoding="utf-8"))
    result = extract_courses(payload["markdown"])
    titles = {course.course_title for course in result.courses}
    assert "Child and Adolescent Development" in titles
    assert "Facilitating Learning" in titles
    assert "unit_lines" in result.diagnostics["method"]
    assert not any(title.lower().endswith("only)") for title in titles)
