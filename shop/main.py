"""Start one service: `uvicorn --factory shop.main:catalog` (or `orders`, `payments`)."""

import httpx
from fastapi import FastAPI

from shop.catalog.app import create_app as catalog_app
from shop.catalog.store import CatalogStore
from shop.common.auth import Auth
from shop.common.db import Database
from shop.common.settings import load
from shop.orders.app import create_app as orders_app
from shop.orders.clients import CatalogClient, PaymentsClient
from shop.orders.store import OrderStore
from shop.payments.app import create_app as payments_app
from shop.payments.ledger import Ledger


def catalog() -> FastAPI:
    s = load()
    return catalog_app(CatalogStore(Database(s.database)), Auth(s.service_token, s.token_secret))


def payments() -> FastAPI:
    s = load()
    return payments_app(Ledger(Database(s.database)), Auth(s.service_token, s.token_secret))


def orders() -> FastAPI:
    s = load()
    return orders_app(
        OrderStore(Database(s.database)),
        CatalogClient(
            httpx.Client(base_url=s.catalog_url, timeout=s.request_timeout), s.service_token
        ),
        PaymentsClient(
            httpx.Client(base_url=s.payments_url, timeout=s.request_timeout), s.service_token
        ),
        Auth(s.service_token, s.token_secret),
    )
