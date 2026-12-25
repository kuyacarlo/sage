from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from sage.routers import study as study_router
from sage.security import SECURITY_HEADERS, RateLimiter, install_security_middleware
from sage.services import study as study_service


def test_rate_limiter_windows_and_recovery():
    clock = [0.0]
    limiter = RateLimiter(per_minute=2, per_hour=3, clock=lambda: clock[0])
    assert limiter.allow("ip") is True
    assert limiter.allow("ip") is True
    assert limiter.allow("ip") is False
    clock[0] = 61.0
    assert limiter.allow("ip") is True
    assert limiter.allow("ip") is False
    clock[0] = 3602.0
    assert limiter.allow("ip") is True


def test_security_headers_rate_limit_and_body_size(monkeypatch):
    async def fake_register(_payload):
        return {"ok": True}

    monkeypatch.setattr(study_service, "register_syllabus", fake_register)
    app = FastAPI()
    app.include_router(study_router.router)
    limiter = RateLimiter(per_minute=2, per_hour=5)
    install_security_middleware(app, limiter=limiter, max_request_bytes=1024)
    client = TestClient(app)

    first = client.post("/api/syllabi", json={"text": "x"}, headers={"X-Real-IP": "203.0.113.10"})
    assert first.status_code == 201
    for name, value in SECURITY_HEADERS.items():
        assert first.headers.get(name) == value

    second = client.post("/api/syllabi", json={"text": "x"}, headers={"X-Real-IP": "203.0.113.10"})
    assert second.status_code == 201
    third = client.post("/api/syllabi", json={"text": "x"}, headers={"X-Real-IP": "203.0.113.10"})
    assert third.status_code == 429
    assert third.headers.get("Retry-After") == "60"

    other = client.post("/api/syllabi", json={"text": "x"}, headers={"X-Real-IP": "203.0.113.11"})
    assert other.status_code == 201

    oversized = client.post(
        "/api/syllabi",
        content=b'{"text": "' + b"x" * 2000 + b'"}',
        headers={"Content-Type": "application/json", "X-Real-IP": "203.0.113.12"},
    )
    assert oversized.status_code == 413
