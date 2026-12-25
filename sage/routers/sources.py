import logging

import httpx
from fastapi import APIRouter, BackgroundTasks, HTTPException
from pydantic import BaseModel

from sage.services.ingest.cmo_sources import (
    SourceKind,
    ingest_prepared,
    prepare_source,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/sources", tags=["Sources"])


class SourceRequest(BaseModel):
    url: str
    force: bool = False


@router.post("")
async def create_source(payload: SourceRequest, background_tasks: BackgroundTasks):
    """Ingest CHED CMO documents from a listing page, index or single PDF URL."""
    try:
        prepared = await prepare_source(payload.url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"failed to fetch source: {exc}") from exc

    if prepared.kind is SourceKind.pdf:
        try:
            return await ingest_prepared(prepared, force=payload.force)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail=f"failed to fetch PDF: {exc}") from exc

    async def _run_ingest() -> None:
        try:
            summary = await ingest_prepared(prepared, force=payload.force)
            logger.info("source ingestion finished: %s", summary)
        except Exception:
            logger.exception("source ingestion failed for %s", payload.url)

    background_tasks.add_task(_run_ingest)
    return {
        "status": "ingestion_started",
        "source_type": prepared.kind.value,
        "discovered": len(prepared.entries),
    }
