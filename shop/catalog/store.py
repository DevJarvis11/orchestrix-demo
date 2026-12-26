"""Products and stock."""

from dataclasses import dataclass

from shop.common.db import Database

SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    sku TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    price_cents INTEGER NOT NULL CHECK (price_cents >= 0),
    stock INTEGER NOT NULL CHECK (stock >= 0)
);
CREATE TABLE IF NOT EXISTS reservations (
    order_id TEXT NOT NULL,
    sku TEXT NOT NULL REFERENCES products (sku),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    PRIMARY KEY (order_id, sku)
);
"""


class OutOfStock(Exception):
    pass


class UnknownProduct(Exception):
    pass


@dataclass(frozen=True)
class Product:
    sku: str
    name: str
    price_cents: int
    stock: int


class CatalogStore:
    def __init__(self, db: Database) -> None:
        self._db = db
        db.create(SCHEMA)

    def add(self, product: Product) -> None:
        with self._db.transaction() as c:
            c.execute(
                "INSERT INTO products (sku, name, price_cents, stock) VALUES (?, ?, ?, ?)",
                (product.sku, product.name, product.price_cents, product.stock),
            )

    def get(self, sku: str) -> Product:
        with self._db.transaction() as c:
            row = c.execute("SELECT * FROM products WHERE sku = ?", (sku,)).fetchone()
        if row is None:
            raise UnknownProduct(sku)
        return Product(**row)

    def page(self, after: str = "", limit: int = 20) -> list[Product]:
        """Products in order of SKU, starting after the given one."""
        with self._db.transaction() as c:
            rows = c.execute(
                "SELECT * FROM products WHERE sku > ? ORDER BY sku LIMIT ?", (after, limit)
            ).fetchall()
        return [Product(**row) for row in rows]

    def reserve(self, order_id: str, items: dict[str, int]) -> None:
        """Take stock for an order: all items or none. Repeating it for one order does nothing."""
        with self._db.transaction() as c:
            seen = c.execute(
                "SELECT 1 FROM reservations WHERE order_id = ? LIMIT 1", (order_id,)
            ).fetchone()
            if seen is not None:
                return
            for sku, quantity in items.items():
                taken = c.execute(
                    "UPDATE products SET stock = stock - ? WHERE sku = ? AND stock >= ?",
                    (quantity, sku, quantity),
                )
                if taken.rowcount == 0:
                    raise OutOfStock(sku)
                c.execute(
                    "INSERT INTO reservations (order_id, sku, quantity) VALUES (?, ?, ?)",
                    (order_id, sku, quantity),
                )

    def release(self, order_id: str) -> None:
        """Give the stock of an order back. Repeating it does nothing."""
        with self._db.transaction() as c:
            rows = c.execute(
                "DELETE FROM reservations WHERE order_id = ? RETURNING sku, quantity", (order_id,)
            ).fetchall()
            for row in rows:
                c.execute(
                    "UPDATE products SET stock = stock + ? WHERE sku = ?",
                    (row["quantity"], row["sku"]),
                )
