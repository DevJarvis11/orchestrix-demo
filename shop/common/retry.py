"""Retry a call that failed for a passing reason."""

import time
from collections.abc import Callable

import httpx


class Unavailable(Exception):
    """The other service did not answer, or answered with a server error."""


def with_retries(
    send: Callable[[], httpx.Response],
    *,
    attempts: int = 3,
    first_wait: float = 0.1,
    sleep: Callable[[float], None] = time.sleep,
) -> httpx.Response:
    """Send until there is an answer below 500. Only for calls that are safe to repeat."""
    for attempt in range(1, attempts + 1):
        try:
            response = send()
            if response.status_code < 500:
                return response
        except httpx.TransportError:
            pass
        if attempt < attempts:
            sleep(first_wait * 2 ** (attempt - 1))
    raise Unavailable(f"no answer after {attempts} attempts")
