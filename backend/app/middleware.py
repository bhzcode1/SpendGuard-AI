"""Security headers, request tracing, and sliding-window rate limiting middleware."""

from __future__ import annotations

import time
import uuid
from collections import defaultdict, deque

import structlog
from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.config import get_settings
from app.observability import get_logger, metrics, parse_or_create_traceparent

logger = get_logger("spendguard.http")


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        req_id = (request.headers.get("x-request-id") or "").strip()[:128] or uuid.uuid4().hex
        trace_id, span_id, traceparent = parse_or_create_traceparent(request.headers.get("traceparent"))
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(
            request_id=req_id,
            trace_id=trace_id,
            span_id=span_id,
        )
        start = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            elapsed_ms = (time.perf_counter() - start) * 1000.0
            metrics.record_http_request(
                method=request.method,
                path=request.url.path,
                status_code=500,
                latency_ms=elapsed_ms,
            )
            logger.exception(
                "http_request_failed",
                method=request.method,
                path=request.url.path,
                status_code=500,
                latency_ms=round(elapsed_ms, 2),
            )
            structlog.contextvars.clear_contextvars()
            raise

        elapsed_ms = (time.perf_counter() - start) * 1000.0
        metrics.record_http_request(
            method=request.method,
            path=request.url.path,
            status_code=response.status_code,
            latency_ms=elapsed_ms,
        )
        if request.url.path not in ("/health", "/metrics"):
            log_fn = (
                logger.error
                if response.status_code >= 500
                else (logger.warning if response.status_code >= 400 else logger.info)
            )
            log_fn(
                "http_request",
                method=request.method,
                path=request.url.path,
                status_code=response.status_code,
                latency_ms=round(elapsed_ms, 2),
            )

        response.headers["X-Request-ID"] = req_id
        response.headers["traceparent"] = traceparent
        response.headers["X-Response-Time-Ms"] = f"{elapsed_ms:.1f}"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(self), microphone=(), geolocation=()"
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
            "frame-ancestors 'none'; object-src 'none'",
        )
        if request.url.scheme == "https":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        structlog.contextvars.clear_contextvars()
        return response


class InMemoryRateLimiter:
    """Thread-safe-in-event-loop sliding-window limiter (Redis upgrade path supported in prod)."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str, limit: int, window_seconds: float = 60.0) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - window_seconds
        bucket = self._hits[key]
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= limit:
            retry_after = max(1, int(window_seconds - (now - bucket[0])))
            return False, retry_after
        bucket.append(now)
        # Periodic bound to avoid unbounded memory growth under IP churn
        if len(self._hits) > 10000:
            stale_keys = [k for k, v in self._hits.items() if not v or v[-1] < cutoff]
            for k in stale_keys:
                self._hits.pop(k, None)
        return True, 0


rate_limiter = InMemoryRateLimiter()


class RateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        settings = get_settings()
        if settings.environment == "testing":
            return await call_next(request)
        path = request.url.path
        if path in ("/health", "/health/ready", "/metrics", "/docs", "/redoc", "/openapi.json"):
            return await call_next(request)
        ip = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip() or (
            request.client.host if request.client else "unknown"
        )
        is_auth = "/auth/login" in path or "/auth/register" in path
        limit = settings.auth_rate_limit_per_minute if is_auth else settings.rate_limit_per_minute
        bucket_key = f"{'auth' if is_auth else 'api'}:{ip}"
        allowed, retry_after = rate_limiter.allow(bucket_key, limit)
        if not allowed:
            return JSONResponse(
                status_code=429,
                content={"detail": "Rate limit exceeded. Please retry shortly."},
                headers={"Retry-After": str(retry_after)},
            )
        return await call_next(request)
