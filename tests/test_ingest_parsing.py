"""Pure parser tests for sage.services.ingest.cmo_sources."""

import pytest

from sage.services.ingest import cmo_sources
from sage.services.ingest.cmo_sources import (
    SourceKind,
    classify_url,
    parse_index_csv,
    parse_index_jsonl,
    parse_listing_html,
    parse_pdf_url,
)

LISTING_HTML = """
<html><body>
<a href="/wp-content/uploads/2025/CMO-No.22-s2025.pdf">CMO No. 22, series of 2025 &#8211; Guidelines for the Support of Students (Revised)</a>
<a href="https://legacy.ched.gov.ph/wp-content/uploads/2025/CMO-No.01-Series-of-2025.pdf">
  CMO No. 01, Series of 2025 - Research Journal Incentive Program
</a>
<a href="/wp-content/uploads/2025/CMO-No.03-s2025.pdf"><span>CMO No. 03, series of 2025: Curriculum Program Standards</span></a>
<a href="/wp-content/uploads/2025/brochure.pdf">Brochure PDF</a>
<a href="/wp-content/uploads/2025/CMO-No.04-s2024.pdf">CMO No. 04, series of 2024 - Old year</a>
<a href="/about/">About CHED</a>
</body></html>
"""


def test_classify_url_kinds_and_validation():
    assert classify_url("https://legacy.ched.gov.ph/2025-ched-memorandum-orders/") is (
        SourceKind.listing
    )
    assert classify_url("https://example.gov/cmo_index.csv") is SourceKind.index_csv
    assert classify_url("https://example.gov/cmo_index.JSONL?raw=1") is SourceKind.index_jsonl
    assert classify_url("https://example.gov/CMO-No.01-s2025.pdf") is SourceKind.pdf

    for bad in ("ftp://example.gov/a.pdf", "not a url", "/local/path.pdf", ""):
        with pytest.raises(ValueError):
            classify_url(bad)


def test_parse_listing_html_rules():
    entries = parse_listing_html(
        LISTING_HTML,
        "https://legacy.ched.gov.ph/2025-ched-memorandum-orders/",
        page_year="2025",
    )
    assert [e.cmo_reference for e in entries] == [
        "CMO No. 22, series of 2025",
        "CMO No. 1, series of 2025",
        "CMO No. 3, series of 2025",
    ]

    first = entries[0]
    assert first.title == "Guidelines for the Support of Students"
    assert first.academic_year == "2025"
    assert first.category == "scholarship_student_services"
    assert first.url == ("https://legacy.ched.gov.ph/wp-content/uploads/2025/CMO-No.22-s2025.pdf")

    second = entries[1]
    assert second.title == "Research Journal Incentive Program"
    assert second.category == "research_journals"
    assert second.url == (
        "https://legacy.ched.gov.ph/wp-content/uploads/2025/CMO-No.01-Series-of-2025.pdf"
    )

    third = entries[2]
    assert third.title == "Curriculum Program Standards"
    assert third.category == "curriculum_program"
    # The 2024 anchor is dropped because page_year is 2025.
    assert all("2024" not in e.cmo_reference for e in entries)


def test_parse_listing_html_without_page_year_includes_all_years():
    entries = parse_listing_html(LISTING_HTML, "https://legacy.ched.gov.ph/some-page/")
    assert "CMO No. 4, series of 2024" in [e.cmo_reference for e in entries]
    assert len(entries) == 4


def test_parse_listing_html_default_category():
    html = (
        '<a href="/CMO-No.05-s2025.pdf">'
        "CMO No. 5, series of 2025 - General Administrative Guidelines</a>"
    )
    [entry] = parse_listing_html(html, "https://example.gov/")
    assert entry.category == "administrative_governance"


def test_parse_index_csv_maps_rows_and_skips_unusable():
    text = (
        "year,cmo_no,cmo_reference,title,category,url\n"
        '2000,1,"CMO No. 01, Series of 2000",First CMO,administrative_governance,'
        "https://example.gov/CMO-No.01-s2000.pdf\n"
        "2001,02,,Derived Reference,,https://example.gov/CMO-No.02-s2001.pdf\n"
        "2002,3,Missing URL Row,No URL,elective,\n"
        "2003,,,No Reference or Number,elective,https://example.gov/x.pdf\n"
    )
    entries = parse_index_csv(text)
    assert len(entries) == 2

    first = entries[0]
    assert first.cmo_reference == "CMO No. 01, Series of 2000"
    assert first.academic_year == "2000"
    assert first.title == "First CMO"
    assert first.category == "administrative_governance"

    second = entries[1]
    assert second.cmo_reference == "CMO No. 2, series of 2001"
    assert second.academic_year == "2001"
    assert second.title == "Derived Reference"
    assert second.category == "administrative_governance"


def test_parse_index_jsonl_maps_rows_and_skips_unusable():
    text = "\n".join(
        [
            '{"year": 2025, "cmo_no": "07", "title": "Scholarship Grants", '
            '"url": "https://example.gov/CMO-No.07-s2025.pdf"}',
            "not json",
            "",
            '{"academic_year": "2024", "cmo_reference": "CMO No. 8, series of 2024", '
            '"title": "Faculty Training", "category": "faculty_development", '
            '"url": "https://example.gov/CMO-No.08-s2024.pdf"}',
            '{"year": 2023, "title": "No url"}',
        ]
    )
    entries = parse_index_jsonl(text)
    assert len(entries) == 2

    first = entries[0]
    assert first.cmo_reference == "CMO No. 7, series of 2025"
    assert first.academic_year == "2025"
    assert first.category == "scholarship_student_services"
    assert first.title == "Scholarship Grants"

    second = entries[1]
    assert second.cmo_reference == "CMO No. 8, series of 2024"
    assert second.academic_year == "2024"
    assert second.category == "faculty_development"


@pytest.mark.parametrize(
    ("url", "reference", "year"),
    [
        (
            "https://legacy.ched.gov.ph/wp-content/uploads/2017/10/CMO-No.01-s2000.pdf",
            "CMO No. 1, series of 2000",
            "2000",
        ),
        (
            "https://legacy.ched.gov.ph/wp-content/uploads/2025/CMO-16-Series-2025.pdf",
            "CMO No. 16, series of 2025",
            "2025",
        ),
        (
            "https://legacy.ched.gov.ph/wp-content/uploads/2025/CMO-NO.-18-S.-2025-Guidelines.pdf",
            "CMO No. 18, series of 2025",
            "2025",
        ),
    ],
)
def test_parse_pdf_url_patterns(url, reference, year):
    entry = parse_pdf_url(url)
    assert entry.cmo_reference == reference
    assert entry.academic_year == year
    assert entry.url == url
    assert entry.title


def test_parse_pdf_url_fallback_to_stem():
    entry = parse_pdf_url("https://example.gov/files/misc-handbook.pdf")
    assert entry.cmo_reference == "misc-handbook"
    assert entry.academic_year is None
    assert entry.title == "misc handbook"
    assert entry.category == "administrative_governance"


def test_parse_pdf_url_category_and_title():
    entry = parse_pdf_url("https://example.gov/CMO-NO.-18-S.-2025-Scholarship-Guidelines.pdf")
    assert entry.title == "CMO NO 18 S 2025 Scholarship Guidelines"
    assert entry.category == "scholarship_student_services"


def test_guess_category_keywords():
    assert cmo_sources.guess_category("Tuition and stipend support") == (
        "scholarship_student_services"
    )
    assert cmo_sources.guess_category("Research publication policy") == ("research_journals")
    assert cmo_sources.guess_category("Teacher education program") == ("faculty_development")
    assert cmo_sources.guess_category("State university accreditation") == ("curriculum_college")
    assert cmo_sources.guess_category("Miscellaneous") == "administrative_governance"
