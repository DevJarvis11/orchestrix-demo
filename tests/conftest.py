"""The three services wired together in one process, each with its own database file."""

from dataclasses import dataclass
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from shop.catalog.app import create_app as catalog_app
from shop.catalog.store import CatalogStore, Product
from shop.common.auth import Auth, make_token
from shop.common.db import Database
from shop.orders.app import create_app as orders_app
from shop.orders.clients import CatalogClient, PaymentsClient
from shop.orders.store import OrderStore
from shop.payments.app import create_app as payments_app
from shop.payments.ledger import Ledger

SERVICE_TOKEN = "service-token-for-tests"
SECRET = "token-secret-for-tests"


@dataclass
class Shop:
    catalog: TestClient
    orders: TestClient
    payments: TestClient
    products: CatalogStore
    order_store: OrderStore
    ledger: Ledger

    @staticmethod
    def sign_in(customer_id: str = "ann") -> dict[str, str]:
        return {"Authorization": f"Bearer {make_token(SECRET, customer_id)}"}

    def buy(self, items: dict[str, int], customer_id: str = "ann", **more):
        body = {"items": items, "card_token": "ok", **more}
        return self.orders.post("/orders", json=body, headers=self.sign_in(customer_id))


@pytest.fixture
def shop(tmp_path: Path) -> Shop:
    auth = Auth(SERVICE_TOKEN, SECRET)
    products = CatalogStore(Database(str(tmp_path / "catalog.db")))
    products.add(Product("mug", "Mug", 1200, 5))
    products.add(Product("pen", "Pen", 150, 100))
    ledger = Ledger(Database(str(tmp_path / "payments.db")))
    order_store = OrderStore(Database(str(tmp_path / "orders.db")))
    catalog = TestClient(catalog_app(products, auth))
    payments = TestClient(payments_app(ledger, auth))
    orders = TestClient(
        orders_app(
            order_store,
            CatalogClient(catalog, SERVICE_TOKEN),
            PaymentsClient(payments, SERVICE_TOKEN),
            auth,
        )
    )
    return Shop(catalog, orders, payments, products, order_store, ledger)
