from __future__ import annotations

import httpx
import pytest

from sage.upstream.cmo import CmoClient, UpstreamError, UpstreamNotFound

DOC_ID = "8da7f0d0-214d-5a0a-978d-3bc1831ba146"


def _transport(handler):
    return httpx.MockTransport(handler)


async def test_search_sends_expected_params_and_parses_items():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        assert request.url.path == "/api/v1/search"
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "id": DOC_ID,
                        "cmo_reference": "CMO No. 30, Series of 2004",
                        "title": "Teacher Education Curriculum",
                        "year": 2004,
                        "category": "curriculum_program",
                        "snippet": "… curriculum …",
                        "source_url": "https://example.test/cmo30.pdf",
                        "url": f"/api/v1/documents/{DOC_ID}",
                    }
                ],
                "meta": {"count": 1},
            },
        )

    async with CmoClient("https://kurso.test", transport=_transport(handler)) as client:
        items = await client.search("curriculum", year=2004, category="curriculum_program", limit=5)

    assert [item.cmo_reference for item in items] == ["CMO No. 30, Series of 2004"]
    assert items[0].id == DOC_ID
    assert items[0].source_url == "https://example.test/cmo30.pdf"
    params = seen[0].url.params
    assert params["dataset"] == "cmo"
    assert params["q"] == "curriculum"
    assert params["year"] == "2004"
    assert params["category"] == "curriculum_program"
    assert params["limit"] == "5"


async def test_search_validates_query_and_clamps_limit():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"items": []})

    async with CmoClient("https://kurso.test", transport=_transport(handler)) as client:
        with pytest.raises(ValueError):
            await client.search("   ")
        await client.search("x", limit=999)
    assert seen[0].url.params["limit"] == "10"


async def test_list_documents_does_not_send_q_and_uses_offset():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"items": []})

    async with CmoClient("https://kurso.test", transport=_transport(handler)) as client:
        await client.list_documents(year=2015, limit=500, offset=20)
    params = seen[0].url.params
    assert seen[0].url.path == "/api/v1/documents"
    assert "q" not in params
    assert params["limit"] == "100"
    assert params["offset"] == "20"
    assert params["year"] == "2015"


async def test_get_document_parses_markdown_and_optional_fields():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == f"/api/v1/documents/{DOC_ID}"
        return httpx.Response(
            200,
            json={
                "id": DOC_ID,
                "cmo_reference": "CMO No. 30, Series of 2004",
                "title": "Teacher Education Curriculum",
                "year": "2004",
                "category": "curriculum_program",
                "source_url": "https://example.test/cmo30.pdf",
                "markdown": "# CMO 30\n\nBody",
                "fulltext_url": f"/api/fulltext/cmo/{DOC_ID}",
                "text_length": "1234",
            },
        )

    async with CmoClient("https://kurso.test", transport=_transport(handler)) as client:
        document = await client.get_document(DOC_ID)
    assert document.year == 2004
    assert document.text_length == 1234
    assert document.markdown.startswith("# CMO 30")
    assert document.title == "Teacher Education Curriculum"


async def test_get_fulltext_accepts_json_text_and_plain_text():
    def json_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == f"/api/fulltext/cmo/{DOC_ID}"
        return httpx.Response(200, json={"text": "plain body"})

    def text_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="raw body")

    async with CmoClient("https://kurso.test", transport=_transport(json_handler)) as client:
        assert await client.get_fulltext(DOC_ID) == "plain body"
    async with CmoClient("https://kurso.test", transport=_transport(text_handler)) as client:
        assert await client.get_fulltext(DOC_ID) == "raw body"


async def test_resolve_uuid_takes_document_fast_path_and_reference_searches():
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        if request.url.path == "/api/v1/search":
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": DOC_ID,
                            "cmo_reference": "CMO No. 30, Series of 2004",
                            "title": "Teacher Education Curriculum",
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "id": DOC_ID,
                "cmo_reference": "CMO No. 30, Series of 2004",
                "title": "Teacher Education Curriculum",
                "markdown": "body",
            },
        )

    async with CmoClient("https://kurso.test", transport=_transport(handler)) as client:
        await client.resolve(DOC_ID)
        seen.append("|")
        document = await client.resolve("CMO No. 30, Series of 2004")
    assert seen == [
        f"/api/v1/documents/{DOC_ID}",
        "|",
        "/api/v1/search",
        f"/api/v1/documents/{DOC_ID}",
    ]
    assert document.id == DOC_ID


async def test_errors_map_to_upstream_exceptions():
    def not_found(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": {"code": "not_found", "message": "nope"}})

    def broken(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="boom")

    async with CmoClient("https://kurso.test", transport=_transport(not_found)) as client:
        with pytest.raises(UpstreamNotFound):
            await client.get_document(DOC_ID)
        with pytest.raises(UpstreamNotFound):
            await client.resolve("CMO No. 999, Series of 1999")

    async with CmoClient("https://kurso.test", transport=_transport(broken)) as client:
        with pytest.raises(UpstreamError) as excinfo:
            await client.get_document(DOC_ID)
    assert excinfo.value.status_code == 500


async def test_transport_errors_become_upstream_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline", request=request)

    async with CmoClient("https://kurso.test", transport=_transport(handler)) as client:
        with pytest.raises(UpstreamError):
            await client.search("curriculum")
