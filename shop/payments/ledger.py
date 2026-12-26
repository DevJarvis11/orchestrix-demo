"""Every charge and refund, once. The balance of an order is the sum of its entries."""

from dataclasses import dataclass

from shop.common.db import Database

SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    key TEXT PRIMARY KEY,
    charge_key TEXT NOT NULL,
    amount_cents INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS entries_charge ON entries (charge_key);
"""


class UnknownCharge(Exception):
    pass


class TooMuch(Exception):
    """A refund of more than what is left of the charge."""


class KeyReused(Exception):
    """The same idempotency key came with a different amount."""


@dataclass(frozen=True)
class Entry:
    key: str
    charge_key: str
    amount_cents: int  # negative for refunds


class Ledger:
    def __init__(self, db: Database) -> None:
        self._db = db
        db.create(SCHEMA)

    def find(self, key: str) -> Entry | None:
        with self._db.transaction() as c:
            row = c.execute("SELECT * FROM entries WHERE key = ?", (key,)).fetchone()
        return Entry(**row) if row else None

    def charge(self, key: str, amount_cents: int) -> Entry:
        return self._add(Entry(key, key, amount_cents))

    def refund(self, key: str, charge_key: str, amount_cents: int) -> Entry:
        return self._add(Entry(key, charge_key, -amount_cents))

    def balance(self, charge_key: str) -> int:
        with self._db.transaction() as c:
            return self._balance(c, charge_key)

    @staticmethod
    def _balance(c, charge_key: str) -> int:  # noqa: ANN001
        row = c.execute(
            "SELECT coalesce(sum(amount_cents), 0) AS total FROM entries WHERE charge_key = ?",
            (charge_key,),
        ).fetchone()
        return row["total"]

    def _add(self, entry: Entry) -> Entry:
        """Check and write in one transaction, so two refunds cannot both pass the check."""
        with self._db.transaction() as c:
            row = c.execute("SELECT * FROM entries WHERE key = ?", (entry.key,)).fetchone()
            if row is not None:
                if Entry(**row) != entry:
                    raise KeyReused(entry.key)
                return entry
            if entry.amount_cents < 0:
                left = self._balance(c, entry.charge_key)
                if left == 0:
                    raise UnknownCharge(entry.charge_key)
                if left + entry.amount_cents < 0:
                    raise TooMuch(f"{left} cents left")
            c.execute(
                "INSERT INTO entries (key, charge_key, amount_cents) VALUES (?, ?, ?)",
                (entry.key, entry.charge_key, entry.amount_cents),
            )
        return entry
