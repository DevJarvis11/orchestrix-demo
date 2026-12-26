"""Metrics, traces and logs of one service.

Metrics are served on SHOP_METRICS_PORT in the Prometheus format. Spans and logs are JSON lines on
standard output, with the ids of the trace they belong to.
"""

import json
import logging
import sys
import time
import traceback
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime

import httpx
from opentelemetry import propagate, trace
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.trace import SpanKind, Status, StatusCode
from prometheus_client import Counter, Gauge, Histogram

from shop.common.db import Database
from shop.common.faults import Faults

BUCKETS = (0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10)
REQUESTS = Counter("http_requests", "Requests answered", ["method", "route", "status"])
DURATION = Histogram("http_request_duration_seconds", "Time to answer", ["route"], buckets=BUCKETS)
CALLS = Counter("client_requests", "Calls to other services", ["target", "status"])
CALL_DURATION = Histogram(
    "client_request_duration_seconds", "Time of calls to others", ["target"], buckets=BUCKETS
)
LOCK_WAIT = Histogram("db_lock_wait_seconds", "Wait for the write lock", buckets=BUCKETS)
DISK_FREE = Gauge("disk_free_bytes", "Free space on the database volume")

SLOW_LOCK = 0.5
VOLUME_BYTES = 2 * 1024**3
log = logging.getLogger("shop")
_provider = TracerProvider()  # not the global one, or FastAPI would add its own spans to ours


class _Lines(SpanExporter):
    def __init__(self, service: str) -> None:
        self._service = service

    def export(self, spans: list[ReadableSpan]) -> SpanExportResult:  # type: ignore[override]
        for s in spans:
            line = {
                "k": "span",
                "trace": f"{s.context.trace_id:032x}",
                "span": f"{s.context.span_id:016x}",
                "parent": f"{s.parent.span_id:016x}" if s.parent else None,
                "service": self._service,
                "name": s.name,
                "t": s.start_time / 1e9,
                "ms": round((s.end_time - s.start_time) / 1e6, 1),
                "error": s.status.status_code is StatusCode.ERROR,
                "attrs": dict(s.attributes or {}),
            }
            sys.stdout.write(json.dumps(line) + "\n")
        sys.stdout.flush()
        return SpanExportResult.SUCCESS


class _JsonLogs(logging.Formatter):
    def __init__(self, service: str) -> None:
        super().__init__()
        self._service = service

    def format(self, record: logging.LogRecord) -> str:
        context = trace.get_current_span().get_span_context()
        line = {
            "k": "log",
            "t": record.created,
            "service": self._service,
            "level": record.levelname.lower(),
            "message": record.getMessage(),
        }
        if context.is_valid:
            line["trace"] = f"{context.trace_id:032x}"
        if record.exc_info and record.exc_info[1]:
            line["error"] = "".join(traceback.format_exception(record.exc_info[1])[-6:]).strip()
        return json.dumps(line)


def start(service: str) -> None:
    _provider.add_span_processor(SimpleSpanProcessor(_Lines(service)))
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(_JsonLogs(service))
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    for noisy in ("httpx", "httpcore", "uvicorn", "uvicorn.error"):
        logging.getLogger(noisy).setLevel(logging.CRITICAL)
    log.info("%s started at %s", service, datetime.now(UTC).isoformat(timespec="seconds"))


def tracer() -> trace.Tracer:
    return _provider.get_tracer("shop")


class Requests:
    """ASGI middleware: one span, one count and one duration for each request."""

    def __init__(self, app, faults: Faults) -> None:  # noqa: ANN001
        self.app = app
        self._faults = faults
        self._hoard: list[bytes] = []

    async def __call__(self, scope, receive, send) -> None:  # noqa: ANN001
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if megabytes := self._faults.get("memory"):  # a cache that nobody empties
            self._hoard.append(b"x" * int(float(megabytes) * 1024 * 1024))
        status = 500
        headers = {k.decode(): v.decode() for k, v in scope["headers"]}
        started = time.perf_counter()

        async def watch(message) -> None:  # noqa: ANN001
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        with tracer().start_as_current_span(
            scope["method"], context=propagate.extract(headers), kind=SpanKind.SERVER,
            record_exception=False,
        ) as span:
            try:
                await self.app(scope, receive, watch)
            except Exception:
                log.exception("%s %s failed", scope["method"], scope["path"])
                raise
            finally:
                route = getattr(scope.get("route"), "path", "unknown")
                span.update_name(f"{scope['method']} {route}")
                span.set_attribute("http.status", status)
                if status >= 500:
                    span.set_status(Status(StatusCode.ERROR))
                elif status >= 400:
                    log.warning("%s %s answered %d", scope["method"], scope["path"], status)
                REQUESTS.labels(scope["method"], route, str(status)).inc()
                DURATION.labels(route).observe(time.perf_counter() - started)


class Outgoing(httpx.BaseTransport):
    """Calls to one other service: traced, measured, and subject to a bad network."""

    def __init__(self, target: str, faults: Faults) -> None:
        self._target = target
        self._faults = faults
        self._real = httpx.HTTPTransport()
        self._calls = 0

    def _network(self, request: httpx.Request) -> None:
        trouble = (self._faults.get("network") or {}).get(self._target) or {}
        self._calls += 1
        if every := trouble.get("drop_every"):
            if self._calls % int(every) != 0:
                limit = (request.extensions.get("timeout") or {}).get("connect") or 5
                time.sleep(min(float(limit), float(trouble.get("wait", 1))))
                raise httpx.ConnectTimeout("connection timed out", request=request)
        time.sleep(float(trouble.get("delay", 0)))

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        started = time.perf_counter()
        status = "error"
        with tracer().start_as_current_span(
            f"call {self._target}", kind=SpanKind.CLIENT, record_exception=False
        ) as span:
            span.set_attribute("peer", self._target)
            propagate.inject(request.headers)
            try:
                self._network(request)
                response = self._real.handle_request(request)
                status = str(response.status_code)
                span.set_attribute("http.status", response.status_code)
                if response.status_code >= 500:
                    span.set_status(Status(StatusCode.ERROR))
                return response
            except httpx.TransportError as exc:
                span.set_attribute("exception", f"{type(exc).__name__}: {exc}")
                url = f"{request.url.scheme}://{request.url.netloc.decode()}"
                log.warning(
                    "call to %s at %s failed: %s: %s", self._target, url, type(exc).__name__, exc
                )
                raise
            finally:
                CALLS.labels(self._target, status).inc()
                CALL_DURATION.labels(self._target).observe(time.perf_counter() - started)


class MeasuredDatabase(Database):
    def __init__(self, path: str, faults: Faults) -> None:
        super().__init__(path)
        self._faults = faults
        DISK_FREE.set_function(lambda: 0 if faults.get("disk_full") else VOLUME_BYTES)

    @contextmanager
    def transaction(self) -> Iterator:
        with tracer().start_as_current_span("db transaction") as span:
            started = time.perf_counter()
            with super().transaction() as connection:
                waited = time.perf_counter() - started
                LOCK_WAIT.observe(waited)
                span.set_attribute("lock_wait_ms", round(waited * 1000, 1))
                if waited >= SLOW_LOCK:
                    log.warning("waited %.1f s for the database write lock", waited)
                if self._faults.get("disk_full"):  # no page more than the file has now
                    connection.execute("PRAGMA max_page_count = 1")
                yield connection
