"""Payment service. Without a card processor, tokens that start with `bad` are declined."""

import logging
from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from shop.common.auth import Auth
from shop.payments.ledger import KeyReused, Ledger, TooMuch, UnknownCharge

log = logging.getLogger("payments")

Key = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=100)]


class ChargeBody(BaseModel):
    amount_cents: int = Field(gt=0)
    card_token: str = Field(min_length=1, max_length=200)


class RefundBody(BaseModel):
    charge_key: str
    amount_cents: int = Field(gt=0)


class EntryView(BaseModel):
    key: str
    amount_cents: int


def approve(card_token: str) -> bool:
    return not card_token.startswith("bad")


def create_app(
    ledger: Ledger, auth: Auth, ask: Callable[[str], bool] = approve
) -> FastAPI:
    app = FastAPI(title="payments", dependencies=[Depends(auth.service)])

    @app.post("/charges", status_code=201)
    def charge(body: ChargeBody, key: Key) -> EntryView:
        if ledger.find(key) is None and not ask(body.card_token):
            log.warning("charge %s declined", key)
            raise HTTPException(402, "declined")
        try:
            entry = ledger.charge(key, body.amount_cents)
        except KeyReused as exc:
            raise HTTPException(409, "this key was used for another charge") from exc
        return EntryView(key=entry.key, amount_cents=entry.amount_cents)

    @app.post("/refunds", status_code=201)
    def refund(body: RefundBody, key: Key) -> EntryView:
        try:
            entry = ledger.refund(key, body.charge_key, body.amount_cents)
        except UnknownCharge as exc:
            raise HTTPException(404, "nothing to refund") from exc
        except TooMuch as exc:
            raise HTTPException(409, str(exc)) from exc
        except KeyReused as exc:
            raise HTTPException(409, "this key was used for another refund") from exc
        return EntryView(key=entry.key, amount_cents=entry.amount_cents)

    return app
