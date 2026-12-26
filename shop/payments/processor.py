"""The card processor: a company outside the shop. Simulated: `bad...` cards are declined."""

import logging
import time

from opentelemetry.trace import SpanKind, Status, StatusCode

from shop.common.faults import Faults
from shop.common.telemetry import CALL_DURATION, CALLS, tracer

HOST = "api.cardprocessor.example"
TIMEOUT = 3.0
log = logging.getLogger("payments")


class ProcessorDown(Exception):
    pass


class Processor:
    def __init__(self, faults: Faults) -> None:
        self._faults = faults

    def __call__(self, card_token: str) -> bool:
        trouble = self._faults.get("processor") or {}
        wait = min(float(trouble.get("delay", 0.02)), TIMEOUT)
        status = "200"
        with tracer().start_as_current_span("call card-processor", kind=SpanKind.CLIENT) as span:
            span.set_attribute("peer", HOST)
            started = time.perf_counter()
            time.sleep(wait)
            if trouble.get("down"):
                status = "503"
            elif wait >= TIMEOUT:
                status = "error"
            CALLS.labels("card-processor", status).inc()
            CALL_DURATION.labels("card-processor").observe(time.perf_counter() - started)
            if status != "200":
                span.set_status(Status(StatusCode.ERROR))
                reason = "answered 503" if status == "503" else f"no answer after {TIMEOUT:.0f} s"
                log.error("card processor %s: %s", HOST, reason)
                raise ProcessorDown(f"{HOST}: {reason}")
        return not card_token.startswith("bad")
