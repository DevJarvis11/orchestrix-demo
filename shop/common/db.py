"""SQLite access. Every service has its own tables and opens its own connections."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager


class Database:
    def __init__(self, path: str) -> None:
        self.path = path

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Commit if the block succeeds, roll back if it raises.

        BEGIN IMMEDIATE takes the write lock at the start, so a read followed by a write in the
        same block cannot be interleaved with another writer.
        """
        connection = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.execute("COMMIT")
        except BaseException:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise
        finally:
            connection.close()

    def create(self, schema: str) -> None:
        connection = sqlite3.connect(self.path)
        try:
            connection.executescript(schema)
        finally:
            connection.close()
