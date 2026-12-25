from fastapi import APIRouter, Depends, HTTPException, Query

from sage.database import get_db_pool
from sage.models.cmo import CMORecord
from sage.routers.notion_auth import get_session_id
from sage.services.cmo_documents import get_cmo, search_cmo

router = APIRouter(prefix="/commons", tags=["Ghost Commons API"])


@router.get("/programs")
async def get_programs():
    """Returns a list of all distinct program codes."""
    pool = await get_db_pool()
    query = "SELECT DISTINCT program_code FROM programs ORDER BY program_code"

    async with pool.acquire() as connection:
        records = await connection.fetch(query)

    return {"programs": [record["program_code"] for record in records]}


@router.get("/documents/search")
async def search_cmo_documents(
    q: str = Query(..., min_length=1, description="Search query"),
    year_min: int | None = None,
    year_max: int | None = None,
    category: str | None = None,
    limit: int = Query(20, ge=1, le=100),
):
    """Search CMO documents by text or metadata."""
    return await search_cmo(
        q,
        year_min=year_min,
        year_max=year_max,
        category=category,
        limit=limit,
    )


@router.get("/documents/{cmo_reference}")
async def get_cmo_document(
    cmo_reference: str,
    offset: int = Query(0, ge=0),
    limit_chars: int = Query(20000, ge=1, le=200000),
):
    """Return metadata and a text slice of one CMO document."""
    document = await get_cmo(cmo_reference, offset=offset, limit_chars=limit_chars)
    if document is None:
        raise HTTPException(status_code=404, detail="CMO document not found")
    return document


@router.get("/tree", response_model=list[CMORecord])
async def get_commons_tree(
    program_code: str, year_level: int, semester: int, workspace_id: str = Depends(get_session_id)
):
    """Returns the CMO records for a specific program, year, and semester."""
    pool = await get_db_pool()
    query = """
        SELECT * FROM cmo_records
        WHERE program_code = $1 AND year_level = $2 AND semester = $3
    """

    async with pool.acquire() as connection:
        records = await connection.fetch(query, program_code, year_level, semester)

    if not records:
        raise HTTPException(status_code=404, detail="No records found for the given criteria.")

    return [dict(record) for record in records]


@router.get("/search", response_model=list[CMORecord])
async def search_commons(
    q: str = Query(..., description="Search query"), workspace_id: str = Depends(get_session_id)
):
    """Searches courses by title or competency tag."""
    pool = await get_db_pool()
    query = """
        SELECT * FROM cmo_records
        WHERE course_title ILIKE $1 OR $2 = ANY(competency_tags)
        LIMIT 20
    """

    # We use ILIKE '%{q}%' for the title, but exact match for the array element
    search_term = f"%{q}%"

    async with pool.acquire() as connection:
        records = await connection.fetch(query, search_term, q)

    return [dict(record) for record in records]
