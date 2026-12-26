"""Catalog service."""

from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from shop.catalog.store import CatalogStore, OutOfStock, Product, UnknownProduct
from shop.common.auth import Auth


class ProductBody(BaseModel):
    sku: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=200)
    price_cents: int = Field(ge=0)
    stock: int = Field(ge=0)


class ReservationBody(BaseModel):
    items: dict[str, Annotated[int, Field(gt=0, le=1000)]] = Field(min_length=1)


def create_app(store: CatalogStore, auth: Auth) -> FastAPI:
    app = FastAPI(title="catalog")

    @app.get("/products")
    def list_products(
        after: str = "", limit: Annotated[int, Query(ge=1, le=100)] = 20
    ) -> list[ProductBody]:
        return [ProductBody(**vars(p)) for p in store.page(after, limit)]

    @app.get("/products/{sku}")
    def get_product(sku: str) -> ProductBody:
        try:
            return ProductBody(**vars(store.get(sku)))
        except UnknownProduct as exc:
            raise HTTPException(404, "no such product") from exc

    @app.post("/products", status_code=201, dependencies=[Depends(auth.service)])
    def add_product(body: ProductBody) -> ProductBody:
        store.add(Product(**body.model_dump()))
        return body

    @app.put(
        "/reservations/{order_id}", status_code=204, dependencies=[Depends(auth.service)]
    )
    def reserve(order_id: str, body: ReservationBody) -> None:
        try:
            store.reserve(order_id, body.items)
        except OutOfStock as exc:
            raise HTTPException(409, f"out of stock: {exc}") from exc

    @app.delete(
        "/reservations/{order_id}", status_code=204, dependencies=[Depends(auth.service)]
    )
    def release(order_id: str) -> None:
        store.release(order_id)

    return app
