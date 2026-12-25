# sage/services/mcp_tools/mcp_server.py

from fastmcp import FastMCP

from sage.services import cmo_documents
from sage.services.agent import SAGE_SYSTEM_PROMPT
from sage.services.ingest import cmo_sources
from sage.services.mcp_tools import commons, sensor, tasks, workspace

mcp = FastMCP("SAGE")


@mcp.prompt
def sage_system_prompt() -> str:
    """SAGE system prompt for academic co-pilot behavior"""
    return SAGE_SYSTEM_PROMPT


@mcp.prompt
def breakdown_system_prompt() -> str:
    """Breakdown system prompt for academic co-pilot behavior"""
    return tasks.BREAKDOWN_SYSTEM_PROMPT


@mcp.resource("commons://programs")
async def list_programs() -> list:
    """List all available programs in Ghost Commons"""
    return await commons.programs()


@mcp.resource("commons://topics")
async def list_topics() -> list:
    """List all available topics in Ghost Commons"""
    return await commons.topics()


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True})
async def get_commons_tree(program_code: str, year_level: int, semester: int) -> dict:
    """Fetch curriculum from Ghost Commons for a program"""
    return await commons.get_commons_tree(program_code.upper(), year_level, semester)


@mcp.tool(annotations={"destructiveHint": False, "idempotentHint": True})
async def create_semester_tree(
    program_code: str, year_level: int, semester: int, workspace_id: str
) -> dict:
    """Build Notion workspace for a semester"""
    return await workspace.create_semester_tree(
        program_code.upper(), year_level, semester, workspace_id=workspace_id
    )


@mcp.tool(annotations={"destructiveHint": False})
async def breakdown_task(
    task_id: str, task_title: str, workspace_id: str, task_notes: str = "none"
) -> dict:
    """Split an overwhelming task into micro-steps"""
    return await tasks.breakdown_task(task_id, task_title, task_notes, workspace_id)


@mcp.tool(annotations={"readOnlyHint": True})
async def get_weekly_load(workspace_id: str, week_start_date: str) -> dict:
    """Calculate current week cognitive load score"""
    return await sensor.get_weekly_load(workspace_id, week_start_date)


@mcp.tool(annotations={"destructiveHint": False})
async def block_calendar_slot(workspace_id: str, date: str, label: str) -> dict:
    """Create protected recovery block on Notion calendar"""
    return await sensor.block_calendar_slot(workspace_id, date, label)


@mcp.tool(annotations={"readOnlyHint": True})
async def get_dismissed_blocks(workspace_id: str, week: str) -> dict:
    """Check if user dismissed a burnout block this week"""
    return await sensor.get_dismissed_blocks(workspace_id, week)


@mcp.resource("cmo://{cmo_reference}")
async def read_cmo_document(cmo_reference: str) -> str:
    """Full extracted text of one CHED CMO document"""
    text = await cmo_documents.get_cmo_text(cmo_reference)
    if text is None:
        raise ValueError(f"CMO document not found: {cmo_reference}")
    return text


@mcp.tool(annotations={"destructiveHint": False, "idempotentHint": True})
async def ingest_source(url: str, force: bool = False) -> dict:
    """Ingest CHED CMO documents from a year listing page, index CSV/JSONL, or PDF URL"""
    return await cmo_sources.ingest_source(url, force=force)


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True})
async def search_cmo(
    query: str,
    year_min: int | None = None,
    year_max: int | None = None,
    category: str | None = None,
) -> list[dict]:
    """Search CHED CMO documents by text or metadata"""
    return await cmo_documents.search_cmo(
        query,
        year_min=year_min,
        year_max=year_max,
        category=category,
    )


@mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True})
async def get_cmo(cmo_reference: str, offset: int = 0, limit_chars: int = 20000) -> dict:
    """Fetch metadata and a text slice of one CHED CMO document"""
    document = await cmo_documents.get_cmo(cmo_reference, offset=offset, limit_chars=limit_chars)
    if document is None:
        raise ValueError(f"CMO document not found: {cmo_reference}")
    return document
