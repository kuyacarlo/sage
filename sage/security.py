from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from sage.config import settings

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
}


class RateLimiter:
    """Small in-process sliding-window limiter for the public syllabus upload."""

    def __init__(
        self,
        per_minute: int = 5,
        per_hour: int = 20,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.per_minute = max(1, per_minute)
        self.per_hour = max(1, per_hour)
        self._clock = clock
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = self._clock()
        with self._lock:
            events = self._events[key]
            cutoff = now - 3600
            while events and events[0] < cutoff:
                events.popleft()
            in_minute = sum(1 for stamp in events if stamp >= now - 60)
            if in_minute >= self.per_minute or len(events) >= self.per_hour:
                return False
            events.append(now)
            return True

    def clear(self) -> None:
        with self._lock:
            self._events.clear()


def client_ip(request: Request) -> str:
    """Return the client address. Caddy overwrites X-Forwarded-For/X-Real-IP."""
    real = request.headers.get("x-real-ip")
    if real and real.strip():
        return real.strip()
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        first = forwarded.split(",", 1)[0].strip()
        if first:
            return first
    return request.client.host if request.client else "unknown"


def install_security_middleware(
    app: FastAPI,
    *,
    limiter: RateLimiter | None = None,
    max_request_bytes: int | None = None,
) -> RateLimiter:
    """Apply body-size limits, syllabus-upload rate limiting, and security headers."""
    active_limiter = limiter or RateLimiter(
        settings.syllabus_rate_limit_per_minute, settings.syllabus_rate_limit_per_hour
    )
    byte_limit = max_request_bytes if max_request_bytes is not None else settings.max_request_bytes

    @app.middleware("http")
    async def _security(request: Request, call_next):
        if request.method in {"POST", "PUT", "PATCH"}:
            length = request.headers.get("content-length")
            if length is not None:
                try:
                    if int(length) > byte_limit:
                        return JSONResponse(
                            status_code=413,
                            content={"error": "Request body too large."},
                        )
                except ValueError:
                    pass
        if request.method == "POST" and request.url.path == "/api/syllabi":
            if not active_limiter.allow(client_ip(request)):
                return JSONResponse(
                    status_code=429,
                    content={"error": "Too many syllabus uploads. Try again later."},
                    headers={"Retry-After": "60"},
                )
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        return response

    app.state.syllabus_limiter = active_limiter
    return active_limiter
