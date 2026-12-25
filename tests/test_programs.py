from __future__ import annotations

from sage.programs import parse_program_title, select_programs

VALID = [
    (
        "Policies, Standards, and Guidelines for the Bachelor of Science in Manufacturing Engineering (BSMfgE) Program Effective Academic Year 2026-2027",
        "Bachelor of Science in Manufacturing Engineering (BSMfgE)",
    ),
    (
        "Policies and Guidelines for the Bachelor of Engineering Technology (BET) Program",
        "Bachelor of Engineering Technology (BET)",
    ),
    (
        "Revised Policies, Standards and Guidelines for Associate in Radiologictechnology Education (ART) Program",
        "Associate in Radiologictechnology Education (ART)",
    ),
    (
        "Revised Policies, Standards, and Guideline for Associate in Computer Technology (ACT) Degree Program",
        "Associate in Computer Technology (ACT)",
    ),
    (
        "Policies, Standards, and Guidelines for the Bachelor of Science in Midwifery Program (BSM)",
        "Bachelor of Science in Midwifery (BSM)",
    ),
    (
        "Policies, Standards and Guidelines (PSG) for the Bachelor of Science in Physics (BS Physics) and Bachelor of Science in Applied Physics (BS Applied Physics) Program",
        "Bachelor of Science in Physics (BS Physics) and Bachelor of Science in Applied Physics (BS Applied Physics)",
    ),
]

INVALID = [
    "Amendment to CHED Memorandum Order No. 15, Series of 2019 on Policies, Standards, and Guidelines for Graduate Programs",
    "Guidelines for the Support and Development of Higher Education Institutions (HEIs) for the Opening and Existing Bachelor of Science in Radiologic Technology Program – Project SIBOL for Radiologic Technology Program",
    "Policies, Standards and Guidelines for the Implementation of the National Merchant Marine Aptitude Test (NaMMAT)",
    "Enhanced Policies, Standards and Guidelines (PSGs) on Student Internship Abroad Program (SIAP)",
    "Moratorium on the Opening of New Bachelor of Science in Marine Transportation and Bachelor of Science in Marine Engineering Programs",
    "Policies, Standards and Guidelines on the Grant of Institutional Recognition as a Higher Education Institution to Local Universities and Colleges (LUCs)",
    "Guidelines on the Lifting of Moratorium on the Offering of New Bachelor of Science in Nursing (BSN) Program",
    "Guidelines on the Conduct of Practicum Activities for Bachelor of Science in Tourism Management (BSTM) and Bachelor of Science in Hospitality Management (BSHM)",
    "Guidelines on the Implementation of Flexible Learning Options and Gradual Reopening of Campuses for limited Face-to-face Classes",
    "Addendum to CHED Memorandum Order No. 67, Series 2017 Entitled “Revised Policies, Standards and Guidelines for the Bachelor of Science in Marine Transportation”",
    "Integration of Peace Studies into the relevant Higher Education Curricula",
    "Policies, Standards and Guidelines for Graduate Programs",
]


def test_parse_program_title_accepts_and_cleans_program_psgs():
    for raw, expected in VALID:
        assert parse_program_title(raw) == expected


def test_parse_program_title_rejects_non_program_cmos():
    for raw in INVALID:
        assert parse_program_title(raw) is None, raw


def test_select_programs_dedupes_and_keeps_first_by_program():
    items = [
        {
            "id": "a",
            "cmo_reference": "CMO No. 15, Series of 2017",
            "year": 2017,
            "title": "Policies, Standards and Guidelines (PSGs) for the Bachelor of Science in Nursing (BSN) Program",
        },
        {
            "id": "b",
            "cmo_reference": "CMO No. 19, Series of 2022",
            "year": 2022,
            "title": "Guidelines on the Lifting of Moratorium on the Offering of New Bachelor of Science in Nursing (BSN) Program",
        },
        {
            "id": "c",
            "cmo_reference": "CMO No. 20, series of 2025",
            "year": 2025,
            "title": "Policies and Guidelines for the Bachelor of Engineering Technology (BET) Program",
        },
        {
            "id": "d",
            "cmo_reference": "CMO No. 99, Series of 2017",
            "year": 2017,
            "title": "Policies, Standards and Guidelines for the Bachelor of Science in Nursing Program",
        },
    ]
    out = select_programs(items, limit=10)
    titles = [item["title"] for item in out]
    assert titles == [
        "Bachelor of Science in Nursing (BSN)",
        "Bachelor of Engineering Technology (BET)",
    ]
    assert out[0]["raw_title"].startswith("Policies, Standards and Guidelines")
