#!/usr/bin/env python3
"""sage/services/etl/seeder.py - Sage ETL Seeder Module

Seed cmo_records and related tables from the CHED CMO dataset or
external sources (Gaffa API). Provides the core seeding logic for
the SAGE application.

Dependencies:
- sage.database: get_db() context manager
- sage.models.cmo: CMORecordCreate, CMORecord, FailedExtraction
- sage.services.etl.load_cmo_dataset: seed_from_dataset, get_dataset_stats (local dataset)
"""

from typing import Any

from pydantic import ValidationError

from sage.database import get_db
from sage.models.cmo import CMORecordCreate

# Gaffa API pipeline is retired; use seed_from_dataset() / load_dataset_into_db() instead.
# The search_and_extract_cmo import has been removed.


PROGRAM_NAME_MAP = {
    "BSCPE": "Bachelor of Science in Computer Engineering",
    "BSCS": "Bachelor of Science in Computer Science",
    "BSIT": "Bachelor of Science in Information Technology",
    "BSIS": "Bachelor of Science in Information Systems",
    "BSECE": "Bachelor of Science in Electronics Engineering",
    "BSIE": "Bachelor of Science in Industrial Engineering",
    "BSA": "Bachelor of Science in Accountancy",
    "BSCE": "Bachelor of Science in Civil Engineering",
    "BSPY": "Bachelor of Science in Psychology",
    "BSN": "Bachelor of Science in Nursing",
}


UPSERT_SQL = """INSERT INTO cmo_records (
    program_code, cmo_reference, academic_year, classification,
    year_level, semester, course_code, course_title,
    competency_tags, source
) VALUES (
    $1, $2, $3, $4, $5, $6, $7, $8, $9, $10
) ON CONFLICT (program_code, cmo_reference, course_code)
DO UPDATE SET
    course_title     = EXCLUDED.course_title,
    competency_tags  = EXCLUDED.competency_tags,
    academic_year    = EXCLUDED.academic_year,
    classification   = EXCLUDED.classification,
    year_level       = EXCLUDED.year_level,
    semester         = EXCLUDED.semester;
"""


FAILED_SQL = """INSERT INTO failed_extractions (program_code, raw_data, error_message)
VALUES ($1, $2, $3)"""


async def upsert_records(records: list[dict], program_code: str) -> tuple[int, int]:
    """Insert or update CMO records into the database.

    Uses the upsert_sql to handle duplicates gracefully.
    Validation errors and other exceptions are recorded in failed_extractions.

    Args:
        records: List of dicts with CMO record data.
        program_code: The program code these records belong to.

    Returns:
        Tuple of (inserted_count, failed_count).
    """
    inserted, failed = 0, 0
    async with get_db() as conn:
        for record in records:
            try:
                # Use target program_code if missing in raw extraction
                prog = record.get("program_code") or program_code
                prog = prog.upper()
                record["program_code"] = prog

                # Ensure program entry exists
                prog_name = PROGRAM_NAME_MAP.get(prog, prog)
                await conn.execute(
                    """INSERT INTO programs (program_code, program_name, degree_level)
                       VALUES ($1, $2, $3)
                       ON CONFLICT (program_code) DO NOTHING""",
                    prog,
                    prog_name,
                    "Undergraduate",
                )

                # Sanitize noisy semester/year data
                if "semester" in record and record["semester"] is not None:
                    if record["semester"] < 1:
                        record["semester"] = None
                if "year_level" in record and record["year_level"] is not None:
                    if record["year_level"] < 1:
                        record["year_level"] = None

                validated = CMORecordCreate(**record)
                await conn.execute(
                    UPSERT_SQL,
                    validated.program_code,
                    validated.cmo_reference or "N/A",
                    validated.academic_year,
                    validated.classification,
                    validated.year_level,
                    validated.semester,
                    validated.course_code.upper(),  # Caps in DB
                    validated.course_title,
                    validated.competency_tags,
                    validated.source,
                )
                inserted += 1
            except (ValidationError, Exception) as e:
                await conn.execute(FAILED_SQL, program_code, str(record), str(e))
                failed += 1

    return inserted, failed


async def seed_program(program_code: str) -> dict:
    """DEPRECATED: the Gaffa API pipeline has been retired.

    Use seed_from_dataset() instead, which reads the locally-hosted
    CHED CMO dataset and needs no external API key.

    Args:
        program_code: The program code that would have been seeded.

    Returns:
        Dict announcing the deprecation.
    """
    message = (
        "seed_program() is deprecated: the Gaffa API pipeline was replaced by "
        "the local CHED CMO dataset. Use seed_from_dataset() instead."
    )
    print(f"[seeder] {message}")
    return {"status": "deprecated", "program": program_code, "message": message}


async def seed_from_dataset(program_code: str | None = None) -> dict:
    """Seed programs from the local CHED CMO dataset.

    This replaces the external Gaffa API pipeline with the locally-hosted
    CHED CMO dataset at /home/kaoru/Desktop/Data/cmo/ched-cmo-search/.

    Args:
        program_code: Optional program code filter. If omitted, all programs
                      from the dataset are loaded.

    Returns:
        Dict with status and inserted/failed counts.
    """
    from sage.services.etl.load_cmo_dataset import load_dataset_into_db

    result = await load_dataset_into_db(program_code=program_code)
    print(f"[dataset] Loaded CMO records: inserted={result['inserted']}, failed={result['failed']}")
    return result


def get_dataset_stats() -> dict[str, Any]:
    """Return statistics about the local CHED CMO dataset.

    Useful for API endpoints or admin UI to inform users about dataset coverage.
    """
    from sage.services.etl.load_cmo_dataset import get_dataset_stats as _stats

    return _stats()
