"""Order service: price the order, reserve the stock, take the payment."""

import logging
import time
import uuid
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from shop.common.auth import Auth
from shop.common.retry import Unavailable
from shop.orders.clients import (
    CatalogClient,
    OutOfStock,
    PaymentDeclined,
    PaymentsClient,
    UnknownProduct,
)
from shop.orders.pricing import Line, UnknownCoupon, price_order
from shop.orders.store import Order, OrderStore, UnknownOrder, WrongStatus

log = logging.getLogger("orders")


class OrderBody(BaseModel):
    items: dict[str, Annotated[int, Field(gt=0, le=1000)]] = Field(min_length=1, max_length=50)
    card_token: str = Field(min_length=1, max_length=200)
    coupon: str | None = None


class RefundBody(BaseModel):
    amount_cents: int | None = Field(default=None, gt=0)  # none: all of it


class OrderView(BaseModel):
    id: str
    items: dict[str, int]
    total_cents: int
    status: str


def _view(order: Order) -> OrderView:
    return OrderView(
        id=order.id, items=order.items, total_cents=order.total_cents, status=order.status
    )


def create_app(
    store: OrderStore, catalog: CatalogClient, payments: PaymentsClient, auth: Auth
) -> FastAPI:
    app = FastAPI(title="orders")
    Customer = Annotated[str, Depends(auth.customer)]

    def own_order(order_id: str, customer_id: Customer) -> Order:
        """An order of someone else looks the same as one that does not exist."""
        try:
            order = store.get(order_id)
        except UnknownOrder as exc:
            raise HTTPException(404, "no such order") from exc
        if order.customer_id != customer_id:
            raise HTTPException(404, "no such order")
        return order

    OwnOrder = Annotated[Order, Depends(own_order)]

    @app.post("/orders", status_code=201)
    def place_order(body: OrderBody, customer_id: Customer) -> OrderView:
        try:
            lines = [Line(sku, catalog.price_cents(sku), n) for sku, n in body.items.items()]
            price = price_order(lines, body.coupon)
        except UnknownProduct as exc:
            raise HTTPException(422, f"unknown product: {exc}") from exc
        except UnknownCoupon as exc:
            raise HTTPException(422, "unknown coupon") from exc
        order = Order(
            id=uuid.uuid4().hex,
            customer_id=customer_id,
            items=body.items,
            total_cents=price.total,
            status="new",
            created_at=time.time(),
        )
        store.add(order)
        try:
            catalog.reserve(order.id, order.items)
        except OutOfStock as exc:
            store.move(order.id, "cancelled")
            raise HTTPException(409, str(exc)) from exc
        try:
            payments.charge(order.id, order.total_cents, body.card_token)
        except PaymentDeclined as exc:
            catalog.release(order.id)
            store.move(order.id, "cancelled")
            raise HTTPException(402, "the card was declined") from exc
        log.info("order %s paid: %d cents", order.id, order.total_cents)
        return _view(store.move(order.id, "paid"))

    @app.get("/orders")
    def list_orders(
        customer_id: Customer, limit: Annotated[int, Query(ge=1, le=100)] = 20
    ) -> list[OrderView]:
        return [_view(o) for o in store.of_customer(customer_id, limit)]

    @app.get("/orders/{order_id}")
    def get_order(order: OwnOrder) -> OrderView:
        return _view(order)

    @app.post("/orders/{order_id}/refund")
    def refund_order(order: OwnOrder, body: RefundBody | None = None) -> OrderView:
        if order.status not in ("paid", "shipped"):
            raise HTTPException(409, f"an order that is {order.status} cannot be refunded")
        amount = (body.amount_cents if body else None) or order.total_cents
        payments.refund(order.id, amount)  # safe to repeat
        if amount < order.total_cents:
            return _view(order)
        try:
            return _view(store.move(order.id, "refunded"))
        except WrongStatus as exc:
            raise HTTPException(409, "the order changed in the meantime") from exc

    @app.exception_handler(Unavailable)
    def unavailable(request, exc):  # noqa: ANN001, ANN202
        log.error("%s %s: %s", request.method, request.url.path, exc)
        return JSONResponse({"detail": "try again in a moment"}, status_code=503)

    return app
