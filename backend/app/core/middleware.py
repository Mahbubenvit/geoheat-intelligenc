"""HTTP middleware: request IDs, access logging, security headers, rate limiting."""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections import defaultdict, deque

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import get_settings

access_log = logging.getLogger("geoheat.access")


class SlidingWindowLimiter:
    """In-memory per-key sliding-window limiter (single process).

    Good enough for one API instance; with several replicas, enforce limits at
    the reverse proxy (nginx `limit_req`, Caddy, Traefik) instead.
    """

    def __init__(self, limit: int, window_s: float = 60.0):
        self.limit, self.window = limit, window_s
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: str) -> tuple[bool, int]:
        """Record a hit; return (allowed, seconds until a slot frees)."""
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] > self.window:
                q.popleft()
            if len(q) >= self.limit:
                return False, int(self.window - (now - q[0])) + 1
            q.append(now)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        rid = request.headers.get("x-request-id", "")[:64] or uuid.uuid4().hex
        request.state.request_id = rid
        start = time.perf_counter()
        response = await call_next(request)
        ms = (time.perf_counter() - start) * 1000
        response.headers["X-Request-ID"] = rid
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        access_log.info(
            "%s %s %s %.1fms", request.method, request.url.path, response.status_code, ms,
            extra={"request_id": rid},
        )
        return response


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, general: SlidingWindowLimiter, auth: SlidingWindowLimiter):
        super().__init__(app)
        self.general, self.auth = general, auth

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if not path.startswith("/api/") or path == "/api/health":
            return await call_next(request)
        client = request.client.host if request.client else "unknown"
        checks = [(self.general, f"g:{client}")]
        if path.startswith("/api/auth/") and request.method == "POST":
            checks.append((self.auth, f"a:{client}"))
        for limiter, key in checks:
            if limiter.limit <= 0:
                continue
            ok, retry = limiter.hit(key)
            if not ok:
                return JSONResponse(
                    {"error": {"code": "rate_limited", "message": "Too many requests",
                               "request_id": getattr(request.state, "request_id", None)}},
                    status_code=429, headers={"Retry-After": str(retry)},
                )
        return await call_next(request)


def install_middleware(app: FastAPI) -> None:
    s = get_settings()
    app.state.rate_limiter = SlidingWindowLimiter(s.rate_limit_per_minute)
    app.state.auth_rate_limiter = SlidingWindowLimiter(s.auth_rate_limit_per_minute)
    # Starlette runs the last-added middleware first: context → rate limit → app.
    app.add_middleware(RateLimitMiddleware, general=app.state.rate_limiter, auth=app.state.auth_rate_limiter)
    app.add_middleware(RequestContextMiddleware)


def configure_logging(level: str) -> None:
    logging.basicConfig(
        level=level.upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
