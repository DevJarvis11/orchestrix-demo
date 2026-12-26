"""Switches for trouble that comes from outside the code. For demos and drills only.

SHOP_FAULTS_FILE names a JSON file, read again when it changes. Without it nothing is switched on.
"""

import json
import os
import threading
import time
from pathlib import Path
from typing import Any


class Faults:
    def __init__(self, path: str | None = None) -> None:
        self._path = Path(path) if path else None
        self._seen: float = -1
        self._on: dict[str, Any] = {}

    def get(self, name: str) -> Any:
        if self._path is not None:
            try:
                changed = self._path.stat().st_mtime
                if changed != self._seen:
                    self._on = json.loads(self._path.read_text())
                    self._seen = changed
            except (OSError, ValueError):
                pass  # missing or half written: keep what we had
        return self._on.get(name)


def from_env() -> Faults:
    return Faults(os.environ.get("SHOP_FAULTS_FILE"))


def in_background(faults: Faults, database: str) -> None:
    """The switches that need a thread of their own: a busy neighbour, a job holding the lock."""

    def burn() -> None:
        while True:
            if faults.get("cpu"):
                deadline = time.monotonic() + 0.05
                while time.monotonic() < deadline:
                    pass
            else:
                time.sleep(0.5)

    def hold_lock() -> None:
        import sqlite3

        while True:
            seconds = faults.get("db_lock")
            if not seconds:
                time.sleep(0.5)
                continue
            connection = sqlite3.connect(database, timeout=30, isolation_level=None)
            try:
                connection.execute("BEGIN IMMEDIATE")
                time.sleep(float(seconds))
                connection.execute("COMMIT")
            finally:
                connection.close()
            time.sleep(0.05)

    for job in (burn, burn, burn, hold_lock):
        threading.Thread(target=job, daemon=True).start()
