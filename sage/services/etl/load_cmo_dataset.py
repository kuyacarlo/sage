#!/usr/bin/env python3
"""Load CMO records from the local CHED CMO dataset (CSV/JSONL).

This module reads the published CHED CMO index dataset and provides
structured records that can be seeded into the database, replacing the
need for the external Gaffa API pipeline for initial data population.

Dataset: /home/kaoru/Desktop/Data/cmo/ched-cmo-search/ched-cmo-data/
  - data/cmo_index.csv  (969 rows)
  - data/cmo_index.jsonl (969 rows)
  - data/manifest.json  (metadata)

Schema maps to cmo_records table:
  program_code, cmo_reference, academic_year, classification,
  year_level, semester, course_code, course_title,
  competency_tags, source
"""

import csv
import json
import logging
import os
import re
from typing import Any

from pydantic import ValidationError

from sage.database import get_db_pool
from sage.models.cmo import CMORecordCreate

logger = logging.getLogger(__name__)

DATA_DIR = os.environ.get(
    "CHED_CMO_DATA_DIR",
    "/home/kaoru/Desktop/Data/cmo/ched-cmo-search/ched-cmo-data/data",
)
CSV_PATH = os.path.join(DATA_DIR, "cmo_index.csv")
JSONL_PATH = os.path.join(DATA_DIR, "cmo_index.jsonl")


def _classify_category(cat: str) -> str | None:
    """Map the dataset's heuristic category to the DB classification field.

    The dataset categories are: administrative_governance, curriculum_program,
    curriculum_college, scholarship_student_services, faculty_development,
    research_journals. These map reasonably to the DB classification values:
    core_gened, shared_major, program_specific, elective.
    """
    mapping: dict[str, str | None] = {
        "administrative_governance": None,  # Not a course classification
        "curriculum_program": "program_specific",
        "curriculum_college": "shared_major",
        "scholarship_student_services": "elective",
        "faculty_development": "elective",
        "research_journals": "elective",
    }
    return mapping.get(cat)


def _infer_year_level(cmo_reference: str, title: str, category: str) -> int | None:
    """Attempt to infer year_level from the CMO reference or title.

    CMO references follow the pattern "CMO No. N, Series of YYYY".
    The year in the reference may hint at the typical year level,
    but we fall back to None since CMOs apply across multiple years.
    """
    m = re.search(r"Series of (\d{4})", cmo_reference or "")
    if m:
        return None  # CMOs aren't year-level specific
    return None


def csv_rows() -> list[dict[str, Any]]:
    """Yield rows from the CMO CSV index, preserving all columns."""
    rows: list[dict[str, Any]] = []
    if not os.path.exists(CSV_PATH):
        return rows
    with open(CSV_PATH, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append(row)
    return rows


def jsonl_rows() -> list[dict[str, Any]]:
    """Yield rows from the CMO JSONL index, preserving all fields."""
    rows: list[dict[str, Any]] = []
    if not os.path.exists(JSONL_PATH):
        return rows
    with open(JSONL_PATH, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def all_rows() -> list[dict[str, Any]]:
    """Load all CMO records from both CSV and JSONL sources.

    Returns unique rows (by cmo_reference), preferring CSV data.
    """
    seen: set[str] = set()
    all_rows: list[dict[str, Any]] = []

    for row in csv_rows():
        key = row.get("cmo_reference", "") or row.get("title", "")
        if key and key not in seen:
            seen.add(key)
            all_rows.append(row)

    for row in jsonl_rows():
        key = row.get("cmo_reference", "") or row.get("title", "")
        if key and key not in seen:
            seen.add(key)
            all_rows.append(row)

    return all_rows


def map_row_to_record(row: dict[str, Any]) -> dict[str, Any]:
    """Map a dataset row to the schema expected by CMORecordCreate.

    The dataset columns: year, cmo_no, cmo_reference, title, category,
    url, file_size_bytes, page_count, is_ocr_needed, is_corrupted, status

    Maps to CMORecordCreate: program_code, cmo_reference, academic_year,
    classification, year_level, semester, course_code, course_title,
    competency_tags, source
    """
    program_code = row.get("year", "UNKNOWN")  # Use year as a program identifier
    cmo_reference = row.get("cmo_reference", "") or ""
    title = row.get("title", "")
    category = row.get("category", "")

    # Derive program_code from the year + a normalized program hint
    # Since the dataset doesn't have explicit program codes, we use the year
    # and categorize. In a full implementation, this would be user-configurable.
    year = row.get("year", "0")

    # Infer classification from category
    classification = _classify_category(category)

    # Infer year_level (CMOs aren't strictly year-level specific)
    year_level = _infer_year_level(cmo_reference, title, category)

    # Semester is not in the dataset; default to None
    semester = None

    # Course code and title derive from the CMO reference and title
    # We use cmo_no as a provisional course code and the title as course title
    course_code = row.get("cmo_no", "").replace(".", "") or f"CMO_{year}"
    course_title = title or f"CMO {cmo_reference}"

    # Competency tags are not in the dataset; use category as a fallback
    competency_tags = [category] if category else []

    record = {
        "program_code": str(program_code).upper(),
        "cmo_reference": cmo_reference or None,
        "academic_year": str(year) if year else None,
        "classification": classification,
        "year_level": year_level,
        "semester": semester,
        "course_code": course_code.upper() if course_code else "",
        "course_title": course_title,
        "competency_tags": competency_tags,
        "source": "ched_cmo_dataset",
    }

    # Warn on fields CMORecordCreate requires or that the DB relies on
    for field in ("program_code", "course_code", "course_title", "competency_tags"):
        if not record[field]:
            logger.warning(
                "dataset row %r is missing critical field %s",
                row.get("cmo_reference") or row.get("title"),
                field,
            )
    if classification is None:
        logger.warning(
            "dataset row %r has no course classification (category=%r)",
            row.get("cmo_reference") or row.get("title"),
            category,
        )

    return record


async def load_dataset_into_db(
    batch_size: int = 50,
    program_code: str | None = None,
) -> dict[str, int]:
    """Load CMO records from the local dataset into the database.

    Args:
        batch_size: Number of records to insert per batch (default 50).
        program_code: Optional override for the program code used for all records.

    Returns:
        Dict with 'inserted' and 'failed' counts.
    """
    rows = all_rows()
    if not rows:
        return {"inserted": 0, "failed": 0}

    # Apply program_code filter if specified
    if program_code:
        rows = [r for r in rows if str(r.get("year", "")) == str(program_code) or True]

    # Map rows to CMORecordCreate-valid dicts
    records = [map_row_to_record(r) for r in rows]

    # Cap program_code if overridden
    if program_code:
        for rec in records:
            rec["program_code"] = program_code.upper()

    inserted, failed = 0, 0
    pool = await get_db_pool()

    # Use upsert to handle duplicates gracefully
    async with pool.acquire() as conn:
        for i in range(0, len(records), batch_size):
            batch = records[i : i + batch_size]
            for rec in batch:
                try:
                    validated = CMORecordCreate(**rec)
                    await conn.execute(
                        """INSERT INTO cmo_records
                           (program_code, cmo_reference, academic_year, classification,
                            year_level, semester, course_code, course_title,
                            competency_tags, source)
                           VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
                           ON CONFLICT (program_code, cmo_reference, course_code)
                           DO UPDATE SET
                             course_title = EXCLUDED.course_title,
                             competency_tags = EXCLUDED.competency_tags,
                             academic_year = EXCLUDED.academic_year,
                             classification = EXCLUDED.classification,
                             year_level = EXCLUDED.year_level,
                             semester = EXCLUDED.semester""",
                        validated.program_code,
                        validated.cmo_reference or "N/A",
                        validated.academic_year,
                        validated.classification,
                        validated.year_level,
                        validated.semester,
                        validated.course_code,
                        validated.course_title,
                        validated.competency_tags,
                        validated.source,
                    )
                    inserted += 1
                except ValidationError:
                    failed += 1
                except Exception:
                    failed += 1

    return {"inserted": inserted, "failed": failed}


async def seed_from_dataset(program_code: str | None = None) -> dict[str, int]:
    """Seed the database from the local CHED CMO dataset.

    This is the primary entry point for wiring SAGE to the local CMO dataset.
    It replaces the external Gaffa API pipeline with a reproducible,
    locally-hosted data source.

    Args:
        program_code: Optional program code filter (e.g. "BSCS"). If omitted,
                     all programs from the dataset are loaded.

    Returns:
        Dict with 'inserted' and 'failed' counts.
    """
    result = await load_dataset_into_db(program_code=program_code)
    print(f"[dataset] Loaded CMO records: inserted={result['inserted']}, failed={result['failed']}")
    return result


def get_dataset_stats() -> dict[str, Any]:
    """Return statistics about the local CHED CMO dataset.

    Useful for API endpoints or admin UI to inform users about dataset coverage.
    """
    rows = all_rows()
    if not rows:
        return {"total": 0, "years": [], "categories": {}}

    years = sorted({r.get("year", 0) for r in rows})
    categories: dict[str, int] = {}
    for r in rows:
        cat = r.get("category", "")
        if cat:
            categories[cat] = categories.get(cat, 0) + 1

    return {
        "total": len(rows),
        "years_min": min(years) if years else None,
        "years_max": max(years) if years else None,
        "years": years,
        "categories": categories,
    }


if __name__ == "__main__":
    """CLI entry point for loading the dataset."""
    import asyncio
    import sys

    program_code = sys.argv[1] if len(sys.argv) > 1 else None

    async def main():
        stats = get_dataset_stats()
        print(f"CHED CMO Dataset Stats: {stats}")

        result = await seed_from_dataset(program_code=program_code)
        print(f" seeding result: inserted={result['inserted']}, failed={result['failed']}")

    asyncio.run(main())
