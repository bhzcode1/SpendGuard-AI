"""Structured JSON logging (with PII/secret redaction), W3C traceparent helpers, and Prometheus metrics."""

from __future__ import annotations

import logging
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from typing import Any

import structlog

_SENSITIVE_KEY_PARTS = (
    "password",
    "passwd",
    "token",
    "secret",
    "authorization",
    "cookie",
    "api_key",
    "apikey",
    "raw_text",
    "credit_card",
    "card_number",
    "cvv",
)

_UUID_RE = re.compile(
    r"/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
    re.IGNORECASE,
)
_NUM_ID_RE = re.compile(r"/\d+(?=/|$)")
_TRACEPARENT_RE = re.compile(r"^([0-9a-f]{2})-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})$")


def _redact_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: ("[REDACTED]" if _is_sensitive_key(str(k)) else _redact_value(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_redact_value(item) for item in value]
    return value


def _is_sensitive_key(key: str) -> bool:
    low = key.lower()
    return any(part in low for part in _SENSITIVE_KEY_PARTS)


def redact_sensitive_processor(
    _logger: Any,
    _method_name: str,
    event_dict: dict[str, Any],
) -> dict[str, Any]:
    """Structlog processor that redacts secrets, tokens, cookies, and raw receipt text."""
    for key in list(event_dict.keys()):
        if _is_sensitive_key(key):
            event_dict[key] = "[REDACTED]"
        else:
            event_dict[key] = _redact_value(event_dict[key])
    return event_dict


_logging_configured = False


def configure_logging(*, level: str = "INFO", fmt: str = "json") -> None:
    """Configure structlog + stdlib logging with contextvars and PII redaction."""
    global _logging_configured
    log_level = getattr(logging, level.upper(), logging.INFO)

    shared_processors: list[Any] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        redact_sensitive_processor,
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]
    renderer: Any = (
        structlog.dev.ConsoleRenderer()
        if fmt == "console"
        else structlog.processors.JSONRenderer()
    )

    structlog.configure(
        processors=[*shared_processors, renderer],
        wrapper_class=structlog.stdlib.BoundLogger,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )

    if not _logging_configured:
        logging.basicConfig(level=log_level, format="%(message)s")
        _logging_configured = True
    else:
        logging.getLogger().setLevel(log_level)


def get_logger(name: str = "spendguard") -> structlog.stdlib.BoundLogger:
    return structlog.get_logger(name)


def parse_or_create_traceparent(header_value: str | None) -> tuple[str, str, str]:
    """Parse an incoming W3C `traceparent` header or mint a new trace context.

    Returns `(trace_id, span_id, outbound_traceparent)`.
    """
    span_id = secrets.token_hex(8)
    if header_value:
        m = _TRACEPARENT_RE.match(header_value.strip().lower())
        if m and m.group(2) != "0" * 32 and m.group(3) != "0" * 16:
            trace_id = m.group(2)
            flags = m.group(4)
            return trace_id, span_id, f"00-{trace_id}-{span_id}-{flags}"
    trace_id = secrets.token_hex(16)
    return trace_id, span_id, f"00-{trace_id}-{span_id}-01"


def normalize_route_group(path: str) -> str:
    """Collapse dynamic IDs to bound metric label cardinality."""
    norm = _UUID_RE.sub("/{id}", path)
    norm = _NUM_ID_RE.sub("/{id}", norm)
    return norm or "/"


def _percentile(samples: list[float], q: float) -> float:
    if not samples:
        return 0.0
    ordered = sorted(samples)
    idx = min(len(ordered) - 1, max(0, int(round((len(ordered) - 1) * q))))
    return ordered[idx]


def _prom_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


class MetricsRegistry:
    """Thread-safe bounded in-process metrics store with Prometheus/OpenMetrics export."""

    def __init__(self, max_samples: int = 512) -> None:
        self._lock = threading.Lock()
        self._started_at = time.time()
        self._max_samples = max_samples
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self._http_requests: dict[tuple[str, str, str], int] = defaultdict(int)
            self._http_latency_ms: dict[str, deque[float]] = defaultdict(
                lambda: deque(maxlen=self._max_samples)
            )
            self._http_latency_sum: dict[str, float] = defaultdict(float)
            self._http_latency_count: dict[str, int] = defaultdict(int)

            self._pipeline_runs: dict[str, int] = defaultdict(int)
            self._pipeline_latency_ms: deque[float] = deque(maxlen=self._max_samples)
            self._pipeline_cache_hits = 0

            self._llm_calls: dict[tuple[str, str], int] = defaultdict(int)
            self._llm_tokens_total: dict[str, int] = defaultdict(int)
            self._llm_cost_usd_total: dict[str, float] = defaultdict(float)
            self._llm_coalesced_total = 0

            self._jobs_events: dict[str, int] = defaultdict(int)

    def record_http_request(
        self,
        *,
        method: str,
        path: str,
        status_code: int,
        latency_ms: float,
    ) -> None:
        route = normalize_route_group(path)
        status_class = f"{status_code // 100}xx"
        with self._lock:
            self._http_requests[(method.upper(), route, status_class)] += 1
            self._http_latency_ms[route].append(latency_ms)
            self._http_latency_sum[route] += latency_ms
            self._http_latency_count[route] += 1

    def record_pipeline_run(
        self,
        *,
        method: str,
        latency_ms: float,
        cache_hit: bool = False,
    ) -> None:
        with self._lock:
            self._pipeline_runs[method] += 1
            self._pipeline_latency_ms.append(latency_ms)
            if cache_hit:
                self._pipeline_cache_hits += 1

    def record_llm_call(
        self,
        *,
        provider: str,
        outcome: str,
        tokens: int = 0,
        cost_usd: float = 0.0,
        coalesced: bool = False,
    ) -> None:
        with self._lock:
            if coalesced:
                self._llm_coalesced_total += 1
                return
            self._llm_calls[(provider, outcome)] += 1
            if tokens:
                self._llm_tokens_total[provider] += int(tokens)
            if cost_usd:
                self._llm_cost_usd_total[provider] += float(cost_usd)

    def record_job_event(self, event: str, count: int = 1) -> None:
        with self._lock:
            self._jobs_events[event] += count

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            all_latencies = [v for q in self._http_latency_ms.values() for v in q]
            pipe_samples = list(self._pipeline_latency_ms)
            return {
                "uptime_seconds": round(time.time() - self._started_at, 1),
                "http_requests_total": sum(self._http_requests.values()),
                "http_errors_5xx": sum(
                    c for (_, _, sc), c in self._http_requests.items() if sc == "5xx"
                ),
                "http_latency_ms": {
                    "p50": round(_percentile(all_latencies, 0.50), 2),
                    "p95": round(_percentile(all_latencies, 0.95), 2),
                },
                "pipeline": {
                    "runs_by_method": dict(self._pipeline_runs),
                    "cache_hits": self._pipeline_cache_hits,
                    "latency_ms": {
                        "p50": round(_percentile(pipe_samples, 0.50), 2),
                        "p95": round(_percentile(pipe_samples, 0.95), 2),
                    },
                },
                "llm": {
                    "calls": {f"{p}:{o}": c for (p, o), c in self._llm_calls.items()},
                    "tokens_total": dict(self._llm_tokens_total),
                    "cost_usd_total": {k: round(v, 6) for k, v in self._llm_cost_usd_total.items()},
                    "coalesced_total": self._llm_coalesced_total,
                },
                "jobs": dict(self._jobs_events),
            }

    def render_prometheus(self, *, queue_depth: dict[str, int] | None = None) -> str:
        lines: list[str] = []
        with self._lock:
            lines.extend(
                [
                    "# HELP spendguard_uptime_seconds Process uptime in seconds.",
                    "# TYPE spendguard_uptime_seconds gauge",
                    f"spendguard_uptime_seconds {time.time() - self._started_at:.1f}",
                    "# HELP spendguard_http_requests_total Total HTTP requests handled.",
                    "# TYPE spendguard_http_requests_total counter",
                ]
            )
            for (method, route, status_class), count in sorted(self._http_requests.items()):
                lines.append(
                    f'spendguard_http_requests_total{{method="{_prom_escape(method)}",'
                    f'route="{_prom_escape(route)}",status="{status_class}"}} {count}'
                )

            lines.extend(
                [
                    "# HELP spendguard_http_request_duration_ms HTTP request duration summary (ms).",
                    "# TYPE spendguard_http_request_duration_ms summary",
                ]
            )
            for route in sorted(self._http_latency_ms.keys()):
                samples = list(self._http_latency_ms[route])
                er = _prom_escape(route)
                lines.append(
                    f'spendguard_http_request_duration_ms{{route="{er}",quantile="0.5"}} '
                    f"{_percentile(samples, 0.50):.2f}"
                )
                lines.append(
                    f'spendguard_http_request_duration_ms{{route="{er}",quantile="0.95"}} '
                    f"{_percentile(samples, 0.95):.2f}"
                )
                lines.append(
                    f'spendguard_http_request_duration_ms_sum{{route="{er}"}} '
                    f"{self._http_latency_sum[route]:.2f}"
                )
                lines.append(
                    f'spendguard_http_request_duration_ms_count{{route="{er}"}} '
                    f"{self._http_latency_count[route]}"
                )

            lines.extend(
                [
                    "# HELP spendguard_pipeline_runs_total Document intelligence pipeline runs by method.",
                    "# TYPE spendguard_pipeline_runs_total counter",
                ]
            )
            for method, count in sorted(self._pipeline_runs.items()):
                lines.append(
                    f'spendguard_pipeline_runs_total{{method="{_prom_escape(method)}"}} {count}'
                )
            lines.extend(
                [
                    "# HELP spendguard_pipeline_cache_hits_total Tier 2 extraction cache hits.",
                    "# TYPE spendguard_pipeline_cache_hits_total counter",
                    f"spendguard_pipeline_cache_hits_total {self._pipeline_cache_hits}",
                ]
            )
            pipe_samples = list(self._pipeline_latency_ms)
            lines.extend(
                [
                    "# HELP spendguard_pipeline_duration_ms Pipeline processing duration quantiles (ms).",
                    "# TYPE spendguard_pipeline_duration_ms summary",
                    f'spendguard_pipeline_duration_ms{{quantile="0.5"}} {_percentile(pipe_samples, 0.50):.2f}',
                    f'spendguard_pipeline_duration_ms{{quantile="0.95"}} {_percentile(pipe_samples, 0.95):.2f}',
                ]
            )

            lines.extend(
                [
                    "# HELP spendguard_llm_calls_total Tier 2 LLM calls by provider and outcome.",
                    "# TYPE spendguard_llm_calls_total counter",
                ]
            )
            for (provider, outcome), count in sorted(self._llm_calls.items()):
                lines.append(
                    f'spendguard_llm_calls_total{{provider="{_prom_escape(provider)}",'
                    f'outcome="{_prom_escape(outcome)}"}} {count}'
                )
            lines.append(
                "# HELP spendguard_llm_coalesced_total Concurrent LLM requests deduplicated by singleflight."
            )
            lines.append("# TYPE spendguard_llm_coalesced_total counter")
            lines.append(f"spendguard_llm_coalesced_total {self._llm_coalesced_total}")

            lines.extend(
                [
                    "# HELP spendguard_llm_tokens_total Total LLM tokens consumed by provider.",
                    "# TYPE spendguard_llm_tokens_total counter",
                ]
            )
            for provider, total in sorted(self._llm_tokens_total.items()):
                lines.append(
                    f'spendguard_llm_tokens_total{{provider="{_prom_escape(provider)}"}} {total}'
                )

            lines.extend(
                [
                    "# HELP spendguard_llm_cost_usd_total Estimated LLM cost in USD by provider.",
                    "# TYPE spendguard_llm_cost_usd_total counter",
                ]
            )
            for provider, total in sorted(self._llm_cost_usd_total.items()):
                lines.append(
                    f'spendguard_llm_cost_usd_total{{provider="{_prom_escape(provider)}"}} {total:.6f}'
                )

            lines.extend(
                [
                    "# HELP spendguard_job_events_total Background worker job lifecycle events.",
                    "# TYPE spendguard_job_events_total counter",
                ]
            )
            for event, count in sorted(self._jobs_events.items()):
                lines.append(
                    f'spendguard_job_events_total{{event="{_prom_escape(event)}"}} {count}'
                )

        if queue_depth:
            lines.extend(
                [
                    "# HELP spendguard_job_queue_depth Current job counts by status.",
                    "# TYPE spendguard_job_queue_depth gauge",
                ]
            )
            for status, count in sorted(queue_depth.items()):
                lines.append(
                    f'spendguard_job_queue_depth{{status="{_prom_escape(status)}"}} {count}'
                )

        return "\n".join(lines) + "\n"


metrics = MetricsRegistry()
