"""Thin async client for the upstream kurso CHED CMO API.

SAGE is strictly downstream: it never owns, ingests, or indexes the corpus.
The upstream is being re-architected, so this client keeps the base URL
configurable and parses optional fields tolerantly.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

import httpx
from pydantic import BaseModel

from sage.config import settings
from sage.models.study import CmoDocument


class UpstreamError(Exception):
    """Upstream kurso returned an error or an unusable response."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class UpstreamNotFound(UpstreamError):
    """Upstream kurso could not find the requested document/reference."""


class CmoSearchItem(BaseModel):
    id: str
    cmo_reference: str
    title: str
    year: int | None = None
    category: str | None = None
    snippet: str = ""
    source_url: str | None = None
    url: str | None = None


def _normalize_reference(value: str) -> str:
    return " ".join(value.lower().replace("series of", "s.").split())


def _is_uuid(value: str) -> bool:
    try:
        UUID(value)
        return True
    except ValueError:
        return False


class CmoClient:
    def __init__(
        self,
        base_url: str | None = None,
        timeout: float | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = (base_url or settings.kurso_api_base_url).rstrip("/")
        self.timeout = timeout if timeout is not None else settings.kurso_api_timeout_seconds
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=self.timeout,
            transport=transport,
            headers={"User-Agent": "sage-study-layer/0.2"},
        )

    async def __aenter__(self) -> CmoClient:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        try:
            response = await self._client.get(path, params=params)
        except httpx.HTTPError as exc:
            raise UpstreamError(f"kurso request failed: {exc}") from exc
        if response.status_code == 404:
            raise UpstreamNotFound(f"not found upstream: {path}", status_code=404)
        if response.status_code >= 400:
            detail = response.text[:300]
            raise UpstreamError(
                f"kurso returned {response.status_code}: {detail}",
                status_code=response.status_code,
            )
        try:
            return response.json()
        except ValueError as exc:
            raise UpstreamError("kurso returned invalid JSON") from exc

    def _search_item(self, raw: dict[str, Any]) -> CmoSearchItem:
        year = raw.get("year")
        try:
            year_value = int(year) if year is not None else None
        except (TypeError, ValueError):
            year_value = None
        return CmoSearchItem(
            id=str(raw.get("id", "")),
            cmo_reference=str(raw.get("cmo_reference", "")),
            title=str(raw.get("title", "")),
            year=year_value,
            category=raw.get("category"),
            snippet=str(raw.get("snippet", "") or ""),
            source_url=raw.get("source_url"),
            url=raw.get("url"),
        )

    async def search(
        self,
        query: str,
        *,
        year: int | None = None,
        category: str | None = None,
        limit: int = 10,
    ) -> list[CmoSearchItem]:
        query = query.strip()
        if not query:
            raise ValueError("search query must not be empty")
        limit = max(1, min(int(limit), 10))
        params: dict[str, Any] = {"dataset": "cmo", "q": query[:500], "limit": limit}
        if year is not None:
            params["year"] = year
        if category:
            params["category"] = category
        payload = await self._get("/api/v1/search", params=params)
        items = payload.get("items", []) if isinstance(payload, dict) else []
        return [self._search_item(item) for item in items if isinstance(item, dict)]

    async def list_documents(
        self,
        *,
        year: int | None = None,
        category: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[CmoSearchItem]:
        limit = max(1, min(int(limit), 100))
        params: dict[str, Any] = {"limit": limit, "offset": max(0, int(offset))}
        if year is not None:
            params["year"] = year
        if category:
            params["category"] = category
        payload = await self._get("/api/v1/documents", params=params)
        items = payload.get("items", []) if isinstance(payload, dict) else []
        return [self._search_item(item) for item in items if isinstance(item, dict)]

    async def get_document(self, document_id: str) -> CmoDocument:
        raw = await self._get(f"/api/v1/documents/{document_id}")
        if not isinstance(raw, dict):
            raise UpstreamError("kurso document response was not an object")
        year = raw.get("year")
        try:
            year_value = int(year) if year is not None else None
        except (TypeError, ValueError):
            year_value = None
        text_length = raw.get("text_length")
        try:
            text_length_value = int(text_length) if text_length is not None else None
        except (TypeError, ValueError):
            text_length_value = None
        return CmoDocument(
            id=str(raw.get("id", document_id)),
            cmo_reference=str(raw.get("cmo_reference", "")),
            title=str(raw.get("title", "")),
            year=year_value,
            category=raw.get("category"),
            source_url=raw.get("source_url"),
            markdown=str(raw.get("markdown", "") or ""),
            fulltext_url=raw.get("fulltext_url"),
            text_length=text_length_value,
        )

    async def get_fulltext(self, document_id: str) -> str:
        try:
            response = await self._client.get(f"/api/fulltext/cmo/{document_id}")
        except httpx.HTTPError as exc:
            raise UpstreamError(f"kurso request failed: {exc}") from exc
        if response.status_code == 404:
            raise UpstreamNotFound(f"fulltext not found upstream: {document_id}", 404)
        if response.status_code >= 400:
            raise UpstreamError(
                f"kurso returned {response.status_code}: {response.text[:300]}",
                status_code=response.status_code,
            )
        try:
            payload = response.json()
        except ValueError:
            return response.text
        if isinstance(payload, dict):
            return str(payload.get("text", "") or "")
        if isinstance(payload, str):
            return payload
        return response.text

    async def resolve(self, id_or_reference: str) -> CmoDocument:
        value = id_or_reference.strip()
        if not value:
            raise ValueError("document id or CMO reference must not be empty")
        if _is_uuid(value):
            return await self.get_document(value)

        items = await self.search(value, limit=10)
        target = _normalize_reference(value)
        chosen = next(
            (item for item in items if _normalize_reference(item.cmo_reference) == target),
            None,
        )
        if chosen is None:
            # Tolerate shorthand like "CMO 30 s2004" vs "CMO No. 30, Series of 2004".
            digits = "".join(ch for ch in value if ch.isdigit())
            if digits:
                chosen = next(
                    (
                        item
                        for item in items
                        if digits in "".join(ch for ch in item.cmo_reference if ch.isdigit())
                    ),
                    None,
                )
        if chosen is None:
            raise UpstreamNotFound(f"no CMO matches reference: {id_or_reference}", 404)
        return await self.get_document(chosen.id)
