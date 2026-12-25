from __future__ import annotations

from pathlib import Path

from sage.extract.syllabus import parse_syllabus

FIXTURES = Path(__file__).parent / "fixtures" / "syllabi"


def test_markdown_syllabus_metadata_and_ordered_topics():
    text = (FIXTURES / "cs102.md").read_text(encoding="utf-8")
    parsed = parse_syllabus(text)
    assert parsed.course_code == "CS 102"
    assert parsed.course_title == "Data Structures and Algorithms"
    assert parsed.title == "Data Structures and Algorithms"
    names = [topic.topic_name for topic in parsed.topics]
    assert names[:2] == ["Arrays and Lists", "Arrays and indexing"]
    assert "Linked lists" in names
    assert "Binary trees" in names
    assert "Graphs" in names
    assert "BFS and DFS" in names
    assert all(topic.topic_order == index for index, topic in enumerate(parsed.topics))
    assert all(topic.study_prompt for topic in parsed.topics)
    assert all(topic.evidence for topic in parsed.topics)
    assert not any("grading" in name.lower() for name in names)
    # Children inherit their module topic as competency.
    linked = next(topic for topic in parsed.topics if topic.topic_name == "Linked lists")
    assert linked.competency == "Arrays and Lists"
    assert parsed.diagnostics["topics_found"] == len(parsed.topics)


def test_messy_plain_text_outline_skips_boilerplate():
    text = (
        "Course Code: MATH 201\n"
        "Course Title: Linear Algebra\n"
        "Instructor: Dr. Reyes\n"
        "Email: reynes@example.edu\n"
        "Grading: 40% exams, 30% quizzes, 30% project\n"
        "Course Topics\n"
        "1. Systems of linear equations\n"
        "2. Matrix operations\n"
        "- Determinants\n"
        "- Eigenvalues and eigenvectors\n"
        "Attendance policy: three absences fail.\n"
    )
    parsed = parse_syllabus(text)
    assert parsed.course_code == "MATH 201"
    assert parsed.course_title == "Linear Algebra"
    names = [topic.topic_name for topic in parsed.topics]
    assert names == [
        "Systems of linear equations",
        "Matrix operations",
        "Determinants",
        "Eigenvalues and eigenvectors",
    ]


def test_metadata_only_returns_no_topics_and_warns():
    parsed = parse_syllabus("Course Code: CS 300\nCourse Title: Software Engineering\n")
    assert parsed.course_code == "CS 300"
    assert parsed.topics == []
    assert parsed.diagnostics["warnings"]


def test_course_hint_fallback_and_week_headings():
    text = "## Week 1: Variables and Types\n## Week 2: Control Flow\n## Week 3: Functions\n"
    parsed = parse_syllabus(text, course_hint="CS 101 — Intro to Programming")
    assert parsed.course_title == "CS 101 — Intro to Programming"
    assert [topic.topic_name for topic in parsed.topics] == [
        "Variables and Types",
        "Control Flow",
        "Functions",
    ]
