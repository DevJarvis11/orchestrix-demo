"""Who is calling: a customer with a signed token, or another service with the shared token."""

import hashlib
import hmac
import time

from fastapi import Header, HTTPException

TOKEN_SECONDS = 3600


def _signature(secret: str, payload: str) -> str:
    return hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()


def make_token(secret: str, customer_id: str, now: float | None = None) -> str:
    expires = int((now if now is not None else time.time()) + TOKEN_SECONDS)
    payload = f"{customer_id}.{expires}"
    return f"{payload}.{_signature(secret, payload)}"


def read_token(secret: str, token: str, now: float | None = None) -> str:
    """The customer id in a valid token. Raises ValueError for any other token."""
    payload, _, signature = token.rpartition(".")
    if not hmac.compare_digest(signature.encode(), _signature(secret, payload).encode()):
        raise ValueError("bad signature")
    customer_id, _, expires = payload.rpartition(".")
    if int(expires) <= (now if now is not None else time.time()):
        raise ValueError("expired")
    return customer_id


class Auth:
    """FastAPI dependencies for one service."""

    def __init__(self, service_token: str, token_secret: str) -> None:
        self._service_token = service_token
        self._token_secret = token_secret

    def customer(self, authorization: str = Header(default="")) -> str:
        try:
            return read_token(self._token_secret, authorization.removeprefix("Bearer "))
        except ValueError as exc:
            raise HTTPException(401, "sign in first") from exc

    def service(self, x_service_token: str = Header(default="")) -> None:
        if not hmac.compare_digest(x_service_token.encode(), self._service_token.encode()):
            raise HTTPException(401, "only for other services")
