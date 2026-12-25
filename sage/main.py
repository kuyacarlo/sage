from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import Any

import fastmcp
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastmcp.utilities.lifespan import combine_lifespans

fastmcp.settings.show_server_banner = False

from sage.config import settings  # noqa: E402
from sage.database import db  # noqa: E402
from sage.mcp.server import mcp as mcp_server  # noqa: E402
from sage.routers import study  # noqa: E402
from sage.services.study import NotFoundError  # noqa: E402
from sage.upstream.cmo import UpstreamError, UpstreamNotFound  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
logger = logging.getLogger("sage")


@asynccontextmanager
async def lifespan(app: Any):
    await db.connect()
    logger.info("SAGE is ready")
    yield
    await db.disconnect()


mcp_app = mcp_server.http_app(path="/")

app = FastAPI(
    title=settings.project_name,
    description="SAGE — study layer over CHED CMO data",
    lifespan=combine_lifespans(lifespan, mcp_app.lifespan),
)

app.include_router(study.router)
app.mount("/mcp-server", mcp_app)


@app.exception_handler(NotFoundError)
async def handle_not_found(_: Request, exc: NotFoundError) -> JSONResponse:
    return JSONResponse(status_code=404, content={"error": str(exc)})


@app.exception_handler(UpstreamNotFound)
async def handle_upstream_not_found(_: Request, exc: UpstreamNotFound) -> JSONResponse:
    return JSONResponse(status_code=404, content={"error": str(exc)})


@app.exception_handler(UpstreamError)
async def handle_upstream_error(_: Request, exc: UpstreamError) -> JSONResponse:
    return JSONResponse(status_code=502, content={"error": str(exc)})


@app.exception_handler(ValueError)
async def handle_value_error(_: Request, exc: ValueError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"error": str(exc)})


@app.get("/health")
async def health_check():
    return {"status": "ok", "project": settings.project_name}


@app.get("/")
async def root():
    return {
        "name": settings.project_name,
        "description": "Downstream study layer over CHED CMO data",
        "docs": "/docs",
        "mcp": "/mcp-server",
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("sage.main:app", host=settings.host, port=settings.port)
