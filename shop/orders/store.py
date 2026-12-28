"""Orders and their status."""

import json
from dataclasses import dataclass
from typing import Any

from shop.common.db import Database

SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL,
    items TEXT NOT NULL,
    total_cents INTEGER NOT NULL,
    status TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS orders_customer ON orders (customer_id, created_at);
"""

# What may follow each status. Paid orders can be shipped or refunded, never paid again.
NEXT = {
    "new": {"paid", "cancelled"},
    "paid": {"shipped", "refunded"},  # stays as it is while a refund is only partial
    "shipped": {"refunded"},
    "cancelled": set(),
    "refunded": set(),
}


class UnknownOrder(Exception):
    pass


class WrongStatus(Exception):
    pass


@dataclass(frozen=True)
class Order:
    id: str
    customer_id: str
    items: dict[str, int]
    total_cents: int
    status: str
    created_at: float


def _order(row: Any) -> Order:
    return Order(**{**dict(row), "items": json.loads(row["items"])})


class OrderStore:
    def __init__(self, db: Database) -> None:
        self._db = db
        db.create(SCHEMA)

    def add(self, order: Order) -> None:
        with self._db.transaction() as c:
            c.execute(
                "INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?)",
                (
                    order.id,
                    order.customer_id,
                    json.dumps(order.items),
                    order.total_cents,
                    order.status,
                    order.created_at,
                ),
            )

    def get(self, order_id: str) -> Order:
        with self._db.transaction() as c:
            row = c.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        if row is None:
            raise UnknownOrder(order_id)
        return _order(row)

    def of_customer(self, customer_id: str, limit: int = 20) -> list[Order]:
        """Newest first."""
        with self._db.transaction() as c:
            rows = c.execute(
                "SELECT * FROM orders WHERE customer_id = ? ORDER BY created_at DESC LIMIT ?",
                (customer_id, limit),
            ).fetchall()
        return [_order(row) for row in rows]

    def move(self, order_id: str, status: str) -> Order:
        """Change the status, if the current one allows it."""
        with self._db.transaction() as c:
            row = c.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
            if row is None:
                raise UnknownOrder(order_id)
            if status not in NEXT[row["status"]]:
                raise WrongStatus(f"{row['status']} -> {status}")
            c.execute("UPDATE orders SET status = ? WHERE id = ?", (status, order_id))
        return _order({**dict(row), "status": status})
