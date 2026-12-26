"""Pricing, tokens, stock, retries and the ledger, one at a time."""

import httpx
import pytest

from shop.common.auth import make_token, read_token
from shop.common.retry import Unavailable, with_retries
from shop.orders.pricing import Line, price_order
from shop.orders.store import NEXT
from shop.payments.ledger import KeyReused, TooMuch, UnknownCharge
from tests.conftest import SERVICE_TOKEN, Shop


@pytest.mark.parametrize(
    ("unit", "coupon", "expected"),
    [
        (4999, None, (4999, 0, 499, 1100)),
        (5000, None, (5000, 0, 0, 1000)),
        (5000, "WELCOME10", (5000, 500, 499, 1000)),
        (10000, "SPRING25", (10000, 2500, 0, 1500)),
    ],
)
def test_prices(unit: int, coupon: str | None, expected: tuple[int, ...]) -> None:
    price = price_order([Line("x", unit, 1)], coupon)
    assert (price.items, price.discount, price.shipping, price.tax) == expected


def test_tokens_expire_and_cannot_be_changed() -> None:
    token = make_token("s", "ann", now=1000)
    assert read_token("s", token, now=1000) == "ann"
    for bad, now in ((token, 1000 + 3600), (token.replace("ann", "bob"), 1000), ("", 1000)):
        with pytest.raises(ValueError):
            read_token("s", bad, now=now)


def test_reserving_twice_takes_stock_once(shop: Shop) -> None:
    for _ in range(2):
        shop.products.reserve("order-1", {"mug": 2})
    assert shop.products.get("mug").stock == 3
    for _ in range(2):
        shop.products.release("order-1")
    assert shop.products.get("mug").stock == 5


def test_products_come_in_pages(shop: Shop) -> None:
    assert [p.sku for p in shop.products.page(limit=1)] == ["mug"]
    assert [p.sku for p in shop.products.page(after="mug")] == ["pen"]


def test_retries_stop_at_the_first_real_answer() -> None:
    answers = [httpx.Response(503), httpx.Response(200)]
    waits: list[float] = []
    assert with_retries(lambda: answers.pop(0), sleep=waits.append).status_code == 200
    assert waits == [0.1]
    with pytest.raises(Unavailable):
        with_retries(lambda: httpx.Response(500), sleep=waits.append)


def test_the_ledger_refuses_refunds_above_the_charge(shop: Shop) -> None:
    shop.ledger.charge("c1", 1000)
    shop.ledger.refund("r1", "c1", 600)
    with pytest.raises(TooMuch):
        shop.ledger.refund("r2", "c1", 500)
    with pytest.raises(KeyReused):
        shop.ledger.refund("r1", "c1", 100)
    with pytest.raises(UnknownCharge):
        shop.ledger.refund("r3", "c2", 1)
    assert shop.ledger.balance("c1") == 400


def test_payments_only_answer_other_services(shop: Shop) -> None:
    body = {"amount_cents": 100, "card_token": "ok"}
    headers = {"Idempotency-Key": "k"}
    assert shop.payments.post("/charges", json=body, headers=headers).status_code == 401
    headers["X-Service-Token"] = SERVICE_TOKEN
    for _ in range(2):  # the same key charges once
        assert shop.payments.post("/charges", json=body, headers=headers).status_code == 201
    assert shop.ledger.balance("k") == 100


def test_final_statuses_have_no_next_status() -> None:
    assert not NEXT["cancelled"]
    assert not NEXT["refunded"]
